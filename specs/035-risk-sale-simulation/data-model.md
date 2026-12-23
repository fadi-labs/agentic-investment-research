# Data model: Risk measures and sale simulation

Nothing is stored and there is no migration. All values are frozen dataclasses in the domain.

## Reason

`RiskReason`: `insufficient_history`, `history_incomplete`, `price_missing`, `fx_rate_missing`, `splits_pending`, `no_benchmark`, `benchmark_history`, `no_other_holdings`, `no_variation`, `no_portfolio_value`, `no_covered_holdings`. Declared in order of precedence.

A figure is a `Decimal` or a `RiskGap(reason, on?, pair?)`.

## Inputs

| Type | Fields |
| --- | --- |
| `RiskSeries` | instrument, values (date → base value, ascending), gap?, stale |
| `RiskInput` | on, window, min_history, series per listing, weights per listing (or missing), benchmark series per exchange, incomplete, omitted_count |

## Results

| Type | Fields |
| --- | --- |
| `Window` | returns used, window asked for, first date, last date, limited_by? |
| `BenchmarkBeta` | exchange, beta, window |
| `HoldingRisk` | instrument, window, volatility, max_drawdown, beta, to_rest, stale |
| `PortfolioRisk` | window, volatility, max_drawdown, betas[], weight_left_out, left_out[] (instrument, reason), incomplete, omitted_count, stale |
| `CorrelationMatrix` | instruments[] (stable order), cells (pair → figure, returns used, first and last date, limited_by?), window asked |
| `RiskResult` | portfolio, holdings[], matrix |
| `TradeSide` | volatility, to_portfolio, top_n_weight, effective_holdings, weight_left_out, incomplete, omitted_count, stale |
| `TradeEffect` | instrument, window, before, after |
| `SaleSimulation` | instrument, share, on, before and after `PolicyEvaluation`, before and after concentration |

`PurchaseSimulation` is unchanged.

## Rules

- `share` is a finite Decimal above 0 and at most 1; the listing must be held. Otherwise `ValueError` before any evaluation.
- `min_history` ≤ `window` (already checked by the settings).
- Drawdown is 0 or more, shown as a positive percentage. Beta and correlation are ratios.

## Maps to the domain model

`RiskMetrics` in `docs/architecture/domain-model.md` is `HoldingRisk` and `PortfolioRisk`; update that row and add `SaleSimulation`, `CorrelationMatrix` and `TradeEffect`.
