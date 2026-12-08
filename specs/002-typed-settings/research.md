# Research: Typed settings

Results marked "tested" come from a throwaway prototype on 2026-12-08, using the versions in [plan.md](plan.md).

## 1. Settings library

**Decision**: plain Pydantic models with a small loader of our own, not the `pydantic-settings` package.

**Rationale**: the spec needs errors that name the source file, errors for unknown variables, exact decimals from YAML and a check for misnamed files. `pydantic-settings` would still need custom code for each, leaving little for the package to do.

**Alternatives considered**: `pydantic-settings` 2.16.4 with custom sources. It adds a dependency and a second set of precedence rules to understand.

## 2. Numbers in YAML

**Decision**: a subclass of PyYAML's `SafeLoader` that builds `Decimal` from the written text and accepts only plain decimal numbers.

**Rationale**: PyYAML turns 0.07 into a `float`. It also reads `050` as 40 and `1:30` as 90 (tested), so a typo could silently change a budget. Numbers written as `050`, `0x1F`, `1:30` or `1_000` become errors that give the line. The loader also rejects duplicate keys and keys that are not text.

**Alternatives considered**: `ruamel.yaml`, which follows YAML 1.2 but still returns a `float` type by default. Converting `float` to `Decimal` through text, which loses digits for long values.

## 3. Strict validation

**Decision**: Pydantic `strict=True` and `extra="forbid"`, with our own number types for weights, thresholds and money.

**Rationale**: strict mode rejects `true`, quoted numbers and 1.0 where another type is expected (tested). Pydantic's own text for decimals, "should be an instance of Decimal", does not help an investor, and its range errors name only one end. The number types accept whole numbers, reject `nan` and `inf`, and state the full range.

**Consequence**: text that looks like a number or a boolean needs quotes in YAML, such as an account id of `"1"`.

## 4. `.env` parsing

**Decision**: `python-dotenv`'s `parse_stream`, without loading anything into `os.environ`.

**Rationale**: it reports malformed lines with their line number (tested), while `dotenv_values` skips them. It also leaves `$` in values alone, which matters for secrets.

**Alternatives considered**: our own parser, which would have to handle quotes, comments and `export`.

## 5. Values from environment variables

**Decision**: parse them as YAML, except for secret fields, which are taken as plain text.

**Rationale**: YAML gives numbers, lists, maps and `null` one set of rules. A secret such as `12345` or `*abc` is not safe to parse: it would become a number or a syntax error.

**Known limit**: every unknown `AIR_` name is an error, so an unrelated variable such as Adobe AIR's `AIR_SDK_HOME` stops the app with a message naming it. This is the price of catching typos.

## 6. Only `composition.py` imports `infrastructure`

**Decision**: an import-linter `protected` contract.

**Rationale**: tested on a copy of this project. It accepts the CLI reaching `infrastructure` through `composition.py`, accepts imports inside `infrastructure`, and rejects a direct import from an existing module, a new subpackage and `interfaces/__init__.py`. The output names both modules.

**Alternatives considered**: a `forbidden` contract with ignored imports, which needs more settings for the same result.

## 7. Printing settings

**Decision**: `config show` prints YAML, with the profile, version and hash as comment lines on top.

**Rationale**: it looks like the files the investor edits. A small PyYAML representer prints `Decimal` values as plain numbers, so 0.10 stays `0.10` (tested). Characters the output encoding cannot show are escaped instead of causing an error.
