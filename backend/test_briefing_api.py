"""简报与追踪的 HTTP 契约测试：路由装配、SSE 信封与端到端降级路径。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import cache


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
    (root / "jobs" / "other.py").write_text(
        "def run_job():\n    return 2\n",
        encoding="utf-8",
    )
    (root / "jobs" / "amb.py").write_text(
        "def trigger(runner):\n    return runner.run_job()\n",
        encoding="utf-8",
    )


def parse_sse(text: str):
    events = []
    for block in text.split("\n\n"):
        event = None
        data_lines = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if event and data_lines:
            events.append((event, json.loads("\n".join(data_lines))))
    return events


def _payload(envelope):
    return envelope[1].get("payload", {})


class BriefingTraceAPIContractTest(unittest.TestCase):
    def setUp(self) -> None:
        try:
            from fastapi.testclient import TestClient
        except ModuleNotFoundError as exc:
            raise unittest.SkipTest(f"FastAPI test dependencies unavailable: {exc}")
        from app.main import create_app
        from app.security import SecuritySettings

        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "project"
        self.root.mkdir()
        _write_fixture(self.root)
        cache.close()
        settings = SecuritySettings.testing(
            allowed_hosts={"testserver"},
            allowed_origins={"http://testserver"},
            session_token="explicit-test-session-token-32-bytes!",
        )
        self.client_context = TestClient(
            create_app(security_settings=settings, start_model=False))
        self.client = self.client_context.__enter__()
        self.headers = {"Origin": "http://testserver"}
        with mock.patch.object(cache, "data_dir", return_value=Path(self.tmp.name)):
            self.authenticate()
            self.project_id = self.open_project()

    def tearDown(self) -> None:
        self.client_context.__exit__(None, None, None)
        cache.close()
        self.tmp.cleanup()

    def authenticate(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.headers_cookie = self.headers

    def open_project(self) -> str:
        response = self.client.post(
            "/api/projects/open", json={"path": str(self.root.resolve())},
            headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["project_id"]

    def test_project_debug_without_selected_file(self) -> None:
        from app import llm

        async def token_count(*args):
            return 100

        async def stream(messages, **kwargs):
            prompt = "\n".join(item["content"] for item in messages)
            self.assertIn("故障诊断", prompt)
            self.assertIn("core/helper.py", prompt)
            yield "定位到输入处理位置；建议增加边界测试。"

        async def decide(*args, **kwargs):
            return {"sufficient": True, "reason": "source inspected", "calls": []}

        with mock.patch.object(llm, "ready_for_generation", side_effect=_async_true), \
                mock.patch.object(llm, "count_tokens", side_effect=token_count), \
                mock.patch.object(llm, "count_message_tokens", side_effect=token_count), \
                mock.patch("app.research_agent.probe_tool_protocol", return_value="json_schema"), \
                mock.patch("app.research_agent.structured_complete", side_effect=decide), \
                mock.patch.object(llm, "structured_complete", return_value={
                    "verdict": "supported", "reason": "source reviewed", "required_change": "",
                    "checks": []}), \
                mock.patch.object(llm, "stream_chat", side_effect=stream):
            response = self.client.post("/api/chat", headers=self.headers, json={
                "project_id": self.project_id, "mode": "debug",
                "question": 'File "core/helper.py", line 2\n输入为空时报错，怎么修复？'})
        self.assertEqual(response.status_code, 200)
        events = parse_sse(response.text)
        self.assertNotIn("error", [name for name, _ in events], response.text)
        self.assertIn("complete", [name for name, _ in events], response.text)
        self.assertIn("core/helper.py", response.text)

    def test_project_chat_rejects_selection_without_file(self) -> None:
        response = self.client.post("/api/chat", headers=self.headers, json={
            "project_id": self.project_id, "question": "排查错误",
            "selection": {"start_line": 1, "end_line": 2}})
        self.assertEqual(response.status_code, 422)

    def test_briefing_get_skeleton_then_generate_then_cached(self) -> None:
        base = f"/api/projects/{self.project_id}/briefing"
        with mock.patch.object(cache, "data_dir", return_value=Path(self.tmp.name)):
            listing = self.client.get(base, headers=self.headers)
            self.assertEqual(listing.status_code, 200, listing.text)
            payload = listing.json()
            self.assertEqual("missing", payload["summary_state"]["status"])
            core_paths = [item["path"] for item in payload["skeleton"]["core_files"]]
            self.assertIn("core/worker.py", core_paths)
            self.assertIn("core/helper.py", core_paths)
            # app/api.py 没有调用方也没有导入方，按设计不入核心榜。
            self.assertNotIn("app/api.py", core_paths)

            async def fake_complete(messages, schema, max_tokens=256):
                if schema.get("properties", {}).get("positioning"):
                    return {"positioning": "契约测试项目", "overview": "概览文本。",
                            "mechanisms": []}
                return {"summary": "模型摘要"}

            with mock.patch("app.llm.ready_for_generation", side_effect=_async_true), \
                    mock.patch("app.llm.structured_complete",
                               side_effect=fake_complete):
                generated = self.client.post(f"{base}/generate", json={"force": False},
                                             headers=self.headers)
            self.assertEqual(generated.status_code, 200, generated.text)
            events = parse_sse(generated.text)
            kinds = [name for name, _ in events]
            self.assertIn("complete", kinds)
            complete_payload = _payload(events[-1])
            result = complete_payload["result"]
            self.assertEqual("complete", result["summary_state"]["status"])
            self.assertTrue(result["files"])
            self.assertTrue(result["skeleton"]["module_graph_mermaid"])

            cached = self.client.get(base, headers=self.headers).json()
            self.assertEqual("cached", cached["summary_state"]["status"])

            export = self.client.get(f"{base}/export", headers=self.headers)
            self.assertEqual(export.status_code, 200)
            self.assertIn("text/markdown", export.headers["content-type"])
            self.assertIn("项目简报", export.text)

    def test_briefing_generation_falls_back_when_model_cannot_start(self) -> None:
        base = f"/api/projects/{self.project_id}/briefing"
        with mock.patch.object(cache, "data_dir", return_value=Path(self.tmp.name)), \
                mock.patch("app.llm.ready_for_generation", side_effect=_async_false), \
                mock.patch("app.llama_launcher.ensure_running",
                           side_effect=_async_false), \
                mock.patch("app.llm.structured_complete",
                           side_effect=AssertionError("model must not be called")):
            response = self.client.post(
                f"{base}/generate", json={"force": True}, headers=self.headers)

        self.assertEqual(200, response.status_code, response.text)
        events = parse_sse(response.text)
        self.assertNotIn("error", [name for name, _ in events])
        fallback_states = [
            _payload(event).get("state") for event in events if event[0] == "status"]
        self.assertIn("model_fallback", fallback_states)
        result = _payload(events[-1])["result"]
        self.assertEqual("complete", result["summary_state"]["status"])
        self.assertTrue(result["files"])
        self.assertTrue(all(record["source"] == "deterministic"
                            for record in result["files"].values()))

    def test_trace_endpoint_returns_resolved_steps(self) -> None:
        symbols = self.client.get(
            f"/api/projects/{self.project_id}/search?q=start&kind=symbol",
            headers=self.headers)
        self.assertEqual(symbols.status_code, 200, symbols.text)
        start_line = next(
            item["start_line"] for item in symbols.json()["items"]
            if item["path"] == "app/api.py")

        with mock.patch.object(cache, "data_dir", return_value=Path(self.tmp.name)), \
                mock.patch("app.llm.ready_for_generation", side_effect=_async_true), \
                mock.patch("app.llm.structured_complete",
                           side_effect=_empty_notes):
            response = self.client.post(
                f"/api/projects/{self.project_id}/trace",
                json={"relative_path": "app/api.py", "line": start_line,
                      "direction": "downstream", "refresh": False},
                headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        events = parse_sse(response.text)
        self.assertEqual("complete", events[-1][0])
        result = _payload(events[-1])["result"]
        names = [step["node"]["name"] for step in result["steps"]]
        self.assertEqual(["start", "run_job", "load", "process"], names)
        self.assertTrue(result["mermaid"].startswith("sequenceDiagram"))

    def test_trace_endpoint_reports_ambiguous_branches(self) -> None:
        symbols = self.client.get(
            f"/api/projects/{self.project_id}/search?q=trigger&kind=symbol",
            headers=self.headers)
        start_line = next(
            item["start_line"] for item in symbols.json()["items"]
            if item["path"] == "jobs/amb.py")

        with mock.patch.object(cache, "data_dir", return_value=Path(self.tmp.name)), \
                mock.patch("app.llm.ready_for_generation", side_effect=_async_true):
            response = self.client.post(
                f"/api/projects/{self.project_id}/trace",
                json={"relative_path": "jobs/amb.py", "line": start_line,
                      "direction": "downstream", "refresh": False},
                headers=self.headers)
        events = parse_sse(response.text)
        self.assertEqual("complete", events[-1][0])
        result = _payload(events[-1])["result"]
        self.assertEqual([], result["edges"])
        branch_names = {branch["callee_name"] for branch in result["possible_branches"]}
        self.assertIn("run_job", branch_names)


async def _async_true() -> bool:
    return True


async def _async_false() -> bool:
    return False


async def _empty_notes(_messages, _schema, _max_tokens=256):
    return {"notes": []}


if __name__ == "__main__":
    unittest.main()
