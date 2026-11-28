#!/usr/bin/env python3
"""Manage this project's loopback Reel admin process, independent of a terminal."""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

HOST = '127.0.0.1'
PORT = 8878
URL = f'http://{HOST}:{PORT}/'


class ServiceError(RuntimeError):
    pass


class ServiceController:
    def __init__(self, project_root=None):
        self.root = Path(project_root or Path(__file__).resolve().parents[1]).resolve()
        self.data = self.root / 'data'
        self.python = self.root / '.venv/bin/python'
        self.database = self.data / 'reel-library.sqlite3'
        self.pidfile = self.data / 'reel-library-service.pid.json'
        self.logfile = self.data / 'reel-library-service.log'
        self.lockfile = self.data / 'reel-library-service.lock'
        self.command = [str(self.python), '-m', 'clip_pipeline', 'library', 'serve',
                        '--db', str(self.database), '--host', HOST, '--port', str(PORT)]

    def _read_record(self):
        try:
            value = json.loads(self.pidfile.read_text())
            return value if isinstance(value, dict) else None
        except (OSError, ValueError):
            return None

    def _record_matches_project(self, record):
        return bool(record and type(record.get('pid')) is int and record['pid'] > 1
                    and record.get('project_root') == str(self.root)
                    and record.get('command') == self.command)

    def _command_for_pid(self, pid):
        try:
            result = subprocess.run(['ps', '-ww', '-p', str(pid), '-o', 'command='],
                                    capture_output=True, text=True, check=False)
            return result.stdout.strip() if result.returncode == 0 else None
        except OSError:
            return None

    def _owned_process(self, record):
        if not self._record_matches_project(record):
            return False
        actual = self._command_for_pid(record['pid'])
        # macOS may resolve the venv executable to its framework binary. The
        # exact module/absolute database/host/port suffix still identifies this
        # project's invocation, including project paths containing spaces.
        interpreters = {str(self.python), str(self.python.resolve()), str(Path(sys.executable)),
                        str(Path(sys.executable).resolve())}
        resolved = self.python.resolve()
        version_root = resolved.parent.parent
        if (resolved.parent.name == 'bin' and version_root.parent.name == 'Versions'
                and version_root.parent.parent.name == 'Python.framework'):
            # Homebrew's macOS framework launcher execs this sibling app binary.
            # Derive it only from this venv's known resolved interpreter, rather
            # than accepting an arbitrary Python.framework executable prefix.
            interpreters.add(str(version_root / 'Resources/Python.app/Contents/MacOS/Python'))
        suffix = ' '.join(self.command[1:])
        return actual in {interpreter + ' ' + suffix for interpreter in interpreters}

    def _probe(self):
        try:
            with urlopen(URL + 'health', timeout=.5) as response:
                payload = json.loads(response.read(16384))
                healthy = response.status == 200 and payload.get('status') == 'ok' and payload.get('local_only') is True
                return {'reachable': True, 'healthy': healthy}
        except (HTTPError, ValueError, AttributeError):
            return {'reachable': True, 'healthy': False}
        except (URLError, TimeoutError, OSError):
            try:
                with socket.create_connection((HOST, PORT), timeout=.2):
                    return {'reachable': True, 'healthy': False}
            except OSError:
                return {'reachable': False, 'healthy': False}

    def status(self):
        record = self._read_record()
        owned = self._owned_process(record)
        health = self._probe()
        state = ('running' if health['healthy'] else 'unhealthy') if owned else ('conflict' if health['reachable'] else 'stopped')
        return {'state': state, 'url': URL, 'managed': owned,
                'pid': record['pid'] if owned else None,
                'stale_pid_record': bool(record and not owned),
                'healthy': health['healthy'], 'log_path': str(self.logfile),
                'pid_path': str(self.pidfile)}

    @contextlib.contextmanager
    def _locked(self):
        self.data.mkdir(parents=True, exist_ok=True)
        with self.lockfile.open('a') as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def _write_record(self, record):
        temporary = self.pidfile.with_name(self.pidfile.name + f'.{os.getpid()}.tmp')
        temporary.write_text(json.dumps(record, indent=2) + '\n')
        temporary.replace(self.pidfile)

    def _remove_record(self, record):
        if self._read_record() == record:
            self.pidfile.unlink(missing_ok=True)

    def start(self, timeout=12):
        with self._locked():
            status = self.status()
            if status['state'] == 'running':
                return {**status, 'already_running': True}
            if status['state'] == 'conflict':
                raise ServiceError(f'Port {PORT} is occupied by an unmanaged process. It was not stopped. Check {URL}')
            if status['managed']:
                raise ServiceError(f'The managed process is running but unhealthy. Check {self.logfile}; use stop, then start to restart it.')
            if not self.python.is_file():
                raise ServiceError(f'Project Python is missing: {self.python}')
            with self.logfile.open('ab', buffering=0) as log:
                process = subprocess.Popen(self.command, cwd=str(self.root), stdin=subprocess.DEVNULL,
                                           stdout=log, stderr=subprocess.STDOUT,
                                           start_new_session=True, close_fds=True)
            record = {'pid': process.pid, 'project_root': str(self.root), 'command': self.command,
                      'started_at': datetime.now(timezone.utc).isoformat()}
            self._write_record(record)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    self._remove_record(record)
                    raise ServiceError(f'The service exited during startup. Check {self.logfile}')
                status = self.status()
                if status['state'] == 'running':
                    return {**status, 'already_running': False}
                time.sleep(.15)
            # This unreaped Popen child was created by this invocation. Clean it
            # up even if ps formats argv differently; never target the process
            # occupying the port or any PID taken only from a saved record.
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired as exc:
                    raise ServiceError(f'The service did not become ready or stop; its PID record was retained. Check {self.logfile}') from exc
            self._remove_record(record)
            raise ServiceError(f'The service did not become ready. Check {self.logfile}')

    def stop(self, timeout=5):
        with self._locked():
            record = self._read_record()
            if not self._owned_process(record):
                status = self.status()
                if status['state'] == 'conflict':
                    raise ServiceError(f'Port {PORT} belongs to an unmanaged process. It was not stopped.')
                if self._record_matches_project(record):
                    self._remove_record(record)
                return {**status, 'state': 'stopped', 'managed': False, 'pid': None}
            os.kill(record['pid'], signal.SIGTERM)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if not self._owned_process(record):
                    self._remove_record(record)
                    return {**self.status(), 'state': 'stopped', 'managed': False, 'pid': None}
                time.sleep(.1)
            raise ServiceError(f'The managed process did not stop. No force-kill was sent. Check {self.logfile}')

    def open(self):
        result = self.start()
        try:
            subprocess.run(['/usr/bin/open', URL], check=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            raise ServiceError(f'The service is running at {URL}, but the browser could not open: {exc}') from exc
        return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['start', 'status', 'stop', 'open'], nargs='?', default='open')
    parser.add_argument('--json', action='store_true', help='Print machine-readable service status')
    args = parser.parse_args(argv)
    controller = ServiceController()
    try:
        result = getattr(controller, args.action)()
    except (ServiceError, OSError) as exc:
        print(json.dumps({'state': 'error', 'error': str(exc)}) if args.json else f'Reel admin: {exc}', file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"Reel admin: {result['state']}\nURL: {result['url']}\nLog: {result['log_path']}")
    return 0 if result['state'] in {'running', 'stopped'} else 1


if __name__ == '__main__':
    raise SystemExit(main())
