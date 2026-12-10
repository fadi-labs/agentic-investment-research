# Data model: Broker mapping files

Nothing is stored in this slice. These are the in-memory types. Names follow `docs/architecture/domain-model.md`; slice 2 turns the rows into `PortfolioSnapshot` holdings and `Transaction`.

## Domain (`domain/broker_export.py`, plain Python)

| Type | Kind | Fields and values |
| --- | --- | --- |
| `ExportKind` | enum | `holdings`, `transactions` |
| `TransactionType` | enum | `buy`, `sell`, `dividend`, `interest`, `fee`, `tax_withheld`, `deposit`, `withdrawal`, `transfer_in`, `transfer_out`, `split`, `corporate_action`, `unclassified` |
| `FxDirection` | enum | `amount_per_price`, `price_per_amount` |
| `Amount` | frozen dataclass | `value: Decimal`, `currency: str` (three capital letters) |
| `HoldingRow` | frozen dataclass | `row_number: int`, `account_ref: str \| None`, `name: str`, `isin`, `ticker`, `exchange: str \| None`, `currency: str`, `quantity: Decimal`, `avg_cost: Amount`, `last_price: Amount \| None`, `as_of: date \| None` |
| `TransactionRow` | frozen dataclass | `row_number: int`, `dedup_key: str`, `broker_txn_id: str \| None`, `account_ref: str \| None`, `trade_date: date`, `settle_date`, `booking_date: date \| None`, `type: TransactionType`, `reversal: bool`, `isin`, `ticker`, `name: str \| None`, `quantity: Decimal \| None`, `price`, `fees`, `brokerage`, `cost_basis`, `realised_result: Amount \| None`, `amount: Amount`, `fx_rate: Decimal \| None`, `fx_direction: FxDirection \| None`, `cancelled_on: date \| None`, `pair_ref: tuple[str, ...] \| None`, `text: str \| None` |
| `RowError` | frozen dataclass | `kind: ExportKind`, `row: int \| None` (None for a file error before any row), `column: str \| None` (header name, or `position <n>` when the header repeats), `reason: str` |
| `RowWarning` | frozen dataclass | `kind`, `row: int`, `reason: str` |
| `ParseResult` | frozen dataclass | `broker: str`, `kind: ExportKind`, `mapping_version: int`, `rows: tuple[HoldingRow, ...] \| tuple[TransactionRow, ...]`, `warnings: tuple[RowWarning, ...]`, `errors: tuple[RowError, ...]`. `rows` is empty whenever `errors` is not |

Domain constants, with the rules from the spec:

| Name | Value |
| --- | --- |
| `REQUIRED_FIELDS` | holdings: `name`, `currency`, `quantity`, `avg_cost`. transactions: `trade_date`, `type`, `amount`, `amount_currency` |
| `AMOUNT_FIELDS` | `avg_cost`, `last_price`, `amount`, `price`, `fees`, `brokerage`, `cost_basis`, `realised_result` |
| `CURRENCY_FIELDS` | `currency`, `amount_currency`, `price_currency`, `fees_currency`, `brokerage_currency`, `cost_basis_currency`, `realised_result_currency` |
| `DATE_FIELDS` | `as_of`, `trade_date`, `settle_date`, `booking_date`, `cancelled_on` |
| `NEEDS_QUANTITY_AND_PRICE` | `buy`, `sell`, `split` |
| `NEEDS_INSTRUMENT` | `buy`, `sell`, `dividend`, `split`, `corporate_action` (at least one of `isin`, `ticker`, `name`) |

Field names in the mapping are the field names above, plus the currency fields, which the parser folds into each `Amount`. `HoldingRow.currency` is the trading currency, the same as the currency of `avg_cost`.

### Validation on a row

| Rule | Result |
| --- | --- |
| A required field's cell is empty | Row error, column of that field |
| A number, date or currency does not parse | Row error, column of that field, reason by kind ("not a number in the mapping's style", "not a date in the mapping's format", "not a currency code") |
| An amount has a value and its currency cell is empty | Row error, column of the currency |
| A type in `NEEDS_QUANTITY_AND_PRICE` lacks `quantity` or `price` | Row error naming the missing fields |
| A type in `NEEDS_INSTRUMENT` has no `isin`, `ticker` or `name` | Row error naming the three fields |
| A row has more or fewer fields than the header | Row error, no column |
| The type is not in the mapping | `unclassified` row and a warning. Not an error |

## Application (`application/broker_mapping.py`, Pydantic)

All models use the `SettingsModel` configuration: frozen, strict, no extra keys, input hidden in errors.

| Model | Fields |
| --- | --- |
| `ColumnByPosition` | `position: int` (1 or more), `header: str` (not empty) |
| `Column` | `str` (a header name, not empty) or `ColumnByPosition` |
| `Detect` | `headers: list[str]` (2 or more, no repeats), `file_name: str \| None` (pattern with `*` and `?`) |
| `TypeTarget` | `TransactionType` other than `unclassified`, or `{type, reversal: true}` |
| `Sensitive` | `hash: list[Column]`, `drop: list[Column]`, each defaulting to empty |
| `Fingerprint` | `fingerprint: list[str]` of canonical field names |
| `Cancellation` | `pair_on: list[Column]` (1 or more) |
| `HoldingsMapping` | `detect`, `encoding: Literal["auto", "utf-8", "utf-16"]`, `separator`, `decimal`, `thousands`, `date_format`, `header_row`, `columns: dict[str, Column]`, `currency_of: dict[str, str \| list[str]]`, `drop_without_currency: list[str]`, `sensitive: Sensitive \| None` |
| `TransactionsMapping` | the `HoldingsMapping` fields, plus `types: dict[str, TypeTarget]`, `signs: dict[TransactionType, dict[str, SignRule]] \| None`, `fx_direction: FxDirection \| None`, `dedup: Literal["broker_txn_id"] \| Fingerprint`, `cancellation: Cancellation \| None` |
| `BrokerMapping` | `broker: str` (`[a-z0-9_]+`), `version: int` (1 or more), `holdings: HoldingsMapping \| None`, `transactions: TransactionsMapping \| None`, at least one of the two |
| `SignRule` | `Literal["as_is", "negate", "positive", "negative"]` |

The value lists for `separator`, `decimal`, `thousands` and `date_format` are in the spec's mapping key table.

Validators on a kind (each error located at the key the spec names):

1. Every name in `columns` is a canonical field of that kind; every required field is bound.
2. Every bound amount field has a `currency_of` entry, and each of its targets is a bound currency field of the same kind. No `currency_of` entry names an unbound amount field.
3. `thousands` differs from `decimal` and `separator`.
4. No two fields bind the same column as written (same name, or same position).
5. `account_ref`, if bound, binds a column listed under `sensitive.hash`. Every `sensitive.hash` column is bound in `columns`. No `sensitive.drop` column is bound in `columns` or `cancellation.pair_on`.
6. `types` keys are unique after trimming and case folding.
7. `fx_direction` is set exactly when `fx_rate` is bound.
8. `dedup: broker_txn_id` needs `broker_txn_id` bound. A fingerprint lists only bound canonical fields and includes `trade_date`, `type` and `amount`.
9. `signs` names only fields that are numbers (`quantity`, `fx_rate` and amount fields).

Validators across a mapping file and across files are in `mapping_files.py` (research R5):

- `broker` equals the file name without `.yaml`.
- No header signature of an enabled kind is a subset of, or equal to, another enabled kind's signature, within one mapping or across mappings.

## Settings changes (`application/settings_models.py`, `application/settings.py`)

| Change | Detail |
| --- | --- |
| `BrokersSettings.account_hash_key` | `EnvironmentOnly`, at least 32 characters when set. Variable `AIR_BROKERS__ACCOUNT_HASH_KEY` |
| `LoadedSettings.broker_mappings` | `tuple[LoadedMapping, ...]`, empty by default |
| `LoadedMapping` | frozen dataclass: `broker: str`, `source: str` (path relative to the repository root, such as `config/brokers/nordnet.yaml`), `mapping: BrokerMapping` |
| `settings_hash(settings, mappings=())` | Covers the mappings as plain values, keyed by broker, without their source (research R14) |
| `SETTINGS_VERSION` | 6 |

## State and lifetime

Mappings load once per command, after the settings, and do not change while it runs. A `ParseResult` lives only in memory. Nothing in this slice writes a file, a log record or a span.
