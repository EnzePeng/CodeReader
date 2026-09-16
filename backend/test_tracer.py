"""链路追踪测试：确定性 BFS、歧义边隔离、环终止、缓存与降级。"""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import cache, tracer
from app.code_index import CodeIndex


def _write_fixture(root: Path) -> None:
    (root / "app").mkdir()
    (root / "app" / "__init__.py").write_text("", encoding="utf-8")
    (root / "app" / "api.py").write_text(
        "from core.worker import run_job\n\n"
        "def start():\n    return run_job(1)\n",
        encoding="utf-8",
    )
    (root / "core").mkdir()
    (root / "core" / "__init__.py").write_text("", encoding="utf-8")
    (root / "core" / "worker.py").write_text(
        "from core.helper import load\n\n"
        "def run_job(value):\n"
        "    data = load(value)\n"
        "    return process(data)\n\n"
        "def process(data):\n    return data\n",
        encoding="utf-8",
    )
    (root / "core" / "helper.py").write_text(
        "def load(value):\n    return value + 1\n",
        encoding="utf-8",
    )
    (root / "jobs").mkdir()
    (root / "jobs" / "__init__.py").write_text("", encoding="utf-8")
    (root / "jobs" / "loop.py").write_text(
        "def a():\n    return b()\n\n"
        "def b():\n    return a()\n",
        encoding="utf-8",
    )
    (root / "jobs" / "other.py").write_text(
        "def run_job():\n    return 2\n",
        encoding="utf-8",
    )
    (root / "jobs" / "amb.py").write_text(
        "def trigger(runner):\n    return runner.run_job()\n",
        encoding="utf-8",
    )


class TraceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "project"
        self.root.mkdir()
        _write_fixture(self.root)
        self.index = CodeIndex(self.base / "index.db")
        self.index.index_project(self.root)
        cache.close()

    def tearDown(self) -> None:
        cache.close()
        self.tmp.cleanup()

    async def _collect(self, *, path: str, line=None, symbol: str = "",
                       direction: str = "downstream", refresh: bool = False):
        events = []
        async for event in tracer.trace_stream(
                self.index, self.root, path=path, line=line, symbol=symbol,
                direction=direction, refresh=refresh):
            events.append(event)
        return events

    def _start_line(self, path: str, name: str) -> int:
        rows = self.index.symbol_rows(self.root, name, current_file=path)
        for row in rows:
            if row["path"] == path:
                return int(row["start_line"])
        raise AssertionError(f"symbol not found: {path}:{name}")

    def test_resolve_start_prefers_enclosing_symbol(self) -> None:
        line = self._start_line("app/api.py", "start") + 1
        start = tracer.resolve_start(
            self.index, self.root, path="app/api.py", line=line, symbol="")
        self.assertIsNotNone(start)
        self.assertEqual("start", start["name"])

    def test_downstream_trace_collects_resolved_edges_and_narrates(self) -> None:
        line = self._start_line("app/api.py", "start")

        async def fake_complete(messages, schema, max_tokens=256):
            return {"notes": [{"id": "E1", "note": "入口把参数交给 run_job"}]}

        with mock.patch.object(cache, "data_dir",
                               return_value=Path(self.tmp.name)), \
                mock.patch.object(tracer.llm, "structured_complete",
                                  side_effect=fake_complete):
            events = asyncio.run(self._collect(
                path="app/api.py", line=line))
        result = events[-1]["result"]
        self.assertFalse(result["cached"])
        names = [step["node"]["name"] for step in result["steps"]]
        self.assertEqual(["start", "run_job", "load", "process"], names)
        hops = {step["node"]["name"]: step["node"]["hop"]
                for step in result["steps"]}
        self.assertEqual({"start": 0, "run_job": 1, "load": 2, "process": 2},
                         hops)
        self.assertEqual(3, len(result["edges"]))
        notes = {step["node"]["name"]: step["note"] for step in result["steps"]}
        self.assertEqual("入口把参数交给 run_job", notes["run_job"])
        # load/process 没有模型解说时必须落回确定性模板句。
        self.assertIn("调用", notes["load"])
        self.assertTrue(result["mermaid"].startswith("sequenceDiagram"))
        self.assertIn("app.api", result["mermaid"])
        self.assertIn("core.worker", result["mermaid"])
        self.assertFalse(result["truncated"])

        # 第二次请求必须命中缓存，且不触发模型。
        with mock.patch.object(cache, "data_dir",
                               return_value=Path(self.tmp.name)), \
                mock.patch.object(tracer.llm, "structured_complete",
                                  side_effect=AssertionError("should be cached")):
            cached_events = asyncio.run(self._collect(
                path="app/api.py", line=line))
        self.assertTrue(cached_events[-1]["result"]["cached"])

    def test_upstream_trace_reaches_callers(self) -> None:
        line = self._start_line("core/helper.py", "load")
        events = asyncio.run(self._collect(
            path="core/helper.py", line=line, direction="upstream"))
        result = events[-1]["result"]
        names = [step["node"]["name"] for step in result["steps"]]
        self.assertEqual(["load", "run_job", "start"], names)
        # Traversal expands from callee to callers, but represented call edges
        # and Mermaid arrows must retain the real caller -> callee direction.
        edge_names = [(edge["from_name"], edge["to_name"])
                      for edge in result["edges"]]
        self.assertEqual([("run_job", "load"), ("start", "run_job")],
                         edge_names)
        step_edges = {step["node"]["name"]: step["edge"]
                      for step in result["steps"] if step["edge"]}
        self.assertEqual("run_job", step_edges["run_job"]["from_name"])
        self.assertEqual("load", step_edges["run_job"]["to_name"])

    def test_ambiguous_calls_stay_out_of_the_main_chain(self) -> None:
        line = self._start_line("jobs/amb.py", "trigger")
        events = asyncio.run(self._collect(path="jobs/amb.py", line=line))
        result = events[-1]["result"]
        self.assertEqual(1, len(result["steps"]))
        self.assertEqual([], result["edges"])
        branch_names = {b["callee_name"] for b in result["possible_branches"]}
        self.assertIn("run_job", branch_names)

    def test_cycles_terminate_without_duplication(self) -> None:
        line = self._start_line("jobs/loop.py", "a")
        events = asyncio.run(self._collect(path="jobs/loop.py", line=line))
        result = events[-1]["result"]
        names = [step["node"]["name"] for step in result["steps"]]
        self.assertEqual(["a", "b"], names)
        self.assertFalse(result["truncated"])

    def test_start_not_found_reports_error_event(self) -> None:
        events = asyncio.run(self._collect(
            path="core/helper.py", symbol="missing_symbol_xyz"))
        self.assertEqual("error", events[-1]["type"])

    def test_markdown_export_contains_steps_and_branches(self) -> None:
        line = self._start_line("jobs/amb.py", "trigger")
        events = asyncio.run(self._collect(path="jobs/amb.py", line=line))
        md = tracer.trace_markdown(events[-1]["result"], "fixture")
        self.assertIn("调用链追踪", md)
        self.assertIn("## 步骤", md)
        self.assertIn("可能的分支", md)
        self.assertIn("run_job", md)


if __name__ == "__main__":
    unittest.main()
