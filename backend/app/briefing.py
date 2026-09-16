"""项目简报（Project Briefing）：确定性骨架 + 受限模型摘要层。

设计红线（ADR-002）：
- 入口点、目录导览、模块依赖图、核心抽象排名与阅读顺序 100% 由 CodeIndex
  确定性计算，模型不参与任何"架构判断"；
- 模型只做三类受限任务——文件一句话职责、模块聚合说明、项目定位——输入
  全部来自索引事实，输出经 ``structured_complete`` JSON Schema 强约束；
- 任何模型失败都降级为确定性大纲文本。最差结果是"难看但真实"，
  绝不出现"好看但编造"。
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, List, Optional, Tuple

from . import cache, llm
from .config import get_config, model_id

BRIEFING_PROMPT_VERSION = "briefing-v1"

_ENTRY_LINE_PATTERNS: List[Tuple[re.Pattern[str], int, str]] = [
    (re.compile(r"if\s+__name__\s*=="), 0, "main_guard"),
    (re.compile(r"\buvicorn\.run\s*\("), 1, "uvicorn"),
    (re.compile(r"=\s*FastAPI\s*\("), 2, "fastapi"),
    (re.compile(r"Flask\s*\(\s*__name__"), 2, "flask"),
    (re.compile(r"argparse\.ArgumentParser\s*\("), 3, "cli"),
    (re.compile(r"@click\.command|@app\.command|typer\.Typer\s*\("), 3, "cli"),
]

_ENTRY_LABELS = {
    "main_guard": "main 入口守卫",
    "uvicorn": "uvicorn 启动调用",
    "fastapi": "FastAPI 应用定义",
    "flask": "Flask 应用定义",
    "cli": "命令行入口",
    "module_entry": "包入口模块",
    "convention": "命名约定入口",
}

_KIND_LABELS = {"class": "类", "function": "函数", "method": "方法",
                "type_alias": "类型别名"}

_FILE_SCHEMA = {
    "type": "object",
    "properties": {"summary": {"type": "string"}},
    "required": ["summary"],
    "additionalProperties": False,
}

_MODULE_SCHEMA = {
    "type": "object",
    "properties": {"summary": {"type": "string"}},
    "required": ["summary"],
    "additionalProperties": False,
}

_PROJECT_SCHEMA = {
    "type": "object",
    "properties": {
        "positioning": {"type": "string"},
        "overview": {"type": "string"},
        "mechanisms": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["positioning", "overview", "mechanisms"],
    "additionalProperties": False,
}

_SYSTEM_PROMPT = (
    "你是资深工程师，为离线代码阅读工具撰写项目导读。"
    "只允许依据用户材料中出现的真实内容作答，绝不推断材料之外的事实。"
    "输出必须是符合给定 JSON Schema 的单一对象，不要输出散文或代码块。"
)


def _top_dir(path: str) -> str:
    parts = path.split("/")
    return parts[0] if len(parts) > 1 else "."


def _display_dir(dir_key: str) -> str:
    return "（根目录）" if dir_key == "." else dir_key + "/"


def compute_signature(snapshot: Dict[str, Any]) -> str:
    import hashlib

    digest = hashlib.sha256()
    for row in snapshot["files"]:
        digest.update(f"{row['path']}|{row['source_hash']}\n".encode("utf-8"))
    return digest.hexdigest()


def _project_signature_key(signature: str) -> str:
    cfg = get_config()
    return cache.make_key(
        "briefing-project", BRIEFING_PROMPT_VERSION, signature,
        model_id(), str(bool(cfg["llama"].get("thinking", False))),
    )


def file_summary_key(source_hash: str) -> str:
    cfg = get_config()
    return cache.make_key(
        "briefing-file", BRIEFING_PROMPT_VERSION, source_hash,
        model_id(), str(bool(cfg["llama"].get("thinking", False))),
    )


def _is_test_path(path: str) -> bool:
    parts = path.split("/")
    return any(part == "tests" or (part.startswith("test_") and part.endswith(".py"))
               for part in parts)


def _entry_points(snapshot: Dict[str, Any]) -> List[Dict[str, Any]]:
    entries: Dict[Tuple[str, int, str], int] = {}
    for chunk in snapshot["entry_chunks"]:
        base = int(chunk["start_line"])
        for offset, line in enumerate(str(chunk["content"]).splitlines()):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            for pattern, priority, kind in _ENTRY_LINE_PATTERNS:
                if pattern.search(line):
                    key = (str(chunk["path"]), base + offset, kind)
                    entries.setdefault(key, priority)
                    break
    pattern_paths = {key[0] for key in entries}
    for row in snapshot["files"]:
        path = str(row["path"])
        if path in pattern_paths:
            continue
        if path.endswith("__main__.py"):
            entries.setdefault((path, 1, "module_entry"), 1)
            continue
        name = path.rsplit("/", 1)[-1]
        if name in ("main.py", "app.py", "manage.py", "run.py", "cli.py"):
            entries.setdefault((path, 1, "convention"), 4)
    # 测试文件里的 __main__ 守卫会把真实入口挤出列表：确定性降权，
    # 同优先级下非测试路径排前。
    ordered = sorted(
        entries.items(),
        key=lambda item: (item[1], _is_test_path(item[0][0]), item[0][0], item[0][1]))
    return [
        {"path": path, "line": line, "kind": kind, "label": _ENTRY_LABELS[kind]}
        for (path, line, kind), _ in ordered[:12]
    ]


def _edge_nodes(source: str, target: str) -> Tuple[str, str]:
    """Name both endpoints of one import edge at the first directory segment
    where their paths diverge (minimal distinguishing prefix).

    ``backend/run.py`` vs ``backend/app/config.py`` → ("backend", "backend/app");
    two files in the same directory collapse to the same node and drop out;
    a root file is the "." node. This adapts to flat and nested layouts alike
    without any per-repo configuration.
    """
    source_dirs = source.split("/")[:-1]
    target_dirs = target.split("/")[:-1]
    common = 0
    while (common < len(source_dirs) and common < len(target_dirs)
           and source_dirs[common] == target_dirs[common]):
        common += 1
    source_node = "/".join(source_dirs[:common + 1]) if source_dirs else "."
    target_node = "/".join(target_dirs[:common + 1]) if target_dirs else "."
    return source_node, target_node


def _module_edges(
    snapshot: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    module_to_path: Dict[str, str] = {}
    for row in snapshot["files"]:
        if row["language"] == "python" and row["module_name"]:
            module_to_path.setdefault(str(row["module_name"]), str(row["path"]))
    import_refs: Dict[str, int] = {}
    weights: Dict[Tuple[str, str], int] = {}
    for row in snapshot["imports"]:
        module = str(row["module"])
        source = str(row["path"])
        target = module_to_path.get(module)
        if target is None:
            candidates = [name for name in module_to_path
                          if name == module or name.startswith(module + ".")]
            if candidates:
                target = module_to_path[min(candidates, key=len)]
        if target is None:
            # 仓库根与 Python 根不一致的常见布局（backend/run.py 里
            # `import app.config` 而索引模块名是 backend.app.config）：
            # 用确定性的后缀匹配兜底，多个候选时取最短模块名。
            suffix = "." + module
            candidates = [name for name in module_to_path
                          if name.endswith(suffix)]
            if candidates:
                target = module_to_path[min(candidates, key=len)]
        if target is None or target == source:
            continue
        import_refs[target] = import_refs.get(target, 0) + 1
        source_dir, target_dir = _edge_nodes(source, target)
        if source_dir != target_dir:
            key = (source_dir, target_dir)
            weights[key] = weights.get(key, 0) + 1
    edges = [
        {"from": source, "to": target, "weight": weight}
        for (source, target), weight in
        sorted(weights.items(), key=lambda item: (-item[1], item[0]))
    ]
    return edges, import_refs


def _core_files(
    snapshot: Dict[str, Any],
    import_refs: Dict[str, int],
    top_files: int,
) -> List[Dict[str, Any]]:
    symbols_by_path: Dict[str, List[Dict[str, Any]]] = {}
    for row in snapshot["symbols"]:
        symbols_by_path.setdefault(str(row["path"]), []).append(row)
    kind_rank = {"class": 0, "function": 1, "type_alias": 2, "method": 3}

    def sort_key(row: Dict[str, Any]) -> Tuple[int, int]:
        return (kind_rank.get(str(row["kind"]), 4), int(row["start_line"]))

    ranked: List[Dict[str, Any]] = []
    for row in snapshot["files"]:
        path = str(row["path"])
        if row["language"] != "python":
            continue
        symbols = sorted(symbols_by_path.get(path, []), key=sort_key)
        if not symbols:
            continue
        inbound = int(snapshot["inbound"].get(path, 0))
        refs = int(import_refs.get(path, 0))
        score = inbound * 2 + refs
        if score <= 0:
            continue
        ranked.append({
            "path": path,
            "score": score,
            "resolved_inbound": inbound,
            "import_refs": refs,
            "line_count": int(row["line_count"]),
            "source_hash": str(row["source_hash"]),
            "symbols": [
                {"name": str(s["name"]), "kind": str(s["kind"]),
                 "signature": str(s["signature"]), "start_line": int(s["start_line"])}
                for s in symbols[:8]
            ],
        })
    ranked.sort(key=lambda item: (-item["score"], item["path"]))
    return ranked[:max(1, top_files)]


def module_graph_mermaid(edges: List[Dict[str, Any]], limit: int = 24) -> str:
    selected = [edge for edge in edges if edge["weight"] > 0][:max(0, limit)]
    if not selected:
        return ""
    nodes: Dict[str, str] = {}
    lines = ["graph LR"]

    def node_id(dir_key: str) -> str:
        if dir_key not in nodes:
            nodes[dir_key] = f"d{len(nodes)}"
        return nodes[dir_key]

    for edge in selected:
        lines.append(
            f'    {node_id(edge["from"])}["{_display_dir(edge["from"])}"] '
            f'--> {node_id(edge["to"])}["{_display_dir(edge["to"])}"]')
    return "\n".join(lines)


def build_skeleton(snapshot: Dict[str, Any], top_files: int) -> Dict[str, Any]:
    """Pure deterministic project skeleton; no model involvement."""
    files = snapshot["files"]
    languages: Dict[str, int] = {}
    directories: Dict[str, Dict[str, Any]] = {}
    for row in files:
        language = str(row["language"])
        languages[language] = languages.get(language, 0) + 1
        dir_key = _top_dir(str(row["path"]))
        bucket = directories.setdefault(
            dir_key, {"path": dir_key, "label": _display_dir(dir_key),
                      "file_count": 0, "languages": {}})
        bucket["file_count"] += 1
        bucket["languages"][language] = bucket["languages"].get(language, 0) + 1

    edges, import_refs = _module_edges(snapshot)
    core = _core_files(snapshot, import_refs, top_files)

    reading_order: List[Dict[str, Any]] = []
    seen_paths: set = set()
    for entry in _entry_points(snapshot)[:3]:
        if entry["path"] in seen_paths:
            continue
        seen_paths.add(entry["path"])
        reading_order.append({
            "path": entry["path"], "line": entry["line"],
            "label": entry["path"].rsplit("/", 1)[-1],
            "reason": f"入口点：{entry['label']}",
        })
    for item in core:
        if len(reading_order) >= 11:
            break
        if item["path"] in seen_paths:
            continue
        seen_paths.add(item["path"])
        line = item["symbols"][0]["start_line"] if item["symbols"] else 1
        reading_order.append({
            "path": item["path"], "line": line,
            "label": item["path"].rsplit("/", 1)[-1],
            "reason": f"被 {item['resolved_inbound']} 处调用、"
                      f"{item['import_refs']} 个文件导入",
        })

    return {
        "project": {
            "total_files": len(files),
            "languages": dict(sorted(languages.items(), key=lambda kv: -kv[1])),
            "total_directories": len(directories),
        },
        "entry_points": _entry_points(snapshot),
        "directories": sorted(
            directories.values(),
            key=lambda bucket: (-bucket["file_count"], bucket["path"]),
        ),
        "module_edges": edges,
        "module_graph_mermaid": module_graph_mermaid(edges),
        "core_files": core,
        "reading_order": reading_order,
    }


def deterministic_file_summary(
    path: str, language: str, symbols: List[Dict[str, Any]],
    inbound: int, import_refs: int,
) -> str:
    if language != "python" or not symbols:
        return f"普通{language}文件，索引未提取到顶层定义。"
    names = "、".join(
        f"{_KIND_LABELS.get(str(s['kind']), str(s['kind']))} `{s['name']}`"
        for s in symbols[:5]
    )
    parts = [f"包含 {len(symbols)} 个顶层定义（{names}）"]
    if inbound:
        parts.append(f"被项目内 {inbound} 处已解析调用引用")
    if import_refs:
        parts.append(f"被 {import_refs} 个文件导入")
    return "；".join(parts) + "。"


def _clamp_text(value: Any, limit: int) -> str:
    text = str(value or "").strip().splitlines()[0] if value else ""
    return text[:limit]


def _file_outline(item: Dict[str, Any]) -> str:
    lines = [f"- {_KIND_LABELS.get(s['kind'], s['kind'])} {s['name']}：{s['signature']}"
             for s in item["symbols"]]
    return "\n".join(lines) or "（索引未提取到顶层定义）"


async def _summarize_file(
    item: Dict[str, Any], *, use_model: bool = True,
) -> Tuple[str, str]:
    """One bounded model task; falls back to the deterministic outline text."""
    cfg = get_config()["briefing"]
    outline = _file_outline(item)
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": (
            f"文件路径：{item['path']}\n顶层定义：\n{outline}\n\n"
            "用不超过 60 个汉字概括这个文件在项目中的职责。"
            "只能描述上面列出的定义与数字，不要推测未列出的行为。")},
    ]
    for _ in range(2 if use_model else 0):
        try:
            value = await llm.structured_complete(
                messages, _FILE_SCHEMA,
                max_tokens=int(cfg["file_summary_max_tokens"]))
            summary = _clamp_text(value.get("summary"), 120)
            if summary:
                return summary, "model"
        except Exception:
            continue
    return deterministic_file_summary(
        item["path"], "python", item["symbols"],
        item["resolved_inbound"], item["import_refs"]), "deterministic"


def _module_material(
    dir_key: str, files: List[Dict[str, Any]],
    file_summaries: Dict[str, str],
) -> str:
    lines = [f"- {row['path']}：{file_summaries.get(row['path'], '')}".rstrip("：")
             for row in files[:16]]
    return f"目录 {dir_key}/ 下的文件：\n" + "\n".join(lines)


async def _summarize_module(
    dir_key: str, material: str, *, use_model: bool = True,
) -> Tuple[str, str]:
    cfg = get_config()["briefing"]
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": (
            f"{material}\n\n"
            "用不超过 80 个汉字概括这个目录（模块）的整体职责。"
            "只能概括材料中出现的内容。")},
    ]
    for _ in range(2 if use_model else 0):
        try:
            value = await llm.structured_complete(
                messages, _MODULE_SCHEMA,
                max_tokens=int(cfg["module_summary_max_tokens"]))
            summary = _clamp_text(value.get("summary"), 160)
            if summary:
                return summary, "model"
        except Exception:
            continue
    return f"该目录聚合了下列文件（由索引确定）：{'、'.join(material.splitlines()[1:9])}", "deterministic"


async def _summarize_project(
    skeleton: Dict[str, Any], modules: Dict[str, str], *, use_model: bool = True,
) -> Tuple[Dict[str, Any], str]:
    cfg = get_config()["briefing"]
    entry_lines = "\n".join(
        f"- {e['path']}:{e['line']}（{e['label']}）"
        for e in skeleton["entry_points"][:6]) or "（未发现显式入口点）"
    module_lines = "\n".join(
        f"- {key}/：{modules[key]}" for key in list(modules)[:12])
    core_lines = "\n".join(
        f"- {item['path']}（被 {item['resolved_inbound']} 处调用、"
        f"{item['import_refs']} 个文件导入）"
        for item in skeleton["core_files"][:12])
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": (
            f"语言分布：{skeleton['project']['languages']}\n"
            f"入口点：\n{entry_lines}\n\n模块职责：\n{module_lines}\n\n"
            f"核心文件：\n{core_lines}\n\n"
            "基于以上事实输出：1) positioning：不超过 40 字的项目一句话定位；"
            "2) overview：不超过 300 字的项目导览（结构、职责、入口）；"
            "3) mechanisms：最多 6 条，每条不超过 30 字，指出值得优先阅读的机制。"
            "不得引入材料之外的事实。")},
    ]
    for _ in range(2 if use_model else 0):
        try:
            value = await llm.structured_complete(
                messages, _PROJECT_SCHEMA,
                max_tokens=int(cfg["project_summary_max_tokens"]))
            mechanisms = [_clamp_text(item, 60)
                          for item in (value.get("mechanisms") or [])][:6]
            positioning = _clamp_text(value.get("positioning"), 80)
            overview = str(value.get("overview") or "").strip()[:900]
            if positioning and overview:
                return ({
                    "positioning": positioning,
                    "overview": overview,
                    "mechanisms": mechanisms,
                }, "model")
        except Exception:
            continue
    top_dirs = [bucket["label"] for bucket in skeleton["directories"][:3]]
    mechanisms = [
        f"优先阅读 `{item['symbols'][0]['name']}`（{item['path']}）"
        for item in skeleton["core_files"][:6] if item["symbols"]]
    return ({
        "positioning": f"包含 {skeleton['project']['total_files']} 个文件的项目，"
                       f"主要目录：{'、'.join(top_dirs)}。",
        "overview": (
            f"索引统计：{skeleton['project']['total_files']} 个文件，"
            f"语言分布 {skeleton['project']['languages']}。"
            f"显式入口点：{entry_lines.count(chr(10)) + 1 if entry_lines != '（未发现显式入口点）' else 0} 个。"
            "以下模块与核心文件排名完全由调用图与导入关系计算得出，详见下方各节。"),
        "mechanisms": mechanisms,
    }, "deterministic")


def load_cached_briefing(
    snapshot: Dict[str, Any], skeleton: Dict[str, Any],
) -> Dict[str, Any]:
    """Assemble the GET payload: fresh skeleton + whatever summaries are cached."""
    signature = compute_signature(snapshot)
    model = model_id()
    thinking = bool(get_config()["llama"].get("thinking", False))
    payload: Dict[str, Any] = {
        "signature": signature,
        "skeleton": skeleton,
        "prompt_version": BRIEFING_PROMPT_VERSION,
        "summary_state": {"status": "missing", "model": model, "thinking": thinking},
        "files": {},
        "modules": {},
        "positioning": None,
    }
    project_row = cache.get(_project_signature_key(signature))
    if project_row:
        try:
            stored = json.loads(project_row)
        except (TypeError, ValueError):
            stored = None
        if isinstance(stored, dict) and stored.get("signature") == signature:
            payload["files"] = dict(stored.get("files") or {})
            payload["modules"] = dict(stored.get("modules") or {})
            positioning = stored.get("positioning")
            if isinstance(positioning, dict):
                payload["positioning"] = positioning
            payload["summary_state"] = {
                "status": "cached", "model": model, "thinking": thinking,
                "generated_at": float(stored.get("generated_at") or 0.0),
            }
            return payload
    # Project-level cache missed (model switch, code change): per-file summaries
    # are keyed by content hash and may still be valid.
    keys: Dict[str, str] = {}
    for item in skeleton["core_files"]:
        keys[file_summary_key(item["source_hash"])] = item["path"]
    hits = cache.get_many(list(keys))
    for key, path in keys.items():
        if key in hits:
            payload["files"][path] = {
                "summary": hits[key], "source": "cache"}
    if payload["files"]:
        payload["summary_state"]["status"] = "partial"
    return payload


async def briefing_stream(
    index: Any,
    root: Any,
    *,
    force: bool = False,
    should_stop: Optional[Callable[[], Awaitable[bool]]] = None,
    use_model: bool = True,
) -> AsyncIterator[Dict[str, Any]]:
    """Yield briefing generation progress; the final event carries the payload."""
    loop = asyncio.get_running_loop()
    snapshot = await loop.run_in_executor(None, index.briefing_snapshot, root)
    skeleton = build_skeleton(
        snapshot, int(get_config()["briefing"]["top_files"]))
    signature = compute_signature(snapshot)
    if not skeleton["core_files"]:
        yield {"type": "complete", "briefing": {
            "signature": signature, "skeleton": skeleton,
            "prompt_version": BRIEFING_PROMPT_VERSION,
            "summary_state": {"status": "empty", "model": model_id(),
                              "thinking": bool(get_config()["llama"].get("thinking", False))},
            "files": {}, "modules": {}, "positioning": None,
        }}
        return

    yield {"type": "status", "stage": "skeleton",
           "message": "已生成确定性骨架，开始逐文件生成导读摘要",
           "total_files": len(skeleton["core_files"])}

    cached_files: Dict[str, Dict[str, Any]] = {}
    if not force:
        keys = {file_summary_key(item["source_hash"]): item["path"]
                for item in skeleton["core_files"]}
        for key, text in cache.get_many(list(keys)).items():
            cached_files[keys[key]] = {"summary": text, "source": "cache"}

    file_summaries: Dict[str, str] = {}
    sources: Dict[str, Dict[str, Any]] = {}
    total = len(skeleton["core_files"])
    for position, item in enumerate(skeleton["core_files"], start=1):
        path = item["path"]
        if path in cached_files:
            record = cached_files[path]
        else:
            if should_stop is not None and await should_stop():
                yield {"type": "cancelled", "stage": "files",
                       "completed": position - 1, "total": total}
                return
            summary, source = await _summarize_file(item, use_model=use_model)
            record = {"summary": summary, "source": source}
            if source == "model":
                cache.put(file_summary_key(item["source_hash"]), path,
                          "briefing:file", summary, model_id())
        file_summaries[path] = record["summary"]
        sources[path] = record
        yield {"type": "file_summary", "path": path, "index": position,
               "total": total, "summary": record["summary"],
               "source": record["source"]}

    yield {"type": "status", "stage": "modules", "message": "正在聚合模块职责"}

    module_keys = [bucket["path"] for bucket in skeleton["directories"]
                   if any(str(row["path"]).startswith(bucket["path"] + "/")
                          for row in skeleton["core_files"])]
    fallback_keys = [bucket["path"] for bucket in skeleton["directories"]
                     if bucket["path"] not in module_keys]
    module_keys = (module_keys + fallback_keys)[
        :max(2, int(get_config()["briefing"]["max_modules"]))]
    modules: Dict[str, Dict[str, Any]] = {}
    for dir_key in module_keys:
        if should_stop is not None and await should_stop():
            yield {"type": "cancelled", "stage": "modules",
                   "completed": len(modules), "total": len(module_keys)}
            return
        dir_files = [row for row in snapshot["files"]
                     if _top_dir(str(row["path"])) == dir_key]
        material = _module_material(dir_key, dir_files, file_summaries)
        summary, source = await _summarize_module(
            dir_key, material, use_model=use_model)
        modules[dir_key] = {"summary": summary, "source": source}
        yield {"type": "module_summary", "dir": dir_key, "summary": summary,
               "source": source}

    yield {"type": "status", "stage": "project", "message": "正在生成项目定位"}
    if should_stop is not None and await should_stop():
        yield {"type": "cancelled", "stage": "project",
               "completed": 0, "total": 1}
        return
    positioning, positioning_source = await _summarize_project(
        skeleton, {key: value["summary"] for key, value in modules.items()},
        use_model=use_model)

    payload = {
        "signature": signature,
        "skeleton": skeleton,
        "prompt_version": BRIEFING_PROMPT_VERSION,
        "summary_state": {
            "status": "complete", "model": model_id(),
            "thinking": bool(get_config()["llama"].get("thinking", False)),
            "generated_at": time.time(),
        },
        "files": sources,
        "modules": modules,
        "positioning": {**positioning, "source": positioning_source},
    }
    cache.put(_project_signature_key(signature), "", "briefing:project",
              json.dumps(payload, ensure_ascii=False), model_id())
    yield {"type": "complete", "briefing": payload}


def briefing_markdown(payload: Dict[str, Any], project_name: str) -> str:
    """Deterministic Markdown export of the briefing payload."""
    skeleton = payload.get("skeleton") or {}
    project = skeleton.get("project") or {}
    positioning = payload.get("positioning") or {}
    files = payload.get("files") or {}
    modules = payload.get("modules") or {}
    lines: List[str] = [f"# {project_name} · 项目简报", ""]

    if positioning:
        lines += [f"**定位**：{positioning.get('positioning', '')}", "",
                  positioning.get("overview", ""), ""]
        mechanisms = positioning.get("mechanisms") or []
        if mechanisms:
            lines += ["## 关键机制", ""]
            lines += [f"- {item}" for item in mechanisms] + [""]

    languages = "、".join(f"{name} ×{count}" for name, count
                          in (project.get("languages") or {}).items())
    lines += ["## 概览", "",
              f"- 文件总数：{project.get('total_files', 0)}",
              f"- 语言分布：{languages or '（无）'}", ""]

    entry_points = skeleton.get("entry_points") or []
    if entry_points:
        lines += ["## 入口点", ""]
        lines += [f"- `{e['path']}:{e['line']}` — {e['label']}"
                  for e in entry_points] + [""]

    lines += ["## 目录导览", ""]
    directories = skeleton.get("directories") or []
    for bucket in directories:
        summary = (modules.get(bucket["path"]) or {}).get("summary", "")
        line = f"- **{bucket['label']}**（{bucket['file_count']} 个文件）"
        lines.append(line + (f"：{summary}" if summary else ""))

    mermaid = skeleton.get("module_graph_mermaid") or ""
    edges = skeleton.get("module_edges") or []
    lines += ["", "## 模块依赖", ""]
    if edges:
        lines += ["```mermaid", mermaid, "```", ""]
        lines += [f"- `{edge['from']}` → `{edge['to']}`（{edge['weight']} 次导入）"
                  for edge in edges[:24]]
    else:
        lines.append("索引未发现跨目录导入关系。")
    lines.append("")

    core = skeleton.get("core_files") or []
    if core:
        lines += ["## 核心抽象（按调用图与导入关系排名）", ""]
        for item in core:
            summary = (files.get(item["path"]) or {}).get("summary", "")
            lines.append(
                f"- **{item['path']}** — 被 {item['resolved_inbound']} 处调用、"
                f"{item['import_refs']} 个文件导入"
                + (f"：{summary}" if summary else ""))
            for symbol in item["symbols"][:5]:
                lines.append(f"  - `{symbol['signature']}`")
        lines.append("")

    order = skeleton.get("reading_order") or []
    if order:
        lines += ["## 建议阅读顺序", ""]
        lines += [f"{index}. `{item['path']}:{item['line']}` — {item['reason']}"
                  for index, item in enumerate(order, start=1)]
        lines.append("")

    lines += ["---", "",
              "本简报由 CodeReader 生成：架构、排名与阅读顺序来自确定性索引，"
              "摘要基于索引事实生成并在模型不可用时降级为确定性文本。", ""]
    return "\n".join(lines)


__all__ = [
    "BRIEFING_PROMPT_VERSION",
    "briefing_markdown",
    "briefing_stream",
    "build_skeleton",
    "compute_signature",
    "deterministic_file_summary",
    "file_summary_key",
    "load_cached_briefing",
    "module_graph_mermaid",
]
