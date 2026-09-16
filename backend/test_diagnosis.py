import tempfile
import unittest
from pathlib import Path

from app.code_index import CodeIndex
from app.context_broker import ContextBroker
from app.diagnosis import diagnostic_context
from app.retriever import Retriever
from app.schemas import ChatRequest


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
