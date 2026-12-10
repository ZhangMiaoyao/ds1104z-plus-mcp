"""Public facade for the DS1104Z-Plus instrument API.

The implementation currently lives in ``core``; the package boundary exists so
the driver can be split into domain modules without changing imports such as
``from ds1104z_mcp.instrument import DS1104Z``.
"""

from __future__ import annotations

from .core import *
from .core import __all__ as _core_all
from .trigger import _advanced_trigger_value as _advanced_trigger_value

__all__ = list(_core_all)
__all__.append("_advanced_trigger_value")
