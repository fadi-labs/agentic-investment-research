# Research: Shared Update Step

## R1. The step is the current import use case, extended

**Decision**: rename `application/import_run.py` to `update_step.py` and `run_import` to `run_update`. It returns `ImportSummary` with a new `evidence` field and prints nothing. Slices 6 and 7 call it.

**Rationale**: it already holds the lock and the order files, instruments, market data. A failed market update no longer ends the run early. Failed instrument resolution still does, with a failing exit code, as today: it is not a fetch, and evidence needs resolved instruments.

**Alternatives**: a wrapper around `run_import` would fetch outside the lock or need a second one.

## R2. One rule for the period

**Decision**: `domain/update.py` has one function: from the last success (or none), today (UTC), the look-back limit and the first-fetch days, it gives the first day and the unchecked range.

| Last success | First day | Unchecked |
| --- | --- | --- |
| none | today - first-fetch days | none |
| within the limit | day of the last success | none |
| older than the limit | today - limit | last success day to first day - 1 |
| after today | today | none |

First-fetch days: `evidence.lookback_days` for filings and fundamentals, `rules.max_lookback_days` for announcements and news. An explicit `first` argument of a use case still wins.

## R3. Last success comes from `fetch_attempts`

**Decision**: the stored `retrieved_at` of an attempt already moves only on `fetched` or `unchanged`. Add a read of it to both store ports. No migration.

| Kind | Subject |
| --- | --- |
| filings, fundamentals | `filings:<id>:<section>` (exists) |
| news | `news:<id>` (exists) |
| announcements | `announcements:<id>` (new, per instrument) |

**Rationale**: the existing announcements attempt is per provider, so it cannot tell a new instrument from an old one. The new attempt is saved per candidate instrument only when every feed of its provider answered. The provider asks from the earliest first day any of its instruments needs.

**Alternatives**: a new table for periods: nothing needs the history.

## R4. A provider switched off and on again

**Decision**: an instrument with an earlier success keeps it while the provider is off. When the provider is back, the gap is named. No gap is reported while it is off, or for a source that does not cover the instrument.

**Rationale**: those days really were not checked. The spec's edge case is worded to match.

## R5. Holdings first

**Decision**: instruments come from `target_inputs()` (held or watchlist, with an exchange; benchmarks-only left out). Order: holdings, then watchlist; inside a group never fetched first, then oldest success, then id. The order is made per kind, as `fetch_order` does for prices.

**Rationale**: budgets are per provider, so ordering inside each kind is enough, and rotation stops the same watchlist names from always missing out. Announcement feeds are shared, so order does not apply.

## R6. Failure boundaries

**Decision**: `application/evidence_update.py` runs the three use cases, each in its own `try`. An unexpected error marks that kind failed and logs type and place only. Expected failures stay states in each result, as today.

## R7. Settings problems stop the run before any file

**Decision**: composition builds the three use cases before the step starts, so a missing adapter raises `SettingsError` naming the setting. `import` catches it, prints it and fails.

**Rationale**: inside a failure boundary the setting's name would be lost.

## R8. Prices and rates

**Decision**: no change. The market data update already fetches to the last close, backfills history and does not reuse a price once a newer close exists. Tests of this spec cover it through the step.

## R9. The `announcements:<id>` subject needs a migration

**Decision**: migration `0012` adds `announcements:<instrument id>` to the check on `fetch_attempts.subject`. A downgrade deletes those rows.

**Rationale**: R3 needs the row and the existing check refuses it. The first plan missed the check.

**Alternatives considered**: deriving the last success from stored announcements, which would leave an instrument without any looking never checked.

## R10. Watchlist tickers

**Decision**: `watchlist.instruments[].ticker` is optional text. Resolution takes a ticker from holdings, then transactions, then the watchlist entry, then the stored instrument.

**Rationale**: the broker's ticker keeps today's behaviour for held instruments, and a changed watchlist ticker takes effect on the next run.

**Alternatives considered**: the symbol from the price lookup, which differs between providers and could attach another company's news.
