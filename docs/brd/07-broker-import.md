# 07 Broker import

Portfolio data comes from the files a broker lets the user export. Every broker is described by a **mapping file** that turns its export into one **canonical model**. The importer is generic; adding a broker means adding a mapping file, a synthetic sample and its test. Code is written only for formats a mapping cannot describe. See ADR-0011.

Formats below were inspected from real samples on 2026-12-04. No real values are recorded here. Test fixtures must be synthetic.

## Canonical model

Every import produces rows of two kinds. Amounts always carry their currency; nothing is converted at import time. Every number is an exact decimal read from its text, never a binary floating-point number.

**Holding row** (from a holdings export)

| Field | Required | Notes |
| --- | --- | --- |
| `account_ref` | no | Keyed hash of the account number; never stored or logged in clear. Empty when the export has no account column, as Nordnet's holdings export: the file then belongs to the broker's one account |
| `name` | yes | As the broker shows it |
| `isin` | no | Blank allowed; resolved later (FR-006) |
| `ticker`, `exchange` | no | Hints for instrument resolution; `exchange` is the broker's text |
| `currency` | yes | Trading currency, also the currency of `avg_cost` and `last_price` |
| `quantity` | yes | |
| `avg_cost` | yes | Average purchase price per share, in `currency` |
| `last_price` | no | Used for reconciliation and as the last-resort price |
| `as_of` | no | If the export has no date: file time, confirmed by the user |

**Transaction row** (from a transactions export)

| Field | Required | Notes |
| --- | --- | --- |
| `broker_txn_id` | no | The broker's id for the row |
| `account_ref` | no | Keyed hash of the account number, as for holdings |
| `trade_date` | yes | |
| `settle_date`, `booking_date` | no | |
| `type` | yes | One of the canonical types below |
| `reversal` | yes | Set when the row cancels an earlier row of its type (for example Nordnet's `Annulleret køb`) |
| `isin`, `ticker`, `name` | no | At least one for buy, sell, dividend, split and corporate_action |
| `quantity`, `price` | no | Required for buy, sell and split |
| `amount` | yes | Signed: negative leaves the account, positive enters it |
| `fees` | no | Total fees |
| `brokerage` | no | Brokerage, where the broker gives it separately |
| `fx_rate` | no | As the broker reports it, never converted |
| `fx_direction` | no | Set with `fx_rate`, from the mapping: `amount_per_price` (units of the amount's currency for one unit of the price's currency) or `price_per_amount` |
| `cost_basis`, `realised_result` | no | Broker's figures, kept for reconciliation |
| `cancelled_on` | no | Date the broker cancelled the row |
| `pair_ref` | no | The values of the mapping's `cancellation.pair_on` columns, shared by a row and its cancellation; paired in slice 6 |
| `dedup_key` | yes | `<broker>:id:<broker_txn_id>`, or `<broker>:fp:<SHA-256 of the fingerprint fields>:<occurrence number among identical rows of the file>` |
| `text` | no | Free text, kept locally, never sent to a model |

Each amount carries its currency, from its own currency field: `amount_currency`, `price_currency`, `fees_currency`, `brokerage_currency`, `cost_basis_currency` and `realised_result_currency` (the mapping's `currency_of` says which field holds the currency of which amount).

**Canonical transaction types:** buy, sell, dividend, interest, fee, tax_withheld, deposit, withdrawal, transfer_in, transfer_out, split, corporate_action, unclassified. Broker types match the mapping regardless of case and surrounding spaces. A broker type that the mapping does not list is imported as `unclassified` with a warning, never dropped.

**Errors:** a row that cannot be read gives an error with the export kind, the row number (counting every line of the file from 1) and the column, never the cell's content. A file with any error gives no rows. Logs and traces hold only the broker, kind, mapping version and counts.

## Mapping files

One file per broker in `config/brokers/<broker>.yaml` (folder set by `brokers.mappings_folder`), or the user's own in `config/local/brokers/`. A mapping has one section per export kind (`holdings`, `transactions`). Mappings are validated at start-up (FR-008); an invalid mapping stops the app with a message naming the file and key. The exact keys and what they accept are in [brd/08](08-configuration.md#broker-mapping-files-configbrokersbrokeryaml) and `specs/008-broker-mapping-files/spec.md`.

| Key | Meaning |
| --- | --- |
| `broker`, `version` | Identity and version; the version is stored with every import |
| `<kind>.detect` | How to recognise the file: `headers` (header signature), optional `file_name` pattern |
| `<kind>.encoding` | `auto`, `utf-8` or `utf-16`; `auto` reads the byte-order mark |
| `<kind>.separator` | Tab, `;`, `,` or `\|` |
| `<kind>.decimal`, `<kind>.thousands` | Number style, for example `,` and `.` |
| `<kind>.date_format` | `iso`, or a pattern such as `%d-%m-%Y` |
| `<kind>.header_row` | Row number of the header, from 1; rows before it are skipped |
| `<kind>.columns` | Canonical field to source column, by name or as `{position, header}` where a name repeats (positions from 1) |
| `<kind>.currency_of` | The currency field of each amount field |
| `<kind>.types` | Broker transaction type to canonical type, or `{type, reversal: true}` for a cancelling row |
| `<kind>.signs` | Sign rules per type and field: `as_is`, `negate`, `positive` or `negative` |
| `<kind>.fx_direction` | `amount_per_price` or `price_per_amount` |
| `<kind>.dedup` | `broker_txn_id`, or `{fingerprint: [fields]}` when the broker has no id (plus the row's occurrence number for identical rows) |
| `<kind>.cancellation` | `{pair_on: [columns]}`: the columns a row and its cancellation share |
| `<kind>.sensitive` | `{hash: [columns], drop: [columns]}`: columns hashed on read (account numbers) or never read |

Account numbers are replaced on read by an HMAC-SHA256 keyed hash, with the environment-only key `AIR_BROKERS__ACCOUNT_HASH_KEY` (brd/08). An unkeyed hash of a short number could be reversed by trying every number. Changing the key later makes the same account hash differently.

The Nordnet mapping, `config/brokers/nordnet.yaml`, is the worked example.

## Adding a broker

1. Get a real export and inspect its format locally; never commit it.
2. Write `config/brokers/<broker>.yaml`.
3. Create synthetic samples of each kind with the same headers and format in `tests/fixtures/synthetic/brokers/<broker>/`, with the expected canonical rows. The check `scripts/check_broker_signatures.py` refuses the header signature anywhere else (threat T5).
4. The mapping contract test (`tests/contract/test_broker_mappings.py`) parses each sample and compares the rows field by field; start-up validation passes. The made-up `examplebroker` in the fixtures shows a second format.
5. Only if the format cannot be described by a mapping (for example PDF, spreadsheets with merged cells, or an API), write a code adapter in `infrastructure/brokers/adapters/` that produces the same canonical rows.

## Getting exports in

- **Import folder** (`brokers.import_folder`): the user saves exports there. The folder is checked by the `import` command and whenever `run`, `allocate` or `sell-check` starts (FR-009, FR-085). The broker and kind are found from the header signature.
- **Processed and failed:** imported files move to `processed/`; files that match no mapping or fail validation move to `failed/` with an error report. Both are local and git-ignored, and are removed after `retention.imports_days`.
- **Overlapping exports:** exporting a period that overlaps the last one is fine; rows already stored are skipped (FR-005).
- **Stale portfolio:** reports and `status` warn when the last import is older than `brokers.stale_after_days` (FR-066). Between imports, holdings are valued with fresh market prices; only quantity changes wait for the next export.

## Why files, not broker APIs

- Nordnet's External API is closed to new subscribers, and existing users pay from 1,290 SEK a month ([Nordnet FAQ](https://www.nordnet.se/faq/handel-vardepapper/handelsapplikationer/kan-jag-automatisera-min-handel-via-nordnet-external-api), checked 2026-12-04).
- Unofficial APIs and scraping need the user's login and break broker terms; they are not used.
- If a broker offers an official, affordable, read-only API later, it becomes a code adapter that produces canonical rows.

## Nordnet (first mapping)

### Holdings overview ("Depotoversigt")

- File extension `.csv`, but encoding is **UTF-16** with BOM, **tab-separated**, Danish decimal commas.
- Columns: `Navn` (name), `Valuta` (currency), `Antal` (quantity), `GAK/gns. kurs` (average purchase price), `I dag %` (today's change), `Seneste kurs` (last price), `Belåningsværdi DKK` (collateral value), `Værdi DKK` (value), `Afkast` (return %), `Afkast DKK` (return), `ISIN`, `Market`.
- Gaps: no snapshot date (use file time and ask for confirmation), no cash, no account column (so `account_ref` stays empty), no account type, ISIN can be blank (seen for a US-listed stock).
- Numbers use `.` as thousands separator, and the mapping detects the file by `Navn`, `GAK/gns. kurs`, `Seneste kurs`, `Belåningsværdi DKK` and `Market`.
- `Valuta` is the trading currency, not the fund's base currency.

### Transactions export

- Tab-separated, UTF-8 in the sample, Danish decimal commas with `.` as thousands separator, ISO dates.
- Columns (in order, 30): `Id`, `Bogføringsdag` (booking date), `Handelsdag` (trade date), `Valørdag` (settlement date), `Depot` (account number), `Transaktionstype`, `Værdipapirer` (ticker), `ISIN`, `Antal`, `Kurs`, `Rente`, `Samlede afgifter` (total fees), `Valuta`, `Beløb` (amount), `Valuta`, `Indkøbsværdi` (purchase value), `Valuta`, `Resultat` (realised result), `Valuta`, `Totalt antal` (position after), `Saldo` (cash balance), `Vekslingskurs` (FX rate), `Transaktionstekst`, `Makuleringsdato` (cancellation date), `Notanummer`, `Verifikationsnummer`, `Kurtage` (brokerage), `Valuta`, `Middelkurs`, `Oprindelig rente`.
- **`Valuta` appears five times** (positions 13, 15, 17, 19 and 28): the mapping binds each by position, as the currency of the amount before it (`fees`, `amount`, `cost_basis`, `realised_result`, `brokerage`). Fees, amount and brokerage are in DKK; `Indkøbsværdi` and `Resultat` are in the instrument's trading currency.
- `Kurs` has no `Valuta` of its own: the price takes the currency of the `Valuta` after `Resultat`, which holds the trading currency even on a sale.
- `Vekslingskurs` is DKK per unit of the instrument's currency (`fx_direction: amount_per_price`).
- `Antal` is positive on a sale in the file; the mapping's sign rule makes it negative.
- `Saldo` is dropped on read; `Rente`, `Totalt antal`, `Middelkurs` and `Oprindelig rente` are not read.
- Transaction types, matched regardless of case (the export writes `KØBT`, the type list `Købt`):

    | Nordnet type | Canonical type |
    | --- | --- |
    | Indsættelse, Indbetaling | deposit |
    | Hævning | withdrawal |
    | Købt | buy |
    | Solgt | sell |
    | Annulleret køb | buy, as a reversal |
    | Depotrente, Overbelåningsrente | interest |
    | Udbytte | dividend |
    | Udbytteskat | tax_withheld |
    | Fission indlæg | corporate_action |

    Any other type is imported as `unclassified` with a warning.
- A cancelled purchase: the original `KØBT` row has `Makuleringsdato` set; its `ANNULLERET KØB` partner has its own `Id`, the same `Notanummer` and `Verifikationsnummer`, a positive quantity, a later booking date and `Makuleringsdato` set. Both rows are kept, with the same `pair_ref`; slice 6 pairs them.
- `Depot` (account number) is replaced by its keyed hash on read and never logged or sent to a model.
- De-duplication uses `Id`.

## Instrument mapping rules (all brokers)

- Instrument identity: ISIN + exchange (+ currency). Ticker is a hint only.
- Fill missing ISINs in holdings from the transactions file by name or ticker; otherwise flag for manual mapping in `config/instrument_overrides.yaml`.
- Transactions are the source of truth for cost basis and realised results; the holdings file is used for reconciliation and last prices.
