# 07 Broker import

Portfolio data comes from the files a broker lets the user export. Every broker is described by a **mapping file** that turns its export into one **canonical model**. The importer is generic; adding a broker means adding a mapping file, a synthetic sample and its test. Code is written only for formats a mapping cannot describe. See ADR-0011. The importer serves one broker and one account per installation (decision-log row 32).

Formats below were inspected from real samples on 2026-12-04. No real values are recorded here. Test fixtures must be synthetic.

## Canonical model

Every import produces rows of two kinds. Amounts always carry their currency; nothing is converted at import time. Every number is an exact decimal read from its text, never a binary floating-point number.

**Holding row** (from a holdings export)

| Field | Required | Notes |
| --- | --- | --- |
| `account_ref` | no | Keyed hash of the account number; never stored or logged in clear. Empty when the export has no account column, as Nordnet's holdings export: the file belongs to the one account |
| `name` | yes | As the broker shows it |
| `isin` | no | Blank allowed; filled or flagged by instrument resolution (below, FR-006) |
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
| `isin`, `ticker`, `name` | no | At least one for buy, sell, dividend, split and corporate_action. At import, those five types must also carry a valid ISIN or be given one by an override (the ISIN requirement, below) |
| `quantity`, `price` | no | Required for buy, sell and split |
| `amount` | yes | Signed: negative leaves the account, positive enters it |
| `fees` | no | Total fees |
| `brokerage` | no | Brokerage, where the broker gives it separately |
| `fx_rate` | no | As the broker reports it, never converted |
| `fx_direction` | no | Set with `fx_rate`, from the mapping: `amount_per_price` (units of the amount's currency for one unit of the price's currency) or `price_per_amount` |
| `cost_basis`, `realised_result` | no | Broker's figures, kept for reconciliation |
| `cancelled_on` | no | Date the broker cancelled the row |
| `pair_ref` | no | The values of the mapping's `cancellation.pair_on` columns, shared by a row and its cancellation; paired by the ledger rebuild (spec 015): an original and a reversal of the same type and `pair_ref` cancel each other in the positions and keep their cash |
| `dedup_key` | yes | `<broker>:id:<broker_txn_id>`, or `<broker>:fp:<SHA-256 of the fingerprint fields>:<occurrence number among identical rows of the file>` |
| `text` | no | Free text, kept locally, never sent to a model |

Each amount carries its currency, from its own currency field: `amount_currency`, `price_currency`, `fees_currency`, `brokerage_currency`, `cost_basis_currency` and `realised_result_currency` (the mapping's `currency_of` says which field holds the currency of which amount).

**Canonical transaction types:** buy, sell, dividend, interest, fee, tax_withheld, deposit, withdrawal, transfer_in, transfer_out, split, corporate_action, unclassified. Broker types match the mapping regardless of case and surrounding spaces. A broker type that the mapping does not list is imported as `unclassified` with a warning, never dropped.

**Errors:** a row that cannot be read gives an error with the export kind, the row number (counting every line of the file from 1) and the column, never the cell's content. A row with bytes that are not text in the file's encoding gives an encoding error for that row, and the rows after it are still read, so that every error is listed; bytes that are not text in or before the header row fail the file as a whole. A file with any error gives no rows. Logs and traces hold only the broker, kind, mapping version and counts.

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
| `<kind>.currency_of` | The currency field of each amount field, or several to try in order |
| `<kind>.drop_without_currency` | Optional amounts to leave out, with a warning, when no currency field is filled |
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
4. The mapping contract test (`tests/contract/test_broker_mappings.py`) parses each sample and compares the rows field by field; start-up validation passes. The made-up `examplebroker` in the fixtures shows a second format; it is a format test only and is never imported together with another broker.
5. Only if the format cannot be described by a mapping (for example PDF, spreadsheets with merged cells, or an API), write a code adapter in `infrastructure/brokers/adapters/` that produces the same canonical rows.

## Getting exports in

The user saves exports in the import folder (`brokers.import_folder`, default `data/imports/`) and runs `agentic-investment-research import`. There is no file watcher (ADR-0018). Later slices also check the folder when `run`, `allocate` or `sell-check` starts (FR-009, FR-085). Only one import runs at a time; a second prints `Another import is running.` The command's output is in `specs/009-import-ledger-storage/contracts/cli.md`.

Each file directly in the folder is handled on its own, in name order, and stored whole or not at all:

1. **Size.** A file larger than `brokers.max_file_mb` is not read; it fails as too large.
2. **Recognition.** The broker and kind come only from the header row, read from the first 64 KiB, never from the file name or the rest of the file. A file must match exactly one kind of one enabled mapping; otherwise it fails as unrecognised.
3. **Account.** The file belongs to the one account of its broker in `portfolio.accounts`. With no such account the file is **held back**: it stays in the import folder, nothing is stored, and a later import tries it again. The first export that holds an account number stores its keyed hash on the account; an export holding another number, or two numbers, is held back (one account per installation, decision-log row 32). A changed `AIR_BROKERS__ACCOUNT_HASH_KEY` has the same effect. Renaming the account's `id` in the settings keeps its history.
4. **Duplicates.** A byte-identical copy of an imported file is recorded as a duplicate and moved to `processed/`. Overlapping exports are fine: only rows whose `dedup_key` is new for the account are stored (FR-005). A stored row is never changed: if a later export gives the same key with other values, the stored row is kept and a warning names the fields that differ (`changed row: cancelled_on`).
5. **Validation.** A file with any row error stores nothing. A transactions export that repeats a broker id fails, and holdings rows with different dates fail.
6. **ISIN.** A row must carry a valid ISIN (the check digit is verified) when it is a holding, or a transaction of type buy, sell, dividend, split or corporate_action. The decision follows the canonical type, never the broker's wording; deposits, withdrawals, interest, fees, taxes, transfers and unclassified rows never block. A row is accepted when an `instrument_overrides` entry that matches its name or ticker sets `isin` (entries that give different ISINs are a gap, `conflicting_overrides`), and a holding row also when the same account's transactions, stored or in the same run, fill it (the ISIN fill below, exactly one ISIN fits). A file with any row that fails this is **held back**: nothing is stored, no import record is written and it stays in the import folder, and the message lists each instrument with the override to copy (reasons `missing_isin`, `invalid_isin`, `ambiguous_isin`, `conflicting_overrides`) and `brokers.lookup_links`. The other files of the run import, and the command exits 1. The fix is the override, never an edit of the export; the next `import` accepts the same file. Rows stored earlier are not checked again. The rule has no switch.
7. **Snapshot date.** A holdings export with its own date uses it. Without one (Nordnet), the import asks in a terminal, with the file's modification date as the default. `agentic-investment-research import --as-of YYYY-MM-DD` gives the date for every such file in the run; the date may not be after today in `markets.timezone`. `import --yes` accepts each file's modification date without asking. The two options cannot be given together; a bad or future date is a usage error (exit 2) before any file is touched. Without a terminal and without either option, the file is held back. An empty holdings export is stored as an empty snapshot, with a warning: the account holds nothing. The current snapshot is the one with the latest date, and of those the last imported.

**Problems outside the file.** A file the system refuses to read, such as one still open in another program, is held back with nothing recorded, and the run goes on. An unexpected error fails only its file, as `internal_error`: what it stored so far is rolled back, and the error's text, which could quote the file, is neither shown nor logged. A text cell holding a NUL character is a row error.

**Processed and failed.** Imported files and duplicates move to `processed/`. Failed files move to `failed/`, each with `<name>.error.txt` next to it. The report gives the reason and, for row errors, the broker, kind, mapping version and every error with its row and column, never a cell's content (`specs/009-import-ledger-storage/contracts/error-report.md`). A name already taken gets ` (1)`, ` (2)` and so on. Both folders are local and git-ignored. At the end of every import, files in them older than `retention.imports_days` are deleted; the rows read from them stay in the database. Files moved by the same run, and their error reports, are kept until a later run.

**Stored records.** Every file that is not held back gets an import record: broker, kind, mapping version, SHA-256 of the bytes (none for a file too large or unrecognised), when it was received, status, counts and warnings. Stored rows cannot be changed or deleted, which a database trigger enforces. Logs hold only events and counts, never file names, hashes, account numbers or cells.

**Status.** `agentic-investment-research status` shows, per account and kind, the last import with its time, age and counts, the current snapshot's date, and the failures since. Reports and `status` will warn when the last import is older than `brokers.stale_after_days` (FR-066). Between imports, holdings are valued with fresh market prices; only quantity changes wait for the next export.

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
- `Kurs` has no `Valuta` of its own: the price takes the currency of the `Valuta` after `Resultat`, which holds the trading currency even on a sale, or else of the one after `Indkøbsværdi`. A row with neither, such as a dividend, is imported without a price and with a warning.
- `Vekslingskurs` is DKK per unit of the instrument's currency (`fx_direction: amount_per_price`).
- `Antal` is positive on a sale and on an outgoing transfer (`OVERF.`) in the file; the mapping's sign rules make it negative. Splits, share exchanges and redemptions appear as transfers, which the ledger rebuild (spec 015) does not read as shares the investor moved, nor count the quantity of a redemption's cash row as shares. It reads same-day `transfer_in` and `transfer_out` rows with no cash, at least one of each, as one corporate event that carries the cost of the outgoing lines to the incoming ones, and a `transfer_out` and a `corporate_action` of one instrument, date and cash amount as one redemption. A `corporate_action` row with a positive quantity and an amount of 0 that is not part of a redemption (Nordnet `Fission indlæg`) is read as shares received in a spin-off: they count in the position, and their cost comes from an allocation entry like that of a redemption's shares, never from the export. The cost split of a split with redemption comes from `config/cost_allocations.yaml`, never from the export. A `split` row's quantity is the signed number of shares added or removed.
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
    | Fission indlæg | corporate_action (spin-off shares received, read as a spin-off by the ledger rebuild) |
    | Bytte indlæg  VP, Split indlæg  VP | transfer_in |
    | Bytte overf. VP, Split overf.  VP, Indløsning overf. VP | transfer_out |
    | Indløsning værdipapir likvid | corporate_action (the cash paid) |
    | Annulering af udbytte | dividend, as a reversal |
    | Annullering udbytteskat | tax_withheld, as a reversal |

    Any other type is imported as `unclassified` with a warning.
- A cancelled purchase: the original `KØBT` row has `Makuleringsdato` set; its `ANNULLERET KØB` partner has its own `Id`, the same `Notanummer` and `Verifikationsnummer`, a positive quantity, a later booking date and `Makuleringsdato` set. Both rows are kept, with the same `pair_ref`; the ledger rebuild (spec 015) pairs them.
- `Depot` (account number) is replaced by its keyed hash on read and never logged or sent to a model.
- De-duplication uses `Id`.

## Instrument mapping rules (all brokers)

- Instrument identity: ISIN + exchange (MIC) + currency. Ticker is a hint only. An instrument's id never changes once stored.
- **Source order** for each field of a holding row: an override matching the row (by ISIN, ticker or name, compared as matching text; it gives the ISIN and the exchange, not the currency, which a holding keeps from its row), then the row itself (the market text goes through the mapping's `markets` key), then inference from transactions (the ISIN only).
- **ISIN fill:** a holding row with a missing or invalid ISIN takes one from the same account's transactions whose name or ticker matches and whose price currency equals the row's, only when exactly one ISIN fits. With none or several the row stays unresolved (`missing_isin` or `ambiguous_isin`) and is never guessed. A name is never matched to a ticker, so Nordnet often needs an override for a blank ISIN.
- **Past instruments:** a transaction gives an ISIN and a currency but no exchange. Its instrument is a past instrument with no exchange until a holding or an override gives one, and then keeps its id.
- **The `markets` key** of a mapping lists the text of the `Market` column and the exchange code (MIC) it means, matched regardless of case and spaces. A text that means several exchanges is left out. A holding row whose market text is not listed gets the warning `market <text> is not in the mapping; the holding has no instrument until it is added`, and stays unresolved (`unknown_market`) until the text is added or an override gives the exchange. An empty market gives no warning.
- Rows that cannot be resolved, and the override to copy for each, are listed by `status`. Fix them in `config/local/instrument_overrides.yaml` (see brd/08); the next `status` or `import` resolves again.
- Transactions are the source of truth for cost basis and realised results; the holdings file is used for reconciliation and last prices.
