import asyncio
import unittest
from unittest import mock

from app import llama_launcher
from app import llm as _llm  # noqa: F401


class LlamaSupervisorTests(unittest.TestCase):
    def test_build_args_hardens_local_server_and_uses_one_slot(self) -> None:
        cfg = {
            "server_exe": "llama/llama-server.exe",
            "model": "Qwen3.5-9B.Q4_K_M.gguf",
            "host": "127.0.0.1",
            "port": 8711,
            "ctx_size": 8192,
            "n_gpu_layers": 99,
            "alias": "local-model",
        }
        args = llama_launcher.build_args(cfg)
        self.assertIn("--api-key", args)
        self.assertIn("--cors-origins", args)
        self.assertIn("http://127.0.0.1:8710", args)
        self.assertIn("--no-webui", args)
        self.assertIn("--no-slots", args)
        self.assertEqual(args[args.index("--parallel") + 1], "1")

    def test_generation_change_makes_old_spawn_stale(self) -> None:
        supervisor = llama_launcher.LlamaSupervisor()
        first = supervisor.new_generation()
        second = supervisor.new_generation()
        self.assertFalse(supervisor.is_current(first))
        self.assertTrue(supervisor.is_current(second))

    def test_stop_sync_terminates_owned_process_and_resets_state(self) -> None:
        supervisor = llama_launcher.LlamaSupervisor()
        process = mock.Mock()
        supervisor._process = process
        supervisor._state.update(phase="ready", spawned=True)
        with mock.patch.object(supervisor, "_terminate_process") as terminate:
            supervisor.stop_sync()
        terminate.assert_called_once_with(process)
        self.assertIsNone(supervisor._process)
        self.assertEqual(supervisor.status()["phase"], "idle")
        self.assertFalse(supervisor.status()["spawned"])

    def test_terminate_process_escalates_from_terminate_to_kill(self) -> None:
        process = mock.Mock()
        process.poll.return_value = None
        process.wait.side_effect = [TimeoutError, None]
        llama_launcher.LlamaSupervisor._terminate_process(process)
        process.terminate.assert_called_once_with()
        process.kill.assert_called_once_with()
        self.assertEqual(process.wait.call_count, 2)


class LlamaSupervisorAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_existing_authorized_service_becomes_ready(self) -> None:
        supervisor = llama_launcher.LlamaSupervisor()
        with (
            mock.patch("app.llm.health_check", new=mock.AsyncMock(return_value=True)),
            mock.patch("app.llm.authorized_check", new=mock.AsyncMock(return_value=True)),
        ):
            ready = await supervisor.ensure_running()
        self.assertTrue(ready)
        self.assertEqual(supervisor.status()["phase"], "ready")

    async def test_existing_foreign_service_reports_key_mismatch(self) -> None:
        supervisor = llama_launcher.LlamaSupervisor()
        with (
            mock.patch("app.llm.health_check", new=mock.AsyncMock(return_value=True)),
            mock.patch("app.llm.authorized_check", new=mock.AsyncMock(return_value=False)),
        ):
            ready = await supervisor.ensure_running()
        self.assertFalse(ready)
        self.assertEqual(supervisor.status()["phase"], "error")
        self.assertIn("密钥不匹配", supervisor.status()["detail"])

    async def test_disabled_autostart_reports_external_service(self) -> None:
        supervisor = llama_launcher.LlamaSupervisor()
        with (
            mock.patch("app.llm.health_check", new=mock.AsyncMock(return_value=False)),
            mock.patch("app.llama_launcher.get_config", return_value={
                "llama": {"autostart": False},
            }),
        ):
            ready = await supervisor.ensure_running()
        self.assertFalse(ready)
        self.assertEqual(supervisor.status()["phase"], "external")

    async def test_recovery_starts_once_and_honors_cooldown(self) -> None:
        supervisor = llama_launcher.LlamaSupervisor()
        config = {"autostart": True}
        with (
            mock.patch("app.llm.health_check", new=mock.AsyncMock(return_value=False)),
            mock.patch("app.llama_launcher.get_config", return_value={"llama": config}),
            mock.patch.object(supervisor, "stop_async", new=mock.AsyncMock()),
            mock.patch.object(
                supervisor, "_spawn_and_wait",
                new=mock.AsyncMock(return_value=True),
            ) as spawn,
            mock.patch("app.llama_launcher.time.monotonic", return_value=100.0),
        ):
            self.assertTrue(await supervisor.ensure_running())
            self.assertFalse(await supervisor.ensure_running())
        spawn.assert_awaited_once()

    async def test_missing_runtime_is_reported_without_spawning(self) -> None:
        supervisor = llama_launcher.LlamaSupervisor()
        config = {"server_exe": "missing.exe", "model": "missing.gguf"}
        missing = mock.Mock()
        missing.is_file.return_value = False
        missing.__str__ = mock.Mock(return_value="missing.exe")
        with (
            mock.patch("app.llama_launcher.resolve_path", return_value=missing),
            mock.patch("app.llama_launcher.resolve_model_path", return_value=missing),
        ):
            ready = await supervisor._spawn_and_wait(config, supervisor.new_generation())
        self.assertFalse(ready)
        self.assertEqual(supervisor.status()["phase"], "error")
        self.assertIn("missing.exe", supervisor.status()["detail"])

    async def test_scheduled_task_is_reaped_and_stop_cancels_pending_tasks(self) -> None:
        supervisor = llama_launcher.LlamaSupervisor()
        gate = asyncio.Event()

        async def wait_forever() -> bool:
            await gate.wait()
            return True

        with mock.patch.object(supervisor, "ensure_running", new=wait_forever):
            task = supervisor.schedule_ensure_running()
            await asyncio.sleep(0)
            self.assertIn(task, supervisor._tasks)
            await supervisor.stop_async()
        self.assertTrue(task.cancelled())
        self.assertEqual(supervisor.status()["phase"], "idle")


if __name__ == "__main__":
    unittest.main()
