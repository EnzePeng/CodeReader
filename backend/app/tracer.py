"""链路追踪（Feature Trace）：确定性调用图遍历 + 单次受限模型解说。

与 ADR-001/ADR-002 一致的红线：
- 遍历、步骤与 Mermaid 时序图完全来自 CodeIndex 已解析（resolved 且
  高置信度）的调用边；歧义绑定只进入「可能分支」，绝不混入主链；
- 模型只做一次受限任务：为每条边写不超过 80 字的流程说明，输出经
  ``structured_complete`` JSON Schema 强约束，失败降级为确定性模板句；
- 无网络、无写入、遍历范围严格限定在已索引的项目内符号。
"""
from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, List, Optional, Tuple

from . import cache, llm
from .config import get_config, model_id

TRACE_PROMPT_VERSION = "trace-v2"

_NARRATION_SCHEMA = {
    "type": "object",
    "properties": {
        "notes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "note": {"type": "string"},
                },
                "required": ["id", "note"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["notes"],
    "additionalProperties": False,
}

_SYSTEM_PROMPT = (
    "你是资深工程师，为离线代码阅读工具解释调用链。"
    "只依据给出的调用边材料（调用方、被调方、调用点表达式与位置）作答，"
    "绝不推断材料之外的实现细节。"
    "输出必须是符合给定 JSON Schema 的单一对象。"
)


def trace_cache_key(start: Dict[str, Any], *, direction: str) -> str:
    cfg = get_config()["trace"]
    return cache.make_key(
        "trace", TRACE_PROMPT_VERSION,
        str(start.get("source_hash") or ""), str(start.get("symbol_key") or ""),
        direction, str(cfg["depth"]), str(cfg["branch_width"]),
        str(cfg["max_nodes"]), str(cfg["min_confidence"]),
        model_id(), str(bool(get_config()["llama"].get("thinking", False))),
    )


def _node(row: Dict[str, Any], hop: int) -> Dict[str, Any]:
    return {
        "symbol_id": int(row["symbol_id"]),
        "name": str(row["symbol_name"]),
        "qualified_name": str(row["qualified_name"]),
        "kind": str(row["symbol_kind"]),
        "signature": str(row["symbol_signature"] or ""),
        "path": str(row["symbol_path"]),
        "module": str(row["symbol_module"] or ""),
        "start_line": int(row["symbol_start_line"]),
        "end_line": int(row["symbol_end_line"]),
        "hop": hop,
    }


def resolve_start(
    index: Any, root: Any, *, path: str, line: Optional[int], symbol: str,
) -> Optional[Dict[str, Any]]:
    """Pick the trace start symbol; innermost enclosing symbol wins."""
    rows: List[Dict[str, Any]] = []
    if path and line:
        rows = index.resolve_symbol_rows(root, path=path, line=line,
                                         expression=symbol or "")
    if not rows and symbol:
        rows = index.resolve_symbol_rows(root, path=path or "", expression=symbol)
    if not rows and symbol:
        rows = index.symbol_rows(root, symbol, current_file=path or "")
    if not rows:
        return None

    def rank(row: Dict[str, Any]) -> Tuple[int, int]:
        kind_rank = {"function": 0, "method": 0}.get(str(row.get("kind")), 1)
        span = int(row["end_line"]) - int(row["start_line"])
        return kind_rank, span

    rows = sorted(rows, key=rank)
    chosen = dict(rows[0])
    if line is not None:
        chosen["anchor_line"] = int(line)
    return chosen


def _collect_graph(
    index: Any, root: Any, start: Dict[str, Any], *,
    direction: str, depth: int, branch_width: int,
    max_nodes: int, min_confidence: float,
) -> Dict[str, Any]:
    """Deterministic BFS over resolved call edges, frontier by frontier."""
    start_node = {
        "symbol_id": int(start["id"]),
        "name": str(start["name"]),
        "qualified_name": str(start["qualified_name"]),
        "kind": str(start["kind"]),
        "signature": str(start.get("signature") or ""),
        "path": str(start["path"]),
        "module": str(start.get("module_name") or ""),
        "start_line": int(start["start_line"]),
        "end_line": int(start["end_line"]),
        "hop": 0,
    }
    nodes: Dict[int, Dict[str, Any]] = {int(start["id"]): start_node}
    ordered_nodes: List[Dict[str, Any]] = [start_node]
    edges: List[Dict[str, Any]] = []
    seen_edges: set = set()
    branches: List[Dict[str, Any]] = []
    truncated = False

    frontier = [start_node]
    for hop in range(1, max(1, depth) + 1):
        next_frontier: List[Dict[str, Any]] = []
        for node in frontier:
            if len(nodes) >= max_nodes:
                truncated = True
                break
            rows = index.trace_edge_rows(
                root, node["symbol_id"], direction,
                min_confidence=min_confidence, limit=branch_width)
            for row in rows:
                edge_key = (str(row["call_path"]), int(row["call_start_line"]),
                            str(row["callee_expr"]))
                upstream = direction == "upstream"
                edge = {
                    "id": f"E{len(edges) + 1}",
                    # Traversal moves away from the start in either mode, but
                    # a call edge always points caller -> callee.  During an
                    # upstream traversal row is the caller and node the callee.
                    "from": int(row["symbol_id"]) if upstream else node["symbol_id"],
                    "to": node["symbol_id"] if upstream else int(row["symbol_id"]),
                    "from_name": str(row["symbol_name"]) if upstream else node["name"],
                    "to_name": node["name"] if upstream else str(row["symbol_name"]),
                    "call_path": str(row["call_path"]),
                    "call_start_line": int(row["call_start_line"]),
                    "call_end_line": int(row["call_end_line"]),
                    "callee_expr": str(row["callee_expr"] or ""),
                    "confidence": float(row["confidence"]),
                }
                if edge_key not in seen_edges:
                    seen_edges.add(edge_key)
                    edges.append(edge)
                if int(row["symbol_id"]) not in nodes:
                    if len(nodes) >= max_nodes:
                        truncated = True
                        continue
                    node_row = _node(row, hop)
                    nodes[node_row["symbol_id"]] = node_row
                    ordered_nodes.append(node_row)
                    next_frontier.append(node_row)
            ambiguous = index.trace_ambiguous_rows(
                root, node["symbol_id"], direction, limit=branch_width)
            for row in ambiguous:
                branches.append({
                    "from_symbol": node["name"],
                    "from_path": node["path"],
                    "callee_name": str(row["callee_name"]),
                    "callee_expr": str(row["callee_expr"] or ""),
                    "call_path": str(row["path"]),
                    "call_line": int(row["start_line"]),
                })
        if truncated or not next_frontier:
            break
        frontier = next_frontier
    return {
        "nodes": ordered_nodes,
        "edges": edges,
        "possible_branches": branches,
        "truncated": truncated,
    }


def _narration_material(graph: Dict[str, Any], direction: str) -> str:
    lines = []
    node_index = {node["symbol_id"]: node for node in graph["nodes"]}
    for edge in graph["edges"]:
        target = node_index.get(edge["to"], {})
        lines.append(
            f"{edge['id']}: `{edge['from_name']}` "
            f"({edge['call_path']}:{edge['call_start_line']}) 调用 "
            f"`{edge['to_name']}` ({target.get('path', '')}:"
            f"{target.get('start_line', 0)})，表达式：{edge['callee_expr'] or '直接调用'}")
    arrow = "被调方" if direction == "downstream" else "调用方"
    return f"调用方向：{arrow}\n" + "\n".join(lines)


async def _narrate(
    graph: Dict[str, Any], direction: str, *, use_model: bool = True,
) -> Dict[str, str]:
    """One bounded model call for all edges; deterministic template fallback."""
    fallback = {
        edge["id"]: f"`{edge['from_name']}` 调用 `{edge['to_name']}`"
                    f"（{edge['callee_expr'] or '直接调用'}）"
        for edge in graph["edges"]
    }
    if not graph["edges"]:
        return {}
    cfg = get_config()["trace"]
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": (
            f"{_narration_material(graph, direction)}\n\n"
            "为上面每条调用边写一条不超过 80 字的流程说明，说明这一步发生了什么、"
            "数据如何流动。只能使用材料中的名称、位置与表达式，不要编造参数含义。"
            "notes 数组必须覆盖全部边，id 原样照抄。")},
    ]
    if not use_model:
        return fallback
    try:
        value = await llm.structured_complete(
            messages, _NARRATION_SCHEMA,
            max_tokens=int(cfg["narration_max_tokens"]))
    except Exception:
        return fallback
    notes: Dict[str, str] = {}
    for item in value.get("notes") or []:
        if not isinstance(item, dict):
            continue
        note_id = str(item.get("id") or "")
        note = str(item.get("note") or "").strip().splitlines()[0][:100] \
            if item.get("note") else ""
        if note_id in fallback and note:
            notes[note_id] = note
    return {**fallback, **notes}


def sequence_diagram_mermaid(graph: Dict[str, Any], limit: int = 24) -> str:
    """Deterministic Mermaid sequence diagram; participants are modules."""
    edges = graph["edges"][:max(0, limit)]
    if not edges:
        return ""
    node_index = {node["symbol_id"]: node for node in graph["nodes"]}
    participants: Dict[str, str] = {}

    def participant(symbol_id: Optional[int], fallback_module: str = "") -> str:
        module = ""
        if symbol_id is not None and symbol_id in node_index:
            module = node_index[symbol_id]["module"] or _module_of(
                node_index[symbol_id]["path"])
        module = module or fallback_module or "project"
        if module not in participants:
            participants[module] = f"p{len(participants)}"
        return participants[module]

    # First pass registers participants in edge order, second pass emits them
    # before the arrows so the diagram declares what it uses.
    registrations = [
        (participant(edge["from"]),
         participant(edge["to"], _module_of(edge["call_path"])),
         (edge["callee_expr"] or edge["to_name"])[:40])
        for edge in edges
    ]
    lines = ["sequenceDiagram"]
    for module, alias in participants.items():
        lines.append(f"    participant {alias} as {module}")
    for source, target, label in registrations:
        lines.append(f"    {source}->>{target}: {label}")
    return "\n".join(lines)


def _module_of(path: str) -> str:
    parts = path.split("/")
    return parts[0] if len(parts) > 1 else "."


def build_result(
    start: Dict[str, Any], graph: Dict[str, Any], direction: str,
    notes: Dict[str, str],
) -> Dict[str, Any]:
    edge_by_node: Dict[int, Dict[str, Any]] = {}
    for edge in graph["edges"]:
        arrival_id = edge["to"] if direction == "downstream" else edge["from"]
        edge_by_node.setdefault(arrival_id, edge)
    steps: List[Dict[str, Any]] = [{
        "hop": 0, "node": graph["nodes"][0], "edge": None,
        "note": "追踪起点",
    }]
    for node in graph["nodes"][1:]:
        edge = edge_by_node.get(node["symbol_id"])
        steps.append({
            "hop": node["hop"],
            "node": node,
            "edge": edge,
            "note": notes.get(edge["id"], "") if edge else "",
        })
    return {
        "start": {
            "name": start["name"], "qualified_name": start["qualified_name"],
            "path": start["path"], "start_line": start["start_line"],
            "end_line": start["end_line"], "kind": start["kind"],
            "signature": start.get("signature") or "",
        },
        "direction": direction,
        "steps": steps,
        "edges": graph["edges"],
        "possible_branches": graph["possible_branches"],
        "truncated": graph["truncated"],
        "mermaid": sequence_diagram_mermaid(graph),
    }


async def trace_stream(
    index: Any, root: Any, *,
    path: str, line: Optional[int], symbol: str, direction: str,
    refresh: bool = False,
    should_stop: Optional[Callable[[], Awaitable[bool]]] = None,
    use_model: bool = True,
) -> AsyncIterator[Dict[str, Any]]:
    """Yield trace progress events; the final event carries the result."""
    cfg = get_config()["trace"]
    loop = asyncio.get_running_loop()
    start = await loop.run_in_executor(
        None, lambda: resolve_start(
            index, root, path=path, line=line, symbol=symbol))
    if start is None:
        yield {"type": "error", "code": "trace_start_not_found",
               "message": "未在索引中找到起始符号；请先定位到函数、方法或类"}
        return
    key = trace_cache_key(start, direction=direction)
    if not refresh:
        cached = cache.get(key)
        if cached:
            try:
                payload = json.loads(cached)
            except (TypeError, ValueError):
                payload = None
            if isinstance(payload, dict) and payload.get("steps") is not None:
                payload["cached"] = True
                yield {"type": "status", "stage": "cache", "message": "命中缓存"}
                yield {"type": "complete", "result": payload}
                return

    yield {"type": "status", "stage": "resolve",
           "message": f"起点：{start['qualified_name'] or start['name']}"}
    graph = await loop.run_in_executor(
        None,
        lambda: _collect_graph(
            index, root, start, direction=direction,
            depth=int(cfg["depth"]), branch_width=int(cfg["branch_width"]),
            max_nodes=int(cfg["max_nodes"]),
            min_confidence=float(cfg["min_confidence"])))
    if not graph["edges"]:
        result = build_result(start, graph, direction, {})
        result["cached"] = False
        cache.put(key, str(start["path"]), "trace",
                  json.dumps(result, ensure_ascii=False), model_id())
        yield {"type": "complete", "result": result}
        return

    yield {"type": "status", "stage": "narrate",
           "message": f"已收集 {len(graph['edges'])} 条调用边，正在生成流程说明"}
    if should_stop is not None and await should_stop():
        yield {"type": "cancelled", "stage": "narrate"}
        return
    notes = await _narrate(graph, direction, use_model=use_model)
    result = build_result(start, graph, direction, notes)
    result["cached"] = False
    cache.put(key, str(start["path"]), "trace",
              json.dumps(result, ensure_ascii=False), model_id())
    yield {"type": "complete", "result": result}


def trace_markdown(payload: Dict[str, Any], project_name: str) -> str:
    start = payload.get("start") or {}
    title = start.get("qualified_name") or start.get("name") or "调用链"
    direction = "下游被调方向" if payload.get("direction") == "downstream" else "上游调用方向"
    lines = [f"# {project_name} · 调用链追踪：`{title}`", "",
             f"- 方向：{direction}",
             f"- 起点：`{start.get('path')}:{start.get('start_line')}`", ""]
    mermaid = payload.get("mermaid") or ""
    if mermaid:
        lines += ["```mermaid", mermaid, "```", ""]
    lines += ["## 步骤", ""]
    for index, step in enumerate(payload.get("steps") or [], start=1):
        node = step.get("node") or {}
        edge = step.get("edge") or {}
        location = f"{node.get('path')}:{node.get('start_line')}-{node.get('end_line')}"
        lines.append(f"{index}. **`{node.get('qualified_name') or node.get('name')}`** — `{location}`")
        if edge:
            lines.append(f"   - 调用点：`{edge.get('call_path')}:{edge.get('call_start_line')}`"
                         f"（表达式 `{edge.get('callee_expr') or '直接调用'}`）")
        if step.get("note"):
            lines.append(f"   - {step['note']}")
    branches = payload.get("possible_branches") or []
    if branches:
        lines += ["", "## 可能的分支（索引无法唯一确定，未计入主链）", ""]
        for branch in branches:
            lines.append(
                f"- `{branch.get('callee_name')}` 于 "
                f"`{branch.get('call_path')}:{branch.get('call_line')}`"
                f"（表达式 `{branch.get('callee_expr') or '直接调用'}`）")
    lines += ["", "---", "",
              "本调用链由 CodeReader 确定性索引遍历生成，"
              "每条边都对应真实源码位置；流程说明基于调用边材料生成。", ""]
    return "\n".join(lines)


__all__ = [
    "TRACE_PROMPT_VERSION",
    "build_result",
    "resolve_start",
    "sequence_diagram_mermaid",
    "trace_cache_key",
    "trace_markdown",
    "trace_stream",
]
