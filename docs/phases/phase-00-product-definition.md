# Phase 0 completion record: product definition

- Completed: 2026-12-04
- Method: product definition sessions, risk review, provider and model research.

## Deliverables

| Deliverable | Where |
| --- | --- |
| Product vision and user journeys | brd/01-product-vision.md |
| Investment policy and assumptions | brd/02-investment-policy.md |
| Market and instrument scope | brd/01-product-vision.md, decision-log.md |
| Data-provider comparison and shortlist | brd/05-data-sources.md |
| Component/context diagram and repo structure | architecture/context.md |
| Threat model and NFRs | architecture/threat-model.md, brd/04-non-functional-requirements.md |
| ADRs | decisions/ |
| Phase-by-phase backlog | roadmap.md, brd/03-functional-requirements.md |

## Acceptance criteria

- [x] First useful journey described end to end (journey A).
- [x] Bounded instrument universe (holdings + 20 to 40 watchlist names).
- [x] Assumptions and open items documented (below).
- [x] No provider treated as production-ready before terms are checked (05-data-sources).
- [x] Architecture starts as a modular application (ADR-0001, ADR-0002).

## Open items carried into Phase 2

1. Read terms of use and test Copenhagen coverage for EODHD, Twelve Data, Finnhub and the Nasdaq Nordic RSS feeds.
2. Confirm the default narrow-ETF cap (15%).
3. Get a full Nordnet transactions export to see all transaction types, dividend withholding tax and cancellations.
4. Confirm EU Data Zone pricing for the chosen Foundry models. Only needed when switching to `eu_data_zone` (ADR-0017).
5. Provide a default example watchlist for the demo profile.

## Key risks still live

- Free-tier data limits (EODHD 20 calls/day) may force an early paid upgrade.
- No Danish fundamentals source approved for private storage and use; the Business Authority distribution terms remain to be checked.
- Short-term opportunity ideas are the weakest area for LLMs; kept paper-only.
