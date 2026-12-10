"""Process-wide instrument session with serialized access."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import TypeVar

from .config import Settings
from .errors import ScopeConnectionError, ScopeTimeoutError
from .instrument import DS1104Z

T = TypeVar("T")


class ScopeSession:
    """Owns at most one open DS1104Z connection.

    FastMCP may invoke tools concurrently; every instrument operation is
    serialized by ``lock`` so SCPI responses cannot interleave.
    """

    def __init__(self, settings: Settings):
        self.settings = settings
        self.lock = threading.RLock()
        self._scope: DS1104Z | None = None
        self._last_host: str | None = None
        self._last_port: int | None = None
        self._last_transport: str | None = None

    @property
    def connected(self) -> bool:
        return self._scope is not None and self._scope.transport.is_open

    def connect(
        self,
        host: str | None = None,
        port: int | None = None,
        transport: str | None = None,
    ) -> DS1104Z:
        with self.lock:
            if self._scope is not None:
                self._scope.close()
                self._scope = None
            target = host or self.settings.host
            if not target:
                raise ScopeConnectionError(
                    "没有指定示波器 IP。请调用 scope_connect(host=\"192.168.x.x\")，"
                    "或设置环境变量 SCOPE_HOST。"
                )
            scope = DS1104Z.connect(
                target,
                port=port or self.settings.port,
                timeout=self.settings.timeout,
                transport=transport or self.settings.transport,
            )
            self._scope = scope
            self._last_host = target
            self._last_port = port or self.settings.port
            self._last_transport = transport or self.settings.transport
            return scope

    def disconnect(self) -> None:
        with self.lock:
            if self._scope is not None:
                self._scope.close()
                self._scope = None
            # Explicit disconnect forgets the auto-reconnect target; a
            # timeout-driven drop keeps it (see _drop).
            self._last_host = None
            self._last_port = None
            self._last_transport = None

    def get(self) -> DS1104Z:
        with self.lock:
            if self._scope is not None and self._scope.transport.is_open:
                return self._scope
            if self._last_host and self.settings.auto_connect:
                return self.connect(
                    self._last_host, self._last_port, self._last_transport
                )
            if self.settings.host and self.settings.auto_connect:
                return self.connect()
            raise ScopeConnectionError(
                "尚未连接示波器。请先调用 scope_connect(host=\"192.168.x.x\")，"
                "或在 MCP 环境变量中设置 SCOPE_HOST。"
            )

    def call(self, function: Callable[[DS1104Z], T]) -> T:
        """Run ``function(scope)`` under the session lock."""
        with self.lock:
            scope = self.get()
            try:
                return function(scope)
            except (ScopeConnectionError, ScopeTimeoutError):
                # A timed-out query may have left unread bytes on the stream;
                # force a new connection instead of reusing a desynced socket.
                self._drop()
                raise

    def _drop(self) -> None:
        if self._scope is not None:
            try:
                self._scope.close()
            finally:
                self._scope = None
