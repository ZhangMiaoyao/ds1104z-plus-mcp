# Public surface baseline (M0)

`surface.json` freezes the observable names and defaults used by the
architecture refactor:

- 82 MCP tools: description + input JSON schema;
- 78 CLI top-level commands: options, actions, types, defaults, choices, help;
- 83 public `DS1104Z` methods: parameter names/kinds/required/defaults;
- public `instrument.py` constants (normalized JSON values).

`instrument-ownership.md` is a planning map for the later `instrument/`
split; `facade/keep` means "do not move in this refactor".

Regenerate only after reviewing an intentional interface change:

```bash
python scripts/contracts.py --write
python scripts/contracts.py --check
```

The checker deliberately has no timestamps and sorts keys/sets, so it is
stable across runs. It does not freeze generated IDs, timestamps or full
result payloads; those are covered by behavior tests and the M0 notes.
