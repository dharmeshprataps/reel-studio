"""Controller lifecycle checks with temporary files and mocked processes/network."""
import importlib.util
import json
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch

SPEC = importlib.util.spec_from_file_location('reel_library_service', Path(__file__).resolve().parents[1] / 'scripts/reel_library_service.py')
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)


class LibraryLauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='reel launcher ')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.controller = launcher.ServiceController(self.root)
        self.controller.python.parent.mkdir(parents=True)
        self.controller.python.write_text('not executed')
        self.process = MagicMock(pid=12345)
        self.process.poll.return_value = None

    def record(self, pid=12345):
        return {'pid': pid, 'project_root': str(self.root), 'command': self.controller.command,
                'started_at': '2026-11-26T00:00:00+00:00'}

    def save_record(self, record=None):
        self.controller.data.mkdir(exist_ok=True)
        self.controller._write_record(record or self.record())

    def test_start_detaches_logs_and_persists_project_identity(self):
        before = {'reachable': False, 'healthy': False}
        after = {'reachable': True, 'healthy': True}
        with patch.object(self.controller, '_probe', side_effect=[before, after]), \
             patch.object(self.controller, '_command_for_pid', return_value=' '.join(self.controller.command)), \
             patch.object(launcher.subprocess, 'Popen', return_value=self.process) as spawn, \
             patch.object(launcher.time, 'sleep'):
            result = self.controller.start()
        self.assertEqual(result['state'], 'running')
        self.assertFalse(result['already_running'])
        self.assertEqual(json.loads(self.controller.pidfile.read_text())['command'], self.controller.command)
        args, options = spawn.call_args
        self.assertEqual(args[0], self.controller.command)
        self.assertTrue(options['start_new_session'])
        self.assertEqual(options['cwd'], str(self.root))
        self.assertEqual(options['stdin'], subprocess.DEVNULL)
        self.assertEqual(options['stderr'], subprocess.STDOUT)
        self.assertTrue(self.controller.logfile.exists())

    def test_repeated_start_reuses_healthy_owned_process(self):
        self.save_record()
        with patch.object(self.controller, '_probe', return_value={'reachable': True, 'healthy': True}), \
             patch.object(self.controller, '_command_for_pid', return_value=' '.join(self.controller.command)), \
             patch.object(launcher.subprocess, 'Popen') as spawn:
            result = self.controller.start()
        self.assertTrue(result['already_running'])
        spawn.assert_not_called()

    def test_foreign_service_and_reused_pid_are_never_killed_or_adopted(self):
        self.save_record()
        with patch.object(self.controller, '_probe', return_value={'reachable': True, 'healthy': True}), \
             patch.object(self.controller, '_command_for_pid', return_value='/usr/bin/python foreign_server.py'), \
             patch.object(launcher.os, 'kill') as kill, \
             patch.object(launcher.subprocess, 'Popen') as spawn:
            self.assertEqual(self.controller.status()['state'], 'conflict')
            with self.assertRaisesRegex(launcher.ServiceError, 'unmanaged'):
                self.controller.start()
            with self.assertRaisesRegex(launcher.ServiceError, 'unmanaged'):
                self.controller.stop()
        kill.assert_not_called()
        spawn.assert_not_called()

    def test_stale_record_is_replaced_when_port_is_free(self):
        self.save_record(self.record(pid=99999))
        with patch.object(self.controller, '_probe', side_effect=[{'reachable': False, 'healthy': False}, {'reachable': True, 'healthy': True}]), \
             patch.object(self.controller, '_command_for_pid', side_effect=lambda pid: ' '.join(self.controller.command) if pid == self.process.pid else None), \
             patch.object(launcher.subprocess, 'Popen', return_value=self.process), \
             patch.object(launcher.os, 'kill') as kill:
            result = self.controller.start()
        self.assertEqual(result['pid'], self.process.pid)
        self.assertEqual(self.controller._read_record()['pid'], self.process.pid)
        kill.assert_not_called()

    def test_stop_then_start_restarts_only_the_managed_process(self):
        self.save_record()
        with patch.object(self.controller, '_command_for_pid', side_effect=[' '.join(self.controller.command), None]), \
             patch.object(self.controller, '_probe', return_value={'reachable': False, 'healthy': False}), \
             patch.object(launcher.os, 'kill') as kill:
            result = self.controller.stop()
        self.assertEqual(result['state'], 'stopped')
        kill.assert_called_once_with(12345, signal.SIGTERM)
        self.assertFalse(self.controller.pidfile.exists())
        with patch.object(self.controller, '_probe', side_effect=[{'reachable': False, 'healthy': False}, {'reachable': True, 'healthy': True}]), \
             patch.object(self.controller, '_command_for_pid', return_value=' '.join(self.controller.command)), \
             patch.object(launcher.subprocess, 'Popen', return_value=self.process) as spawn:
            self.assertEqual(self.controller.start()['state'], 'running')
        spawn.assert_called_once()

    def test_ownership_rejects_other_project_db_even_with_same_interpreter(self):
        self.save_record()
        altered = self.controller.command.copy()
        altered[altered.index('--db') + 1] = '/different/project/data/reel-library.sqlite3'
        with patch.object(self.controller, '_command_for_pid', return_value=' '.join(altered)):
            self.assertFalse(self.controller._owned_process(self.controller._read_record()))
        record = self.record(pid=1)
        self.assertFalse(self.controller._owned_process(record))

    def test_macos_framework_app_binary_is_derived_only_from_known_venv_interpreter(self):
        executable = self.root / 'known/Python.framework/Versions/3.12/bin/python3.12'
        executable.parent.mkdir(parents=True)
        executable.write_text('not executed')
        self.controller.python.unlink()
        self.controller.python.symlink_to(executable)
        app_binary = executable.parent.parent / 'Resources/Python.app/Contents/MacOS/Python'
        suffix = ' '.join(self.controller.command[1:])
        with patch.object(self.controller, '_command_for_pid', return_value=str(app_binary) + ' ' + suffix):
            self.assertTrue(self.controller._owned_process(self.record()))
        unrelated = self.root / 'unrelated/Python.framework/Versions/3.12/Resources/Python.app/Contents/MacOS/Python'
        with patch.object(self.controller, '_command_for_pid', return_value=str(unrelated) + ' ' + suffix):
            self.assertFalse(self.controller._owned_process(self.record()))
        wrong_version = executable.parent.parent.parent / '3.11/Resources/Python.app/Contents/MacOS/Python'
        with patch.object(self.controller, '_command_for_pid', return_value=str(wrong_version) + ' ' + suffix):
            self.assertFalse(self.controller._owned_process(self.record()))

    def test_startup_exit_cleans_only_its_record_and_reports_log(self):
        self.process.poll.return_value = 1
        with patch.object(self.controller, '_probe', return_value={'reachable': False, 'healthy': False}), \
             patch.object(launcher.subprocess, 'Popen', return_value=self.process), \
             patch.object(launcher.os, 'kill') as kill:
            with self.assertRaisesRegex(launcher.ServiceError, 'log'):
                self.controller.start()
        self.assertFalse(self.controller.pidfile.exists())
        kill.assert_not_called()

    def test_startup_timeout_cleans_direct_child_even_if_ps_ownership_format_mismatches(self):
        with patch.object(self.controller, '_probe', return_value={'reachable': False, 'healthy': False}), \
             patch.object(self.controller, '_command_for_pid', return_value='/unexpected/framework/python'), \
             patch.object(launcher.subprocess, 'Popen', return_value=self.process), \
             patch.object(launcher.os, 'kill') as kill:
            with self.assertRaisesRegex(launcher.ServiceError, 'did not become ready'):
                self.controller.start(timeout=0)
        self.process.terminate.assert_called_once()
        self.process.wait.assert_called_once_with(timeout=2)
        self.assertFalse(self.controller.pidfile.exists())
        kill.assert_not_called()

    def test_unhealthy_managed_process_requires_explicit_stop_before_restart(self):
        self.save_record()
        with patch.object(self.controller, '_probe', return_value={'reachable': True, 'healthy': False}), \
             patch.object(self.controller, '_command_for_pid', return_value=' '.join(self.controller.command)), \
             patch.object(launcher.subprocess, 'Popen') as spawn, \
             patch.object(launcher.os, 'kill') as kill:
            with self.assertRaisesRegex(launcher.ServiceError, 'stop, then start'):
                self.controller.start()
        spawn.assert_not_called()
        kill.assert_not_called()

    def test_open_starts_first_then_uses_native_browser_command(self):
        result = {'state': 'running', 'url': launcher.URL}
        with patch.object(self.controller, 'start', return_value=result) as start, \
             patch.object(launcher.subprocess, 'run') as browser:
            self.assertEqual(self.controller.open(), result)
        start.assert_called_once()
        browser.assert_called_once_with(['/usr/bin/open', launcher.URL], check=True)

    def test_status_without_data_does_not_create_state_files(self):
        with patch.object(self.controller, '_probe', return_value={'reachable': False, 'healthy': False}):
            self.assertEqual(self.controller.status()['state'], 'stopped')
        self.assertFalse(self.controller.data.exists())


if __name__ == '__main__':
    unittest.main()
