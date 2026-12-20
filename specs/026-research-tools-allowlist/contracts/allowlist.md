# Contract: allowlist

- `allowed_for(narrowing: Narrowing) -> Allowed`: pure; the result is always a subset of `ALLOWED`.
- `enforce(payload: JsonValue, allowed: Allowed) -> None`: raises `DisallowedField(path)` for the first key not in the tree, at any depth, inside lists too. Leaves that are strings are not scanned for values.
- Tool results and, in slice 6, prompt payloads both call `enforce` as the last step. No other function returns data for a model.
- A test reads the "Allowed" and "Never sent" tables of `docs/brd/09-data-sent-to-models.md` and fails when a category appears in one and not the other.
