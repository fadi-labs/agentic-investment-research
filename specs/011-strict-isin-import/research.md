# Research: ISIN required on import

Decisions behind [plan.md](plan.md). Each answers a question the spec leaves to design.

## R1. Where the check runs: a read pass before any storing

- **Decision**: `import_exports` reads, recognises and parses every file first (steps 1 to 7 of today's `_handle`: size, header, account, hash, duplicate, rows, other account), keeping each parsed file in memory. Then it finds the ISIN gaps of all parsed files at once, holds back the files with gaps, and stores the rest one by one as today. The snapshot date question for a holdings export is asked only after the check, so a file that will be held is never asked about.
- **Rationale**: REQ-001 needs every file of the batch read before any is stored, so that a transactions file in the same batch can fill a holdings ISIN. Splitting today's `_handle` into `_read` (no writes, except recording a duplicate) and `_store` keeps each file's unit of work as it is (spec 009 research R4).
- **Alternatives**: store transactions files first, then check holdings against the database. Rejected: it makes the order of files decide the result, and a refused transactions file would already be stored. Re-reading files in a second pass: rejected, a file may change between reads (spec 009 edge case).
- **Memory**: one investor's exports are a few megabytes, capped by `brokers.max_file_mb` each; holding them for one run is fine.

## R2. Which rows have an ISIN gap

- **Decision**: a pure function `isin_gaps` in `domain/instruments.py`:
  - **Transactions**: a row whose canonical type is in `MUST_CARRY_ISIN = {buy, sell, dividend, split, corporate_action}` (`# not a setting: brd/07 rule`), without a valid ISIN, and with no override that matches it by name or ticker and sets `isin`.
  - **Holdings**: a row without a valid ISIN, with no override matching it by name or ticker that sets `isin`, and for which `fill_isin` (spec 010 REQ-005) over the same broker's fill candidates gives no single ISIN. The candidates are the account's stored transactions plus the rows of the batch's transactions files of that broker that will be stored (R4).
  - Reasons: `missing_isin`, `invalid_isin`, `ambiguous_isin` (two or more ISINs fit).
- **Rationale**: reuses spec 010's `isin_is_valid`, `match_text`, `fill_isin` and override matching, so import and resolution agree on what "has an ISIN" means. The type set is the one brd/07 already requires an ISIN, ticker or name for; it is a domain rule, not a business value, like spec 010's `stock`/`etf` vocabulary.
- **Why not spec 010's "needs an instrument" definition**: it also counts any row carrying a ticker or name, so a fee or interest row with a text would block. The maintainer asked that cash rows never block (spec User Story 2, scenario 5).
- **Alternatives**: a list of exempt types in settings. Rejected: the exemption follows the canonical types, which are code (spec 008), and a setting would let a mistake block every import.

## R3. A refused file is held, not failed

- **Decision**: a new `HeldReason.ISIN_GAPS`. The file stays in the import folder, nothing is recorded in `import_files`, and `FileOutcome` carries the gaps (`isin_gaps: tuple[IsinGap, ...]`). `ImportSummary.succeeded` is already false for a held file, so the exit code is 1.
- **Rationale**: spec 009 holds files for setup problems that the investor fixes outside the file (no account, no date, another account); an ISIN gap is the same kind of problem, fixed in the settings. `failed/` is for files that are wrong themselves.
- **Alternatives**: record a `held` import record. Rejected: spec 009 holds without recording, and a record would need a new status.

## R4. Which transactions fill a holdings ISIN in the batch

- **Decision**: the fill uses stored transactions of the broker's account plus the rows of transactions files in the same batch that are going to be stored: parsed without errors, not a duplicate, not held for any reason, including their own ISIN gaps. A held transactions file fills nothing (spec edge case).
- **Rationale**: a holding must never be accepted on the strength of rows that are not stored, or the holding would lose its ISIN on the next resolution.
- **Order**: transactions gaps are found first, then holdings gaps with the accepted transactions. One pass, no fixed point needed: a holding never unblocks a transaction.

## R5. Loading the stored fill candidates

- **Decision**: a new `LedgerSession.fill_candidates(account) -> tuple[FillCandidate, ...]` returning name, ticker, ISIN and price currency of the account's stored transactions that have a valid ISIN. Loaded once per broker per run, only when a holdings file of that broker has a row without a valid ISIN.
- **Rationale**: the fill needs only these four fields; the instruments store (spec 010) loads more and belongs to resolution.

## R6. The overrides reach the import

- **Decision**: `import_exports` receives the overrides as `tuple[OverrideEntry, ...]` (spec 010's domain type, built by `ResolutionConfig.from_settings`), not the settings object. The CLI receives the overrides file to name from `StatusFiles` (spec 010), so the import message and `status` name the same file.
- **Rationale**: principle IV, the domain gets values; one source of the file name.

## R7. The suggested override

- **Decision**: reuse spec 010's `suggest_override` with the gap's name, ticker and currency: `{match: {name: …}, isin: <ISIN>}` when the row has a name, else `{match: {ticker: …}, isin: <ISIN>}`. A holding row whose market is not in the mapping also gets `exchange: <MIC>`, as in `status`. A row with neither name nor ticker gets the hint `nothing to match an override on: no name and no ticker`, as in `status`; it can never be imported. That should not happen: brd/07 requires an ISIN, ticker or name on a buy, sell, dividend, split or corporate action, and on every holding row a name. The tasks confirm the parser enforces both; if it does not, the row is refused with that hint, which is the safe side.
- **Grouping**: gaps of one file are grouped by broker name, ticker and currency (as matching text), with the row count, as in `status` (spec 010 R11).

## R8. Lookup links as a setting

- **Decision**: `brokers.lookup_links`, a list of `{label, url}`. `label`: 1 to 80 characters of plain text; `url`: an absolute `https://` address. Shipped defaults:

  | Label | Address |
  | --- | --- |
  | `Nasdaq-listed US symbols (no ISINs)` | `https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt` |
  | `Other US-listed symbols (no ISINs)` | `https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt` |
  | `ESMA register of instruments (ISINs, EU and Denmark)` | `https://registers.esma.europa.eu/publication/searchRegister?core=esma_registers_firds` |
  | `Nasdaq Nordic shares` | `https://www.nasdaqomxnordic.com/shares` |
  | `Xetra instrument lists` | `https://www.xetra.com/xetra-en/instruments` |

  The last three addresses are to be confirmed by the maintainer in a browser before approval (open input); a wrong address is a settings change, not code.
- **Rationale**: principle IV and the maintainer's request. `brokers` holds the import settings. The links are public addresses, not personal data, so they are not hidden in messages.
- **Version**: settings version 8 (spec 002: a setting is added). If spec 010's unreleased version 7 is still unmerged when this slice starts, this slice still takes 8, because 010 is merged first.

## R9. Logs and traces

- **Decision**: the existing per-file event `import_file_held` (outcome `failed`) is kept; one new integer count field `isin_gaps` (0 to 1,000,000, the spec 010 count-field mechanism) is added to it and to the import span as the total of gaps. No name, ticker, ISIN, file name or account reference.
- **Rationale**: REQ-007; the count mechanism already guards against text.

## R10. Tests and samples

- **Decision**: the shared synthetic samples keep their gaps (Nordnet holdings' US stock without ISIN, the `SYNSP` corporate action, the invalid ISIN), so they now trip the check. Tests that import them as part of other behaviour add the sample overrides through one shared fixture (`SAMPLE_OVERRIDES`, extending spec 010's `SC001_OVERRIDES`). New samples are added only where a kind of gap is missing (`ambiguous_isin` in the same batch).
- **Rationale**: REQ-009; the samples stay the single source of planted cases.

## R11. No ADR needed

The change follows ADR-0005 (no guessing; deterministic rules) and spec 009's holding of files. It changes no storage, dependency or model access.
