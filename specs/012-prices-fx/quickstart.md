# Quickstart: validate Prices and FX

How to show that the slice works. The details are in [contracts/](contracts/) and [data-model.md](data-model.md).

## Prerequisites

- `uv sync`. This adds `httpx` and `exchange-calendars`.
- Docker running, for the integration tests' PostgreSQL.

## Automated checks (CI)

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run lint-imports
uv run pytest -n auto --ignore tests/integration/test_stack.py --ignore tests/integration/test_image.py --ignore tests/integration/test_compose.py
```

Expected: every check passes, with the network guard on. The tests named in [plan.md](plan.md) cover each acceptance scenario.

| Show | Test |
| --- | --- |
| Freshness across weekends, holidays and close times (US3) | `tests/unit/test_market_data_rules.py`, `tests/unit/test_market_data_status.py`, `tests/unit/test_calendars.py` |
| Budget across two runs, priority order, rotation (US4) | `tests/integration/test_market_data_update.py::test_a_small_daily_limit_*`, `test_the_next_utc_day_has_a_new_budget`, `test_the_watchlist_rotates_over_days` |
| Cache rule and idempotency (US5, SC-005) | `tests/integration/test_market_data_update.py::test_a_price_retrieved_after_todays_close_*`, `test_a_close_since_the_retrieval_*`, `test_a_second_update_with_nothing_new_*`; the late provider and the FX close in `tests/unit/test_market_data_use_case.py` |
| Each adapter against its recordings (US6, US10) | `tests/contract/test_twelvedata.py`, `test_eodhd.py`, `test_frankfurter.py` |
| `import` then `status` on the demo portfolio (SC-009) | `tests/integration/test_market_data_import.py` |
| Nothing sensitive in logs or spans (SC-011) | `tests/unit/test_market_data_privacy.py` |

## By hand, offline (demo profile)

```bash
AIR_PROFILE=demo AIR_PROVIDERS__EODHD_API_KEY= AIR_PROVIDERS__TWELVEDATA_API_KEY= uv run agentic-investment-research import
AIR_PROFILE=demo AIR_PROVIDERS__EODHD_API_KEY= AIR_PROVIDERS__TWELVEDATA_API_KEY= uv run agentic-investment-research status
```

The app reads `.env` itself, also under the demo profile. With real keys there, the demo's made-up symbols would go to the real providers and use their daily budget, so the commands above blank both keys for the run: a process variable beats `.env`, and an empty one counts as not set.

With no keys, expect `Market data:` with `not fetched (no API key)` for `eodhd` (the demo's Copenhagen and US instruments are all routed to it; a Twelve Data key is only needed for a market routed to `twelvedata`), the `holdings export` prices stored, and `status` showing `Missing API keys`. Frankfurter needs no key. In the demo it is reached only if you allow the network.

## Live smoke tests and the coverage check (maintainer, by hand)

1. Put free keys in `.env`: `AIR_PROVIDERS__EODHD_API_KEY` (US and Copenhagen prices by default) and, to check the Twelve Data adapter, `AIR_PROVIDERS__TWELVEDATA_API_KEY`.
2. Read each shortlisted provider's terms of use.
3. Run `uv run --env-file .env python scripts/smoke_providers.py --live`. It checks each provider whose key is set and says which it skipped.
4. Expect, per provider: whether search and price answers parse with the adapter's parsers, the listing found per market (Copenhagen coverage), whether volume is present and `adjust=none` is accepted, and the history depth. Then a Markdown block to paste into `docs/brd/05-data-sources.md`.
5. Paste the block, add the date the terms were read and what they allow, and confirm or correct the rate limits in `config/providers.yaml` and brd/08.
6. Check that no watchlist entry or holding appears in brd/05. The script uses only its own fixed public listings.

The slice is done only after step 5 (spec REQ-029, phase open question 4).
