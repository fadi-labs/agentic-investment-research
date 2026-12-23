# Phase 2: Data foundation

Source: the Phase 2 brief in [roadmap.md](../roadmap.md). Depends on Phase 1, completed 2026-12-18. Its slice 7 (replay clients and frozen clock) is merged, and slice 4's contract tests use it for recorded provider responses and the network guard.

## Goal

Trustworthy portfolio and market data before any agent exists.

## Non-goals

Filings, announcements, news and agents. This also leaves out:

- the shared update step for `run`, `allocate` and `sell-check`, and the period and gap tracking that goes with it (FR-009 update-step part, FR-085, Phase 4)
- simulating a sale (FR-023 sales part, Phase 4), recommendation categories and the downgrade to "Watch" (Phase 4)
- returns and risk: time-weighted and money-weighted returns, volatility, drawdown, beta, correlation (FR-055, FR-056, Phase 4)
- agent tools, including `get_technicals`, its market-structure and support/resistance output, and the %-only serializers (FR-027, FR-028, FR-038, FR-057, Phases 3 and 4)
- technical triggers and paper-trade stops (Phase 5), the stale-portfolio warning in reports (FR-066, Phase 5), backups (NFR-023, Phase 5), demo mode (FR-082, Phase 5)
- reference data fetched from a provider (`ReferenceDataProvider`). In Phase 2, sector, country and ETF type come from settings only (open question 2)
- code adapters for brokers whose formats a mapping cannot describe
- several brokers or accounts in one installation (decision-log row 32)

## Roadmap notes

- The roadmap table and the brief list the same FRs: FR-001 to FR-026, FR-036, FR-037 and FR-052 to FR-054. Inside the first range, FR-015 to FR-019 do not exist. The FR-009 update-step part and the FR-023 sales part are Phase 4 (Phase 4 brief), and FR-027, FR-028 and FR-038 are Phase 3.
- Some of the brief's scope has no FR in the list. The `status` command is FR-081, and Phase 1 built it as a stub. The provider terms and coverage check is Phase 0 open item 1. The commit check for broker header signatures is threat T5, deferred from Phase 1. Deleting old raw exports is NFR-013. Each one is placed in a slice below.

## Slices

| # | Name | FRs | Depends on | Status | Spec |
| --- | --- | --- | --- | --- | --- |
| 1 | Broker mapping files | FR-003, FR-007, FR-008 | Phase 1 slices 1 to 6 | done | [008](../../specs/008-broker-mapping-files/) |
| 2 | Import command and ledger storage | FR-001, FR-002, FR-004, FR-005, FR-009 (`import` part) | 1 | done | [009](../../specs/009-import-ledger-storage/) |
| 3 | Instruments | FR-006, FR-021 (reference data part) | 2 | done | [010](../../specs/010-instrument-resolution/) |
| 3a | ISIN required on import | FR-006, FR-007 | 3 | done | [011](../../specs/011-strict-isin-import/) |
| 4 | Prices and FX | FR-010 to FR-014 | 3, Phase 1 slice 7 | done | [012](../../specs/012-prices-fx/) |
| 5 | Price history and technical indicators | FR-024 to FR-026 | 4 | done | [013](../../specs/013-price-history-technicals/) |
| 6 | Ledger rebuild, lots and cost basis | FR-052, FR-053 | 3 | done | [015](../../specs/015-ledger-rebuild-cost-basis/) |
| 7 | Valuation, exposure and concentration | FR-020, FR-021, FR-054 | 4, 6 | done | [016](../../specs/016-valuation-exposure-concentration/) |
| 8 | Single-broker, single-account enforcement | FR-007, NFR-081 | Phase 1 | done | [018](../../specs/018-single-broker-account/) |
| 9 | Policy checks and purchase simulation | FR-022, FR-023 (purchases) | 5, 7 | done | [019](../../specs/019-policy-purchase-simulation/) |
| 10 | Concentration and caps across listings | FR-021, FR-054, FR-022, FR-023 (same ISIN on several listings) | 7, 9 | done | [020](../../specs/020-concentration-across-listings/) |
| 11 | Market structure and technical levels | FR-036, FR-037 | 5 | done | [021](../../specs/021-market-structure-levels/) |
| 12 | Zone strength: independent touches, breaks and rejection | FR-036, FR-037 | 11 | done | [032](../../specs/032-zone-strength/) |
| 13 (optional) | Zone status: intact, broken and retested | FR-036, FR-037, FR-081 (structure part of `status`) | 12 | planned | |

Slices 4 and 5 can run beside slice 6, because they share only slice 3. `status` starts in slice 2, and later data and analytics slices add their own sections. Everything `status` prints is local terminal output: the logging rules from Phase 1 still keep holdings, quantities, values and account numbers out of logs and traces.

## Slice 1: Broker mapping files

**Delivers:** Nordnet exports, and those of a made-up second broker, parse into canonical holding and transaction rows through mapping files. The second broker's sample is a format-generality test only; it is never imported together with another broker. A broken mapping stops start-up.

**Refs:** FR-003, FR-007, FR-008, NFR-083, ADR-0011, threats T5 and T13, brd/07

**Acceptance criteria**

1. `config/brokers/nordnet.yaml` describes the Nordnet holdings and transactions exports in brd/07, and maps every type in open question 5. The account number in `Depot` is hashed on read. A user's own mapping in `config/local/brokers/` also loads, except in the `demo` and `test` profiles. `brokers.enabled` decides which mappings are active.
2. Every enabled mapping is validated at start-up: the schema, every required canonical field mapped, every amount bound to its currency column, every listed broker type mapped to a canonical type, and a header signature for each kind. An invalid mapping stops start-up with a message that names the file and key and shows no values.
3. One generic parser handles each mapping's format settings: encoding (`auto` reads the byte-order mark, or `utf-8` or `utf-16`), separator, decimal and thousands style, date format, header row, and columns by name or by position. Nordnet's five `Valuta` columns bind by position. Sign rules, FX direction, cancellation and sensitive columns apply on read. Amounts become `Decimal` with their currency, and nothing is converted.
4. A broker type the mapping does not list becomes `unclassified` with a warning. No row is dropped.
5. The account number is hashed on read. It never appears in canonical rows, logs, traces or error messages.
6. Each mapping ships with a synthetic sample in `tests/fixtures/synthetic/brokers/<broker>/` and its expected canonical rows, and a contract test compares them. The Nordnet holdings sample is UTF-16 with a byte-order mark and tab-separated; the transactions sample is UTF-8 and tab-separated, both with Danish decimal commas.
7. A made-up second broker mapping parses its synthetic sample with no code change. It has a different encoding, separator, number style and date style, and no transaction id, so it de-duplicates on a row fingerprint. It is never imported together with another broker.
8. A row error, such as a bad number, a bad date or a missing required field, names the export kind, the row number and the column, never the cell value.
9. A check in CI fails when a file outside `tests/fixtures/synthetic/` contains the header signature of any mapping (T5). It also runs as a pre-commit hook.

**Non-goals:** the database, the import folder, instrument resolution, code adapters.

**Assumption:** account numbers have few digits, so an unkeyed hash of one can be reversed by trying every number. The spec chooses the hash method and says whether it needs a local key. A key would be a new environment-only setting.

```text
/speckit-specify Phase 2, slice 1 "Broker mapping files" from docs/phases/phase-02-data-foundation.md. Add broker mapping files (config/brokers/<broker>.yaml, plus user mappings in config/local/brokers/) validated at start-up, and a generic parser that turns a delimited export into canonical holding and transaction rows as described in docs/brd/07-broker-import.md. Ship the Nordnet mapping, a made-up second broker mapping, synthetic samples with expected rows, contract tests, and a check that fails when a broker header signature appears outside tests/fixtures/synthetic/. No database yet. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-003, FR-007, FR-008, NFR-083, ADR-0011.
```

## Slice 2: Import command and ledger storage

**Delivers:** `import` reads the import folder, stores holdings snapshots and an append-only transaction ledger in PostgreSQL, and moves each file to `processed/` or `failed/`.

**Refs:** FR-001, FR-002, FR-004, FR-005, FR-009 (`import` part), FR-081 (`import`, and the first part of `status`), NFR-013, NFR-022, NFR-055, ADR-0003, ADR-0011, threat T13

**Acceptance criteria**

1. The domain has `Account`, `ImportFile`, `PortfolioSnapshot` with its holding rows, and `Transaction` (architecture/domain-model.md). A migration adds their tables, and repositories have integration tests against PostgreSQL.
2. `import` finds the broker and export kind of each file in `brokers.import_folder` from the header signature. A file larger than `brokers.max_file_mb`, or one that matches no mapping, moves to `failed/` with an error report, and nothing past its header is read. An imported file moves to `processed/`.
3. A holdings export creates a new, immutable, timestamped snapshot. Without a date in the export, the snapshot date is the file time, which the user confirms or replaces.
4. Transactions are appended only, and de-duplicated by broker and transaction id, or by the mapping's row fingerprint plus the row's occurrence number. A cancelled row is stored as a reversal.
5. Importing the same file twice changes nothing, and the second `ImportFile` is recorded as `duplicate`. Overlapping exports add only new rows. A property test shows that any import order gives the same ledger.
6. A file with any row error is rejected whole: nothing is stored, the current snapshot stays, and the file moves to `failed/` with an error report that gives row numbers and columns but no values.
7. Only the file hash is stored, never the file name or contents. Each file goes to the one account in `portfolio.accounts` (decision-log row 32), and the account number is kept only as its hash. A second account number, or an export for a broker other than the enabled one, stops the import with a clear message.
8. `import` deletes files in `processed/` and `failed/` that are older than `retention.imports_days`.
9. `status` shows, per account and export kind, the last import, its age and its new and duplicate row counts. It works with an empty database.
10. A synthetic demo portfolio exists for later end-to-end tests: holdings and transactions exports for one account at Nordnet, with stocks and ETFs in DKK, USD and EUR. An integration test imports it into the database. The made-up second broker's sample is imported by a separate test into its own empty database, to show the importer needs no code change.

**Non-goals:** instrument resolution (instrument hints are stored as the broker gave them), positions, prices.

```text
/speckit-specify Phase 2, slice 2 "Import command and ledger storage" from docs/phases/phase-02-data-foundation.md. Make the import command read the import folder, detect broker and export kind from the header signature, and store immutable holdings snapshots and an append-only, de-duplicated transaction ledger in PostgreSQL, moving files to processed/ or failed/ with an error report. Add the domain entities, migration and repositories, the first part of the status command, retention of old export files, and a synthetic demo portfolio. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-001, FR-002, FR-004, FR-005, FR-009, FR-081, NFR-013, NFR-022, NFR-055, ADR-0011.
```

## Slice 3: Instruments

**Delivers:** every holding, transaction, watchlist entry and benchmark points to a canonical instrument with a sleeve. Anything that cannot be resolved is listed, with what to add to the overrides file.

**Refs:** FR-006, FR-021 (reference data part), brd/07 (instrument mapping rules), brd/08 (`portfolio.sleeve_rules`, `watchlist`, `markets`)

**Acceptance criteria**

1. An instrument's identity is ISIN plus exchange (MIC) plus currency. A ticker is only a hint. Instrument ids stay the same when resolution runs again.
2. Each mapping file maps the broker's market names to MICs.
3. A holding without an ISIN gets one from the transactions, matched by name or ticker. If that fails, it is flagged as unresolved.
4. A new settings file, `config/instrument_overrides.yaml`, matches instruments by name or ticker and sets their ISIN and exchange, plus the reference fields decided in open question 2. The settings version goes up, `config show` lists the file, and brd/08 documents it.
5. Watchlist instruments and the benchmarks in `markets.benchmark_per_market` become instruments too. Instruments on `markets.tracked_only_markets` are marked tracked-only.
6. Each held instrument gets a sleeve from `portfolio.sleeve_rules`, matched by instrument, then tag, then instrument type, and the spec fixes that order.
7. Resolution runs after each import and when the overrides change. Running it again with nothing new changes nothing.
8. `status` lists unresolved instruments with the name and ticker the broker gave, and the override that would resolve each one.

**Non-goals:** reference data from a provider, prices, positions.

```text
/speckit-specify Phase 2, slice 3 "Instruments" from docs/phases/phase-02-data-foundation.md. Resolve holdings, transactions, watchlist entries and benchmarks to canonical instruments (ISIN + exchange + currency), fill missing ISINs from transactions, add config/instrument_overrides.yaml for manual mapping and reference fields, assign sleeves from portfolio.sleeve_rules, and list unresolved instruments in status. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-006, FR-021, brd/07.
```

## Slice 4: Prices and FX

**Delivers:** end-of-day prices for holdings, watchlist and benchmarks, and daily FX rates, are fetched through replaceable providers and stored with their source and point-in-time timestamps. Missing or stale values are shown.

**Refs:** FR-010, FR-011, FR-012, FR-013, FR-014, NFR-020, ADR-0006, ADR-0013, threat T11, Phase 0 open item 1, brd/05

**Acceptance criteria**

1. `PriceProvider` and `FxProvider` are ports in `application`. Twelve Data, EODHD and Frankfurter are adapters in `infrastructure`, and each declares its coverage, freshness and rate limit.
2. A router picks the price provider for each instrument from `providers.prices.routing`. The `holdings_export` fallback uses the last price in the latest holdings snapshot and is labelled with that source.
3. Each `PricePoint` and `FxRate` stores its source, retrieval time, as-of date, market close time, currency and whether it is adjusted. Freshness is worked out from the market's calendar (`markets.exchange_calendars`) and `policy.max_data_age_trading_days`.
4. Rate limits hold across commands, because request counts are kept per window. When a limit binds, holdings are fetched first, then benchmarks, then the watchlist, and whatever is left is reported as not fetched.
5. A price is not fetched again within `providers.cache_ttl.prices_hours` unless a newer close is due. Nothing is stored twice.
6. Calls have timeouts and bounded retries with backoff. A failure leaves an explicit failed state. A missing or stale value is shown as such, never invented or silently carried forward.
7. Each adapter has contract tests on synthetic recorded responses, served by the Phase 1 replay client. Each also has a live smoke test, run by hand and never in CI.
8. A benchmark is fetched like a holding once it is set. A benchmark that is not set is reported as "not chosen".
9. `import` fetches market data after importing files, through one application use case that Phase 4 turns into the shared update step (open question 3). `status` shows, per instrument and currency pair, the latest value's date, source and freshness.
10. brd/05 records, for each provider in its shortlist, that its terms of use were read, plus the Copenhagen coverage, adjusted prices, volume and history depth found by the price providers' live smoke tests. The maintainer runs these with their own keys. Coverage of the news and announcement feeds is tested in Phase 3, when their adapters exist.

**Non-goals:** history backfill (slice 5), filings, announcements and news (Phase 3), reference data from a provider, the update step's period and gap tracking (Phase 4).

**Assumption:** if the spec needs more than 25 tasks, the EODHD adapter and the Copenhagen coverage check move to the start of slice 5.

```text
/speckit-specify Phase 2, slice 4 "Prices and FX" from docs/phases/phase-02-data-foundation.md. Add price and FX ports with Twelve Data, EODHD and Frankfurter adapters, a router by market with the holdings-export fallback, persisted rate limits, caching, timeouts and retries, and storage of prices and rates with source, retrieval time, as-of date and freshness from exchange calendars. Fetch holdings, benchmarks and watchlist, show freshness in status, and record the provider terms and coverage check in docs/brd/05-data-sources.md. Contract tests use recorded synthetic responses. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-010, FR-011, FR-012, FR-013, FR-014, NFR-020, ADR-0006, ADR-0013.
```

## Slice 5: Price history and technical indicators

**Delivers:** each instrument has the price history the indicators need, and every configured indicator is computed in code and stored, or shown as "unavailable".

**Refs:** FR-024, FR-025, FR-026, NFR-033, ADR-0005, brd/08 (`technicals.yaml`)

**Acceptance criteria**

1. Backfill fetches split-adjusted end-of-day prices and volume up to `technicals.history_days` trading days per instrument. It stays within rate limits, runs after current prices and resumes where it stopped.
2. Each indicator in `technicals.indicators` is computed in code from stored prices, with parameters from settings only: SMA, EMA, MACD, RSI, ATR, distance from the 52-week high and low, volume ratio, and relative strength against the market's benchmark.
3. Each `IndicatorValue` is stored with its as-of date, parameters, the price series it came from, and its status.
4. With too little history, or no benchmark for relative strength, the value is "unavailable" and never estimated.
5. Every indicator matches reference values on fixtures, using documented formulas such as Wilder smoothing for RSI and ATR. The reference values come from an independent source, not from the code under test.
6. Computing again from the same prices gives the same values, stored once.
7. `status` shows how complete each instrument's history is.

**Non-goals:** the `get_technicals` tool (Phase 3), technical triggers and paper-trade stops (Phase 5).

```text
/speckit-specify Phase 2, slice 5 "Price history and technical indicators" from docs/phases/phase-02-data-foundation.md. Backfill split-adjusted end-of-day prices and volume up to technicals.history_days within provider rate limits, then compute every indicator in technicals.yaml in code, store each value with its as-of date, parameters and source series, and return "unavailable" when history is too short. Test every indicator against independent reference values. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-024, FR-025, FR-026, NFR-033, ADR-0005.
```

## Slice 6: Ledger rebuild, lots and cost basis

**Delivers:** daily positions, cash and cost basis are rebuilt from the transaction ledger and reconciled with the latest holdings export, and any difference is flagged.

**Refs:** FR-052, FR-053, NFR-030, NFR-031, ADR-0005, brd/08 (`analytics.yaml`)

**Acceptance criteria**

1. Daily positions (quantity and cost basis) and cash per account are rebuilt from buys, sells, dividends, interest, fees, withheld tax, deposits, withdrawals, transfers, splits and cancellations. Corporate actions and `unclassified` rows are listed as not applied, never guessed.
2. Each purchase keeps one lot, with its trade date, quantity, price, fees, FX rate and remaining quantity. Cost basis per instrument follows `analytics.cost_basis_method` (average by default, or FIFO), and realised results use the same method.
3. Average cost and realised results match hand-calculated reference cases: partial sales, fees, a split, a purchase in a foreign currency, and a cancelled trade. Wherever they are shown, they are labelled "not a tax calculation".
4. Reconciliation compares the rebuilt positions with the latest holdings snapshot and flags a quantity or value difference above `analytics.reconcile_tolerance`. A difference planted in the synthetic fixtures is flagged.
5. Property tests: positions equal the sum of open lots, the same transactions in any import order give the same positions, and a rebuild is deterministic.
6. `status` shows the reconciliation result for each account.

**Non-goals:** values in the base currency (slice 7), returns and risk (Phase 4), tax.

**Known case: a split with redemption shares (Nordnet).** Seen in real exports. A split with redemption ("Split med inlösen") is booked as a `transfer_in` of redemption shares with no cash. On the redemption day ("Indløsning") two rows follow: a `transfer_out` of those shares and a `corporate_action` row, each carrying the same cash amount; a `tax_withheld` row may follow days later, with the same quantity. The rebuild must treat the pair as one event: the shares leave once, the cash comes in once, and the `corporate_action` row's quantity is not shares. The cost basis of the original line is split between the new shares and the redemption shares. Add a synthetic sample of this sequence, with tests that the shares net to 0 and the cash is counted once. `scripts/sql/reconcile_holdings.sql` is the interim check until this slice.

```text
/speckit-specify Phase 2, slice 6 "Ledger rebuild, lots and cost basis" from docs/phases/phase-02-data-foundation.md. Rebuild daily positions, cash and cost basis from the transaction ledger, keep one lot per purchase with average cost (default) or FIFO from analytics.yaml, compute realised results labelled "not a tax calculation", and reconcile against the latest holdings snapshot within analytics.reconcile_tolerance. Test against hand-calculated cases and with property tests. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-052, FR-053, NFR-030, NFR-031, ADR-0005.
```

## Slice 7: Valuation, exposure and concentration

**Delivers:** the portfolio is valued in the base currency, with weights, returns, exposure, concentration and the currency effect, and each figure shows its as-of date and whether it is stale.

**Refs:** FR-020, FR-021, FR-054, NFR-030, NFR-031, ADR-0005

**Acceptance criteria**

1. Market value per holding and in total is in `portfolio.base_currency`, from the latest price and FX rate. When a price is missing, the holdings export's last price is used and labelled. When an FX rate is missing, the value is "unavailable", never invented.
2. Weights are computed, and a property test shows they sum to 100% under the documented rounding rule.
3. Unrealised and realised return, dividends and fees are shown in the base currency.
4. Exposure is shown by instrument, currency, sector and geography, with "unknown" where reference data is missing.
5. Concentration: the top-N weight (`analytics.concentration.top_n`), the effective number of holdings (inverse Herfindahl index), and exposure by trading currency.
6. Each holding's return splits into a local price effect and a currency effect, matching hand-calculated cases.
7. Unit and property tests cover rounding, missing prices, FX (including round-trips and cross rates through the base currency) and duplicates. The spec documents the currency, rounding and timezone conventions (NFR-030).
8. `status` shows the portfolio summary, with as-of times and stale values marked.

**Non-goals:** time- and money-weighted returns and risk (Phase 4), agent tool output in % (Phases 3 and 4).

```text
/speckit-specify Phase 2, slice 7 "Valuation, exposure and concentration" from docs/phases/phase-02-data-foundation.md. Value the rebuilt positions in the base currency from stored prices and FX, compute weights, unrealised and realised return, dividends and fees, exposure by instrument, currency, sector and geography, top-N weight, effective number of holdings and the split of each holding's return into price and currency effect. Missing values are shown, never invented. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-020, FR-021, FR-054, NFR-030, NFR-031, ADR-0005.
```

## Slice 8: Single-broker, single-account enforcement

**Delivers:** Every command that loads settings refuses an effective configuration unless it has exactly one enabled broker and exactly one account for that broker. Errors identify the setting and rule without exposing configured values. Mapping files and the general account model remain unchanged.

**Refs:** FR-007, NFR-081, decision-log row 32, ADR-0011

**Acceptance criteria**

1. A configuration with exactly one enabled broker and one account for it passes settings validation.
2. No enabled broker, multiple enabled brokers, no account, or multiple accounts fails settings validation before command-specific work or database access.
3. An account configured for a different broker than the enabled broker fails settings validation.
4. Errors name the setting and rule, expose no broker or account values, and use the existing settings error behavior. Help-only invocations remain available.
5. The general account and broker data model, database schema, and synthetic second-broker mapping remain unchanged. Broker format tests run without enabling multiple brokers together.

**Non-goals:** multi-broker or multi-account support in one installation; database schema changes; a broker-switch or migration tool.

See [spec 018](../../specs/018-single-broker-account/) for the approved requirements.

---

## Slice 9: Policy checks and purchase simulation

**Delivers:** the investment policy is checked against the portfolio, and a candidate purchase can be simulated, with `limit_scope` applied as in brd/02.

**Refs:** FR-022, FR-023 (purchases), brd/02, ADR-0005

**Acceptance criteria**

1. An `InvestmentPolicy` value is built from `policy.yaml` and passed into the domain. Each `PolicyResult` covers one rule: the single-stock cap, the broad and narrow ETF caps, the opportunity-sleeve cap, and the review drop. The drop is measured from the purchase price or from the highest close since entry, set per sleeve by `review_drop_basis`.
2. With `limit_scope: new_positions`, an existing holding above a cap is `over_limit_existing`, shown as info. With `all_positions`, it is a breach.
3. A purchase of an amount in the base currency can be simulated. The result says whether it is a new position or a top-up, and gives every policy result before and after.
4. With the synthetic fixtures and default settings: the 7% cap, the 15% sleeve cap and the 10% review drop flag the right cases. A holding above 7% shows as `over_limit_existing`, as info only. A simulated new position above 7% is flagged. A simulated top-up of that holding is allowed, with an info note.
5. With `all_positions`, a simulated top-up that would end above a cap is flagged.
6. A result that depends on a price or FX rate older than `policy.max_data_age_trading_days` is marked stale.
7. The same inputs give the same results. Terminal `status` and `status --report` show the policy results, with existing holdings above a cap as info ("above limit (info)").
8. The synthetic demo portfolio covers every case above and is documented for the Phase 3 and 5 end-to-end tests.
9. `status --report` includes the complete policy projection and provenance in its local Markdown file; generated research reports remain unchanged.
10. Shipped market defaults research XCSE and XNAS, track XETR only, and include null benchmark defaults only for XCSE and XNAS; local overrides continue to work.

**Non-goals:** simulating a sale (Phase 4), recommendation categories and the downgrade to "Watch" (Phase 4), the `allocate` command (Phase 4).

```text
/speckit-specify Phase 2, slice 9 "Policy checks and purchase simulation" from docs/phases/phase-02-data-foundation.md. Evaluate the investment policy from policy.yaml (single-stock, ETF and opportunity-sleeve caps, review drop by sleeve basis) with limit_scope as in docs/brd/02-investment-policy.md, simulate a candidate purchase as a new position or a top-up with before and after results, mark results that rest on stale data, and show policy results in terminal status and status --report. Complete the synthetic demo portfolio so every case is covered. Also ship research markets XCSE/XNAS, tracked-only XETR, and null benchmarks for XCSE/XNAS while preserving local overrides. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-022, FR-023, ADR-0005.
```

## Slice 10: Concentration and caps across listings

**Delivers:** the same ISIN held on several listings, such as a USD and a EUR listing of one ETF or share, counts as one holding in exposure by instrument, concentration and the position caps. Today each listing counts on its own, which understates concentration.

**Refs:** FR-021, FR-054, FR-022, FR-023 (purchases), NFR-030, NFR-031, ADR-0005, brd/02

**Acceptance criteria**

1. Exposure by instrument has one line per ISIN, with the summed value and weight. The holdings section shows each listing (until 2026-12-22 they were also listed under that line).
2. The top-N weight and the effective number of holdings count each ISIN once. A synthetic case with one ISIN on two listings in two trading currencies matches hand-calculated values.
3. The single-stock and ETF caps act on the combined weight of the ISIN. A synthetic case where each listing is under the cap and both together are over it is flagged.
4. A simulated purchase on a second listing of a held ISIN is a top-up, not a new position, so `limit_scope` applies to it as a top-up.
5. Values, costs, returns, the currency effect, the review drop, reconciliation and exposure by trading currency stay per listing. Instrument identity (ISIN + MIC + currency) does not change.
6. When one listing has no value, the ISIN's line shows that something is left out, never a full figure.
7. A portfolio with no ISIN on two listings gives the same results as before.
8. brd/02 and brd/03 say that concentration and caps count an ISIN once.

**Non-goals:** grouping different ISINs of one company (depositary receipts, share classes), resolving rows that are `missing_currency` or `ambiguous_exchange`, pooling cost basis across accounts or listings.

```text
/speckit-specify Phase 2, slice 10 "Concentration and caps across listings" from docs/phases/phase-02-data-foundation.md. Count the same ISIN on several listings as one holding in exposure by instrument, top-N weight, effective number of holdings, the single-stock and ETF caps and purchase simulation, with the listings shown under it. Instrument identity, values, costs, returns and exposure by trading currency stay per listing. Settle open question 6 in the phase file. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-021, FR-054, FR-022, FR-023, NFR-030, NFR-031, ADR-0005.
```

## Slice 11: Market structure and technical levels

**Delivers:** deterministic swing structure, market-state and range labels, and support/resistance zones are computed in code from the stored price history and stored as typed, as-of results. Later agent tools can return these values without asking a model to read a chart.

**Refs:** FR-036, FR-037, NFR-033, ADR-0005, brd/08 (`technicals.yaml`), decision-log row 33

**Acceptance criteria**

1. The spec fixes exact, deterministic definitions and settings for swing detection, market state, trading ranges and support/resistance zones: price basis, confirmation, tie handling, zone tolerance and any strength rule. They live under `technicals.structure`, with no business value hard-coded, and brd/08 documents the keys and defaults.
2. Swing highs and lows and their sequences, including higher highs and higher lows, produce market-state labels such as uptrend, downtrend and range. A result as of a day uses no later price; a label confirmed later carries its confirmation date so the delay is explicit.
3. Each support/resistance result is a typed price zone with its band, touch count, as-of date and confirmation metadata. A strength label such as "strong" appears only when its exact configured rule is met; there is no unexplained qualitative score.
4. Every result is stored with its as-of date, parameters, source price series and status. Too little history, or history without the fields the chosen definition needs, gives "unavailable", never an estimate.
5. Independent reference fixtures cover an uptrend, a downtrend, a trading range, support and resistance zones, a strength rule, ties, confirmation delay and insufficient history. Every label, band and count matches values worked out independently of the implementation.
6. Computing again from the same prices gives the same typed results, stored once, and leaves the existing indicator results unchanged.
7. The calculations use only the bars and split events already stored by the market-data update. They add no provider request: no EODHD call beyond today's price/history and split-list behaviour, and no request when results are recomputed after a settings change.

**Non-goals:** the `get_technicals` output and agent instructions (Phase 3), technical triggers and paper-trade stops (Phase 5), price predictions or recommendations, candlestick and chart patterns, Fibonacci analysis, multi-timeframe analysis and intraday data.

```text
/speckit-specify Phase 2, slice 11 "Market structure and technical levels" from docs/phases/phase-02-data-foundation.md. Compute deterministic swing highs and lows, market-state and range labels, and support/resistance zones from stored split-adjusted end-of-day prices, with every definition, threshold and tolerance in technicals.structure. Store typed results with as-of dates, parameters, source series and confirmation or touch metadata, return unavailable when the history is insufficient, and test against independent reference fixtures without look-ahead. Use only the already stored bars and split events, adding no provider request, including when settings change. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-036, FR-037, NFR-033, ADR-0005.
```

## Slice 12: Zone strength

**Delivers:** a stricter `strong` label for support/resistance zones, added after the phase was completed. It counts only touches that are apart in time and come after the last break, and asks for a real move away from the zone. `status` says why a zone is not strong.

**Refs:** FR-036, FR-037, NFR-033, ADR-0005, spec 021 REQ-008 (replaced)

**Acceptance criteria:** the success criteria of [spec 032](../../specs/032-zone-strength/spec.md).

**Non-goals:** volume at a touch, a score or weights, changes to how zones are found, new fields for the agents.

## Slice 13 (optional): Zone status

**Delivers:** a status for each support/resistance zone, separate from its strength, so that a zone with a strong history that has just been broken is not shown like one that was never strong. Nothing else depends on it, and it starts only when the maintainer asks.

**Refs:** FR-036, FR-037, FR-081, NFR-033, ADR-0005, ADR-0013, spec 032

**Acceptance criteria**

1. Every zone has exactly one status, decided in code from its breaks and touches: `intact` (no break since its first touch), `broken` (no touch since its last break) or `retested` (at least one touch since its last break). The existing role says which side of the price it is on. The spec settles how the sessions a swing point needs for confirmation are handled.
2. A broken or retested zone also says when and in which direction it was last broken (`upward` or `downward`), and whether it was strong before that break, with the reasons if not. The spec defines the day it is judged on. Only prices known by that day are used.
3. `status` keeps one short line per zone, with its status. `status --report` adds the details of each zone that was broken, including its touches before and since the break. The spec says whether each count means all touches or only separate ones.
4. One sentence, chosen in code from the status, the direction and where the price is now, says what the prices show. It states facts only and predicts nothing.
5. Broken zones stay listed as long as the stored price window holds their touches.
6. The `strong` rule, bands, touches and roles do not change. Results stored earlier stay unchanged and readable, and no provider request is added.
7. Reference values are worked out by hand, without look-ahead, and cover each status, a break in both directions and a fall with a recovery.

**Example** of the details in the report, with made-up values. The spec decides the final words and layout:

```text
130.00 – 131.00
- Status:                   broken
- Last break:               2026-10-14, upward
- Strong before the break:  no (too few separate touches)
- Touches before the break: 2
- Touches since the break:  0
- Now:                      price is above the zone and has not turned there since the break
```

**Non-goals:** a relevance score or weights, an `invalidated` status, volume, predictions, new fields for the agents.

```text
/speckit-specify Phase 2, slice 13 "Zone status" from docs/phases/phase-02-data-foundation.md. Give each support/resistance zone a deterministic status, separate from its strength: intact, broken or retested, from the breaks and touches of spec 032. Say when and in which direction a broken or retested zone was last broken and whether it was strong before that, without look-ahead. Keep one short line per zone in status, and show the details of broken zones in its report as in the slice's example, with one factual sentence chosen in code. Keep the strong rule, bands, touches, roles and older results unchanged, with no score and no provider request. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-036, FR-037, FR-081, NFR-033, ADR-0005, ADR-0013.
```

## Coverage

| FR | Slice |
| --- | --- |
| FR-001 | 2 |
| FR-002 | 1 (parse, fingerprint), 2 (store, de-duplicate) |
| FR-003 | 1 |
| FR-004 | 1 (row errors), 2 (whole file rejected, snapshot kept) |
| FR-005 | 2 |
| FR-006 | 3 |
| FR-007 | 1 (mapping), 8 (MVP limit) |
| FR-008 | 1 |
| FR-009 | 2 (`import` command; the update-step part is Phase 4) |
| FR-010 | 4 |
| FR-011 | 4 |
| FR-012 | 4 (prices and rates; filings, announcements and news get `published_at` in Phase 3) |
| FR-013 | 4 |
| FR-014 | 4 |
| FR-020 | 7 |
| FR-021 | 3 (reference data), 7 (exposure), 10 (one ISIN on several listings) |
| FR-022 | 9, 10 (one ISIN on several listings) |
| FR-023 | 9 (purchases; sales are Phase 4), 10 (one ISIN on several listings) |
| FR-024 | 5 |
| FR-025 | 5 |
| FR-026 | 5 |
| FR-036 | 11, 12 (zone strength), 13 (zone status, optional) |
| FR-037 | 11, 12 (zone strength), 13 (zone status, optional) |
| FR-052 | 6 |
| FR-053 | 6 |
| FR-054 | 7, 10 (one ISIN on several listings) |

| Acceptance criterion in the brief | Slice |
| --- | --- |
| Positions rebuilt from synthetic transactions match the synthetic holdings export, and a planted difference is flagged | 6 |
| Average cost and realised results match hand-calculated cases and are labelled "not a tax calculation" | 6 |
| Re-import is idempotent | 2 |
| Overlapping exports give the same ledger in any import order | 2 |
| A second, made-up broker mapping imports its synthetic sample with no code change | 1 (parse), 2 (into the database) |
| Malformed files give actionable errors and leave the current snapshot untouched | 1, 2 |
| Every price and rate carries source and timestamps | 4 |
| Calculations covered by unit and property tests (rounding, missing prices, FX, duplicates) | 6, 7 |
| The 7% cap, 15% sleeve cap and 10% review rules flag the right synthetic cases | 9 |
| With `limit_scope: new_positions`: existing holding above 7% is info only, a simulated new position above 7% is flagged, a simulated top-up is allowed with an info note | 9 |
| Stale data is visible | 4 (prices, FX), 7 (values), 9 (policy results) |
| Integration tests cover import to database and repositories against PostgreSQL | 2, and every slice that adds a repository |
| Synthetic demo portfolio fixtures exist for later end-to-end tests | 2 (exports), 6 (planted difference), 9 (policy cases, documented) |
| Every indicator matches reference values on fixtures | 5 |
| Every market-structure label and support/resistance zone matches reference fixtures | 11 |
| Too-short history yields "unavailable" | 5, 11 |

| Other scope in the brief | Slice |
| --- | --- |
| Domain model (architecture/domain-model.md) | 2 to 7, and 9 to 10, each adding the entities it needs |
| Canonical import model and generic mapping importer, Nordnet mapping, mapping validation at start-up | 1 |
| Import folder with `processed/` and `failed/`, de-duplication across overlapping exports | 2 |
| Instrument resolution and overrides | 3 |
| Ports and adapters for Twelve Data, EODHD and Frankfurter, provider router with coverage and rate limits, caching | 4 |
| Point-in-time timestamps on stored data and benchmark prices (ADR-0013) | 4 |
| Price-history backfill and technical indicator service | 5 |
| Market structure, ranges and support/resistance service | 11 |
| Ledger rebuild with reconciliation, lots and average cost | 6 |
| Portfolio calculations, concentration and currency exposure with currency effect | 7 |
| Policy evaluation and purchase simulation | 9 |
| `import` and `status` commands working | 2 (`import`, first part of `status`), 3 to 7 and 9 to 11 (a `status` section each) |
| Provider terms and Copenhagen coverage check recorded in brd/05 | 4 |
| Commit check for broker header signatures (T5, deferred from Phase 1) | 1 |
| Raw exports deleted after `retention.imports_days` (NFR-013) | 2 |

## Open questions

1. **Accounts and the holdings export.** Resolved: the maintainer has one Nordnet account. Every file from a broker goes to that broker's one account in `portfolio.accounts`, so the holdings export needs no account column. Files go straight into the import folder, and the broker is recognised from the file's column headers. Several accounts per broker (decision-log row 8) are left for later: slice 2 stops with a clear message if it finds a second account number. Resolved again by decision-log row 32: one broker and one account for the MVP; several accounts per broker is no longer "left for later" but out of scope until a later phase.
2. **Where ETF type, sector and country come from.** Resolved: `instrument_overrides.yaml` and watchlist entries can set `etf_kind` (broad or narrow), `sector` and `country`. An ETF without `etf_kind` is treated as narrow (the stricter cap) and listed in `status`.
3. **How market data is fetched before the Phase 4 update step.** Resolved: `import` fetches prices, FX, benchmarks and the history backfill after importing files, through one application use case that Phase 4 turns into the shared update step.
4. **Provider keys for the coverage check (blocks finishing slice 4).** The terms and coverage check needs free Twelve Data and EODHD keys in `.env`, and the real watchlist in `config/local/`. The maintainer runs the live smoke tests. Only the results go into brd/05, never the watchlist.
5. **Nordnet transaction types and cancellations (Phase 0 open item 3).** Resolved. The maintainer reported Nordnet's full list of types and one cancelled row with its values removed. Slice 1 maps the types and updates brd/07:

    | Nordnet type | Group | Canonical type |
    | --- | --- | --- |
    | Indsættelse | Ind- og udbetalinger | deposit |
    | Indbetaling | Ind- og udbetalinger | deposit |
    | Hævning | Ind- og udbetalinger | withdrawal |
    | Købt | Køb og salg | buy |
    | Solgt | Køb og salg | sell |
    | Annulleret køb | Køb og salg | reversal of a buy (see below) |
    | Depotrente | Renter og gebyrer | interest (the amount's sign says which way) |
    | Overbelåningsrente | Renter og gebyrer | interest (charged on borrowing above the collateral value) |
    | Udbytte | Udbytte | dividend |
    | Udbytteskat | Udbytte | tax_withheld, on its own row |
    | Fission indlæg | Corporate actions | corporate_action (spin-off shares received); slice 6 counts the shares, with a cost allocation entry for their cost |

    The export writes the types in capitals (`KØBT`, `ANNULLERET KØB`), so the slice 1 spec decides whether names match regardless of case. Any other type is imported as `unclassified` with a warning.

    The column list matches brd/07, with five `Valuta` columns (spec 008 found that "six" was a miscount).

    How a cancelled purchase looks, from the maintainer's real export (values not recorded here):

    - The original `KØBT` row stays in the export, and its `Makuleringsdato` is set.
    - The cancellation is a separate row with its own `Id` and type `ANNULLERET KØB`. It has the same trade date, value date, instrument and quantity (positive) as the purchase, a booking date a few days later, and `Makuleringsdato` set.
    - The purchase and its cancellation share `Notanummer` and `Verifikationsnummer`. Slice 6 pairs them on those numbers, and the pair cancels out once: the trade counts neither as bought nor as cancelled twice. A cancelled row without its partner is flagged, never guessed. The slice 1 spec fixes how the mapping describes this pairing.
    - An order cancelled before it was filled leaves nothing in the export.
6. **Listings of one ISIN with different sleeves or types.** Resolved by slice 10: calculate concentration and each applicable single-stock/ETF cap on the combined ISIN weight. When the listings have conflicting types or ETF kinds, apply every applicable non-null position cap to that combined weight (equivalent to the strictest limit); expose the conflicting listing metadata and selected limit in `status`. Sleeves remain per listing and are not used to resolve the position cap. Review drops remain per listing.

Phase 0 open items 2 (narrow-ETF cap), 4 (EU Data Zone pricing) and 5 (demo watchlist) do not block Phase 2.

## Completion record

Done 2026-12-18, marked complete by the maintainer. All 11 slices are merged (specs 008 to 021, without 014 and 017). Slice 12 (spec 032) was added on 2026-12-22 as a follow-up, and was built and passed its review the same day. Slice 13 is optional and not started; it does not reopen the phase.
