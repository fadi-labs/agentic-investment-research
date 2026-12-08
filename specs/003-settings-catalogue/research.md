# Research: Settings catalogue

Results marked "tested" come from a throwaway script on Windows on 2026-12-08, using the versions in [plan.md](plan.md).

## 1. Timezone names

**Decision**: accept a name that is in `zoneinfo.available_timezones()`, and add `tzdata` as a runtime dependency.

**Rationale**: without `tzdata`, Windows knows 0 timezones, and with it 598 (tested). Slim container images can lack the data too. Looking the name up in the set also rejects folder names such as `Europe`.

**Alternatives considered**: checking only the form of the name, which lets `Europe/Copenhagn` through until the first scheduled run.

## 2. Settings that accept only `true` or only `false`

**Decision**: a strict boolean with a small check, not `Literal[False]`.

**Rationale**: `Literal[False]` accepts 0 even in strict mode (tested), and its error says `False`, not `false` as in YAML.

## 3. `.env` values

**Decision**: keep `python-dotenv`, and tell the investor to put secrets in single quotes.

**Rationale** (all tested):

| Line | Value read |
| --- | --- |
| `A='"22:30"'` | `"22:30"`, which YAML reads as text |
| `A="22:30"` | `22:30`, which is rejected as a number |
| `A=abc #def` | `abc`, so an unquoted secret could be cut off |
| `A="C:\new"` | `\n` becomes a line break. Single quotes keep it |
| `AIR_N__PASSWORDZmFrZQ==` | Name `AIR_N__PASSWORDZmFrZQ`, value `=` |

The last line is a valid assignment, so only hiding unknown names keeps the secret out of the message.

## 4. Which unknown names to show

**Decision**: only names inside an area that has no environment-only setting and no instruments.

**Rationale**: no pattern can tell a typo from a typo with a secret attached. Where the name is written can be checked exactly.

**Alternatives considered**: hiding only names that start with a known secret's name, which misses a second typo (US4.1). Showing the closest known name, which can be wrong and adds code.

## 5. Where environment-only settings sit

**Decision**: directly under their area, such as `providers.eodhd_api_key`.

**Rationale**: `AIR_<AREA>__<KEY>` already reaches them, so variable names need no new nesting rule.

**Alternatives considered**: `providers.eodhd.api_key`, set by `AIR_PROVIDERS__EODHD__API_KEY`. It needs a second form of variable name, with its own merge and error rules.

## 6. Rules between settings

**Decision**: a Pydantic field check on the later field, which raises one `conflict` error with the broken paths and the other setting's path.

**Rationale**: this extends how slice 2 checks `model_monthly_warn_at`. An error raised for a whole area would lose the path, and with it the source file. A list of paths lets one error report every agent without a price (tested that Pydantic keeps it).

## 7. Existence and permissions

**Decision**: `lstat` for existence, and try to list and enter each folder.

**Rationale**: in Python 3.13, `Path.exists()` returns `False` both for a broken link and for a path it may not look at, so local limits would silently not apply. On Linux, a folder can be listable but not enterable, so both are checked.

## 8. Finding hard-coded values

**Decision**: a pytest test with `ast` and `tokenize`.

**Rationale**: it runs in the existing CI step and needs no new dependency. Text search would report comments and docstrings.

**Alternatives considered**: ruff's `PLR2004` (magic values). It only looks at comparisons, ignores text by default, and cannot read the names in `config/`.
