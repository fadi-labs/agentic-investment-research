# Research: Broker mapping files

Decisions behind [plan.md](plan.md). Each has the decision, the reason and what else was weighed.

## R1. Where the parts live

- **Decision**: canonical rows, canonical types and the row-level rules (required fields, cash-only types) go in `domain/broker_export.py` as plain dataclasses and enums. The Pydantic model of a mapping file goes in `application/broker_mapping.py`. Reading mapping files and parsing exports go in `infrastructure/brokers/`, as `docs/architecture/context.md` lays out (`mapping_importer/`). Only `interfaces/composition.py` calls the infrastructure part.
- **Rationale**: slice 2 turns canonical rows into `PortfolioSnapshot` and `Transaction`, so the rows are shared business models, and context.md puts those in `domain`. The mapping model is settings, like `settings_models.py`, and `application` may use Pydantic. Decoding bytes and reading delimited text is an adapter.
- **Alternatives**: everything in `infrastructure`. Slice 2's use case in `application` could then not name the row types without importing `infrastructure`, which the layering check forbids.

## R2. No application port yet

- **Decision**: this slice adds no `ExportParser` port. Contract and unit tests call the parser directly. Slice 2 adds the port when its `import` use case needs one.
- **Rationale**: no command uses the parser yet (spec, non-goals), and principle IX keeps infrastructure without a demonstrated need out.

## R3. Validation at start-up

- **Decision**: `composition.load_settings()` loads the settings as now, then loads every enabled mapping with `infrastructure/brokers/mapping_files.py`. All mapping problems go into one `SettingsError`, so `main.py` handles them as it handles settings errors today: printed, exit code 1, nothing else done. `LoadedSettings` gains `broker_mappings`, a tuple of `LoadedMapping` (broker, source file, mapping).
- **Rationale**: the existing error path already guarantees no values and no stack trace, and `--help` is answered by argparse before settings load. Mappings need `brokers.enabled`, `brokers.mappings_folder` and the profile, so they load after the settings.
- **Alternatives**: a `broker_mappings` field on `Settings`. The settings loader treats every field of `Settings` as an area with a file `config/<area>.yaml`, so this would need special cases throughout the loader.
- **Consequence**: when the settings themselves are invalid, mapping problems are reported only once those are fixed. That matches how spec 002 reports a file that cannot be parsed.

## R4. Reading mapping YAML

- **Decision**: reuse `infrastructure/settings/yaml_values.parse_yaml`. It already rejects duplicate keys, tags and numbers that are not plain, marks empty values, and quotes nothing in its errors. Validation uses Pydantic models with `strict=True`, `extra="forbid"` and `hide_input_in_errors=True`, like `SettingsModel`.
- **Rationale**: the same rules and the same message style as the settings, with no new YAML code.
- **Message format**: `<file>: <key path>: <reason>`. The key path is the Pydantic location joined with dots. A key is shown only if it is made of letters, digits and `_` (the settings rule, `_is_plain_name`), except for keys under `types`, which are broker vocabulary (spec, User Story 2). Values, such as header names, never appear, because Pydantic's message for a rejected value describes what is expected and `hide_input_in_errors` drops the input.

## R5. Mapping rules that span keys or files

- **Decision**: rules within one mapping are `model_validator`s on the mapping model and raise errors with a location, so the message names the key. Rules across mappings (a signature that is a subset of another enabled one) run in `mapping_files.py` after each mapping is valid, and name both files.
- **"Same source column bound twice"**: compared as written, by name or by position. A name-bound column and a position-bound column can only be compared against a real header row, so the parser checks that case when it reads the header, as a file error.
- **`pair_on` and `sensitive`**: a column under `pair_on` is a column the mapping reads, for `pair_ref`, so the parser's header check (REQ-006) catches a misspelt one. A column under `sensitive.hash` must also be bound in `columns`, because otherwise nothing is hashed. A column under `sensitive.drop` must not be bound in `columns` or `pair_on`, and the parser's header check fails a file whose header lacks it, so a misspelt one is not silently ignored.
- **`signs` and `fx_direction`** apply only to `transactions`, because holding rows have no type and no FX rate. Both keys under `holdings` are unknown keys.

## R6. Decoding

- **Decision**: `auto` looks for a UTF-8, UTF-16 LE or UTF-16 BE byte-order mark and decodes with that encoding, or as UTF-8 without one. `utf-8` removes a UTF-8 byte-order mark if there is one. `utf-16` needs a byte-order mark and fails without one. Decoding is strict: bad bytes fail the file with a message that names the kind and the encoding.
- **Rationale**: Python's `utf-16` codec guesses the byte order without a byte-order mark, and a wrong guess gives readable but wrong text. A strict failure is safer.

## R7. Delimited text and row numbers

- **Decision**: Python's `csv.reader` with the mapping's separator, `quotechar='"'`, `doublequote=True` and `strict=True`, over the text after the header row. Lines before `header_row` are skipped as raw lines and never parsed, so a preamble may hold anything. The row number of a record is the file line where it starts: the reader's `line_num` before the record is read, plus one, plus the skipped lines. A `csv.Error` (such as a stray quote) fails the file with the row number.
- **Rationale**: the standard library handles quotes, separators inside quotes and line breaks inside fields. `strict=True` turns malformed quoting into an error, not a silently merged row.
- **Alternatives**: pandas or polars. They add a dependency, guess types and use binary floating-point numbers by default.

## R8. Numbers and dates

- **Decision**: a number is checked against one pattern built from the mapping's style: an optional `+` or `-`, digits, the thousands separator only between groups of three, and the decimal separator followed by at least one digit. The thousands separators are removed, the decimal separator becomes `.`, and the text goes to `Decimal`. No other path exists, so a binary floating-point number never appears.
- **Dates**: `iso` means `YYYY-MM-DD`. A pattern such as `%d/%m/%Y` becomes a regular expression with exactly two digits for day and month and four for the year, and the parts go to `datetime.date`, which rejects impossible dates. `strptime` is not used: it accepts single digits and returns a naive `datetime`, which the `DTZ` lint rule rejects.
- **Rationale**: the spec's edge cases (`1.23,4`, `(5)`, `1e3`, `NaN`) all fail the pattern. `Decimal("NaN")` and `Decimal("1e3")` would otherwise be accepted.

## R9. Account-number hash

- **Decision**: HMAC-SHA256 with the key from `brokers.account_hash_key`, over the cell's text after trimming spaces, written as 64 lower-case hex digits. The key is an `EnvironmentOnly` field (`SecretStr | None`) of `BrokersSettings`, with a check that it has at least 32 characters. The parser receives the key as an argument and fails the file before reading any row if a kind hashes a column and the key is `None`.
- **Rationale**: the maintainer chose a key in `.env` (spec, Assumptions). HMAC is the standard keyed hash and is in the standard library. A field of secret type is automatically masked in `config show`, left out of the settings hash, rejected in YAML and null when not set (spec 003).
- **Tests**: a synthetic key with little randomness, such as `synthetic-hash-key-for-tests-only-0001`, so gitleaks ignores it. The expected rows hold the HMAC values, computed once with `hmac` from the standard library, never with the code under test. [quickstart.md](quickstart.md) shows the command.

## R10. `dedup_key` and `pair_ref`

- **Decision**: with `dedup: broker_txn_id`, the key is `<broker>:id:<broker_txn_id>`. With a fingerprint, it is `<broker>:fp:<sha256>:<n>`. The SHA-256 is taken over JSON of the listed fields in mapping order, with decimals written by the same function as the settings hash (`0.10` and `0.1` the same), dates in ISO form, amounts as value and currency, and `account_ref` already hashed. `n` counts rows with the same fingerprint in the file, from 1. `pair_ref` is the tuple of trimmed `pair_on` cells, or `None` when all are empty.
- **Rationale**: the same input always gives the same key (REQ-011). Writing numbers the same way stops `10,0` and `10,00` from giving different keys for the same value. The occurrence number keeps identical rows apart, as brd/07 asks.
- **Alternatives**: a fingerprint over the raw line. A change in number style or spacing would then change the key.

## R11. Unclassified types and warnings

- **Decision**: a type is matched after `str.strip()` and `str.casefold()`. Mapping validation applies the same normalisation to the keys of `types` and rejects two that become equal. A warning names the type only if, after trimming, it is 1 to 40 characters, each a letter from any alphabet (`str.isalpha()`), a space, `-` or `.`, so no digits of any kind and no `_`; otherwise it says `unreadable type`.

## R12. Logging and tracing

- **Decision**: the parser and the mapping loader log nothing and open no spans in this slice.
- **Rationale**: REQ-014 limits logs and traces to broker, kind, mapping version and counts. Logging nothing meets that. The log field allowlist (`application/log_fields.py`) accepts only fixed values, and counts would need a new kind of field. Slice 2, which runs imports from a command, adds the fields together with the `import` command's logging. The test for User Story 5.6 captures all log records and spans during a parse and finds none.

## R13. The T5 check

- **Decision**: `scripts/check_broker_signatures.py`, run with `uv run python scripts/check_broker_signatures.py`. With no argument it checks every file `git ls-files -z` lists. With `--staged` it checks the staged content of each added, copied, modified or renamed file (`git diff --cached --name-only -z --diff-filter=ACMR`, then `git show :<path>`), so a file changed again after staging cannot slip through. `--mappings <folder>` replaces the default folders, for tests.
- **Mappings used**: every `*.yaml` in `config/brokers/` and in `config/local/brokers/` when it exists, enabled or not, read with `parse_yaml`. Only `<kind>.detect.headers` and `<kind>.separator` are needed. A mapping the check cannot read fails the check and names the file, so a broken mapping cannot turn the check off.
- **Reading files**: a file with a UTF-8 or UTF-16 byte-order mark is decoded in that encoding; any other file is decoded as UTF-8 with bad bytes replaced, so a binary or Latin-1 file is still searched. Lines are split by the kind's separator, and each field is trimmed of spaces and double quotes. The mapping files themselves are skipped.
- **Hook**: `.githooks/pre-commit`, a short `sh` script that runs the check with `--staged`. The README gives the one install command, `git config core.hooksPath .githooks`. Git for Windows runs hooks with its own `sh`, so the same file works on both platforms.
- **CI**: a new step in `ci.yml`, after Lint. It runs without `--staged`.
- **Alternatives**: the `pre-commit` package. It adds a dependency and a second configuration format for one hook. A script outside `src/` keeps tooling out of the shipped package, which has no place for it in the six layers.
- **Limit**: a UTF-16 file without a byte-order mark is not found. Nordnet writes one, and CI also runs gitleaks.

## R14. Settings hash and version

- **Decision**: `settings_hash(settings, mappings=())` adds `{"broker_mappings": {<broker>: <mapping as plain values>}}` to the hashed JSON when mappings are given. The source file is not part of it, so the same mapping in `config/local/brokers/` gives the same hash. The four callers (`health.py`, `logs.py`, `traces.py`, `main.py`) pass `loaded.broker_mappings`. `SETTINGS_VERSION` goes from 5 to 6 for the new `brokers.account_hash_key`.

## R15. Fixture files

- **Decision**: samples are committed as exact bytes. `.gitattributes` gets `tests/fixtures/synthetic/brokers/**/*.csv -text`, so git never changes their line endings or treats UTF-16 as text. The expected rows are JSON files with every decimal written as a string, such as `"-12345.67"`, and dates as ISO text, so the comparison never goes through a binary floating-point number. The Nordnet holdings sample uses CRLF line endings, as Windows exports do; the others use LF.

## R16. The search for hard-coded values

- **Decision**: the search in `tests/unit/test_hard_coded_values.py` covers `domain/` and `application/`. The new modules hold fixed numbers that are not settings (three letters in a currency code, groups of three digits, 32 characters in a key, 40 characters in a shown type), each with `# not a setting: <reason>`. Canonical field and type names are not names from `config/`, so the search does not flag them.
