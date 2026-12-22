# Data model: Zone strength

## New values (`domain/zone_strength.py`, frozen dataclasses)

- `StrengthRule`: `min_touches`, `max_age_sessions`, `min_gap_sessions`, `break_margin_pct`, `rejection_sessions`, `rejection_min_atr`, `atr_sessions`. Counts are `int`, the other two `Decimal`.
- `Touch`: `position` (index of its bar), `kind` (`high`, `low`), `price`.
- `StrengthReason` (stored as text): `too_few_touches`, `too_old`, `rejection_unknown`, `weak_rejection`.
- `CountedTouch`: `session` (date), `rejection?` (`None` = unknown).
- `ZoneAssessment`: `last_break?` (date), `counted` (counted touches, oldest first), `typical_rejection?`, `reasons` (in the order above).

Rules checked by the constructors:

- reasons are unique and in order;
- `rejection_unknown` never comes with `too_few_touches` or `weak_rejection`;
- `weak_rejection` needs a typical rejection;
- no counted touch is on or before the last break;
- a rejection is finite.

Entry point: `assess_zone(rule, bottom, top, touches, bars) -> ZoneAssessment`. `bars` are the bars the zones were found in, oldest first; the newest is the as-of session.

`bars` have their high and low: `compute_structure` already gives no zones when one is missing.

## Changed values (`domain/technicals.py`)

- `true_range(before, bar) -> Decimal` (new, public): the formula of REQ-005, taken out of `atr`, which now calls it.

## Changed values (`domain/structure.py`)

- `StructureParameters`: five more fields, `strong_min_gap_sessions`, `strong_break_margin_pct`, `strong_rejection_sessions`, `strong_rejection_min_atr`, `strong_atr_sessions`. Each is `None` only in a row stored under the rule of spec 021 (research R3). The fields have no default; only the store's reader passes `None`, for keys the row lacks. `strength_rule()` gives the `StrengthRule`, or raises when one is `None`.
- `PriceZone`: `assessment?`. When present, `strength` is `strong` exactly when it has no reasons. `None` only for a zone stored under the old rule, or made up by a test.
- `structure_parameters_key`: leaves out `None` fields.

## Stored content (table `structure_results`, no migration)

A zone in `content` gains one key:

```json
"assessment": {
  "last_break": "2026-10-14",
  "counted": [
    {"session": "2026-10-30", "rejection": "2.5"},
    {"session": "2026-12-08", "rejection": null}
  ],
  "typical_rejection": null,
  "reasons": ["too_few_touches"]
}
```

`parameters` gains the five values. A row without `assessment` or without these parameters reads as an old result.
