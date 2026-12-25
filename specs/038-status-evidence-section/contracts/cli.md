# Contract: the section of `status` and `status.md`

In the terminal it follows the price sections and comes before reconciliation; in `status.md` it follows Market structure. Synthetic names.

```text
News, filings and announcements
  Filings
    Instrument    Source     State        Last fetched  History                        Reason
    Example Corp  sec_edgar  fetched      2026-12-25    12, 2025-11-20 to 2026-11-30
    Demo A/S      none       not covered  never         none                           no filings source
  Announcements
    Instrument    Source             State        Last fetched  History  Reason
    Example Corp  none               not covered  never         none     no announcements source
    Demo A/S      nasdaq_nordic_rss  old          2026-12-01    none     last fetched 24 days ago
  News
    Instrument    Source   State        Last fetched  History                          Reason
    Example Corp  finnhub  failed       2026-12-20    150, 2026-12-11 to 2026-12-20    timeout
    Demo A/S      finnhub  not covered  never         none                             market not served
```

- An ETF's filings row has the source `none`, the state `not covered` and the reason `funds have no company filings`.
- Holdings come first. Columns are as wide as their longest value.
- `never fetched` has the reason `run import`; an `off` row names the setting (`evidence.enabled_providers`, `providers.sec_edgar_contact` or the key's variable name).
- A history without any dated item reads as the count alone.
- No holdings and no watchlist: `  Nothing to show.`
- Failure: the heading and `  Could not be read.`
- `status.md` holds the same three tables as Markdown, each under its own subheading, with the values escaped as elsewhere in the report.
