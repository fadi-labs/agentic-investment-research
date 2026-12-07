# 07 Broker import

Portfolio data comes from the files a broker lets the user export. Every broker is described by a **mapping file** that turns its export into one **canonical model**. The importer is generic; adding a broker means adding a mapping file, a synthetic sample and its test. Code is written only for formats a mapping cannot describe. See ADR-0011.

Formats below were inspected from real samples on 2026-12-04. No real values are recorded here. Test fixtures must be synthetic.

## Canonical model

Every import produces rows of two kinds. Amounts always carry their currency; nothing is converted at import time.

**Holding row** (from a holdings export)

| Field | Required | Notes |
| --- | --- | --- |
| `account_ref` | yes | Hashed on read; never stored or logged in clear |
| `name` | yes | As the broker shows it |
| `isin` | no | Blank allowed; resolved later (FR-006) |
| `ticker`, `exchange` | no | Hints for instrument resolution |
| `currency` | yes | Trading currency |
| `quantity` | yes | |
| `avg_cost` | yes | Average purchase price per share, in `currency` |
| `last_price` | no | Used for reconciliation and as the last-resort price |
| `as_of` | no | If the export has no date: file time, confirmed by the user |

**Transaction row** (from a transactions export)

| Field | Required | Notes |
| --- | --- | --- |
| `broker_txn_id` | no | Used for de-duplication when present |
| `account_ref` | yes | Hashed on read |
| `trade_date` | yes | |
| `settle_date`, `booking_date` | no | |
| `type` | yes | One of the canonical types below |
| `isin`, `ticker`, `name` | no | At least one, except for cash-only types |
| `quantity`, `price` | no | Required for buy, sell and split |
| `amount` | yes | Signed: negative leaves the account, positive enters it |
| `fees` | no | Total fees; brokerage separately if the broker gives it |
| `fx_rate` | no | As the broker reports it; direction set in the mapping |
| `cost_basis`, `realised_result` | no | Broker's figures, kept for reconciliation |
| `cancelled_on` | no | Set means a reversal |
| `text` | no | Free text, kept locally, never sent to a model |

Each amount field has a matching currency field (`amount_currency`, `price_currency`, `fees_currency`, and so on).

**Canonical transaction types:** buy, sell, dividend, interest, fee, tax_withheld, deposit, withdrawal, transfer_in, transfer_out, split, corporate_action, unclassified. A broker type that the mapping does not list is imported as `unclassified` with a warning, never dropped.

## Mapping files

One file per broker in `config/brokers/<broker>.yaml` (folder set by `brokers.mappings_folder`). A mapping has one section per export kind (`holdings`, `transactions`). Mappings are validated at start-up (FR-008); an invalid mapping stops the app with a clear message.

| Key | Meaning |
| --- | --- |
| `broker`, `version` | Identity and version; the version is stored with every import |
| `<kind>.detect` | How to recognise the file: required header names (header signature), optional file-name pattern |
| `<kind>.encoding` | `auto`, `utf-8` or `utf-16`; `auto` reads the byte-order mark |
| `<kind>.separator` | For example tab, `;` or `,` |
| `<kind>.decimal`, `<kind>.thousands` | Number style, for example `,` and `.` |
| `<kind>.date_format` | For example ISO or `%d-%m-%Y` |
| `<kind>.header_row` | Row number of the header; rows before it are skipped |
| `<kind>.columns` | Canonical field to source column, by name or by position (needed where a name repeats) |
| `<kind>.currency_of` | Which currency column belongs to which amount column |
| `<kind>.types` | Broker transaction type to canonical type, for example `KØBT: buy` |
| `<kind>.signs` | Sign rules, for example "sell quantity is positive in the file and stored negative" |
| `<kind>.fx_direction` | Whether `fx_rate` is quote-per-base or base-per-quote |
| `<kind>.dedup` | `broker_txn_id`, or a list of fingerprint fields when the broker has no id (plus the row's occurrence number for identical rows) |
| `<kind>.cancellation` | Column that marks a cancelled row |
| `<kind>.sensitive` | Columns to hash (account numbers) or drop on read |

Illustrative sketch (exact keys are fixed in the Phase 2 spec):

```yaml
broker: nordnet
version: 1
transactions:
  detect: {headers: [Id, Bogføringsdag, Handelsdag, Transaktionstype]}
  encoding: auto
  separator: "\t"
  decimal: ","
  date_format: iso
  columns:
    broker_txn_id: Id
    trade_date: Handelsdag
    type: Transaktionstype
    isin: ISIN
    quantity: Antal
    price: Kurs
    amount: "Beløb"
    amount_currency: {position: 14}   # 0-based; "Valuta" repeats
  types: {KØBT: buy, SOLGT: sell, UDBYTTE: dividend}
  dedup: broker_txn_id
  cancellation: Makuleringsdato
  sensitive: {hash: [Depot]}
```

## Adding a broker

1. Get a real export and inspect its format locally; never commit it.
2. Write `config/brokers/<broker>.yaml`.
3. Create a synthetic sample with the same headers and format in `tests/fixtures/synthetic/brokers/<broker>/`, with the expected canonical rows.
4. The mapping contract test imports the sample and compares the result; start-up validation passes.
5. Only if the format cannot be described by a mapping (for example PDF, spreadsheets with merged cells, or an API), write a code adapter in `infrastructure/brokers/adapters/` that produces the same canonical rows.

## Getting exports in

- **Import folder** (`brokers.import_folder`): the user saves exports there. The folder is checked at the start of every scheduled run and by the `import` command (FR-009). The broker and kind are found from the header signature.
- **Processed and failed:** imported files move to `processed/`; files that match no mapping or fail validation move to `failed/` with an error report. Both are local and git-ignored, and are removed after `retention.imports_days`.
- **Watcher (optional):** with `brokers.watch_folder` on, a file is imported as soon as it lands while the app is running (FR-084).
- **Overlapping exports:** exporting a period that overlaps the last one is fine; rows already stored are skipped (FR-005).
- **Stale portfolio:** the digest and `status` warn when the last import is older than `brokers.stale_after_days` (FR-066). Between imports, holdings are valued with fresh market prices; only quantity changes wait for the next export.

## Why files, not broker APIs

- Nordnet's External API is closed to new subscribers, and existing users pay from 1,290 SEK a month ([Nordnet FAQ](https://www.nordnet.se/faq/handel-vardepapper/handelsapplikationer/kan-jag-automatisera-min-handel-via-nordnet-external-api), checked 2026-12-04).
- Unofficial APIs and scraping need the user's login and break broker terms; they are not used.
- If a broker offers an official, affordable, read-only API later, it becomes a code adapter that produces canonical rows.

## Nordnet (first mapping)

### Holdings overview ("Depotoversigt")

- File extension `.csv`, but encoding is **UTF-16** with BOM, **tab-separated**, Danish decimal commas.
- Columns: `Navn` (name), `Valuta` (currency), `Antal` (quantity), `GAK/gns. kurs` (average purchase price), `I dag %` (today's change), `Seneste kurs` (last price), `Belåningsværdi DKK` (collateral value), `Værdi DKK` (value), `Afkast` (return %), `Afkast DKK` (return), `ISIN`, `Market`.
- Gaps: no snapshot date (use file time and ask for confirmation), no cash, no account type, ISIN can be blank (seen for a US-listed stock).
- `Valuta` is the trading currency, not the fund's base currency.

### Transactions export

- Tab-separated, UTF-8 in the sample, Danish decimal commas, ISO dates.
- Columns (in order): `Id`, `Bogføringsdag` (booking date), `Handelsdag` (trade date), `Valørdag` (settlement date), `Depot` (account number), `Transaktionstype`, `Værdipapirer` (ticker), `ISIN`, `Antal`, `Kurs`, `Rente`, `Samlede afgifter` (total fees), `Valuta`, `Beløb` (amount), `Valuta`, `Indkøbsværdi` (purchase value), `Valuta`, `Resultat` (realised result), `Valuta`, `Totalt antal` (position after), `Saldo` (cash balance), `Vekslingskurs` (FX rate), `Transaktionstekst`, `Makuleringsdato` (cancellation date), `Notanummer`, `Verifikationsnummer`, `Kurtage` (brokerage), `Valuta`, `Middelkurs`, `Oprindelig rente`.
- **`Valuta` appears six times**: the mapping binds columns by position, each currency column to the amount before it.
- Transaction types seen: `KØBT` (buy), `SOLGT` (sell), `UDBYTTE` (dividend). Expect others (deposits, withdrawals, fees, corporate actions); unknown types are imported as `unclassified` with a warning.
- `Makuleringsdato` set means the transaction was cancelled; handle as reversal.
- `Depot` (account number) is hashed on read and never logged or sent to a model.
- Dividend withholding tax is not visible in the sample; check a full export.

## Instrument mapping rules (all brokers)

- Instrument identity: ISIN + exchange (+ currency). Ticker is a hint only.
- Fill missing ISINs in holdings from the transactions file by name or ticker; otherwise flag for manual mapping in `config/instrument_overrides.yaml`.
- Transactions are the source of truth for cost basis and realised results; the holdings file is used for reconciliation and last prices.
