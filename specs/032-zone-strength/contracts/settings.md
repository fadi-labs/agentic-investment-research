# Contract: settings

## `config/technicals.yaml`

```yaml
structure:
  zones:
    strong:
      min_touches: 3          # counted touches a strong zone needs
      max_age_sessions: 120   # the newest touch since the last break is at most this old
      min_gap_sessions: 10    # fewest sessions between two independent touches
      break_margin_pct: 1.0   # a close this far beyond the zone breaks it
      rejection_sessions: 10  # sessions after a touch in which the move away is measured
      rejection_min_atr: 2.0  # smallest typical move away, in ATR
      atr_sessions: 14        # sessions before a touch over which the ATR is averaged
```

The other `structure` keys do not change. `SETTINGS_VERSION` goes from 20 to 21.

A `config/local/technicals.yaml` that sets only the two existing keys still loads and takes the defaults for the rest.

## Start-up checks (REQ-002)

- `min_gap_sessions`, `rejection_sessions` and `atr_sessions` are at least 1.
- `break_margin_pct` is not negative.
- `rejection_min_atr` is above 0.
- The checks of spec 021 stay.

The message names the key and no value, in the loader's format.

## Logs

No new event or field. `structure_computed` keeps its counts (REQ-013).
