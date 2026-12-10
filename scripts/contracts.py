"""Snapshot and check the public MCP/CLI/Python surface.

M0 of the architecture refactor freezes observable names, schemas, defaults and
public method signatures before implementation is moved.  Run:

    python scripts/contracts.py --write   # refresh the checked-in baseline
    python scripts/contracts.py --check   # fail on unintended drift

The baseline is intentionally deterministic: no timestamps, sorted keys, and
only inspectable values (not repr of arbitrary objects).
"""

from __future__ import annotations

import argparse
import ast
import inspect
import json
import tempfile
from pathlib import Path
from typing import Any

from ds1104z_mcp.cli import build_parser
from ds1104z_mcp.config import Settings
from ds1104z_mcp.instrument import DS1104Z
from ds1104z_mcp.server import build_server

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "docs" / "notes" / "contracts"


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted(_jsonable(item) for item in value)
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    return repr(value)


def _mcp_contract() -> dict:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        settings = Settings(
            host=None,
            capture_dir=Path(tmp) / "captures",
            log_dir=Path(tmp) / "logs",
        )
        server = build_server(settings)
        tools = sorted(server._tool_manager.list_tools(), key=lambda item: item.name)
    return {
        str(tool.name): {
            "description": tool.description or "",
            "input_schema": _jsonable(tool.parameters),
        }
        for tool in tools
    }


def _parser_options(parser: argparse.ArgumentParser) -> list[dict]:
    options: list[dict] = []
    for action in parser._actions:
        type_name = None
        if action.type is not None:
            type_name = getattr(action.type, "__name__", repr(action.type))
        options.append(
            {
                "option_strings": list(action.option_strings),
                "dest": action.dest,
                "action": type(action).__name__,
                "type": type_name,
                "default": _jsonable(action.default),
                "required": bool(action.required),
                "nargs": _jsonable(action.nargs),
                "choices": _jsonable(action.choices),
                "help": action.help or "",
            }
        )
    return options


def _cli_contract() -> dict:
    parser = build_parser()
    subparsers = [
        action
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    ]
    if len(subparsers) != 1:
        raise RuntimeError("CLI 必须恰好有一个顶层 subparser")
    commands: dict[str, dict] = {}
    for name, subparser in sorted(subparsers[0].choices.items()):
        commands[name] = {
            "help": subparser.description or "",
            "options": _parser_options(subparser),
        }
    return {
        "global_options": _parser_options(parser),
        "commands": commands,
    }


def _instrument_contract() -> dict:
    methods: dict[str, dict] = {}
    for name, member in inspect.getmembers(DS1104Z, predicate=inspect.isfunction):
        if name.startswith("_"):
            continue
        signature = inspect.signature(member)
        params = []
        for parameter in signature.parameters.values():
            if parameter.name == "self":
                continue
            has_default = parameter.default is not inspect.Parameter.empty
            params.append(
                {
                    "name": parameter.name,
                    "kind": parameter.kind.name,
                    "required": not has_default,
                    "default": (
                        _jsonable(parameter.default) if has_default else None
                    ),
                }
            )
        methods[name] = {"parameters": params}

    tree = ast.parse((ROOT / "src/ds1104z_mcp/instrument/tables.py").read_text(encoding="utf-8"))
    constants: dict[str, Any] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = [target.id for target in node.targets if isinstance(target, ast.Name)]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            targets = [node.target.id]
        else:
            continue
        for target in targets:
            if target.isupper() and hasattr(
                __import__("ds1104z_mcp.instrument", fromlist=[target]), target
            ):
                constants[target] = _jsonable(
                    getattr(
                        __import__("ds1104z_mcp.instrument", fromlist=[target]),
                        target,
                    )
                )
    return {"methods": methods, "constants": constants}


def _category(name: str) -> str:
    groups = (
        ("channel/timebase", ("channel", "timebase", "acquisition")),
        ("trigger", ("trigger", "edge", "pulse", "slope", "video", "advanced_trigger")),
        ("measurement", ("measure", "frequency_counter")),
        ("math/display", ("math", "fft", "display")),
        ("cursor", ("cursor",)),
        ("mask/ref", ("mask", "reference")),
        ("record/playback", ("record", "playback", "read_recorded")),
        ("decoder/event-table", ("decoder", "event_table")),
        ("la/digital", ("la_", "digital")),
        ("capture/waveform", ("capture", "waveform")),
        ("system/info", ("info", "status", "refresh_idn", "self_test", "error_queue", "clear_status", "close")),
    )
    for label, prefixes in groups:
        if any(name == prefix or name.startswith(prefix) for prefix in prefixes):
            return label
    return "facade/keep"


def ownership_markdown(methods: dict[str, dict]) -> str:
    grouped: dict[str, list[str]] = {}
    for name in methods:
        grouped.setdefault(_category(name), []).append(name)
    lines = [
        "# Instrument method ownership (M0)",
        "",
        "Generated from `src/ds1104z_mcp/instrument/core.py`. This is a planning map,",
        "not a requirement to move every method. `facade/keep` stays in the",
        "public `DS1104Z` facade for this refactor.",
        "",
    ]
    for category in sorted(grouped):
        lines.append(f"## {category}")
        lines.append("")
        for name in sorted(grouped[category]):
            lines.append(f"- `{name}`")
        lines.append("")
    return "\n".join(lines)


def build_all() -> dict[str, Any]:
    mcp = _mcp_contract()
    cli = _cli_contract()
    instrument = _instrument_contract()
    return {
        "mcp_tools": mcp,
        "cli": cli,
        "instrument": instrument,
        "counts": {
            "mcp_tools": len(mcp),
            "cli_commands": len(cli["commands"]),
            "instrument_public_methods": len(instrument["methods"]),
        },
    }


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="刷新基线快照")
    group.add_argument("--check", action="store_true", help="检查是否漂移")
    args = parser.parse_args()

    current = build_all()
    if args.write:
        _write(BASELINE / "surface.json", current)
        (BASELINE / "instrument-ownership.md").write_text(
            ownership_markdown(current["instrument"]["methods"]), encoding="utf-8"
        )
        print(
            "written:",
            current["counts"],
            "->",
            BASELINE,
        )
        return 0

    expected = json.loads((BASELINE / "surface.json").read_text(encoding="utf-8"))
    if current != expected:
        expected_text = json.dumps(expected, ensure_ascii=False, indent=2, sort_keys=True)
        current_text = json.dumps(current, ensure_ascii=False, indent=2, sort_keys=True)
        import difflib

        diff = list(
            difflib.unified_diff(
                expected_text.splitlines(),
                current_text.splitlines(),
                fromfile="baseline",
                tofile="current",
                lineterm="",
            )
        )
        print("\n".join(diff[:400]))
        print("contract drift detected; run scripts/contracts.py --write after review")
        return 1
    print("contracts match:", current["counts"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
