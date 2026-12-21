# Research: Danish annual reports

Probes run 2026-12-21 on public companies (Novo Nordisk, DSV, Danske Bank), none taken from holdings. They show what these answers looked like that day, not a documented contract.

## R1 Source and addresses

- **Decision**: search `GET http://distribution.virk.dk/offentliggoerelser/_search` with `q=cvrNummer:<n> AND offentliggoerelsesTidspunkt:[first TO last]`, `size`, newest first. Files are at `http://regnskaber.virk.dk/...` as listed in each hit, gzip encoded.
- A hit has `_id`, `cvrNummer`, `offentliggoerelsesTidspunkt` (UTC), `omgoerelse`, `regnskab.regnskabsperiode`, and `dokumenter[]` with `dokumentUrl`, `dokumentMimeType`, `dokumentType`.
- No credential was needed. No rate limit is published; we use 2 requests a second.
- **Alternative**: filings.xbrl.org, not official (spec decision).

## R2 Plain HTTP

- HTTPS to both hosts timed out. **Decision**: these two hosts, and no other, are asked over HTTP. No key, contact or cookie is sent; redirects are not followed.
- Risks: a network observer sees the CVR numbers, and could change a report or a figure on the way. The content hash does not detect that.

## R3 Match

- **Decision**: `GET https://api.gleif.org/api/v1/lei-records?filter[isin]=<ISIN>`. Accept exactly one record with `jurisdiction` DK, `registeredAt.id` RA000170 and an 8-digit `registeredAs`. No record or a different register: `company_not_found`. Several: `ambiguous_company`.
- All three probes returned one record with these fields. RA000170 being the CVR register is inferred from them.
- Limit: no official figure found; we use 30 a minute. Terms: CC0 per a partial read; the maintainer reads them.

## R4 Which hits are reports

- **Decision**: a hit with a readable document of type `AARSRAPPORT` (annual), `HALVAARSRAPPORT` or `DELAARSRAPPORT` (interim). The `_ESEF` types never classify a hit: some 2021 interim hits carry `AARSRAPPORT_ESEF`.
- `omgoerelse: true` is a correction and is its own item. The item id is `_id`; `published_at` is `offentliggoerelsesTidspunkt`.

## R5 Figures

- **Decision**: read the hit's `_ESEF` XML if present, else the XML of its report type. Both are plain XBRL instances. The ESEF zip and the XHTML are not used for figures.
- ESEF files hold `ifrs-full` facts, identified by LEI. Pre-ESEF files of Novo and DSV (2019) also held `ifrs-full`. Danish GAAP files hold `fsa` facts.
- Consolidated: if any context has `ConsolidatedSoloDimension` = `ConsolidatedMember`, use only those; else only contexts with no dimension. Every other dimension is ignored.
- Values are full amounts; `decimals` is precision, not scale. `xsi:nil` is skipped.
- Annual periods: the report's own period, and each earlier period that ends the day before a kept one starts. Instants only at those ends.
- Interim periods: durations of 80 to 100 days, as the SEC adapter does (the current quarter and its comparative). Other lengths are year-to-date and are dropped. Instants only at the report's period end.

| Concept | Tags, first found wins |
| --- | --- |
| revenue | `ifrs-full:Revenue`, `fsa:Revenue` |
| net_income | `ifrs-full:ProfitLossAttributableToOwnersOfParent`, `ifrs-full:ProfitLoss`, `fsa:ProfitLoss` |
| operating_income | `ifrs-full:ProfitLossFromOperatingActivities`, `fsa:ProfitLossFromOrdinaryOperatingActivities` |
| diluted_eps | `ifrs-full:DilutedEarningsLossPerShare` |
| total_assets | `ifrs-full:Assets`, `fsa:Assets` |
| total_liabilities | `ifrs-full:Liabilities` (the `fsa` tag excludes provisions, so none) |
| stockholders_equity | `ifrs-full:EquityAttributableToOwnersOfParent`, `ifrs-full:Equity`, `fsa:Equity` |
| operating_cash_flow | `ifrs-full:CashFlowsFromUsedInOperatingActivities`, `fsa:CashFlowsFromUsedInOperatingActivities` |
| shares_outstanding | `ifrs-full:NumberOfSharesOutstanding` |

- A total used where the parent's share is not tagged includes minority interests; `source_tag` records which.
- Seen in a sample of 60 `fsa` files: `ProfitLoss`, `Assets`, `Equity`, `ProfitLossFromOrdinaryOperatingActivities`. **To verify**: `fsa:Revenue` and `fsa:CashFlowsFromUsedInOperatingActivities`.
- Units: `DKK`, `DKK/shares`, `shares`, which the research tools already read.

## R6 Document text and size

| XHTML, decompressed | Novo | DSV | Danske Bank (2024) |
| --- | --- | --- | --- |
| Size | 37 MB | 22 MB | 148 MB |

- **Decision**: `evidence.filing_document_max_mb` 64. A larger document is stored without text (`text_unavailable`), as the spec's edge case says. `evidence.filing_data_max_mb` 32 for XBRL; larger is `invalid_response`.
- A PDF or TIFF only report: stored without text, no figures.
- The text comes from a PDF conversion, so some words are split by spaces, and text kept as images is lost.

## R7 Port

- **Decision**: two optional protocols, so `SecEdgar` is untouched. `InstrumentLookup` (`lookup_request`, `parse_lookup`) and `FactsPerFiling` (`facts_of`).
- Figures are requested only for reports with none stored.
- `_send` takes rules and the blocked state from the request's provider, so a GLEIF limit does not stop SEC requests.
- An `isin` match is reused within the TTL whether or not a ticker exists; the ticker rule stays for `ticker` matches.
- No new reason code: a report without an XBRL file gives fundamentals `not_reported`; an unreadable file gives `invalid_response`.

## R8 Coverage

- Novo and DSV: tagged annual reports for 2020 to 2025 by ESEF.
- Danske Bank: PDF only for 2023 and earlier, tagged for 2024, and **no 2025 annual report in the index** on 2026-12-21. With a 400-day look-back a default run stores nothing for it. The cause is not known.

## R9 Interim reports

- **Decision** (maintainer, 2026-12-21): stored, with figures where tagged.
- Novo and DSV gave `_ESEF` XML for every 2026 interim. Their Q3 files hold three-month revenue, profit and EPS and period-end assets, equity and liabilities. Novo gives operating cash flow year-to-date only, so it has no quarterly value. Danske Bank's 2026 interims are PDF only.
- **To verify**: that half-year files also hold the three-month columns.
- No fourth quarter exists: the annual report covers the year.
