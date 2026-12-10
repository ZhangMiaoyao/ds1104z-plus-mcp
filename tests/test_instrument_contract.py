from __future__ import annotations

import inspect

import pytest

from ds1104z_mcp.instrument import (
    DS1104Z,
    MEASUREMENT_ITEMS,
    _advanced_trigger_value,
)


def test_public_exports_classmethod_properties_and_private_helper():
    assert isinstance(DS1104Z.__dict__["connect"], classmethod)
    assert isinstance(DS1104Z.idn, property)
    assert isinstance(DS1104Z.info, property)
    assert "VPP" in MEASUREMENT_ITEMS
    assert callable(_advanced_trigger_value)
    assert callable(DS1104Z.channel)
    assert callable(DS1104Z.configure_timebase)


def test_channel_wrapper_is_not_shadowed_and_keeps_command_order(scope, mock_scope):
    scope.configure_channel(1, display=True, scale_vdiv=0.5)
    assert scope.channel(1)["channel"] == 1
    channel_commands = [
        command for command in mock_scope.commands if command.startswith(":CHAN1")
    ]
    display = next(
        index
        for index, command in enumerate(channel_commands)
        if command.startswith(":CHAN1:DISPlay ON")
    )
    scale = next(
        index
        for index, command in enumerate(channel_commands)
        if command.startswith(":CHAN1:SCALe")
    )
    assert display < scale
    assert inspect.signature(DS1104Z.channel).parameters["channel"].default == 1


def test_trigger_wrapper_keeps_command_order(scope, mock_scope):
    scope.configure_channel(2, display=True)
    scope.configure_edge_trigger(source=2, level_v=0.1, slope="NEG")
    trigger_commands = [
        command for command in mock_scope.commands if command.startswith(":TRIGger")
    ]
    assert trigger_commands[0] == ":TRIGger:MODE EDGE"
    source = next(
        index
        for index, command in enumerate(trigger_commands)
        if command.startswith(":TRIGger:EDGe:SOURce")
    )
    level = next(
        index
        for index, command in enumerate(trigger_commands)
        if command.startswith(":TRIGger:EDGe:LEVel")
    )
    slope = next(
        index
        for index, command in enumerate(trigger_commands)
        if command.startswith(":TRIGger:EDGe:SLOPe")
    )
    assert source < level < slope


def test_la_wrapper_keeps_command_order(scope, mock_scope):
    scope.configure_la(
        state=True, size="LARGE", active="D0", pod1_threshold_v=1.5
    )
    writes = [
        command
        for command in mock_scope.commands
        if command.startswith(":LA:") and "?" not in command
    ]
    assert writes[0] == ":LA:STATe ON"
    assert writes[1] == ":LA:SIZE LARG"
    assert writes[2] == ":LA:ACTive D0"
    assert writes[3].startswith(":LA:POD1:THReshold")


def test_measure_statistics_restores_stop_after_failure(scope, monkeypatch):
    from ds1104z_mcp.errors import ScopeTimeoutError

    original = scope.transport.query
    commands: list[str] = []

    def fake_query(command, timeout=None):
        commands.append(command)
        if command.startswith(":MEASure:STATistic:ITEM?"):
            raise ScopeTimeoutError("injected statistics timeout")
        return original(command, timeout=timeout)

    original_write = scope.transport.write

    def fake_write(command):
        commands.append(command)
        return original_write(command)

    monkeypatch.setattr(scope.transport, "query", fake_query)
    monkeypatch.setattr(scope.transport, "write", fake_write)
    with pytest.raises(ScopeTimeoutError):
        scope.measure_statistics(1, ["VPP"])
    assert ":RUN" in commands
    assert commands[-1] == ":STOP"
