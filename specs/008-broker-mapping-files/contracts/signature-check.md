# Contract: header signature check (threat T5)

## Command

```text
uv run python scripts/check_broker_signatures.py [--staged] [--mappings <folder> ...]
```

| Option | Effect |
| --- | --- |
| none | Checks every file `git ls-files` lists, as it is in the working tree. Used by CI |
| `--staged` | Checks the staged content of every added, copied, modified or renamed file. Used by the pre-commit hook |
| `--mappings <folder>` | Uses the mappings in these folders in place of `config/brokers/` and `config/local/brokers/`. Used by tests |

Runs from the repository root. Needs `git` and no settings, so it works when the settings are invalid.

## What counts as a hit

A file hits a mapping kind when one of its lines, split by that kind's `separator`, has every header in `detect.headers` among its fields, each compared after trimming spaces and double quotes. The rules for reading files and the files left out are in [research.md](../research.md), R13.

Left out: everything under `tests/fixtures/synthetic/`, and the mapping files themselves (`*.yaml` in the folders whose mappings are used).

## Output and exit codes

| Result | Exit code | Output |
| --- | --- | --- |
| No hit | 0 | Nothing |
| One or more hits | 1 | One line per file and kind, then a hint |
| A mapping cannot be read | 2 | The mapping file and the reason, no content |
| `git` fails | 2 | The git command and its exit code |

```text
notes/export.csv: contains the header of a nordnet holdings export
data-copy/tx.txt: contains the header of a nordnet transactions export
Real broker exports must not be committed. Synthetic samples belong in tests/fixtures/synthetic/.
```

Nothing from a file's content is printed.

## Pre-commit hook

`.githooks/pre-commit`:

```sh
#!/bin/sh
exec uv run python scripts/check_broker_signatures.py --staged
```

Installed once per clone with `git config core.hooksPath .githooks` (README). The file is committed with LF line endings and the executable bit (`git update-index --chmod=+x`).

## CI

A step in `.github/workflows/ci.yml`, after Lint and with `if: ${{ !cancelled() }}` like the others:

```yaml
- name: Broker export headers
  if: ${{ !cancelled() }}
  run: uv run python scripts/check_broker_signatures.py
```
