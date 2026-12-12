# Quickstart: validate Price history and technical indicators

How to show that the slice works. The details are in [contracts/cli.md](contracts/cli.md) and [data-model.md](data-model.md).

## Prerequisites

- `uv sync`. No new project dependency.
- Docker running, for the integration tests' PostgreSQL.

## Automated checks (CI)

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run lint-imports
uv run pytest -n auto --ignore tests/integration/test_stack.py --ignore tests/integration/test_image.py --ignore tests/integration/test_compose.py
```

Expected: every check passes with the network guard on.

| Show | Test |
| --- | --- |
| Every indicator matches TA-Lib and the hand-worked cases (US5, SC-005) | `tests/unit/test_technicals_reference.py` |
| One bar short gives `unavailable`, exactly enough gives `ok` (US4, SC-004) | `tests/unit/test_technicals.py::test_*_boundary` |
| Bounds hold on generated series (US5.4) | `tests/unit/test_technicals_property.py` |
| Split adjustment, including a reverse and a non-standard ratio | `tests/unit/test_technicals.py::test_split_adjust_*` |
| Budget, order, resume, split lists (US1, SC-001) | `tests/integration/test_price_history_update.py` |
| Split signal and a new split list (US2.4, SC-008) | `tests/integration/test_price_history_update.py::test_a_split_*` |
| Same inputs stored once (US6, SC-006) | `tests/integration/test_price_history_store.py::test_computing_again_adds_nothing` |
| Request count equals slice 4's (SC-009) | `tests/integration/test_price_history_update.py::test_a_complete_history_costs_no_extra_request` |
| Adapters against recordings | `tests/contract/test_eodhd.py`, `tests/contract/test_twelvedata.py` |
| `status` and `import` output (US7) | `tests/unit/test_cli.py`, `tests/integration/test_market_data_import.py` |
| Nothing sensitive in logs (SC-010) | `tests/unit/test_price_history_privacy.py` |
| 100 instruments in under 5 seconds (SC-011) | `tests/unit/test_technicals_speed.py` (marked `slow`, run by hand) |

## Reference values (maintainer or implementer, by hand)

```bash
uv run scripts/make_indicator_references.py
```

Writes `tests/fixtures/synthetic/technicals/reference-series.json` from a fixed seed. Running it again gives the same file (check with `git diff`). TA-Lib is installed only for that run, from the script's own pinned metadata; it is not a project dependency.

## By hand, offline (demo profile)

```bash
AIR_PROFILE=demo AIR_PROVIDERS__EODHD_API_KEY= AIR_PROVIDERS__TWELVEDATA_API_KEY= uv run agentic-investment-research import
AIR_PROFILE=demo AIR_PROVIDERS__EODHD_API_KEY= AIR_PROVIDERS__TWELVEDATA_API_KEY= uv run agentic-investment-research status
```

With no keys, expect `Price history:` with `pending (no API key)` for `eodhd`, `no source` for the Xetra holding, and in `status` every indicator `unavailable (no_history)`.

## Live check (maintainer, by hand)

1. With the EODHD key in `.env`, run `uv run --env-file .env python scripts/smoke_providers.py --live`.
2. Expect for EODHD: about 249 rows for a 260-session request, high, low and volume present, and a split list that parses for the script's public listing with a known split.
3. Paste the block into `docs/brd/05-data-sources.md`.
4. Run `import` and `status` on your own data and check that the `Price history and indicators` section shows each holding as `complete` or `limited` after at most two days (two imports on two days with 20 or fewer EODHD instruments). Share only counts and states, never names or values.
