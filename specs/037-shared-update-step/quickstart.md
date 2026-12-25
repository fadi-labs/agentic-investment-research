# Quickstart: Shared Update Step

## Automated

```bash
uv run pytest tests/unit
uv run pytest tests/integration/<the new update step file>   # needs Docker or PostgreSQL
```

Plus the fast checks of `CLAUDE.md`.

Scenarios that must be covered with a frozen clock and recorded answers:

| Scenario | Expected |
| --- | --- |
| New file, one holding, one watchlist instrument | File first, then every kind stored for both |
| Run twice | Second run stores 0 items |
| Clock moved 20 days, look-back 14 | 6 days listed under `Not checked` |
| US watchlist entry with a `ticker`, never held | Its filings and news are fetched |
| News fails, then succeeds | Others unaffected; second run asks from the earlier success |
| News budget for one request | The holding is asked, the watchlist instrument is not |
| Watchlist instrument added | It looks back the full period, no gap |

## By the maintainer

Agents never run the app against real data. After the merge, run `uv run agentic-investment-research import` twice and share only the period lines and counts. The first run can take long: filings go back `evidence.lookback_days`.
