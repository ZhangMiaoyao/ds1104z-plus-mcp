from __future__ import annotations

import pytest

from ds1104z_mcp.errors import ValidationError
from ds1104z_mcp.instrument import (
    TRIGGER_MODES,
    TRIGGER_PARAM_NAMES,
    TRIGGER_PARAM_PREFIX,
    TRIGGER_VALUE_ALIASES,
    _advanced_trigger_value,
)


def test_all_trigger_modes_are_covered():
    expected = {
        "EDGE", "PULS", "RUNT", "WIND", "NEDG", "SLOP", "VID",
        "PATT", "DEL", "TIM", "DUR", "SHOL", "RS232", "IIC", "SPI",
    }
    assert set(TRIGGER_MODES.values()) == expected
    # Canonical values must also be accepted as input aliases; otherwise a
    # configure-then-status round trip fails for NEDG/SHOL.
    for canonical in expected:
        assert canonical in TRIGGER_MODES
    assert set(TRIGGER_PARAM_NAMES) == expected - {
        "EDGE", "PULS", "SLOP", "VID"
    }


def test_advanced_trigger_tables_are_consistent():
    for mode, names in TRIGGER_PARAM_NAMES.items():
        assert mode in TRIGGER_PARAM_PREFIX
        for name, suffix in names.items():
            assert name
            assert suffix
            assert suffix[0].isupper()


def test_trigger_value_aliases_are_valid():
    for (mode, name), aliases in TRIGGER_VALUE_ALIASES.items():
        assert mode in TRIGGER_PARAM_NAMES
        assert name in TRIGGER_PARAM_NAMES[mode]
        for key, canonical in aliases.items():
            assert _advanced_trigger_value(mode, name, key) == canonical
        with pytest.raises(ValidationError):
            _advanced_trigger_value(mode, name, "__INVALID__")
