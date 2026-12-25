# Quickstart: News, Filings and Announcements in Status

All test input is synthetic.

## Run the tests

```bash
uv run pytest tests/unit -k "evidence_status"
uv run pytest tests/integration/test_evidence_status.py
```

## Scenarios

| Stored | Expected in `status` |
| --- | --- |
| A successful news fetch today | `fetched` with today's date |
| The same, then a failed one | `failed` with its reason, the earlier date kept |
| A success 20 days old, look-back 14 | `old` |
| A US instrument whose company was not found | filings `not fetched`, `company not found` |
| A Danish instrument | filings and news `not covered` |
| A provider removed from `evidence.enabled_providers` | `off`, history still shown |

`status --report` writes the same rows to `status.md`. No scenario sends a request.
