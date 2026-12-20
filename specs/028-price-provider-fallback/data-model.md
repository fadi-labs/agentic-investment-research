# Data model: Price provider fallback chain

No table or column changes. New and changed values:

## Domain (`domain/price_routing.py`, new)

- **`Availability`** (frozen): `provider: str`, `skip: Reason | None` (`NO_API_KEY`, `NO_SOURCE`, `RATE_LIMIT` when blocked or a spent day limit), `remaining: int`, `wait_seconds: float | None` (None when the limit cannot be waited for: a day window).
- **`Choice`** (frozen): `provider: str | None`, `wait_seconds: float`, `reason: Reason | None` (why none), `skipped: tuple[tuple[str, Reason], ...]`.
- **`next_provider(routes, availability, wait_left, *, tried=()) -> Choice`**: the first entry not in `tried` with no `skip` and either `remaining > 0` or `wait_seconds <= wait_left`. `holdings_export` is always available. With none: `reason` is `RATE_LIMIT` if any entry was skipped for it, else the last skip's reason, else `NO_SOURCE`.
- **`current_source(routes, as_of_by_source) -> str`**: the entry with the newest stored as-of, ties by list order; the first entry when none is stored.
- **`FALLBACK_REASONS: frozenset[Reason]`**: the reasons after which the next entry is tried (every reason except `unauthorised`).

## Domain (`domain/market_data.py`)

- **`Target`**: adds `routes: tuple[str, ...]`, `as_of_by_source: Mapping[str, date]`, `symbol_overrides: Mapping[str, str]`, `override_conflicts: frozenset[str]`. `source` is the serving or current provider (R3). `routed_as_of`, `symbol_override`, `override_conflict` are replaced by lookups on the maps.

## Application

- **`MarketDataConfig.routing`**: `Mapping[str, tuple[str, ...]]`. **`max_wait_seconds: int`**.
- **`RequestBudget.remaining(provider, limit, now) -> int`**.
- **`WaitAllowance`**: `left: float`, `spent: float`, `try_spend(seconds) -> bool`.
- **`MarketDataSummary.waited_seconds: int`**.
- **`FetchRun.served: dict[int, str]`**, **`availability(provider, target) -> Availability`**.

## Settings (see [contracts/settings.md](contracts/settings.md))

- `providers.prices.routing`: `dict[market or fallback, list[provider or holdings_export]]`.
- `providers.prices.max_wait_seconds`, `providers.massive.*`, `providers.massive_api_key`.

## Stored data

- `price_points.source`, bars and split lists: the new value `massive`, with `volume_adjusted = false`.
- `fetch_attempts`: one row per (instrument, provider), so a fallback leaves the earlier provider's reason beside the later one's result.
- Request counts: rows for provider `massive`, per minute.
