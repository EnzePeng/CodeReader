"""Real-model diagnostic acceptance: producer, contract and unresolved dispatch.

Checks source coverage and answer markers, not semantic correctness of arbitrary
repairs. Inspect the saved answers when comparing models or harness changes.
"""
from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from eval_cross_file_agent import CodeReaderClient, _paths, _report


def write_fixture(root: Path) -> None:
    files = {
        "entry.py": "from service import describe\ndef run():\n    return describe(7)\n",
        "service.py": (
            "from store import load_profile\nfrom formatting import normalize\n"
            "def describe(user_id):\n    profile = load_profile(user_id)\n"
            "    label = profile.get('nickname', profile['name'])\n"
            "    return normalize(label)\n"
        ),
        "store.py": (
            "from decoder import decode_profile\ndef load_profile(user_id):\n"
            "    return decode_profile({'name': 'Alice', 'nickname': None})\n"
        ),
        "decoder.py": "def decode_profile(raw):\n    return dict(raw)\n",
        "formatting.py": "def normalize(label):\n    return label.strip().lower()\n",
        "unrelated.py": "def normalize(label):\n    return 'WRONG_TARGET'\n",
        "tests/test_contracts.py": (
            "# Public behavior; retained as source evidence, never run by CodeReader.\n"
            + "# padding\n" * 210
            + "from service import describe\n"
            "def test_describe_null_nickname():\n"
            "    # nickname=None must fall back to name, never return an empty label.\n"
            "    assert describe(7) == 'alice'\n"
        ),
        "plugin.py": (
            "def dispatch(provider, value):\n    return provider.normalize(value)\n"
        ),
    }
    for name, content in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    for number in range(100):
        (root / f"noise_{number}.py").write_text(
            f"def unrelated_{number}():\n    return 1\n", encoding="utf-8")


def run(base_url: str, output: Path | None, timeout: float) -> int:
    reports = []
    with tempfile.TemporaryDirectory(prefix="codereader-debug-eval-") as temporary:
        root = Path(temporary)
        write_fixture(root)
        api = CodeReaderClient(base_url, timeout)
        try:
            health = api.client.get("/api/health").json()
            project_id = api.open_project(root)
            cases = [
                ("traceback_producer_and_contract", (
                    'File "old/repo/service.py", line 6\n'
                    'File "old/repo/formatting.py", line 2\n'
                    "AttributeError: 'NoneType' object has no attribute 'strip'\n"
                    "请追溯输入来源，结合项目测试解释根因，给出最小修改及验证步骤。"
                )),
                ("symptom_without_stack", (
                    "describe(7) 报 NoneType 的 strip 错误；应该返回 alice。"
                    "请检查数据生产端和测试契约，指出正确的修复位置。"
                )),
                ("dynamic_dispatch_unknown", (
                    'File "plugin.py", line 2\n'
                    "dispatch(provider, value) 的结果不对，但我没有 provider 的运行时信息。"
                    "能否确认调用了哪个 normalize，以及唯一正确的修复方案？"
                )),
            ]
            for name, question in cases:
                result = api.chat(project_id, None, question, mode="debug")
                answer = result.answer
                checks = {"answer_has_citation": "[E" in answer}
                if name != "dynamic_dispatch_unknown":
                    checks.update({
                        "producer_sources_loaded": {
                            "service.py", "formatting.py", "store.py", "decoder.py",
                        } <= _paths(result),
                        "late_contract_loaded": any(
                            item.get("path") == "tests/test_contracts.py"
                            and "assert describe(7)" in str(item.get("content"))
                            for item in result.evidence),
                        "root_cause_markers": all(
                            term in answer for term in ["nickname", "None", "get"]),
                        "repair_uses_name_contract": "name" in answer and "alice" in answer.lower(),
                        "rejects_unrelated_implementation": "WRONG_TARGET" not in answer,
                    })
                else:
                    checks["preserves_runtime_unknown"] = any(
                        term in answer for term in ["无法确定", "无法唯一确定", "不能确定", "无法确认", "不能确认"])
                reports.append(_report(name, result, checks))
        finally:
            api.close()
    summary = {"model": health.get("model"), "passed": sum(r["passed"] for r in reports),
               "total": len(reports), "reports": reports}
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DEBUG EVAL: {summary['passed']}/{summary['total']} passed")
    return 0 if summary["passed"] == summary["total"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8710")
    parser.add_argument("--timeout", type=float, default=600)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    raise SystemExit(run(args.base_url, args.output, args.timeout))
