# Data model: Typed settings

Defaults and accepted values are in the table in [spec.md](spec.md), User Story 1. This page adds types and rules. No model field has a default, except an optional secret, which is `None` when not set.

All models are frozen, strict and reject unknown keys.

## Settings

| Field | Type |
| --- | --- |
| `portfolio` | `PortfolioSettings` |
| `policy` | `PolicySettings` |
| `budget` | `BudgetSettings` |

## Shared types

| Type | Meaning |
| --- | --- |
| `Weight` | `Decimal` from 0 to 1 |
| `Threshold` | `Decimal` above 0 and up to 1 |
| `Money` | `Decimal`, 0 or more |
| `CurrencyCode` | Three capital letters |
| `Sleeve` | `core`, `core_stock` or `opportunity` |
| `DropBasis` | `purchase_price` or `recent_high` |

## PortfolioSettings

| Field | Type | Rule |
| --- | --- | --- |
| `currencies` | list of `CurrencyCode` | No duplicates. Declared before `base_currency`, whose check needs it |
| `base_currency` | `CurrencyCode` | In `currencies` |
| `accounts` | list of `AccountSettings` | Unique `id` |
| `sleeve_rules` | map of text to `Sleeve` | |

`AccountSettings` has `id`, `broker`, `type` and `label`, all non-empty text.

## PolicySettings

| Field | Type |
| --- | --- |
| `max_single_stock_weight`, `max_narrow_etf_weight`, `opportunity_sleeve_cap` | `Weight` |
| `max_broad_etf_weight` | `Weight` or null |
| `opportunity_sleeve_mode` | `paper` or `live` |
| `review_drop_threshold` | `Threshold` |
| `review_drop_basis` | `core`, `core_stock` and `opportunity`, each a `DropBasis` |
| `max_data_age_trading_days`, `max_critic_rounds` | whole number, 0 or more |
| `min_sources_per_material_claim` | whole number, 1 or more |
| `limit_scope` | `new_positions` or `all_positions` |

## BudgetSettings

| Field | Type | Rule |
| --- | --- | --- |
| `currency` | `CurrencyCode` | |
| `model_monthly_cap` | `Money` | Declared before `model_monthly_warn_at` |
| `model_monthly_warn_at` | `Money` | Not above `model_monthly_cap` |
| `data_monthly_cap` | `Money` | |
| `live_eval_monthly_runs` | whole number, 0 or more | |
| `on_cap_reached` | `rules_only_digest` | |

## LoadedSettings

| Field | Meaning |
| --- | --- |
| `settings` | The validated settings |
| `profile` | `dev`, `test`, `demo` or `prod` |

The hash and version come from `settings_hash(settings)` and `SETTINGS_VERSION`.
