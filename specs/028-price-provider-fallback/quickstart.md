# Quickstart: Price provider fallback chain

Checks that prove the slice end to end. None touches the real data or database: the tests start their own throwaway database and use synthetic recordings (`.claude/rules/data-access.md`).

## Prerequisites

`uv sync`. A container runtime for the integration tests, as for the other slices.

## 1. The rules, no network

```text
uv run pytest tests/unit/test_price_routing.py tests/unit/test_wait_allowance.py tests/unit/test_settings.py -q
```

Expect: every budget combination of the next-provider rule, the wait cap, and every routing refusal pass.

## 2. The adapter on recordings

```text
uv run pytest tests/contract/test_massive.py tests/unit/test_technicals_adjustment.py -q
```

Expect: the CUSIP lookup, raw bars with their dates, the refusals and the split adjustment of price and volume pass, with the network guard on.

## 3. The update across providers

```text
uv run pytest tests/unit/test_market_update.py tests/unit/test_market_prices_routing.py -q
```

Expect: US instruments from `massive`, Copenhagen from `eodhd`, holdings served before the watchlist when a budget binds, and `not fetched (rate limit)` for the rest.

## 4. The store

```text
uv run pytest tests/integration/test_market_data_store.py -q
```

Expect: `remaining` is right across two commands and two parallel sessions.

## 5. Everything

`uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`, `uv run lint-imports`, `uv run python scripts/check_broker_signatures.py`, `uv run pytest -n auto`.

## 6. Maintainer, by hand

With your own Massive key in `.env`, ask for the smoke check (it prints no key and no holding):

```text
uv run python scripts/smoke_providers.py --live --provider massive
```

Expect: a CUSIP lookup of a public ticker, one window of bars with their dates, and a split list. Then run `import` with a few US names on the watchlist and read the per-provider lines and the waited time. Record the date and result in brd/05.
