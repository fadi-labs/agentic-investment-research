# Contract: `ResearchResult` schema and the reusable contract test

## Schema

Pydantic models of [data-model.md](../data-model.md). `strict_schema(model)` in `agents/schema_contract.py` returns the JSON schema with `additionalProperties: false` on every object, every property in `required`, optional values as `["T", "null"]`, no `default`, `oneOf` or `anyOf` other than the nullable form, and no keyword the strict mode refuses (`minLength`, `pattern`, `format`, `minItems` and similar; limits are checked in code). `schema_version` is a `const` string.

## Contract test (`tests/agent_schema_contract.py`)

```python
def assert_schema_contract(model: type[BaseModel], good: Sequence[Mapping], bad: Sequence[Mapping],
                           expected_version: str, expected_fields_hash: str) -> None: ...
```

It checks, for any agent schema: (1) `check_strict_compatible(strict_schema(model))` finds no problem; (2) every `good` example validates and every `bad` example is rejected; (3) the hash of the sorted field names and types equals `expected_fields_hash`, and the `schema_version` equals `expected_version`, so a changed schema fails until both are raised on purpose. The research test passes its examples; the critic and assessor tests (later) call the same function.

## Known examples for `ResearchResult`

- Good: a full normal result; a result with empty `bull_points` and a `basis: "unknown"` claim; a result with `key_metrics` empty.
- Bad: an extra field; a missing field; `confidence: "certain"`; `source_ref` and `basis` both set at the schema level is **not** a schema failure (it is `bad_claim_shape`, the check's job) and a test states that; `claim_indexes` with a string; `schema_version: "2"`.
