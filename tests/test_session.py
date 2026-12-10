from __future__ import annotations

from ds1104z_mcp.session import ScopeSession


def test_session_reconnects_after_transport_close(mock_scope, settings):
    session = ScopeSession(settings)
    first = session.connect()
    first.close()

    second = session.get()
    assert second is not first
    assert second.idn
    assert session.connected is True

    session.disconnect()
    assert session._last_host is None
    assert session.connected is False


def test_vxi11_low_level_io_errors_are_translated():
    from ds1104z_mcp.errors import ScopeConnectionError
    from ds1104z_mcp.vxi11_transport import Vxi11Transport

    translated = Vxi11Transport._translate(
        ConnectionResetError("peer reset"), "*IDN?"
    )
    assert isinstance(translated, ScopeConnectionError)
