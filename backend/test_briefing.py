"""项目简报测试：确定性骨架正确性 + 模型层降级与缓存。"""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import briefing, cache
from app.code_index import CodeIndex


def _write_fixture(root: Path) -> None:
    (root / "main.py").write_text(
        "from app import run\n\n"
        "if __name__ == \"__main__\":\n"
        "    run()\n",
        encoding="utf-8",
    )
    (root / "app.py").write_text(
        "from fastapi import FastAPI\n\n"
        "from service.core import handle_request\n\n"
        "app = FastAPI()\n\n"
        "def run():\n"
        "    return handle_request()\n",
        encoding="utf-8",
    )
    service = root / "service"
    service.mkdir()
    (service / "__init__.py").write_text("", encoding="utf-8")
    (service / "core.py").write_text(
        "from service.store import save\n\n"
        "def handle_request():\n"
        "    return save(1)\n",
        encoding="utf-8",
    )
    (service / "store.py").write_text(
        "def save(value):\n    return value\n",
        encoding="utf-8",
    )
    (root / "utils.py").write_text(
        "def fmt(value):\n    return str(value)\n",
        encoding="utf-8",
    )


class BriefingSkeletonTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "project"
        self.root.mkdir()
        _write_fixture(self.root)
        self.index = CodeIndex(self.base / "index.db")
        self.index.index_project(self.root)
        self.snapshot = self.index.briefing_snapshot(self.root)

    def tearDown(self) -> None:
        cache.close()
        self.tmp.cleanup()

    def test_skeleton_entry_points_modules_and_core_files(self) -> None:
        skeleton = briefing.build_skeleton(self.snapshot, top_files=24)

        entry_kinds = {(e["path"], e["kind"]) for e in skeleton["entry_points"]}
        self.assertIn(("main.py", "main_guard"), entry_kinds)
        self.assertIn(("app.py", "fastapi"), entry_kinds)

        edges = {(e["from"], e["to"]): e["weight"]
                 for e in skeleton["module_edges"]}
        # app.py → service.core 是唯一跨目录导入；main→app 同目录、fastapi 外部。
        self.assertEqual({(".", "service"): 1}, edges)

        core_paths = [item["path"] for item in skeleton["core_files"]]
        self.assertIn("service/core.py", core_paths)
        self.assertIn("app.py", core_paths)
        self.assertNotIn("utils.py", core_paths)
        for item in skeleton["core_files"]:
            self.assertGreater(item["score"], 0)
            self.assertTrue(item["symbols"])

        order_paths = [item["path"] for item in skeleton["reading_order"]]
        self.assertEqual("main.py", order_paths[0])
        self.assertIn("app.py", order_paths)

    def test_module_graph_mermaid_is_deterministic(self) -> None:
        skeleton = briefing.build_skeleton(self.snapshot, top_files=24)
        mermaid = skeleton["module_graph_mermaid"]
        self.assertTrue(mermaid.startswith("graph LR"))
        self.assertIn("（根目录）", mermaid)
        self.assertIn("service/", mermaid)
        self.assertEqual(mermaid, briefing.module_graph_mermaid(
            skeleton["module_edges"]))

    def test_nested_python_root_resolves_via_suffix_match(self) -> None:
        # 仓库根与 Python 根不一致：boot.py 以 `from pkgcore.engine import ...`
        # 导入，而索引模块名是 project.pkgcore.engine。后缀匹配必须兜底成边。
        project_pkg = self.root / "project"
        project_pkg.mkdir()
        (project_pkg / "pkgcore").mkdir()
        (project_pkg / "pkgcore" / "__init__.py").write_text("", encoding="utf-8")
        (project_pkg / "pkgcore" / "engine.py").write_text(
            "def handle():\n    return 1\n", encoding="utf-8")
        (self.root / "boot.py").write_text(
            "from pkgcore.engine import handle\n\n"
            "if __name__ == \"__main__\":\n"
            "    handle()\n",
            encoding="utf-8",
        )
        self.index.index_project(self.root)
        snapshot = self.index.briefing_snapshot(self.root)
        skeleton = briefing.build_skeleton(snapshot, top_files=24)
        edges = {(e["from"], e["to"]) for e in skeleton["module_edges"]}
        self.assertIn((".", "project"), edges)

    def test_single_top_dir_groups_by_two_levels(self) -> None:
        # 所有 Python 代码都在 src/ 下时，一级聚合会塌缩成单节点；
        # 必须自适应改用两级目录，让 src/main → src/app 的边显现。
        root = self.base / "srcproj"
        root.mkdir()
        (root / "src").mkdir()
        (root / "src" / "app").mkdir()
        (root / "src" / "__init__.py").write_text("", encoding="utf-8")
        (root / "src" / "app" / "__init__.py").write_text("", encoding="utf-8")
        (root / "src" / "app" / "core.py").write_text(
            "def go():\n    return 1\n", encoding="utf-8")
        (root / "src" / "main.py").write_text(
            "from app.core import go\n\n"
            "if __name__ == \"__main__\":\n"
            "    go()\n",
            encoding="utf-8",
        )
        self.index.index_project(root)
        snapshot = self.index.briefing_snapshot(root)
        skeleton = briefing.build_skeleton(snapshot, top_files=24)
        edges = {(e["from"], e["to"]) for e in skeleton["module_edges"]}
        self.assertIn(("src", "src/app"), edges)

    def test_signature_changes_with_file_content(self) -> None:
        before = briefing.compute_signature(self.snapshot)
        (self.root / "utils.py").write_text(
            "def fmt(value):\n    return repr(value)\n", encoding="utf-8")
        self.index.index_project(self.root)
        after = briefing.compute_signature(
            self.index.briefing_snapshot(self.root))
        self.assertNotEqual(before, after)

    def test_empty_project_yields_empty_skeleton(self) -> None:
        empty = self.base / "empty"
        empty.mkdir()
        CodeIndex(self.base / "empty.db").index_project(empty)
        snapshot = self.index.briefing_snapshot(empty)
        skeleton = briefing.build_skeleton(snapshot, top_files=24)
        self.assertEqual([], skeleton["core_files"])
        self.assertEqual([], skeleton["module_edges"])


class BriefingGenerationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "project"
        self.root.mkdir()
        _write_fixture(self.root)
        cache.close()

    def tearDown(self) -> None:
        cache.close()
        self.tmp.cleanup()

    def _index(self) -> CodeIndex:
        index = CodeIndex(self.base / "index.db")
        index.index_project(self.root)
        return index

    def test_stream_generates_and_caches_summaries(self) -> None:
        index = self._index()

        async def fake_complete(messages, schema, max_tokens=256):
            if schema is briefing._FILE_SCHEMA:
                return {"summary": "模型职责摘要"}
            if schema is briefing._PROJECT_SCHEMA:
                return {"positioning": "一个测试项目",
                        "overview": "用于验证简报管线的最小项目。",
                        "mechanisms": ["调用链"]}
            return {"summary": "模型模块摘要"}

        with mock.patch.object(cache, "data_dir",
                               return_value=Path(self.tmp.name)), \
                mock.patch.object(briefing.llm, "structured_complete",
                                  side_effect=fake_complete):
            events = asyncio.run(self._collect(index, force=False))

        kinds = [event["type"] for event in events]
        self.assertIn("status", kinds)
        self.assertIn("complete", kinds)
        complete = events[-1]["briefing"]
        self.assertEqual("complete", complete["summary_state"]["status"])
        self.assertTrue(complete["files"])
        for record in complete["files"].values():
            self.assertEqual("model", record["source"])
        self.assertTrue(complete["modules"])
        self.assertEqual("一个测试项目", complete["positioning"]["positioning"])

        # Second load must come back fully cached with a fresh skeleton.
        snapshot = index.briefing_snapshot(self.root)
        skeleton = briefing.build_skeleton(snapshot, top_files=24)
        payload = briefing.load_cached_briefing(snapshot, skeleton)
        self.assertEqual("cached", payload["summary_state"]["status"])
        self.assertTrue(payload["files"])

    async def _collect(self, index, *, force: bool):
        events = []
        async for event in briefing.briefing_stream(
                index, self.root, force=force, should_stop=None):
            events.append(event)
        return events

    def test_model_failure_degrades_to_deterministic_text(self) -> None:
        index = self._index()

        async def broken_complete(messages, schema, max_tokens=256):
            raise RuntimeError("model offline")

        with mock.patch.object(cache, "data_dir",
                               return_value=Path(self.tmp.name)), \
                mock.patch.object(briefing.llm, "structured_complete",
                                  side_effect=broken_complete):
            events = asyncio.run(self._collect(index, force=False))

        complete = events[-1]["briefing"]
        self.assertEqual("complete", complete["summary_state"]["status"])
        self.assertTrue(complete["files"])
        for record in complete["files"].values():
            self.assertEqual("deterministic", record["source"])
        self.assertTrue(complete["positioning"])
        self.assertEqual("deterministic", complete["positioning"]["source"])
        # 降级文本必须仍由索引事实构成，绝不留空。
        for record in complete["files"].values():
            self.assertGreater(len(record["summary"]), 4)

    def test_markdown_export_contains_skeleton_facts(self) -> None:
        index = self._index()
        snapshot = index.briefing_snapshot(self.root)
        skeleton = briefing.build_skeleton(snapshot, top_files=24)
        payload = briefing.load_cached_briefing(snapshot, skeleton)
        payload["positioning"] = {"positioning": "定位文本", "overview": "概览文本",
                                  "mechanisms": [], "source": "deterministic"}
        payload["files"] = {"app.py": {"summary": "应用入口", "source": "cache"}}
        md = briefing.briefing_markdown(payload, "fixture")
        self.assertIn("# fixture · 项目简报", md)
        self.assertIn("定位文本", md)
        self.assertIn("```mermaid", md)
        self.assertIn("## 建议阅读顺序", md)
        self.assertIn("app.py", md)

    def test_deterministic_file_summary_mentions_index_facts(self) -> None:
        text = briefing.deterministic_file_summary(
            "service/core.py", "python",
            [{"name": "handle_request", "kind": "function",
              "signature": "def handle_request():", "start_line": 3}],
            inbound=3, import_refs=1)
        self.assertIn("handle_request", text)
        self.assertIn("3", text)


if __name__ == "__main__":
    unittest.main()
