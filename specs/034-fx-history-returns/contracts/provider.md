# Contract: FX history

Port additions on `FxProvider`:

- `history(currency, base, first, last) -> ProviderRequest`
- `parse_history(response, currency, base, first, last, today) -> RateSeriesResult`: rates by date, or one reason. All or nothing.

Frankfurter:

```text
GET /v1/2025-01-01..2025-12-31?base=USD&symbols=DKK
{"amount":1.0,"base":"USD","start_date":"2024-12-31","end_date":"2025-12-31",
 "rates":{"2024-12-31":{"DKK":7.1786},"2025-01-02":{"DKK":7.2263}}}
```

(Values in recordings are synthetic.)

Contract tests, on hand-written recordings (ADR-0023): a full year; a current year; an earlier first date within 14 days (accepted); wrong base, non-positive rate, date after today or the range, date too early, empty `rates`, not JSON (all `invalid_response`).

Requests go through the existing send path: rate limit, timeout and retries of `providers.frankfurter`. A limit that binds leaves the year due for the next run.
