# Contract: the SEC part of `scripts/smoke_providers.py`

Run by the maintainer only: `uv run --env-file .env python scripts/smoke_providers.py --live`. Never by pytest or CI (a test already checks that the script refuses without `--live`, as for the price providers).

- **Without** `AIR_PROVIDERS__SEC_EDGAR_CONTACT`: prints "SEC EDGAR skipped: no contact set" and sends nothing (US6-3).
- **With** it: matches one fixed public company by ticker (written in the script, not read from settings, holdings or the watchlist), fetches its filings of the last 30 days through the real transport and the adapter's own parsers, reads the main document of the newest one (size and plain-text length only), and reads company facts. It prints a Markdown block for `docs/brd/05-data-sources.md`: date, whether each step parsed, the number of filings and figures found, the oldest filing and fact date seen, the User-Agent form (with the contact shown as `<contact>`), and the request rate used.
- **Rate**: it sends its requests through `send_with_retries` with the configured limit, then once at a higher rate only if the maintainer passes `--probe-rate N`; the default makes no probe, so a first run cannot upset the SEC.
- **Output rule**: the contact, the address and any body text are never printed; only counts, dates and the fixed listing.
- **Maintainer's reading** (not code): the fair-access policy is read on the SEC site, and brd/05 records its date and the confirmed rate (REQ-022). If the confirmed rate differs from 5 a second, `config/providers.yaml` changes with it. The same run is the check of every **[confirm]** item in research and `contracts/sec-edgar.md`; a difference becomes a fix to the adapter and the recordings before the slice is done.
