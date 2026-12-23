# Feature Specification: Zone strength from independent touches, breaks and rejection

**Feature Branch**: `feat/spec-032-zone-strength`

**Created**: 2026-12-22

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 2, slice 12 in `docs/phases/phase-02-data-foundation.md`, a follow-up to slice 11 (spec 021) | **BRD**: FR-036, FR-037, FR-081 (structure part of `status`), NFR-010, NFR-022, NFR-033, NFR-055, NFR-081 | **ADRs**: ADR-0005, ADR-0013

**Input**: User description: "Zone strength from independent touches, breaks and rejection. Tighten the deterministic rule that labels a support/resistance zone `strong`. Today it needs a minimum number of touches and a recent newest touch. Add: touches count as independent only when far enough apart in sessions; closes through the zone by a margin are breaks, and only independent touches after the last break count; the typical move away after a touch must reach a multiple of ATR within a set number of sessions, and a touch whose sessions have not passed is not yet known. Keep pass/fail conditions, no weighted score, every threshold a setting in technicals.structure.zones.strong, no look-ahead, no provider request. Show why a zone is not strong and when it was last broken. Volume during rejection is out of scope. Refs: FR-036, FR-037, NFR-033, ADR-0005."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: each condition against independent hand-worked values, no look-ahead, and storing each result once. Storage is tested against a real PostgreSQL (NFR-055).

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation. Terms from spec 021 keep their meaning: **swing point**, **zone**, **touch**, **role**, **structure result**, **as-of date**. How zones are found, their bands, touches and roles do not change. New here:

- An **independent touch** is a touch far enough in time from the independent touch before it (REQ-004).
- A **break** is a session whose close moves from one side of the zone to the other by more than a margin (REQ-003).
- The **rejection** of a touch is how far the price moved away from it in the sessions that follow, in multiples of the average true range (**ATR**) before the touch (REQ-005).
- The **typical rejection** of a zone is the median of the known rejections of its counted touches (REQ-006).

The examples use the default settings (REQ-002) and a zone with the band 100 to 101. With a margin of 1%, a close is beyond the zone when it is below 99.00 or above 102.01.

### User Story 1 - `strong` ignores touches made before a break (Priority: P1)

A level the price has closed through no longer counts as strong because of what happened before. It can become strong again from new touches, also in the opposite role.

**Why this priority**: The most misleading gap in today's rule: a level broken again and again can still read `strong`.

**Independent Test**: Synthetic series with planted touches and closes through the band; compare the break dates and counted touches with hand-worked values.

**Acceptance Scenarios**:

1. **Given** swing lows in the zone at sessions 20, 40 and 60, a close of 98.50 at session 70 and no later close beyond the zone on the other side, **When** the zone is judged, **Then** its last break is session 70, no touch counts, and it is not strong.
2. **Given** the same lows and a lowest later close of 99.50, **Then** there is no break and all three touches count.
3. **Given** scenario 1 and then a close of 103.00 at session 75, **Then** the last break is session 75: falling through and recovering are two breaks.
4. **Given** swing highs in the zone at sessions 20 and 40, a close of 103.00 at session 50, and swing lows in the zone at sessions 70, 90 and 110, **Then** the last break is session 50 and the three later lows count, so former resistance can be strong support.
5. **Given** closes through the band before the zone's first touch, **Then** they are not breaks.

---

### User Story 2 - Touches close together count once (Priority: P1)

Several turns within a few days are one test of the level, not several.

**Why this priority**: It decides what every other condition counts.

**Independent Test**: Synthetic touches at known distances; compare the counted touches.

**Acceptance Scenarios**:

1. **Given** touches at sessions 20, 26 and 32 and no break, **When** they are counted, **Then** 20 and 32 are independent and 26 is not: 26 is 6 sessions after 20, and 32 is 12 after 20.
2. **Given** touches exactly 10 sessions apart, **Then** both are independent; **Given** 9, **Then** only the earlier one is.
3. **Given** touches at sessions 20 and 28 with a break at 25, **Then** counting starts again after the break and 28 counts, whatever its distance from 20.
4. **Given** any zone, **Then** its shown touch count is still all its touches, as in spec 021. When it has too few counted touches, the shown reason says that *separate* touches are missing, so it does not contradict that count.

---

### User Story 3 - The price must have moved away (Priority: P1)

A level where the price only paused is not strong. The move away is measured against how much the instrument normally moves, so a calm and a volatile share are judged alike.

**Why this priority**: It separates a real reaction from drifting along a level.

**Independent Test**: Synthetic series with a constant true range and planted moves; compare each rejection and the median with hand-worked values.

**Acceptance Scenarios**:

1. **Given** a swing low at 100, an ATR of 2.00 before it and a highest close of 105.00 in the 10 sessions after it, **When** its rejection is measured, **Then** it is 2.5; a swing high mirrors this with the lowest close.
2. **Given** three counted touches with rejections 1.0, 2.0 and 4.0, **Then** the typical rejection is 2.0 and the condition holds; **Given** 1.0, 1.9 and 4.0, **Then** it does not.
3. **Given** a touch with only 9 sessions after it, **Then** its rejection is unknown; **When** the 10th is stored, **Then** it is known.
4. **Given** three independent touches of which one has an unknown rejection, **Then** the zone is not strong and the reason is `rejection_unknown`, never `weak_rejection`.
5. **Given** a touch with fewer than 15 sessions before it in the window, **Then** its rejection is unknown, never estimated.

---

### User Story 4 - See why a zone is not strong (Priority: P2)

`status` and its report say what each zone lacks and when it was last broken.

**Why this priority**: Fewer zones will be strong. Without a reason the change looks like an error.

**Independent Test**: Seed stored results for each reason and compare the output with synthetic values.

**Acceptance Scenarios**:

1. **Given** a zone that meets every condition, **When** `status` or `status --report` runs, **Then** it reads `strong`, with no reason.
2. **Given** a zone that misses conditions, **Then** every reason it carries is named in short plain words, in the order of REQ-007.
3. **Given** a zone with a break, strong or not, **Then** the date of its last break is shown.
4. **Given** the section has zones, **Then** the line that explains the terms also says what makes a zone strong, and still says that this describes past prices and predicts nothing.

---

### User Story 5 - Stored once, with no new request (Priority: P1)

The new rule uses only stored prices. Earlier results stay as they were.

**Why this priority**: FR-037, NFR-022, ADR-0013.

**Independent Test**: Seed results of the old rule, run the update twice, then change a new setting; count rows and requests.

**Acceptance Scenarios**:

1. **Given** results stored under the old rule, **When** the update runs, **Then** new results are stored with the new parameters and the old ones are unchanged and still readable.
2. **Given** results of the new rule, **When** the update runs again on the same series, **Then** no row is added.
3. **Given** any new setting is changed, **When** the update runs, **Then** the requests sent are exactly those it would send without the change.
4. **Given** any series and any session D in it, **When** strength is judged from the bars up to D, **Then** the result is the same whatever bars or later splits come after D.

### Edge Cases

- **Close exactly at the margin**: not beyond the zone.
- **Closes inside the band or the margin**: the side stays what it was, however long the price remains there.
- **A touch in the same session as the break**: does not count; only later sessions do.
- **A session that is both a swing high and a swing low in one zone**: two touches, at most one of them independent.
- **An ATR of zero before a touch** (a halted or flat share): its rejection is unknown.
- **The window moves on**: a break or touch older than the window drops out of later results. Earlier results keep it.
- **A split**: all prices, breaks and ATR values come from the same split-adjusted series.
- **An even number of known rejections**: the median is the mean of the middle two.
- **`status` before the first update under the new rule**: it reads `none computed`, as after any structure setting change.

## Requirements *(mandatory)*

### Functional Requirements

**Input and settings**

- **REQ-001** (FR-036, ADR-0005): Strength MUST be computed in deterministic code with exact decimals from the same split-adjusted bars as the zones. For as-of date D it MUST use only bars up to D and split events with ex-date up to D. It MUST NOT depend on the settings under `technicals.indicators`, and no model takes part.
- **REQ-002** (FR-036, NFR-081): Every number MUST come from `technicals.structure.zones.strong`; none is a constant in code:

  | Key | Default | Meaning |
  | --- | --- | --- |
  | `min_touches` (existing) | 3 | counted touches a strong zone needs |
  | `max_age_sessions` (existing) | 120 | the newest touch since the last break is at most this old |
  | `min_gap_sessions` (new) | 10 | fewest sessions between two independent touches |
  | `break_margin_pct` (new) | 1.0 | how far beyond the band a close must be, in percent of the band edge |
  | `rejection_sessions` (new) | 10 | sessions after a touch in which the move away is measured |
  | `rejection_min_atr` (new) | 2.0 | smallest typical rejection of a strong zone |
  | `atr_sessions` (new) | 14 | sessions before a touch over which the ATR is averaged |

  Start-up MUST fail, naming the key, when a new session count is below 1, `break_margin_pct` is negative or `rejection_min_atr` is not above 0. The checks of spec 021 REQ-003 stay.

**Definitions**

- **REQ-003** (FR-036): A close is above the zone when it is more than `break_margin_pct` above the band top, and below it when more than that below the band bottom. The side starts at the zone's first touch: above for a swing low, below for a swing high; a session with both starts as a swing low. In each later session, a close beyond the zone on the other side is a break and changes the side. Any other close leaves the side unchanged.
- **REQ-004** (FR-036): Only touches in sessions after the last break are considered; without a break, all are. In session order, the first is independent, and each next one is when it is at least `min_gap_sessions` stored sessions after the previous independent touch. Independent touches found this way are the **counted touches**.
- **REQ-005** (FR-036): The rejection of a swing low is (highest close of the next `rejection_sessions` sessions − the low) ÷ ATR; of a swing high, (the high − lowest close of those sessions) ÷ ATR. ATR is the plain mean of the true ranges of the `atr_sessions` sessions before the touch, not including it. The true range of a session is the largest of: its high − its low, the distance between its high and the previous session's close, and the distance between its low and that close. The rejection is unknown when fewer than `rejection_sessions` sessions follow, when a true range is missing because the window starts too late, or when the ATR is zero.
- **REQ-006** (FR-036, FR-037): A zone is `strong` only when **all** of these hold. Otherwise it has no strength value:
  1. it has at least `min_touches` counted touches;
  2. its newest touch after the last break is at most `max_age_sessions` stored sessions before the as-of session;
  3. at least `min_touches` counted touches have a known rejection;
  4. the median of the known rejections is at least `rejection_min_atr`.

  This replaces spec 021 REQ-008. There is still no score, weight or other qualitative label.
- **REQ-007** (FR-037): A zone that is not strong MUST carry its reasons in this order: `too_few_touches`, `too_old`, `rejection_unknown`, `weak_rejection`, one for each of conditions 1 to 4 that fails. With no touch after the last break only `too_few_touches` is given. `rejection_unknown` is given only when condition 1 holds, and `weak_rejection` only when condition 3 holds.

**Results and storage**

- **REQ-008** (FR-037, ADR-0013): Each stored zone MUST also hold its last break date if any, the sessions of its counted touches, each one's rejection or that it is unknown, the typical rejection if condition 3 holds, and the reasons. The new settings MUST be part of the stored parameters. Band, touches, role and confirmation date MUST be the same as before this change.
- **REQ-009** (FR-037, NFR-022): Results stored under the old rule MUST NOT be changed or deleted and MUST stay readable. The store-once and current-result rules of spec 021 REQ-012 apply unchanged. Swing and market state values and indicator values MUST NOT change.
- **REQ-010** (FR-036): The change MUST NOT add a provider request, also not after a change to one of its settings.

**Output**

- **REQ-011** (FR-081): `status` and `status --report` MUST show for each zone `strong` or its reasons in short plain words, and the date of the last break if any. The report's table MUST NOT gain a column.
- **REQ-012** (FR-037, ADR-0005): `get_technicals` MUST keep its zone fields. `strength` follows the new rule; the reasons, break date and rejection values are not returned to the agent in this slice. A result computed under the old rule MUST NOT be returned as current.
- **REQ-013** (NFR-010): Logs and traces MUST NOT contain instrument identifiers, prices, break dates, rejections or per-instrument reasons.

**Testing and documents**

- **REQ-014** (NFR-033): Reference values MUST be worked out by hand, independently of the code, with the steps written in each synthetic fixture. They cover each condition met and missed, a break in both directions, a role reversal, a gap at and one below the limit, an unknown rejection and an even count. Storage MUST be tested against a real PostgreSQL (NFR-055).
- **REQ-015** (supporting): `docs/brd/08-configuration.md`, `docs/guide/market-data.md`, `docs/architecture/domain-model.md` and the decision log MUST describe the new rule, and spec 021 REQ-008 MUST point here.

### Key Entities *(include if feature involves data)*

- **PriceZone** (existing): gains last break date?, counted touches with rejection?, typical rejection?, and reasons. `strength?` keeps its single value `strong`.
- **StructureResult** (existing): unchanged, except for five more parameters.

## Non-goals *(mandatory)*

- Volume at a touch: it can be missing or cover one exchange only, and often reflects earnings or index changes. A later slice can add it if there is evidence that it helps.
- A strength score, weights, or labels such as `weak`.
- Any change to swing points, how zones are grouped, the market state or the range rule.
- Tuning the defaults on past data, backtests, and any claim that a strong zone will hold.
- Giving the agents the reasons, break dates or rejections (would extend FR-038's tool output).

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: which instruments have results reveals holdings; logs and traces carry counts only (REQ-013). Fixtures are synthetic.
- **Sent to models**: no new kind of data. `strength` is already allowed as public market data by brd/09.
- **Provenance**: each result keeps its parameters, source series and computed time. Older results are kept.
- **Settings**: adds five keys under `technicals.structure.zones.strong` (REQ-002).
- **Running cost**: none. No provider request and no model call.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 0 zones are `strong` on the basis of a touch made before their last break.
- **SC-002**: 100% of zones that are not strong show at least one reason, and 100% of zones with a break show its date.
- **SC-003**: 100% of the reference cases in REQ-014 match the hand-worked values exactly.
- **SC-004**: 100% of results as of a day are unchanged by any later bar or split.
- **SC-005**: Bands, touches, roles, swings, market states and indicator values are identical before and after the change on the same series.
- **SC-006**: Computing twice adds 0 results, and the update sends the same number of provider requests with and without this change.
- **SC-007**: Every new number can be changed in the user's local settings with no code change.
- **SC-008**: Computing structure for 100 instruments with 260 sessions each still takes under 5 seconds on the maintainer's machine (spec 021 SC-008).

## Assumptions

- The defaults are judgement calls for daily bars, not values from a source or a test. In particular, 2 ATR within 10 sessions is a modest bar, meant to filter drift only.
- A fall through a zone and the recovery are two breaks, so a brief false break also resets the count. A wider `break_margin_pct` makes this more tolerant.
- One year of prices may hold too few touches since a break, so many instruments may have no strong zone. That is the intended outcome, not missing data.
- The ATR here is a plain mean over the sessions before the touch, not the smoothed ATR indicator. The smoothed value depends on where the window starts, so an old touch would get a different rejection as the window moves.
- Rejection is measured on closes, as breaks are, so one intraday spike does not count as a reaction.
- The display builds on the zone columns and wording of pull request 66 (readable status tables), merged 2026-12-22.
