# Feature Specification: Market structure and technical levels

**Feature Branch**: `feat/spec-021-market-structure-levels`

**Created**: 2026-12-17

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 2, slice 11 in `docs/phases/phase-02-data-foundation.md` | **BRD**: FR-036, FR-037, FR-081 (structure part of `import` and `status`), NFR-010, NFR-022, NFR-033, NFR-055, NFR-081 | **ADRs**: ADR-0005, ADR-0013

**Input**: User description: "Phase 2, slice 11 "Market structure and technical levels" from docs/phases/phase-02-data-foundation.md. Compute deterministic swing highs and lows, market-state and range labels, and support/resistance zones from stored split-adjusted end-of-day prices, with every definition, threshold and tolerance in technicals.structure. Store typed results with as-of dates, parameters, source series and confirmation or touch metadata, return unavailable when the history is insufficient, and test against independent reference fixtures without look-ahead. Use only the already stored bars and split events, adding no provider request, including when settings change. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-036, FR-037, NFR-033, ADR-0005."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: each definition against independent reference values, no look-ahead, the "unavailable" rules, storing each result once, and keeping instruments and values out of logs. Storage is tested against a real PostgreSQL (NFR-055).

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation. Terms from spec 013 keep their meaning: **history**, **split-adjusted series**, **history window**, **market data update**. New here:

- A **swing high** or **swing low** is a session whose high (or low) stands out from the sessions on both sides of it (REQ-004). Together they are **swing points**.
- The **confirmation date** of a swing point is the date of the last session needed to know it is one. Before that session it does not exist.
- The **market state** is one of `uptrend`, `downtrend`, `range` or `undetermined`.
- A **zone** is a price band built from swing points that lie close together. Each swing point in it is one **touch**.
- A **structure result** is what is stored for one instrument, as-of date and kind (`swings`, `market_state`, `zones`), with status `ok` or `unavailable`.
- The **as-of date** is the newest session of the series the result was computed from.

The examples below use the default settings (REQ-002).

### User Story 1 - Swing points and market state, without look-ahead (Priority: P1)

After the history is updated, each instrument's swing highs and lows are found, compared with the ones before them, and summed up as a market state.

**Why this priority**: The zones and the range label are built on the swing points (FR-036).

**Independent Test**: Compute on synthetic series with known turning points and compare with hand-worked swings and labels.

**Acceptance Scenarios**:

1. **Given** a synthetic series whose last two swing highs and last two swing lows each rise by more than 1%, and whose latest close is not below the last swing low, **When** structure is computed, **Then** the second high is labelled `higher_high`, the second low `higher_low`, and the market state is `uptrend` with the confirmation date of the newest of those four swings.
2. **Given** the mirrored series, **When** structure is computed, **Then** the labels are `lower_high` and `lower_low` and the state is `downtrend`.
3. **Given** a series whose last two swing highs are within 1% of each other, the last two swing lows likewise, the band at least 3% wide and the latest close inside it, **When** structure is computed, **Then** the state is `range`, with the band's bottom and top and the sessions of the swings that form it.
4. **Given** higher highs and lower lows, **When** structure is computed, **Then** the state is `undetermined`.
5. **Given** an uptrend by its swings and a latest close more than 1% below the last swing low, **When** structure is computed, **Then** the state is `undetermined`; a downtrend with a close above the last swing high behaves the same way.
6. **Given** a session whose high is above the 5 sessions before it, **When** only 4 sessions follow it, **Then** it is not a swing high; **When** the 5th follows and stays at or below it, **Then** it is a swing high whose confirmation date is that 5th session.
7. **Given** two equal highs 3 sessions apart, both above everything else around them, **When** swings are found, **Then** only the earlier one is a swing high; **Given** they are 6 or more sessions apart with lower highs between, **Then** both are, and the second is `equal_high`.
8. **Given** any series and any session D in it, **When** structure is computed from the bars up to D, **Then** the result is the same whatever bars or later splits come after D.

---

### User Story 2 - Support and resistance zones (Priority: P1)

Swing points that lie close together form a zone with a band, a touch count and a role against the latest close. A zone is called strong only when the configured rule is met.

**Why this priority**: Second half of FR-036 and the values Phase 3 agents will quote.

**Independent Test**: Synthetic series with planted turning points at known levels; compare bands, touches, roles and strength with hand-worked values.

**Acceptance Scenarios**:

1. **Given** two swing lows at 100 and 101 and a latest close of 120, **When** zones are computed, **Then** there is one zone with band 100 to 101, 2 touches, role `support`, each touch's session, price, kind and confirmation date, and as the zone's confirmation date that of its second confirmed touch.
2. **Given** two swing highs at 130 and 131 and a close of 120, **Then** the zone's role is `resistance`; **Given** a close of 130.5, **Then** it is `at_price`.
3. **Given** a swing high and a later swing low at the same level, **When** zones are computed, **Then** both are touches of one zone.
4. **Given** swing prices 100, 101.4 and 102.8 and a zone width of 1.5%, **When** zones are computed, **Then** 100 and 101.4 form one zone and 102.8 does not join it, because the width is measured from the lowest price.
5. **Given** a zone with 3 touches, the newest 40 sessions old, **Then** it has strength `strong`; **Given** 2 touches, or the newest touch more than 120 sessions old, **Then** it has no strength label at all.
6. **Given** enough history and no two swing points close together, **When** zones are computed, **Then** the result is `ok` with no zones, which is different from `unavailable`.

---

### User Story 3 - "Unavailable", never estimated (Priority: P1)

When the data cannot support a definition, the result says why and holds no label, band or count.

**Why this priority**: FR-037 and constitution VI.

**Independent Test**: Synthetic histories one short of each need and exactly at it.

**Acceptance Scenarios**:

1. **Given** 59 sessions, **When** structure is computed, **Then** all three results are `unavailable` with reason `insufficient_history` (needed 60, available 59); **Given** 60, **Then** swings and zones are `ok`.
2. **Given** 60 sessions with fewer than two swing highs or fewer than two swing lows, **Then** the market state is `unavailable` with reason `insufficient_swings`, while swings and zones are `ok`.
3. **Given** a bar with no high or low in the window, **Then** all three are `unavailable` with reason `missing_high_low`.
4. **Given** no stored bars, or a split list still awaited, **Then** all three are `unavailable` with reason `no_history` or `splits_pending`.
5. **Given** `technicals.use_adjusted_prices: false`, **Then** all three are `unavailable` with reason `adjustment_off`, because FR-036 works on split-adjusted prices only.

---

### User Story 4 - Stored once, recomputed from stored data only (Priority: P1)

Results are stored with their parameters and source series. The same input adds nothing; a changed setting or series adds new results and sends no request.

**Why this priority**: Slice acceptance criteria 4, 6 and 7 (NFR-022, ADR-0013).

**Independent Test**: Run the update twice, then after a setting change and after a split, counting stored rows and recorded requests.

**Acceptance Scenarios**:

1. **Given** stored results, **When** they are computed again with the same series and settings, **Then** they are identical, no row is added, and the stored indicator values are unchanged.
2. **Given** any `technicals.structure` value is changed, **When** the update runs, **Then** new results are stored with the new parameters, the old ones are kept, and the requests sent are exactly those the update would send without the change.
3. **Given** a new split, **When** the update has fetched it as spec 013 does, **Then** new results with the new source series are stored for the same as-of date and are the current ones; the earlier ones are kept.
4. **Given** default settings and all current prices fetched, **When** the update runs, **Then** structure is computed with no provider request at all.

---

### User Story 5 - Results match independent references (Priority: P1)

**Why this priority**: NFR-033 and slice acceptance criterion 5.

**Independent Test**: Run the reference tests; every swing, label, band, count and date matches.

**Acceptance Scenarios**:

1. **Given** hand-worked synthetic fixtures for an uptrend, a downtrend, a trading range, support and resistance zones, the strength rule, ties, confirmation delay and insufficient history, **When** structure is computed, **Then** every label, band, count and date matches the worked values exactly.
2. **Given** each fixture, **When** a reviewer reads it, **Then** it shows how its expected values follow from the definitions in this spec, without running the code under test.
3. **Given** generated series, **When** property tests run, **Then** every swing is confirmed exactly `right_bars` sessions after it, every zone band is no wider than the zone width, no swing point is in two zones, and each result equals the one computed from the series cut at its as-of date.

---

### User Story 6 - See the structure in `status` (Priority: P2)

**Why this priority**: The investor can check the values before any agent quotes them.

**Independent Test**: Seed results and run `status`.

**Acceptance Scenarios**:

1. **Given** stored results, **When** `status` or `status --report` runs, **Then** each held, benchmark and watchlist instrument shows its market state with as-of and confirmation date, the range band when the state is `range`, its zones (band, touches, role, strength) and, for `unavailable` results, the reason.
2. **Given** results whose as-of date is older than `policy.max_data_age_trading_days`, **Then** they are marked stale.
3. **Given** no stored results, **When** `status` runs, **Then** it still works and says none are computed.
4. **Given** `import` ran the update, **Then** its summary counts the structure results computed and unavailable per provider, also when no file was imported.

### Edge Cases

- **One session is both a swing high and a swing low** (a wide bar): both are recorded.
- **History shorter than `history_days`** (EODHD's free year): computed once `min_sessions` is reached; the source series shows the first and last session used.
- **Missing sessions** (a halt): windows count stored bars; nothing is filled in.
- **The window moves on**: a swing point older than the window drops out of later results; earlier results keep it.
- **A split between two updates**: all prices in a new result come from the newly adjusted series; bands are never mixed.
- **A zone with all touches at one price**: its band has equal bottom and top.
- **A setting changed and then changed back**: nothing new is stored; `status` shows the result whose parameters match the current settings.
- **A failure while computing one instrument** does not stop the others and does not change `import`'s exit code.

## Requirements *(mandatory)*

### Functional Requirements

**Input and settings**

- **REQ-001** (FR-036, ADR-0005): Structure MUST be computed in deterministic code with exact decimals, from the split-adjusted series of the history window at the instrument's routed source (spec 013 REQ-005), for each held, benchmark and watchlist instrument. No model takes part. Highs and lows give swing points; closes give the comparisons with the latest price.
- **REQ-002** (FR-036, NFR-081): Every number and tolerance in the definitions MUST come from `technicals.structure`; none is a constant in code:

  | Key | Default | Meaning |
  | --- | --- | --- |
  | `min_sessions` | 60 | fewest bars for any result |
  | `swing.left_bars` | 5 | sessions before a swing point that it must exceed |
  | `swing.right_bars` | 5 | sessions after it that confirm it |
  | `swing.equal_tolerance_pct` | 1.0 | two prices this close count as equal |
  | `state.swing_comparisons` | 1 | newest high-to-high and low-to-low comparisons that must all agree for a trend |
  | `range.min_touches` | 2 | equal swing highs, and equal swing lows, that make a range |
  | `range.min_width_pct` | 3.0 | narrowest band that is a range |
  | `zones.width_pct` | 1.5 | widest a zone may be, from its lowest price |
  | `zones.min_touches` | 2 | fewest swing points that make a zone |
  | `zones.strong.min_touches` | 3 | touches a strong zone needs |
  | `zones.strong.max_age_sessions` | 120 | newest touch of a strong zone is at most this old |

- **REQ-003** (NFR-081): Start-up MUST fail, naming the keys, when a count is below 1 (`range.min_touches`, `zones.min_touches` and `zones.strong.min_touches` below 2), a percentage is negative, `min_sessions` is below `left_bars + right_bars + 1` or above `history_days`, or `strong.min_touches` is below `zones.min_touches`.

**Definitions** (percentages are of the earlier or lower price named)

- **REQ-004** (FR-036): Session i is a swing high when `left_bars` sessions precede it and `right_bars` follow it, its high is **strictly above** every high in the preceding ones and **at or above** every high in the following ones. A swing low is the mirror on lows. So of equal extremes within the window, the earliest wins. Its confirmation date is that of session i + `right_bars`.
- **REQ-005** (FR-036): Each swing high after the first is compared with the swing high before it: `equal_high` when their difference is at most `equal_tolerance_pct` of the earlier price, else `higher_high` or `lower_high`. Swing lows likewise: `equal_low`, `higher_low`, `lower_low`.
- **REQ-006** (FR-036): The market state is the first of these that holds, with t = `equal_tolerance_pct` and N = `state.swing_comparisons`:
  1. `range`: there are `range.min_touches` swing highs and as many swing lows; among the newest that many highs, (highest − lowest) ≤ t of the lowest, and the same for the lows; top = the highest of those highs, bottom = the lowest of those lows; (top − bottom) ≥ `range.min_width_pct` of bottom; and the latest close is not above top or below bottom by more than t.
  2. `uptrend`: the newest N high comparisons are all `higher_high`, the newest N low comparisons are all `higher_low`, and the latest close is not below the newest swing low by more than t.
  3. `downtrend`: the newest N are all `lower_high` and `lower_low`, and the latest close is not above the newest swing high by more than t.
  4. `undetermined`.

  The state is `unavailable` (`insufficient_swings`) when `range` does not hold and there are fewer than N + 1 swing highs or N + 1 swing lows. A label other than `undetermined` carries the sessions of the swings it rests on and, as confirmation date, the latest of their confirmation dates.
- **REQ-007** (FR-036): Zones are built from all swing points, highs and lows together, sorted by price (then by session): the lowest not yet in a zone starts one, and each next price joins while it is at most `zones.width_pct` above that starting price. A group of at least `zones.min_touches` points is a zone; smaller groups are discarded. Band = lowest to highest price in the group. Role: `support` when the latest close is above the band, `resistance` when below, `at_price` when inside or on an edge. Zones are listed by band bottom.
- **REQ-008** (FR-036, FR-037): A zone has strength `strong` only when it has at least `strong.min_touches` touches and its newest touching session is at most `strong.max_age_sessions` stored sessions before the as-of session. Otherwise it has no strength value. No score or other qualitative label exists. *Replaced on 2026-12-22 by REQ-003 to REQ-007 of [spec 032](../032-zone-strength/spec.md); this rule now describes only results stored before that change.*
- **REQ-009** (FR-036, ADR-0013): A result for as-of date D MUST use only bars up to D and split events with ex-date up to D. Each update computes the newest session only.

**Results and storage**

- **REQ-010** (FR-037): When the series cannot support a result, it MUST be stored as `unavailable` with one reason and no label, swing, band or count: `no_history`, `splits_pending`, `adjustment_off`, `insufficient_history` (with sessions needed and available), `missing_high_low` or `insufficient_swings`.
- **REQ-011** (FR-037, ADR-0013): Each result MUST be typed and stored with instrument, as-of date, kind, status, reason, all `technicals.structure` parameters, the source series (as spec 013 REQ-015) and the time computed. Prices are stored unrounded in the instrument's currency and rounded only when shown. An `ok` result holds: for `swings`, each point's kind, session, price, confirmation date and comparison label; for `market_state`, the label, its confirmation date, the sessions it rests on and, for a range, top and bottom; for `zones`, each zone's band, touch count, role, strength, confirmation date (that of the `zones.min_touches`-th confirmed touch) and touches.
- **REQ-012** (FR-037, NFR-022): A result MUST be stored at most once per instrument, as-of date, kind, parameters and source series. Stored results are never changed or deleted. The current result is, among those whose parameters and adjustment match the current settings, the one with the newest as-of date, then the latest computed. Indicator values MUST NOT change.

**Commands**

- **REQ-013** (FR-036, FR-081): The market data update MUST compute structure after the history step, using only stored bars and split events. The structure step MUST send no provider request, and a change to `technicals.structure` MUST NOT change which requests the update sends. `import`'s summary MUST count results computed and unavailable per provider; failures MUST NOT change its exit code.
- **REQ-014** (FR-081): `status` and `status --report` MUST show, per held, benchmark and watchlist instrument, the current results as in User Story 6, marked stale when the as-of date is older than `policy.max_data_age_trading_days`.
- **REQ-015** (NFR-010): Logs and traces of this step MUST NOT contain instrument identifiers, prices, dates of swings, bands or per-instrument labels; they MAY contain provider names, counts, statuses, reasons and durations.

**Testing and documents**

- **REQ-016** (NFR-033): Reference values MUST be worked out independently of the code under test, by hand with the steps written in the fixture, on synthetic series. Each fixture records how its values were made. Storage MUST be tested against a real PostgreSQL (NFR-055).
- **REQ-017** (supporting): `docs/brd/08-configuration.md` MUST list the `technicals.structure` keys and defaults (and name slice 11 where it says slice 10), and `docs/architecture/domain-model.md` MUST gain the structure result.

### Key Entities *(include if feature involves data)*

- **StructureResult** (new): instrument, as-of date, kind (`swings`, `market_state`, `zones`), status, reason, parameters, source series, computed time, typed content.
- **SwingPoint** (new): kind (high, low), session, price, confirmation date, comparison label.
- **PriceZone** (new): bottom, top, touch count, touches (swing points), role, strength?, confirmation date.
- **PricePoint**, **SplitEvent** (existing): the only price inputs.

## Non-goals *(mandatory)*

- The `get_technicals` output and agent instructions (FR-038, Phase 3).
- Technical triggers and paper-trade stops (Phase 5).
- Price predictions or recommendations, candlestick and chart patterns, Fibonacci analysis, multi-timeframe analysis and intraday data.
- Results for past as-of dates beyond the one computed each update, and backtests.
- Any new or changed provider request.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: which instruments have results reveals holdings; logs and traces carry counts only (REQ-015). Fixtures are synthetic.
- **Sent to models**: None in this slice. Phase 3 may send these values, which brd/09 allows as public market data.
- **Provenance**: each result keeps its parameters, source series and computed time; older results are kept.
- **Settings**: adds `technicals.structure` (REQ-002); uses `technicals.history_days`, `technicals.use_adjusted_prices` and `policy.max_data_age_trading_days`. The settings version follows the rule in brd/08.
- **Running cost**: none. No provider request and no model call.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** (AC 1): Every number in the definitions can be changed in `config/local/` with no code change, and brd/08 lists every key and default.
- **SC-002** (AC 2): 100% of labels computed as of a day are unchanged by any later bar or split, and each carries its confirmation date.
- **SC-003** (AC 3): 100% of zones show band, touch count, as-of date and confirmation data; no zone that misses the strength rule has a strength label.
- **SC-004** (AC 4): 100% of results carry as-of date, parameters, source series and status; each shortfall gives `unavailable` with no value.
- **SC-005** (AC 5): All reference cases named in User Story 5 match exactly.
- **SC-006** (AC 6): Computing twice adds 0 results and changes 0 indicator values.
- **SC-007** (AC 7): The update sends the same number of provider requests with and without this slice, and after any structure setting change.
- **SC-008**: Computing structure for 100 instruments with 260 sessions each takes under 5 seconds on the maintainer's machine.

## Assumptions

- Spec 013's history, split adjustment and market data update are reused unchanged.
- The shape of each definition (which side wins a tie, the order of the state rules, zones anchored on their lowest price) is fixed here; every number is a setting.
- Tolerances are percentages of price, not multiples of ATR, so structure does not depend on indicator settings.
- One comparison of highs and one of lows is enough for a trend (common Dow theory); a stricter value is one setting away.
- With `use_adjusted_prices: false` structure is `unavailable`: FR-036 requires split-adjusted prices. A market routed to a provider without a split list therefore has no structure.
- A trading range is reported through the market state `range` with its band, not as a separate result.
- A zone below the close is support and above it resistance, whichever kind of swing formed it.
- The default values are starting points chosen for daily bars, not taken from a source.
