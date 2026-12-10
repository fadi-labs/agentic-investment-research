# Contract: mapping files, start-up messages and the parser

The mapping keys and what they accept are in the spec ("Mapping keys"). This file gives the shipped Nordnet mapping, the shape of the made-up broker's mapping, the messages and the parser's entry point.

## `config/brokers/nordnet.yaml`

Column positions count from 1 and follow the full transactions header in brd/07 (30 columns, five `Valuta`). Checked on 2026-12-09 against the header of the maintainer's real export: 30 columns, `Valuta` at 13, 15, 17, 19 and 28, and every column bound by name appears exactly once.

```yaml
broker: nordnet
version: 1

holdings:
  detect:
    headers:
      - Navn
      - GAK/gns. kurs
      - Seneste kurs
      - Belåningsværdi DKK
      - Market
  encoding: auto            # UTF-16 with a byte-order mark
  separator: "\t"
  decimal: ","
  thousands: "."
  date_format: iso          # no date column; kept for completeness
  header_row: 1
  columns:
    name: Navn
    currency: Valuta
    quantity: Antal
    avg_cost: GAK/gns. kurs
    last_price: Seneste kurs
    isin: ISIN
    exchange: Market
  currency_of:
    avg_cost: currency
    last_price: currency

transactions:
  detect:
    headers:
      - Id
      - Bogføringsdag
      - Handelsdag
      - Valørdag
      - Transaktionstype
      - Makuleringsdato
  encoding: auto            # UTF-8 in the sample
  separator: "\t"
  decimal: ","
  thousands: "."
  date_format: iso
  header_row: 1
  columns:
    broker_txn_id: Id
    booking_date: Bogføringsdag
    trade_date: Handelsdag
    settle_date: Valørdag
    account_ref: Depot
    type: Transaktionstype
    ticker: Værdipapirer
    isin: ISIN
    quantity: Antal
    price: Kurs
    fees: Samlede afgifter
    fees_currency: {position: 13, header: Valuta}
    amount: Beløb
    amount_currency: {position: 15, header: Valuta}
    cost_basis: Indkøbsværdi
    cost_basis_currency: {position: 17, header: Valuta}
    realised_result: Resultat
    realised_result_currency: {position: 19, header: Valuta}
    fx_rate: Vekslingskurs
    text: Transaktionstekst
    cancelled_on: Makuleringsdato
    brokerage: Kurtage
    brokerage_currency: {position: 28, header: Valuta}
  currency_of:
    fees: fees_currency
    amount: amount_currency
    cost_basis: cost_basis_currency
    realised_result: realised_result_currency
    # Kurs has no Valuta of its own. Resultat's holds the trading currency, and
    # Indkøbsværdi's does on the purchases where Resultat's is empty
    price: [realised_result_currency, cost_basis_currency]
    brokerage: brokerage_currency
  # Dividends, taxes, redemptions and cancellations can name neither
  drop_without_currency: [price]
  types:
    Indsættelse: deposit
    Indbetaling: deposit
    Hævning: withdrawal
    Købt: buy
    Solgt: sell
    Annulleret køb: {type: buy, reversal: true}
    Depotrente: interest
    Overbelåningsrente: interest
    Udbytte: dividend
    Udbytteskat: tax_withheld
    Fission indlæg: corporate_action
    # Share exchanges, splits and redemptions. The export's quantities are all
    # positive, so the direction is kept by the type
    Bytte indlæg  VP: transfer_in    # two spaces, as Nordnet writes it
    Bytte overf. VP: transfer_out
    Split indlæg  VP: transfer_in
    Split overf.  VP: transfer_out
    Indløsning overf. VP: transfer_out
    Indløsning værdipapir likvid: corporate_action    # the cash paid
    Annulering af udbytte: {type: dividend, reversal: true}
    Annullering udbytteskat: {type: tax_withheld, reversal: true}
  signs:
    sell: {quantity: negative}
    transfer_out: {quantity: negative}
  fx_direction: amount_per_price    # DKK per unit of the instrument's currency
  dedup: broker_txn_id
  cancellation:
    pair_on: [Notanummer, Verifikationsnummer]
  sensitive:
    hash: [Depot]
    drop: [Saldo]
```

`price` takes its currency from `realised_result_currency`, or else `cost_basis_currency`, through `currency_of`, so no column is bound twice. `Totalt antal`, `Rente`, `Middelkurs` and `Oprindelig rente` are not read.

## `tests/fixtures/synthetic/brokers/examplebroker/examplebroker.yaml`

Shape only; the implementer writes the full file to match its samples and User Story 3.

| Key | holdings | transactions |
| --- | --- | --- |
| `encoding` | `utf-8` | `auto` (UTF-16 BE with a byte-order mark) |
| `separator` | `";"` | `";"` |
| `decimal`, `thousands` | `"."`, `","` | `"."`, `","` |
| `date_format` | `"%d/%m/%Y"` | `"%d/%m/%Y"` |
| `header_row` | 3 | 3 |
| `columns` | by name, including `account_ref` and `as_of` | by name, including `account_ref`; no `broker_txn_id` |
| `signs` | none | `buy: {amount: negative}`, `sell: {amount: positive, quantity: negative}`, `fee: {amount: negative}`, `withdrawal: {amount: negative}` |
| `fx_direction` | none | `price_per_amount` |
| `dedup` | none | `{fingerprint: [account_ref, trade_date, type, isin, quantity, amount]}` |
| `sensitive` | `hash` on the account column | `hash` on the account column |

Its header names are English and made up, such as `Account no.` and `Trade date`, so they cannot match a real broker.

## Fixture layout

```text
tests/fixtures/synthetic/brokers/
├── nordnet/
│   ├── holdings.csv                     # UTF-16 LE with BOM, tab, CRLF
│   ├── holdings.expected.json
│   ├── transactions.csv                 # UTF-8, tab, LF
│   ├── transactions.expected.json
│   └── faults/                          # one planted fault per file (User Story 5)
└── examplebroker/
    ├── examplebroker.yaml
    ├── holdings.csv                     # UTF-8 without BOM, ";"
    ├── holdings.expected.json
    ├── transactions.csv                 # UTF-16 BE with BOM, ";"
    └── transactions.expected.json
```

Expected rows are a JSON list of objects, one per row, with every field of `HoldingRow` or `TransactionRow` ([data-model.md](../data-model.md)). Decimals are strings (`"-12345.67"`), dates are ISO strings, amounts are `{"value": "...", "currency": "DKK"}`, absent values are `null`, and `pair_ref` is a list.

The Nordnet transactions sample holds at least: one row of each of the 11 types, a cancelled `Købt` and its `Annulleret køb` partner, a type the mapping does not list, a US stock in USD with amount and fees in DKK, a sale, a value with a thousands separator, a row with an empty `ISIN`, and rows for one synthetic account number. The holdings sample holds stocks and ETFs in DKK, USD and EUR and one row with an empty `ISIN`.

## Start-up messages

Printed by every command except `--help`, with exit code 1, in the format of the settings errors:

```text
Invalid settings:
- config/brokers/nordnet.yaml: transactions.currency_of.amount: must name a currency field that is bound in columns
- config/brokers/nordnet.yaml: transactions.columns: must bind trade_date
- config/brokers/nordnet.yaml: transactions.types.Annulleret køb: must not repeat another type in a different case
- config/brokers/nordnet.yaml: transactions.sensitive.hash: must contain the column bound to account_ref
- config/brokers/nordnet.yaml: transactions.fx_direction: must be set when fx_rate is bound
- config/brokers/nordnet.yaml: broker: must equal the file name
- config/local/brokers/examplebroker.yaml: line 12: the same key appears twice
- config/local/brokers/examplebroker.yaml: holdings.detect.headers: must not be part of another signature (config/brokers/nordnet.yaml: holdings)
- config/local/brokers/examplebroker.yml: mapping files must end in .yaml
- brokers.enabled: no mapping file for nordnet in config/brokers or config/local/brokers
```

The wording may change; each message keeps the file, the key path and what is expected, and never a value from the mapping.

## `config show`

Two new header lines per enabled broker, after the settings hash, and `account_hash_key` under `brokers`:

```text
# profile: dev
# settings version: 6
# settings hash: <64 hex digits>
# broker mapping: nordnet, version 1, config/brokers/nordnet.yaml
...
brokers:
  enabled:
  - nordnet
  ...
  account_hash_key: null
```

`account_hash_key` prints `'********'` when set.

## Parser entry point

`infrastructure/brokers/mapping_importer/parser.py`:

```python
def parse_export(
    mapping: BrokerMapping,
    kind: ExportKind,
    data: bytes,
    account_hash_key: SecretStr | None,
) -> ParseResult: ...
```

- Reads only `data`; opens no file and uses no network. Slice 2 reads the file and enforces `brokers.max_file_mb` before calling it.
- Never raises for a problem in `data`: every problem is a `RowError` in the result. It raises `ValueError` only if `mapping` has no section for `kind`, which is a programming error.
- File errors (decoding, quoting, missing headers, missing key) give one `RowError` with `row` set where known, and no rows.

Row error reasons (no cell content):

```text
transactions, row 7, Beløb: not a number in the mapping's style
transactions, row 9, Handelsdag: not a date in the mapping's format
transactions, row 11, Transaktionstype: required field is empty
transactions, row 12, position 15: not a currency code
transactions, row 14: has 29 fields; the header has 30
transactions, row 15: buy needs quantity and price
transactions: header lacks a column the mapping needs: Makuleringsdato
transactions: not valid utf-16
transactions: AIR_BROKERS__ACCOUNT_HASH_KEY must be set to hash account numbers
```

Header names in file errors come from the mapping, never from the file, so a crafted header cannot reach the screen. Warning: `transactions, row 21: type KONVERTERING is not in the mapping; imported as unclassified`.
