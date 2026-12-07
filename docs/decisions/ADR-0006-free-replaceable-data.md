# ADR-0006: Free data providers behind replaceable adapters

- Status: Accepted (2026-12-04)
- Decision: Start with free official APIs (see brd/05-data-sources.md). Each data need has a port; adapters declare coverage, freshness and rate limits; a router chooses per instrument. Unofficial scraping is not used.
- Consequences: Paid providers can replace free ones by adding an adapter. Free-tier limits constrain watchlist size until upgraded.
