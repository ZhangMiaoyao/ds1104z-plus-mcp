"""Exception hierarchy for the DS1104Z-Plus driver."""

from __future__ import annotations


class ScopeError(RuntimeError):
    """Base error for all driver failures."""


class ScopeConnectionError(ScopeError):
    """TCP link could not be established or was lost."""


class ScopeTimeoutError(ScopeError):
    """The instrument did not answer within the allotted time."""


class ScpiProtocolError(ScopeError):
    """Malformed, truncated, or unexpected SCPI response."""


class ValidationError(ScopeError):
    """A caller-supplied setting is outside the documented range."""
