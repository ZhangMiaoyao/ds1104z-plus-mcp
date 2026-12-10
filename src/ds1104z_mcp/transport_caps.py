"""Explicit, verified transport capabilities.

The capability object records facts that were measured on the bench, while
``waveform._effective_chunk_limit`` still applies the dynamic VXI-11 buffer
rule.  It is intentionally read-only: transports expose it for contract tests
and callers, but changing a transport's diagnostic knobs (for example the USB
bench chunk size) remains an instance-level operation.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any


@dataclass(frozen=True)
class TransportCapabilities:
    """Facts verified for one transport/firmware combination.

    ``waveform_chunk_limit`` contains only transport-specific overrides; an
    empty mapping means the official ``WAV_CHUNK_LIMIT`` table applies.
    ``digital_chunk_limit`` is ``None`` when the analog BYTE limit already
    bounds digital bitmap reads.
    """

    name: str
    waveform_chunk_limit: Mapping[str, int] = field(default_factory=dict)
    digital_chunk_limit: int | None = None
    supports_screenshot: bool = True
    supports_error_queue: bool = True
    supports_recover: bool = False
    notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "waveform_chunk_limit",
            MappingProxyType(dict(self.waveform_chunk_limit)),
        )

    def as_dict(self) -> dict[str, Any]:
        """JSON-friendly representation for diagnostics."""
        return {
            "name": self.name,
            "waveform_chunk_limit": dict(self.waveform_chunk_limit),
            "digital_chunk_limit": self.digital_chunk_limit,
            "supports_screenshot": self.supports_screenshot,
            "supports_error_queue": self.supports_error_queue,
            "supports_recover": self.supports_recover,
            "notes": list(self.notes),
        }


def capabilities_of(transport: Any) -> TransportCapabilities:
    """Return a transport's explicit capabilities, with a legacy fallback.

    The fallback keeps third-party/test transports that only expose the old
    duck-typed attributes working during the transition.
    """
    caps = getattr(transport, "capabilities", None)
    if isinstance(caps, TransportCapabilities):
        return caps
    limits = getattr(transport, "waveform_chunk_limit", None)
    return TransportCapabilities(
        name=type(transport).__name__,
        waveform_chunk_limit=dict(limits) if isinstance(limits, Mapping) else {},
        digital_chunk_limit=getattr(transport, "digital_chunk_limit", None),
        supports_screenshot=bool(
            getattr(transport, "supports_screenshot", True)
        ),
        supports_error_queue=bool(
            getattr(transport, "supports_error_queue", True)
        ),
        supports_recover=callable(getattr(transport, "recover", None)),
    )
