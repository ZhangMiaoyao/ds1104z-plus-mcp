from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_personal_info.py"
SPEC = importlib.util.spec_from_file_location("check_personal_info", SCRIPT)
assert SPEC and SPEC.loader
CHECK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECK)


def test_single_and_json_windows_user_paths_are_flagged():
    backslash = chr(92)
    single = "C:" + backslash + "Users" + backslash + "Alice" + backslash + "x"
    doubled = (
        "C:" + backslash * 2 + "Users" + backslash * 2 + "Alice"
    )
    assert any("Windows user path" in item for item in CHECK.find_findings(single))
    assert any("JSON Windows user path" in item for item in CHECK.find_findings(doubled))


def test_codex_path_is_flagged_but_placeholder_is_allowed():
    backslash = chr(92)
    actual = (
        "C:" + backslash + "Users" + backslash + "Alice"
        + backslash + ".codex" + backslash + "ws-token.txt"
    )
    placeholder = (
        "C:" + backslash + "Users" + backslash + "<user>"
        + backslash + ".codex" + backslash + "ws-token.txt"
    )
    assert any("Codex path" in item for item in CHECK.find_findings(actual))
    assert CHECK.find_findings(placeholder) == []


def test_checker_source_does_not_flag_itself():
    assert CHECK.find_findings(SCRIPT.read_text(encoding="utf-8")) == []
