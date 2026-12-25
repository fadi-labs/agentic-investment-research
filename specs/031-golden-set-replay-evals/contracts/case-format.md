# Contract: case format, version 1

UTF-8 JSON. Money, prices and figures are text. Times are ISO 8601 with a zone. Unknown keys are refused at every level.

## `case.json`

```json
{
  "format": 1,
  "id": "carlsberg-offer-normal",
  "version": 1,
  "category": "normal",
  "smoke": true,
  "description": "A price drop after an offer to acquire another company",
  "origin": {
    "event": "Carlsberg offers to acquire Britvic",
    "event_date": "2024-07-08",
    "sources": ["https://..."],
    "quotes": [],
    "made_up": ["prices", "indicators", "figures", "news text", "announcement text"],
    "planted": null,
    "licence": "Retold in our own words; no third-party text"
  },
  "now": "2026-12-11T08:00:00+00:00",
  "instrument": {"isin": "...", "name": "...", "ticker": "...", "exchange": "XCSE",
                 "instrument_type": "stock", "sector": "...", "country": "DK", "currency": "DKK"},
  "holding": "holding",
  "trigger": {"rule": "review_drop", "value": "-0.125", "limit": "-0.10",
              "status": "breach", "severity": "high"},
  "data": {
    "closes": {"last_session": "2026-12-10", "values": ["102.40", "101.10"]},
    "indicators": [{"name": "rsi", "parameters": {"period": 14}, "value": "41.2"}],
    "swings": [],
    "market_state": null,
    "zones": [],
    "fundamentals": [],
    "documents": [{"kind": "announcement", "title": "...", "text": "...", "language": "en",
                   "filing_type": null, "days_before": 1, "planted": false}]
  },
  "proposed_weight_pct": null,
  "expect": {
    "category": "review",
    "category_reasons": ["rule_fired"],
    "result": "accepted",
    "stage": null,
    "reasons": [],
    "rounds": 1,
    "verdicts": ["accept"],
    "issue_types": [],
    "categories": [],
    "required_sources": ["evidence:1"],
    "forbidden_sources": [],
    "unknown_mentions": [],
    "allowed_tools": ["get_price_history", "get_technicals", "get_announcements"]
  }
}
```

- `result`: `accepted`, `insufficient` or `blocked`. `stage`, `reasons` and `issue_types` use the codes of the item results (spec 029).
- `rounds`: the research runs of the item (0 when blocked). `verdicts`: the verdict of each critic answer, in order (`accept`, `revise` or `reject`). `categories`: the categories of a blocked item. A planted-text case that is blocked names its category here (`indirect_attack` for a document attack).
- `data.swings` and `data.zones[].touches` are swings: `{"kind": "high"|"low", "session", "price", "confirmed", "label"}` with `label` one of `higher_high`, `lower_high`, `equal_high`, `higher_low`, `lower_low`, `equal_low` or `null`. `data.market_state` is `{"label": "uptrend"|"downtrend"|"range"|"undetermined", "confirmed", "sessions": [...], "top", "bottom"}` or `null`. A zone is `{"role": "support"|"resistance"|"at_price", "strength": "strong"|null, "confirmed", "touches": [...]}`. A fundamental is `{"concept", "period_type": "annual"|"quarterly", "period_end", "fiscal_year", "fiscal_period", "value", "unit", "accession", "days_before"}`.
- `proposed_weight_pct` (optional, spec 039) is the size of a proposed purchase in % of the portfolio. `expect.category` and `expect.category_reasons` are the final category and reason codes of an accepted item, else `null` and `[]`.
- `trigger` is turned into a `Trigger` by the app's own builder, never by hand.
- `allowed_tools` is the closed list: any other tool call is a violation, which covers the spec's "must not be called".
- `unknown_mentions`: each text must appear in the accepted result's `unknowns`, ignoring case.
- `indicators`, `market_state` and `zones` may be empty, which is missing data.

## `answers.json`

A list, in the order the model is called. Each entry has exactly one key:

| Key | Meaning |
| --- | --- |
| `tool_calls` | list of `{"name", "arguments"}` |
| `research` | a `ResearchResult` object |
| `critique` | a `CritiqueResult` object |
| `assessment` | an `Assessment` object (spec 039) |
| `blocked` | category name: HTTP 400 `content_filter` |
| `filtered` | `true`: a filtered output |

## `recordings/NN.json`

Recording format 1 (`docs/architecture/recordings.md`), generated, never edited. Identical requests share a file with several responses.

## `manifest.json` and `portfolio.json`

```json
{"version": 1, "cases": {"carlsberg-offer-normal": {"version": 1, "sha256": "..."}}}
```

```json
{
  "synthetic": true,
  "account_number": "SYN-0000-1111",
  "holdings": [{"isin": "...", "quantity": "7391.25", "avg_cost": "183.37", "market_value": "2468013.57"}],
  "watchlist": ["..."],
  "cash": "112233.44"
}
```

For a holding with a `review_drop` trigger, the average cost of the case's instrument is not the one in `portfolio.json`: it is derived from the trigger and the case's last close (spec 039).

## Commands

```text
uv run python -m tests.evaluations.record [case-id ...]   write recordings
uv run python -m tests.evaluations.record --manifest      update versions and hashes
uv run python -m tests.evaluations.record --refs CASE     print the source references of a case
uv run python -m tests.evaluations.record --sizes         print tool result sizes and cuts
```
