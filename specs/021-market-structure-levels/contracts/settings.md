# Contract: settings and logs

## `config/technicals.yaml`

```yaml
structure:
  min_sessions: 60
  swing: {left_bars: 5, right_bars: 5, equal_tolerance_pct: 1.0}
  state: {swing_comparisons: 1}
  range: {min_touches: 2, min_width_pct: 3.0}
  zones:
    width_pct: 1.5
    min_touches: 2
    strong: {min_touches: 3, max_age_sessions: 120}
```

The meaning of each key is in spec REQ-002. `SETTINGS_VERSION` goes from 12 to 13.

> Spec 032 (zone strength) adds five keys to `zones.strong` and replaces the strength rule of REQ-008: see `specs/032-zone-strength/contracts/settings.md`. The two keys above keep their names; `min_touches` now counts separate touches and `max_age_sessions` the newest touch since the last break.

## Start-up checks (REQ-003)

- Counts are at least 1; `range.min_touches`, `zones.min_touches` and `zones.strong.min_touches` at least 2.
- Percentages are not negative.
- `min_sessions` is at least `left_bars + right_bars + 1` and at most `history_days`.
- `zones.strong.min_touches` is at least `zones.min_touches`.

The message names the keys and no values, in the loader's format.

## Logs

New event `structure_computed`, one per source and update, with the existing fields `provider`, `computed`, `unavailable`, `already_stored`, `failed` and `duration_ms`. No new log field, so `logging.yaml` does not change.
