# Architecture: domain model (outline)

Pure Python in `src/agentic_investment_research/domain/`. Money is `Decimal` with an explicit currency; the reporting currency is the configured base currency; timestamps are timezone-aware UTC, displayed in Europe/Copenhagen.

| Entity / value | Key fields | Notes |
| --- | --- | --- |
| `Money` | amount: Decimal, currency: ISO 4217 | Arithmetic only within one currency; conversion via `FxRate` |
| `Instrument` | id, isin, ticker, exchange (MIC), currency, type (stock, etf), name, sector?, country? | Identity = ISIN + exchange |
| `InstrumentOverride` | match (name/ticker), isin, exchange | Manual mapping for gaps |
| `PricePoint` | instrument_id, date, close, volume, currency, source, retrieved_at, adjusted | Freshness derived |
| `EvidenceItem` | id, kind (filing, announcement, news), instrument_id?, source, url, title, published_at, retrieved_at, content_hash | Point-in-time: `published_at` is when it became public (FR-012, ADR-0013) |
| `IndicatorValue` | instrument_id, date, name, parameters, value, price_series_ref, status (ok, unavailable) | Computed in code from `PricePoint`s; parameters from `technicals.yaml` |
| `FxRate` | base, quote, date, rate, source, retrieved_at | |
| `Account` | id, broker, account_ref?, type (from `portfolio.accounts`, e.g. regular, tax-advantaged, pension) | Found by broker: one account per broker for now. The stored row keeps the broker and the keyed hash of the account number, set once from the first export that has one; id, type and label come from the settings, so renaming the id keeps the history |
| `Transaction` | account_id, import_file_id, and every field of the canonical transaction row (brd/07): dedup_key, broker_txn_id?, trade_date, settle_date?, booking_date?, type, reversal, isin?, ticker?, name?, quantity?, price?, fees?, brokerage?, cost_basis?, realised_result?, amount, fx_rate?, fx_direction?, cancelled_on?, pair_ref?, text?; each amount with its currency | Append-only; unique per account on `dedup_key`; a later export never changes a stored row. Instruments are resolved in a later slice. `type` is canonical: buy, sell, dividend, interest, fee, tax_withheld, deposit, withdrawal, transfer_in, transfer_out, split, corporate_action, unclassified. `dedup_key` = broker + broker_txn_id, or a row fingerprint when the broker has none (brd/07) |
| `BrokerMapping` | broker, version, kinds (holdings, transactions), header signatures | Built from `config/brokers/<broker>.yaml`, validated at start-up, passed in as a value; version recorded on each `ImportFile` |
| `ImportFile` | id, broker?, kind?, mapping_version?, file_hash?, received_at, status (imported, duplicate, failed), reason? (too_large, unrecognised, invalid_rows, internal_error), rows_new, rows_duplicate, error_count, warnings | One per file that is not held back; file name and contents are not stored, only the hash. A file too large or unrecognised has no hash, broker, kind or mapping version. An internal error keeps what was known when it came: broker, kind and mapping version once recognised, the hash once read. A warning about the whole file has no row |
| `PortfolioSnapshot` | id, account_id, as_of, as_of_source (export, file_time, user), import_file_id, imported_at, holdings[] | Immutable; may be empty (the account holds nothing). The current one has the latest `as_of`, then the latest import |
| `Lot` | id, account_id, instrument_id, trade_date, quantity, price, fees, fx_rate, remaining_quantity | One per purchase; rebuilt from the ledger (FR-053) |
| `DailyPosition` | account_id, instrument_id, date, quantity, cost_basis, market_value_base | Rebuilt from the ledger and prices (FR-052) |
| `RiskMetrics` | scope (portfolio or instrument), as_of, window_days, volatility, max_drawdown, beta, correlations, status (ok, unavailable) | Computed in code (FR-056) |
| `Holding` | instrument_id, quantity, avg_cost, last_price, value_base, sleeve (core, core_stock, opportunity) | Sleeve from `portfolio.sleeve_rules` |
| `Watchlist` | instruments[], tags | From `config/watchlist.yaml` (user list in `config/local/`) |
| `InvestmentPolicy` | limits, review thresholds, sleeve caps | Built from `config/policy.yaml`, passed into the domain as a value, versioned |
| `Settings` | effective settings hash and version | Recorded on each `ResearchRun` |
| `PolicyResult` | rule, instrument_id?, value, limit, status (ok, warn, breach, over_limit_existing); over_limit_existing = an existing holding above a cap under `limit_scope: new_positions`, info only | |
| `Trigger` | id, instrument_id, rule, values, evidence_ref?, detected_at, handled_by_run_id? | Output of event detection; each is handled by one `run` (FR-086) |
| `ResearchRun` | id, command (run, allocate, sell-check), status, period_from, period_to, gaps[], started_at, finished_at, cost, tokens | Any number a day; triggers, not dates, prevent duplicates |
| `AgentCall` | run_id, agent, version, model, schema_version, input_hash, tokens, cost, latency, outcome, safety_outcome (passed, annotated, blocked_input, filtered_output), safety_categories[] | Safety fields come from the deployment guardrail's response (ADR-0012); no content is stored |
| `Recommendation` | run_id, instrument_id, category, assessment_json, trigger_rule, agent_versions, models, as_of, price_at, benchmark_id, benchmark_level_at, rules_only_category | Immutable; never deleted (FR-074) |
| `RecommendationScore` | recommendation_id, horizon_days, start_date, start_price, start_benchmark_level, scored_on, price_return_pct, benchmark_return_pct, excess_return_pct, hit (true, false, not_scored) | Computed in code at each horizon, from the first market close after the recommendation (FR-075) |
| `PaperTrade` | id, instrument_id, opened_on?, entry?, target?, stop?, horizon_days, status (pending, open, closed), closed_on?, exit?, return_pct? | Opportunity sleeve; pending until the first market close after the idea, which is its entry |
