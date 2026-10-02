import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.code_index import CodeIndex
from app.context_broker import ContextBroker
from app.diagnosis import diagnostic_context, diagnostic_contract_note, reviewed_diagnosis
from app.exploration import ReadOnlyExplorer
from app.research_agent import ResearchAgent
from app.retriever import Retriever
from app.schemas import ChatRequest
from test_api import _json_protocol, _native_protocol, agent_settings


class DiagnosticContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "repo"
        self.root.mkdir()
        (self.root / "entry.py").write_text(
            "from worker import calculate\ndef run():\n    return calculate(0)\n")
        (self.root / "worker.py").write_text(
            "def calculate(n):\n    return 10 / n\n")
        # Unrelated files must not crowd out the error's graph neighborhood.
        for i in range(120):
            (self.root / f"noise{i}.py").write_text(f"def unrelated{i}():\n    return 1\n")
        self.index = CodeIndex(Path(self.tmp.name) / "index.sqlite")
        self.broker = ContextBroker(self.index, Retriever(self.index, self.root), self.root)

    def test_project_traceback_finds_failure_and_caller(self):
        question = 'File "C:\\old\\repo\\worker.py", line 2\nZeroDivisionError'
        context = self.broker.collect(question, "")
        result = diagnostic_context(self.broker, context, question)
        paths = {item.path for item in result.evidence}
        self.assertIn("worker.py", paths)
        self.assertIn("entry.py", paths)
        self.assertFalse(any(path.startswith("noise") for path in paths))
        self.assertTrue(all(item.validate(self.root) for item in result.evidence))
        self.assertFalse(result.sufficient)
        self.assertFalse(result.direct_target)

    def test_outside_stack_is_not_read(self):
        outside = Path(self.tmp.name) / "secret.py"
        outside.write_text("SECRET_OUTSIDE_REPOSITORY = 123\n")
        question = f'File "{outside}", line 1'
        result = diagnostic_context(self.broker, self.broker.collect(question, ""), question)
        self.assertFalse(any("SECRET_OUTSIDE" in item.content for item in result.evidence))
        self.assertTrue(any("未唯一匹配" in warning for warning in result.warnings))

    def test_invalid_stack_line_is_reported(self):
        question = "worker.py:99999"
        result = diagnostic_context(self.broker, self.broker.collect(question, ""), question)
        self.assertTrue(any("行号超出" in warning for warning in result.warnings))

    def test_chat_accepts_project_without_file(self):
        body = ChatRequest(project_id="project", question="为什么失败", mode="debug")
        self.assertIsNone(body.relative_path)

    def test_long_failure_body_keeps_middle_and_reverse_stack_focus(self):
        lines = ["def calculate(n):"] + ["    n += 0"] * 220 + ["    return 10 / n"]
        (self.root / "worker.py").write_text("\n".join(lines) + "\n")
        question = 'File "entry.py", line 3\nFile "worker.py", line 200\nZeroDivisionError'
        result = diagnostic_context(self.broker, self.broker.collect(question, ""), question)
        self.assertEqual(result.evidence[0].path, "worker.py")
        self.assertTrue(any(item.path == "worker.py" and item.symbol == "calculate"
                            and item.start_line <= 200 <= item.end_line
                            for item in result.evidence))
        self.assertTrue(any(item.path == "entry.py" and item.relation == "caller"
                            for item in result.evidence))

    def test_test_contract_after_150_lines_is_retrieved_by_symbol(self):
        (self.root / "tests").mkdir()
        (self.root / "tests/test_contracts.py").write_text(
            "# padding\n" * 220 + "from worker import calculate\n"
            "def test_contract():\n    assert calculate(2) == 5\n")
        question = 'File "worker.py", line 2\nZeroDivisionError'
        result = diagnostic_context(self.broker, self.broker.collect(question, ""), question)
        contracts = [item for item in result.evidence
                     if item.path == "tests/test_contracts.py"]
        self.assertTrue(any("assert calculate(2)" in item.content for item in contracts))
        self.assertTrue(any(item.metadata.get("diagnostic_test") for item in contracts))


class DiagnosticResearchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "repo"
        self.root.mkdir()
        (self.root / "entry.py").write_text(
            "from worker import calculate\ndef run():\n    return calculate(0)\n")
        (self.root / "worker.py").write_text("def calculate(n):\n    return 10 / n\n")
        self.index = CodeIndex(Path(self.tmp.name) / "index.sqlite")
        retriever = Retriever(self.index, self.root)
        broker = ContextBroker(self.index, retriever, self.root)
        self.question = 'File "worker.py", line 2\nZeroDivisionError: 怎么修复？'
        self.context = diagnostic_context(broker, broker.collect(self.question, ""), self.question)
        self.explorer = ReadOnlyExplorer(self.root, retriever)

    async def test_early_stop_requires_graph_references_and_contract_search(self):
        histories = []

        async def enough(messages, *_args):
            histories.append(messages)
            return {"sufficient": True, "reason": "enough", "calls": []}

        outcome = await ResearchAgent(
            self.explorer, agent_settings(max_research_steps=6),
            structured_decider=enough, protocol_probe=_json_protocol,
        ).run(self.question, self.context.evidence, "", diagnostic=True)
        self.assertEqual(outcome.stop_reason, "diagnostic_review_complete")
        self.assertEqual(outcome.tool_calls_used, 4)
        self.assertEqual({event["tool"] for event in outcome.tool_events},
                         {"trace_calls", "find_references", "search_text"})
        self.assertEqual({event["arguments"]["direction"] for event in outcome.tool_events
                          if event["tool"] == "trace_calls"}, {"callers", "callees"})
        prompt = json.dumps(histories[0], ensure_ascii=False)
        self.assertIn("return 10 / n", prompt)
        self.assertIn("calculate(0)", prompt)
        self.assertIn("symbol_id=", prompt)
        self.assertTrue(any("测试契约未知" in text for text in outcome.warnings))
        # The preflight already had these bodies. Rechecking them must not
        # trigger no_progress before the required contract search completes.
        self.assertGreater(outcome.steps_used, 2)

    async def test_native_required_calls_have_matching_tool_result_ids(self):
        histories = []

        async def enough(messages, *_args):
            histories.append(messages)
            return {"role": "assistant", "content": "enough", "tool_calls": []}

        outcome = await ResearchAgent(
            self.explorer, agent_settings(max_research_steps=6),
            native_decider=enough, protocol_probe=_native_protocol,
        ).run(self.question, self.context.evidence, "", diagnostic=True)
        self.assertEqual(outcome.stop_reason, "diagnostic_review_complete")
        for messages in histories:
            requested = {call["id"] for item in messages for call in item.get("tool_calls", [])}
            returned = {item["tool_call_id"] for item in messages if item["role"] == "tool"}
            self.assertEqual(requested, returned)
            self.assertTrue(requested)

    async def test_protocol_failure_cannot_skip_required_diagnostic_reads(self):
        async def invalid(*_args):
            raise json.JSONDecodeError("invalid", "", 0)

        outcome = await ResearchAgent(
            self.explorer, agent_settings(max_research_steps=6),
            structured_decider=invalid, protocol_probe=_json_protocol,
        ).run(self.question, self.context.evidence, "", diagnostic=True)
        self.assertEqual(outcome.stop_reason, "diagnostic_review_complete")
        self.assertEqual(outcome.tool_calls_used, 4)
        self.assertEqual(outcome.protocol, "deterministic")

    async def test_failed_required_read_is_reported_as_incomplete(self):
        original = self.explorer.invoke

        def invoke(request):
            if request.tool == "trace_calls":
                raise ValueError("index unavailable")
            return original(request)

        with mock.patch.object(self.explorer, "invoke", side_effect=invoke):
            outcome = await ResearchAgent(
                self.explorer, agent_settings(max_research_steps=6), protocol_probe=_json_protocol,
            ).run(self.question, self.context.evidence, "", diagnostic=True)
        self.assertNotEqual(outcome.stop_reason, "diagnostic_review_complete")
        self.assertTrue(any("失败：2" in text for text in outcome.warnings))

    async def test_unlocated_empty_search_is_not_sufficient(self):
        async def enough(*_args):
            return {"sufficient": True, "reason": "enough", "calls": []}

        outcome = await ResearchAgent(
            self.explorer, agent_settings(max_research_steps=6),
            structured_decider=enough, protocol_probe=_json_protocol,
        ).run("为什么失败", [], "", diagnostic=True)
        self.assertEqual(outcome.stop_reason, "insufficient_evidence")

    async def test_planner_compaction_reserves_output_and_keeps_complete_transactions(self):
        self.explorer = ReadOnlyExplorer(
            self.root, self.explorer.retriever, model_config={"ctx_size": 1000})
        agent = ResearchAgent(self.explorer, agent_settings(planner_max_tokens=100))
        messages = [
            {"role": "system", "content": "planner"},
            {"role": "user", "content": "question"},
            {"role": "user", "content": "中文源码\n\n" * 500},
            {"role": "assistant", "tool_calls": [{"id": "read"}]},
            {"role": "tool", "tool_call_id": "read", "content": "x" * 1000},
        ]

        async def count(items, _tools):
            return len(json.dumps(items, ensure_ascii=False))

        with mock.patch("app.llm.count_message_tokens", side_effect=count):
            self.assertTrue(await agent._fit_planner_context(messages, "native"))
        self.assertLessEqual(await count(messages, None), 800)
        self.assertEqual(len(messages), 3)

    async def test_source_validation_failure_cannot_complete_a_required_check(self):
        original = self.explorer.invoke

        def stale(request):
            result = original(request)
            if request.tool == "trace_calls":
                for item in result["items"]:
                    item["source_hash"] = "stale"
            return result

        with mock.patch.object(self.explorer, "invoke", side_effect=stale):
            outcome = await ResearchAgent(
                self.explorer, agent_settings(max_research_steps=6), protocol_probe=_json_protocol,
            ).run(self.question, self.context.evidence, "", diagnostic=True)
        self.assertNotEqual(outcome.stop_reason, "diagnostic_review_complete")
        self.assertTrue(any("源码校验失败" in text for text in outcome.warnings))


class RepairReviewTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.items = [{"id": "E1", "path": "tests/test_contract.py", "start_line": 20,
                       "end_line": 22, "content": "def test_label():\n"
                       "    assert describe(7) == 'alice'\n"}]
        self.messages = [{"role": "system", "content": "diagnose"},
                         {"role": "user", "content": "why does describe(7) fail?"}]

    async def test_wrong_repair_is_revised_and_reviewed_before_publishing(self):
        async def reviewer(messages, *_args):
            self.assertIn("assert describe(7) == 'alice'", messages[1]["content"])
            if "return ''" in messages[1]["content"]:
                return {"verdict": "revise", "reason": "空字符串与 alice 冲突",
                        "required_change": "在调用者回退到 name",
                        "checks": [{"key": "E1:21", "determined": True, "actual_output": ""}]}
            return {"verdict": "supported", "reason": "回退与断言相符", "required_change": "",
                    "checks": [{"key": "E1:21", "determined": True, "actual_output": "alice"}]}

        with mock.patch("app.llm.count_message_tokens", return_value=100), \
                mock.patch("app.llm.complete", side_effect=["return ''", "回退到 name [E1]"]) as complete, \
                mock.patch("app.llm.structured_complete", side_effect=reviewer) as review:
            answer, warnings = await reviewed_diagnosis(
                self.messages, self.items, 1000, 4000, 10)
        self.assertEqual(answer, "回退到 name [E1]")
        self.assertEqual(complete.await_count, 2)
        self.assertEqual(review.await_count, 2)
        self.assertTrue(any("源码要求 'alice'" in text for text in warnings))

    async def test_conflicting_or_unknown_patch_is_withheld_after_one_revision(self):
        with mock.patch("app.llm.count_message_tokens", return_value=100), \
                mock.patch("app.llm.complete", return_value="return ''") as complete, \
                mock.patch("app.llm.structured_complete", return_value={
                    "verdict": "revise", "reason": "violates contract", "required_change": "fallback",
                    "checks": [{"key": "E1:21", "determined": True, "actual_output": ""}]}):
            answer, _ = await reviewed_diagnosis(self.messages, self.items, 1000, 4000, 10)
        self.assertNotIn("return ''", answer)
        self.assertIn("暂不能给出可信", answer)
        self.assertIn("[E1]", answer)
        self.assertEqual(complete.await_count, 2)

    async def test_review_failure_degrades_without_publishing_the_draft(self):
        with mock.patch("app.llm.count_message_tokens", return_value=100), \
                mock.patch("app.llm.complete", return_value="unreviewed patch"), \
                mock.patch("app.llm.structured_complete", side_effect=ValueError("invalid review")):
            answer, warnings = await reviewed_diagnosis(self.messages, self.items, 1000, 4000, 10)
        self.assertNotIn("unreviewed patch", answer)
        self.assertTrue(any("invalid review" in text for text in warnings))

    async def test_positive_verdict_cannot_override_a_literal_assertion_mismatch(self):
        with mock.patch("app.llm.count_message_tokens", return_value=100), \
                mock.patch("app.llm.complete", return_value="return ''"), \
                mock.patch("app.llm.structured_complete", return_value={
                    "verdict": "supported", "reason": "looks correct", "required_change": "",
                    "checks": [{"key": "E1:21", "determined": True, "actual_output": ""}]}):
            answer, warnings = await reviewed_diagnosis(self.messages, self.items, 1000, 4000, 10)
        self.assertNotIn("return ''", answer)
        self.assertTrue(any("源码要求 'alice'" in text for text in warnings))

    def test_contract_notes_use_verbatim_assertions_and_source_locators(self):
        note = diagnostic_contract_note(self.items)
        self.assertIn("tests/test_contract.py:20 [E1]", note)
        self.assertIn("assert describe(7) == 'alice'", note)
