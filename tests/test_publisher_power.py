import subprocess
import unittest
from unittest.mock import MagicMock, Mock

from clip_pipeline.publisher_power import MacIdleSleepGuard


class PublisherPowerTests(unittest.TestCase):
    def guard(self, **kwargs):
        self.child = MagicMock(pid=5678)
        self.child.poll.return_value = None
        self.factory = Mock(return_value=self.child)
        return MacIdleSleepGuard(process_factory=self.factory, platform_name="darwin",
            binary_exists=lambda _: True, parent_pid=4321, **kwargs)

    def test_construction_and_status_do_not_spawn(self):
        guard = self.guard()
        self.assertEqual(guard.status(), {"supported": True, "enabled": False,
            "active": False, "helper_pid": None, "error": None})
        guard.sync(False)
        self.factory.assert_not_called()

    def test_enabled_uses_only_idle_sleep_assertion_tied_to_server_pid(self):
        guard = self.guard()
        result = guard.sync(True)
        self.assertTrue(result["active"])
        self.assertEqual(result["helper_pid"], 5678)
        self.factory.assert_called_once_with(["/usr/bin/caffeinate", "-i", "-w", "4321"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, close_fds=True)
        # In particular, no -d display assertion, -s AC-wide assertion, or
        # global power configuration command is requested.
        guard.sync(True)
        self.factory.assert_called_once()

    def test_pause_releases_only_owned_child_and_reenable_can_start_fresh(self):
        guard = self.guard()
        guard.sync(True)
        result = guard.sync(False)
        self.assertFalse(result["active"])
        self.assertFalse(result["enabled"])
        self.child.terminate.assert_called_once()
        self.child.wait.assert_called_once_with(timeout=2)
        self.child.kill.assert_not_called()
        guard.sync(True)
        self.assertEqual(self.factory.call_count, 2)

    def test_close_is_idempotent_and_never_restarts(self):
        guard = self.guard()
        guard.sync(True)
        guard.close()
        guard.close()
        result = guard.sync(True)
        self.assertFalse(result["enabled"])
        self.assertFalse(result["active"])
        self.child.terminate.assert_called_once()
        self.factory.assert_called_once()

    def test_non_macos_is_unsupported_without_side_effects(self):
        factory = Mock()
        guard = MacIdleSleepGuard(process_factory=factory, platform_name="linux", parent_pid=4321)
        result = guard.sync(True)
        self.assertFalse(result["supported"])
        self.assertFalse(result["active"])
        self.assertTrue(result["enabled"])
        self.assertIsNone(result["error"])
        guard.close()
        factory.assert_not_called()

    def test_missing_binary_reports_safe_error_and_can_retry_when_available(self):
        child = MagicMock(pid=5678)
        child.poll.return_value = None
        factory, exists = Mock(return_value=child), Mock(side_effect=[False, True])
        guard = MacIdleSleepGuard(process_factory=factory, platform_name="darwin",
            binary_exists=exists, parent_pid=4321)
        self.assertIn("missing", guard.sync(True)["error"])
        self.assertFalse(guard.status()["active"])
        result = guard.sync(True)
        self.assertTrue(result["active"])
        self.assertIsNone(result["error"])
        factory.assert_called_once()

    def test_spawn_error_does_not_leak_raw_exception_or_crash_publisher(self):
        child = MagicMock(pid=5678)
        child.poll.return_value = None
        factory = Mock(side_effect=[OSError("private machine detail"), child])
        guard = MacIdleSleepGuard(process_factory=factory, platform_name="darwin",
            binary_exists=lambda _: True, parent_pid=4321)
        failed = guard.sync(True)
        self.assertFalse(failed["active"])
        self.assertNotIn("private", failed["error"])
        self.assertTrue(guard.sync(True)["active"])

    def test_dead_helper_is_reported_and_restarted_on_sync_only(self):
        guard = self.guard()
        guard.sync(True)
        self.child.poll.return_value = 2
        state = guard.status()
        self.assertFalse(state["active"])
        self.assertIn("retry", state["error"])
        self.factory.assert_called_once()
        replacement = MagicMock(pid=6789)
        replacement.poll.return_value = None
        self.factory.return_value = replacement
        state = guard.sync(True)
        self.assertTrue(state["active"])
        self.assertEqual(state["helper_pid"], 6789)
        self.child.terminate.assert_not_called()

    def test_immediate_child_exit_is_not_reported_as_active(self):
        guard = self.guard()
        self.child.poll.return_value = 1
        state = guard.sync(True)
        self.assertFalse(state["active"])
        self.assertIsNotNone(state["error"])
        self.factory.assert_called_once()

    def test_stop_timeout_kills_only_live_owned_popen_child(self):
        guard = self.guard()
        guard.sync(True)
        self.child.wait.side_effect = [subprocess.TimeoutExpired("caffeinate", 2), 0]
        state = guard.close()
        self.assertFalse(state["active"])
        self.child.kill.assert_called_once()
        self.assertEqual(self.child.wait.call_count, 2)

    def test_stop_failure_is_visible_and_can_be_retried(self):
        guard = self.guard()
        guard.sync(True)
        self.child.wait.side_effect = subprocess.TimeoutExpired("caffeinate", 2)
        state = guard.sync(False)
        self.assertTrue(state["active"])
        self.assertFalse(state["enabled"])
        self.assertIn("stop", state["error"])
        self.child.wait.side_effect = None
        self.assertFalse(guard.sync(False)["active"])

    def test_invalid_flags_and_parent_pid_do_not_spawn(self):
        guard = self.guard()
        for value in ["false", None, 1]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                guard.sync(value)
        self.factory.assert_not_called()
        for pid in [None, 0, 1, True, "4321"]:
            if pid is None:  # None means the real current PID by design.
                continue
            with self.subTest(pid=pid), self.assertRaises(ValueError):
                MacIdleSleepGuard(parent_pid=pid)


if __name__ == "__main__":
    unittest.main()
