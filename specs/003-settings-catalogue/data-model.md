# Data model: Settings catalogue

Defaults, accepted values and rules between settings are in the [catalogue](spec.md#catalogue). This page adds how they are modelled.

All models are frozen, strict and reject unknown keys. No field has a default, except environment-only settings, which are `None` when not set.

## New shared types

Existing types (`Weight`, `Threshold`, `Money`, `CurrencyCode`, `Text`, `Count`) are reused.

| Type | Meaning |
| --- | --- |
| `Positive` | Whole number, 1 or more |
| `Percent` | `Decimal` from 0 to 100 |
| `Market` | Four capital letters or digits |
| `Time` | Text from "00:00" to "23:59" |
| `EmailAddress` | Text with one `@`, something on both sides and no blanks |
| `OnlyTrue`, `OnlyFalse` | Boolean with one accepted value |
| `Unique[T]` | List without repeats. A second version needs at least one entry |
| `EnvironmentOnly` | `SecretStr` or `None`, default `None` |

Other numbers with a range use the existing `_number` helper, so the message states the whole range.

## Areas

One model per area, named like `MarketsSettings`. Nested maps with fixed keys are models too. Points that are not obvious from the catalogue:

| Area | Modelling |
| --- | --- |
| `markets` | `exchange_calendars` and `benchmark_per_market` are free maps with `Market` keys. Both come after the market lists, which their checks need |
| `watchlist` | `max_size` comes before `instruments` |
| `providers` | One `ProviderSettings` (`rate_limit`, `timeout_seconds`, `max_retries`) for each of the six providers. `prices.routing` is a free map whose keys are a `Market` or `fallback`, with a check that `fallback` is there |
| `models` | One `AgentSettings` for each of the four agents. `prices_per_million_tokens` is a free map and comes before `agents`. `auth.disable_local_auth` comes before `auth.mode` |
| `models.endpoint` | `EnvironmentOnly` with a check on the whole value: `https://`, one resource name of letters, digits and hyphens, then `.openai.azure.com/openai/v1/` |
| `notifications` | `quiet_hours` is a model or null. `from` is an alias in `email` and in `quiet_hours` |
| `technicals` | `indicators` comes before `triggers`. In `macd`, `fast` comes before `slow`. In `rsi_extreme`, `oversold` comes before `overbought` |
| `analytics` | `risk_window_days` comes before `min_history_days` |

A **free map** is one whose keys the investor chooses. Its entries are never named in messages.

## Conflict error

| Field | Meaning |
| --- | --- |
| `at` | Paths that break the rule, relative to the area |
| `other` | Path of the other setting, relative to the area |

The existing checks in `portfolio` and `budget` use the same form.

## Name visibility

| Area | Unknown names |
| --- | --- |
| `portfolio`, `watchlist` | Hidden: can be instruments |
| `providers`, `models`, `notifications` | Hidden: can contain a secret |
| Where an area name belongs | Hidden: the area is not known |
| All other areas | Shown, if made of letters, digits and underscores |
