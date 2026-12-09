# ADR-0011: Broker import through declarative mapping files

- Status: Accepted (2026-12-04); amended by ADR-0018 (no file watcher)
- Context: The product starts with Nordnet but must support more brokers. Each broker exports holdings and transactions in its own format: different encodings, separators, number and date styles, column names (sometimes repeated, such as Nordnet's five `Valuta` columns) and transaction type names. Official broker APIs are not a practical source: Nordnet's External API is closed to new subscribers and costs from 1,290 SEK a month for existing users (checked 2026-12-04), and unofficial APIs need the user's login and break broker terms.

## Decision

- Portfolio data enters through **files the user exports** and saves in the import folder.
- One **canonical model** for holdings and transactions (brd/07-broker-import.md), with canonical transaction types.
- Each broker is a **mapping file** in `config/brokers/<broker>.yaml`: header signature, encoding, separator, number and date style, column map by name or position, currency binding, transaction-type map, sign and FX rules, de-duplication key, sensitive columns.
- One **generic importer** reads any export through its mapping. A **code adapter** is written only for formats a mapping cannot describe (for example PDF, spreadsheets with merged cells, or an official API); it produces the same canonical rows.
- Every mapping ships with a **synthetic sample and a contract test**; all mappings are validated at start-up.
- Nordnet is the first mapping.

## Alternatives considered

- **One code adapter per broker:** works, but every broker needs code, tests and a release; format changes need a code fix. Kept only as the fallback for unusual formats.
- **Broker APIs:** not available or not affordable for retail users of the first broker; unofficial APIs are excluded for security and terms reasons. An official, affordable, read-only API can be added later as an adapter.
- **Paid aggregation services:** add cost, a third party holding account access, and data outside the user's control; against the self-hosted, privacy-first design.

## Consequences

- Adding a broker is a configuration change plus a synthetic sample and test; no code change for delimited text exports.
- The mapping schema must be expressive enough for common export quirks; anything beyond it goes to an adapter rather than growing the schema without limit.
- Imports depend on the user exporting files; the stale-portfolio warning (FR-066), the import-folder check on every run (FR-009) and the optional watcher (FR-084) keep this light.
- A broker changing its export format breaks only its mapping, which start-up validation and the header signature detect.
