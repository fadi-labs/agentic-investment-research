# Data model: Market structure and technical levels

## Domain values (`domain/structure.py`, frozen dataclasses)

- `StructureParameters`: `min_sessions`, `left_bars`, `right_bars`, `equal_tolerance_pct`, `swing_comparisons`, `range_min_touches`, `range_min_width_pct`, `zone_width_pct`, `zone_min_touches`, `strong_min_touches`, `strong_max_age_sessions`. Counts are `int`, percentages `Decimal`. Spec 032 adds five more, `strong_min_gap_sessions`, `strong_break_margin_pct`, `strong_rejection_sessions`, `strong_rejection_min_atr` and `strong_atr_sessions`; they are `None` only in a result stored before it (`specs/032-zone-strength/data-model.md`).
- `SwingPoint`: `kind` (`high`, `low`), `session`, `price`, `confirmed` (date), `label?` (`higher_high`, `lower_high`, `equal_high`, `higher_low`, `lower_low`, `equal_low`). The first of each kind has no label.
- `MarketState`: `label` (`uptrend`, `downtrend`, `range`, `undetermined`), `confirmed?`, `sessions` (of the swings it rests on), `top?`, `bottom?` (range only). `undetermined` has no date and no sessions.
- `PriceZone`: `bottom`, `top`, `touches` (swing points; the count is their number), `role` (`support`, `resistance`, `at_price`), `strength?` (`strong`, by the rule of spec 032, which replaces REQ-008), `confirmed`, `assessment?` (spec 032: last break, counted touches, rejections, reasons).
- `StructureResult`: `kind` (`swings`, `market_state`, `zones`), `status`, `reason?`, `needed?`, `available?`, `content?`.

`ok` has content and no reason; `unavailable` has a reason and no content. An `ok` result may hold an empty list of swings or zones.

Reasons: `no_history`, `splits_pending`, `adjustment_off`, `insufficient_history` (with `needed`, `available`), `missing_high_low`, `insufficient_swings`.

Entry point: `compute_structure(parameters, bars, *, splits_pending, adjusted)` returns the three results. `bars` are oldest first, already cut and split-adjusted up to the as-of date.

## Table `structure_results` (migration `0006_structure_results`)

| Column | Type | Notes |
| --- | --- | --- |
| `id` | bigint identity | primary key |
| `instrument_id` | bigint | references `instruments` |
| `as_of` | date | |
| `kind` | text | checked against the three kinds |
| `status` | text | `ok` or `unavailable` |
| `reason` | text, null | checked against the reasons |
| `needed`, `available` | int, null | only with `insufficient_history` |
| `parameters` | jsonb | all eleven values |
| `parameters_key` | text | canonical JSON |
| `content` | jsonb, null | typed content, prices as strings |
| `source_series` | jsonb | `provider`, `adjustment`, `first`, `last`, `retrieved_at`, `split_list_id` |
| `series_key` | text | 64 hex characters |
| `computed_at` | timestamptz | |

- Unique: `instrument_id`, `as_of`, `kind`, `parameters_key`, `series_key`.
- Check: content is set exactly when `status = 'ok'`, reason exactly when `unavailable`.
- Index for the current result: `instrument_id`, `kind`, `parameters_key`, `as_of desc`, `computed_at desc`.
- Append-only: the trigger `market_data_append_only()` refuses update, delete and truncate.

## Port `StructureStore` (`application/structure.py`)

- `add_structure_results(rows) -> int`: how many were new.
- `current_structure(*, adjusted, parameters_key)`: per instrument and kind, among rows whose `source_series.adjustment` matches `adjusted` (`none` when off, else `split` or `pending`) and whose parameters key matches, the newest `as_of`, then the latest computed.
