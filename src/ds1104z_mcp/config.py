"""Runtime configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _as_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() not in ("0", "false", "no", "off", "")


@dataclass(frozen=True)
class Settings:
    """All knobs that can be set through the MCP server environment."""

    host: str | None = None
    port: int = 5555
    timeout: float = 10.0
    transport: str = "vxi11"
    capture_dir: Path = PROJECT_ROOT / "captures"
    log_dir: Path = PROJECT_ROOT / "logs"
    log_level: str = "INFO"
    auto_connect: bool = True

    @classmethod
    def from_env(cls, env: os._Environ[str] | dict[str, str] | None = None) -> Settings:
        values = os.environ if env is None else env
        host = (values.get("SCOPE_HOST") or "").strip() or None
        return cls(
            host=host,
            port=int(values.get("SCOPE_PORT", "5555")),
            timeout=float(values.get("SCOPE_TIMEOUT", "10")),
            transport=values.get("SCOPE_TRANSPORT", "vxi11").strip().lower(),
            capture_dir=Path(
                values.get("SCOPE_CAPTURE_DIR", str(PROJECT_ROOT / "captures"))
            ).expanduser(),
            log_dir=Path(
                values.get("SCOPE_LOG_DIR", str(PROJECT_ROOT / "logs"))
            ).expanduser(),
            log_level=values.get("SCOPE_LOG_LEVEL", "INFO").upper(),
            auto_connect=_as_bool(values.get("SCOPE_AUTO_CONNECT"), True),
        )
