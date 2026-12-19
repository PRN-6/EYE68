"""Prevent duplicate EYE68 instances and wake the running window when re-launched."""

from __future__ import annotations

import ctypes
import logging
import sys
from typing import Callable

from PySide6.QtNetwork import QLocalServer, QLocalSocket

logger = logging.getLogger(__name__)

_MUTEX_NAME = "Local\\EYE68_SingleInstance_Mutex"
_PIPE_NAME = "EYE68_SingleInstance_IPC"
_ERROR_ALREADY_EXISTS = 183


class SingleInstanceGuard:
    """Enforces a single running desktop instance per Windows user session."""

    def __init__(self, name: str = _PIPE_NAME, mutex_name: str = _MUTEX_NAME) -> None:
        self._pipe_name = name
        self._mutex_name = mutex_name
        self._mutex_handle: int | None = None
        self._server: QLocalServer | None = None
        self._on_activate: Callable[[], None] | None = None
        self.is_primary: bool = False

    def try_acquire(self) -> bool:
        """Return True if this process is the primary instance, False if another is running."""
        if sys.platform == "win32":
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.CreateMutexW(None, False, self._mutex_name)
            last_err = kernel32.GetLastError()
            if not handle:
                logger.warning("CreateMutexW failed with error %d; falling back to IPC check", last_err)
            elif last_err == _ERROR_ALREADY_EXISTS:
                kernel32.CloseHandle(handle)
                self.is_primary = False
                return False
            else:
                self._mutex_handle = int(handle)

        # IPC server allows secondary launches to bring the existing dashboard forward.
        if sys.platform != "win32":
            probe = QLocalSocket()
            probe.connectToServer(self._pipe_name)
            if probe.waitForConnected(200):
                probe.write(b"ACTIVATE")
                probe.waitForBytesWritten(200)
                probe.disconnectFromServer()
                self.is_primary = False
                return False

        QLocalServer.removeServer(self._pipe_name)
        server = QLocalServer()
        if server.listen(self._pipe_name):
            server.newConnection.connect(self._handle_connection)
            self._server = server
        self.is_primary = True
        return True

    def notify_existing(self) -> None:
        """Signal the primary instance to restore/focus its dashboard window."""
        sock = QLocalSocket()
        sock.connectToServer(self._pipe_name)
        if sock.waitForConnected(500):
            sock.write(b"ACTIVATE")
            sock.waitForBytesWritten(500)
            sock.disconnectFromServer()

    def set_activate_callback(self, cb: Callable[[], None]) -> None:
        self._on_activate = cb

    def _handle_connection(self) -> None:
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            sock = self._server.nextPendingConnection()
            if sock is None:
                continue
            sock.waitForReadyRead(150)
            msg = bytes(sock.readAll()).decode("utf-8", errors="ignore").strip()
            sock.disconnectFromServer()
            sock.deleteLater()
            if msg == "ACTIVATE" and self._on_activate is not None:
                self._on_activate()

    def release(self) -> None:
        if self._server is not None:
            try:
                self._server.close()
                QLocalServer.removeServer(self._pipe_name)
            except Exception:
                pass
            self._server = None
        if sys.platform == "win32" and self._mutex_handle is not None:
            try:
                ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self._mutex_handle))
            except Exception:
                pass
            self._mutex_handle = None
        self.is_primary = False
