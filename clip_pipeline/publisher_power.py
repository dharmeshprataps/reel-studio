"""Process-scoped macOS idle-sleep protection for the background publisher.

The service owns the child directly. ``-i`` permits display sleep, and ``-w``
ties the assertion to this server's lifetime even after an unexpected exit.
No system power preferences, login items, credentials, or network are used.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import threading


class MacIdleSleepGuard:
    def __init__(self, *, process_factory=None, platform_name=None,
                 binary="/usr/bin/caffeinate", binary_exists=None, parent_pid=None):
        self._factory = process_factory or subprocess.Popen
        self._supported = (sys.platform if platform_name is None else platform_name) == "darwin"
        self._binary = str(binary)
        self._binary_exists = binary_exists or (lambda path: Path(path).is_file() and os.access(path, os.X_OK))
        self._parent_pid = os.getpid() if parent_pid is None else parent_pid
        if type(self._parent_pid) is not int or self._parent_pid <= 1:
            raise ValueError("Idle sleep protection requires this server's process ID")
        self._process = None
        self._enabled = False
        self._closed = False
        self._error = None
        self._lock = threading.Lock()

    def _reap_locked(self):
        if self._process is not None and self._process.poll() is not None:
            self._process = None
            if self._enabled:
                self._error = "The macOS idle sleep helper stopped; the publisher will retry it."

    def _status_locked(self):
        self._reap_locked()
        return {"supported": self._supported, "enabled": self._enabled,
                "active": self._process is not None,
                "helper_pid": self._process.pid if self._process is not None else None,
                "error": self._error}

    def status(self):
        """Return nonsecret state without starting or changing a helper."""
        with self._lock:
            return self._status_locked()

    def sync(self, enabled):
        """Match the saved publishing flag; retry a dead child on the next tick."""
        if type(enabled) is not bool:
            raise ValueError("Publishing enabled must be true or false")
        with self._lock:
            if self._closed:
                return self._status_locked()
            self._enabled = enabled
            self._reap_locked()
            if not enabled:
                self._stop_locked()
                return self._status_locked()
            if not self._supported:
                return self._status_locked()
            if self._process is None:
                try:
                    available = self._binary_exists(self._binary)
                except OSError:
                    available = False
                if not available:
                    self._error = "macOS idle sleep protection is unavailable: caffeinate is missing."
                    return self._status_locked()
                try:
                    self._process = self._factory(
                        [self._binary, "-i", "-w", str(self._parent_pid)],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, close_fds=True)
                    self._error = None
                except OSError:
                    # Do not expose raw process exceptions or host details in
                    # the admin status. A later publisher tick may retry.
                    self._error = "Could not start macOS idle sleep protection."
            return self._status_locked()

    def _stop_locked(self):
        self._reap_locked()
        if self._process is None:
            self._error = None
            return
        process = self._process
        try:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                # This is the live Popen child created above, never a PID
                # loaded from disk or a different process on the computer.
                process.kill()
                process.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            self._reap_locked()
            if self._process is not None:
                self._error = "Could not stop the owned macOS idle sleep helper."
                return
        self._process = None
        self._error = None

    def close(self):
        """Release only this guard's child; a closed guard cannot restart it."""
        with self._lock:
            self._closed = True
            self._enabled = False
            self._stop_locked()
            return self._status_locked()
