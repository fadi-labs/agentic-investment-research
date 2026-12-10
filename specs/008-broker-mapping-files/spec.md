# Feature Specification: Broker mapping files

**Feature Branch**: `feat/spec-008-broker-mapping-files`

**Created**: 2026-12-09

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 2, slice 1 in `docs/phases/phase-02-data-foundation.md` | **BRD**: FR-003, FR-007, FR-008, NFR-083 | **ADRs**: ADR-0011 | **Threats**: T5, T13

**Input**: User description: "Phase 2, slice 1 "Broker mapping files" from docs/phases/phase-02-data-foundation.md. Add broker mapping files (config/brokers/<broker>.yaml, plus user mappings in config/local/brokers/) validated at start-up, and a generic parser that turns a delimited export into canonical holding and transaction rows as described in docs/brd/07-broker-import.md. Ship the Nordnet mapping, a made-up second broker mapping, synthetic samples with expected rows, contract tests, and a check that fails when a broker header signature appears outside tests/fixtures/synthetic/. No database yet. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-003, FR-007, FR-008, NFR-083, ADR-0011."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: amounts and their currencies, signs, FX direction, account-number hashing, and keeping values out of messages, logs and traces. Pure configuration may use a named verification command instead.

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation, unless a story says otherwise. An **export** is a delimited text file a broker lets the user download. Its **kind** is `holdings` or `transactions`. A **mapping** is one YAML file that describes one broker's exports. A **canonical row** is a holding row or a transaction row in the model of brd/07. The **parser** is the one generic piece of code that reads any export through its mapping. In this slice the parser is called by tests and by code that later slices use; no command imports files yet (slice 2).

Row numbers in messages count every line of the file from 1, as a spreadsheet shows them, so the header row of a file with `header_row: 1` is row 1 and its first data row is row 2.

### Mapping keys

These are the exact keys, replacing the sketch in brd/07. Every key not marked optional is required. Unknown keys are errors.

| Key | Accepted |
| --- | --- |
| `broker` | Lower-case letters, digits and `_`, equal to the file name without `.yaml` |
| `version` | Whole number, 1 or more |
| `holdings`, `transactions` | One section per export kind. At least one of the two |
| `<kind>.detect.headers` | Header signature: a list of at least two distinct header names, all present in the header row of every file of this kind |
| `<kind>.detect.file_name` | Optional. A file-name pattern with `*` and `?`, kept for slice 2 |
| `<kind>.encoding` | `auto` (byte-order mark decides; UTF-8 without one), `utf-8` or `utf-16` |
| `<kind>.separator` | One character, written as `"\t"`, `";"`, `","` or `"\|"` |
| `<kind>.decimal` | `","` or `"."` |
| `<kind>.thousands` | `"."`, `","`, `" "` or `null` (none). Not equal to `decimal` or `separator` |
| `<kind>.date_format` | `iso` (`2026-12-31`) or a pattern built from `%d`, `%m`, `%Y` and one separator character, such as `%d-%m-%Y` |
| `<kind>.header_row` | Whole number, 1 or more. Lines before it are skipped |
| `<kind>.columns` | Canonical field to source column. A column is a header name, or `{position: <n>, header: <name>}` counted from 1, where `header` is the name expected at that position |
| `<kind>.currency_of` | Each mapped amount field to the canonical currency field that holds its currency, or a list of them: the first one the row fills is used |
| `<kind>.drop_without_currency` | Optional. Optional amount fields to leave out, with a warning, when the row fills none of their currencies |
| `<kind>.types` | `transactions` only. Broker type to a canonical type, or to `{type: <canonical type>, reversal: true}` for a row that cancels an earlier one |
| `<kind>.signs` | Optional. Canonical type to field to `as_is`, `negate`, `positive` or `negative`. A field without a rule is `as_is` |
| `<kind>.fx_direction` | Required when `fx_rate` is mapped: `amount_per_price` (units of the amount currency for one unit of the price currency) or `price_per_amount` |
| `<kind>.dedup` | `transactions` only. `broker_txn_id`, or `{fingerprint: [<canonical fields>]}` |
| `<kind>.cancellation` | Optional, `transactions` only. `{pair_on: [<columns>]}`: the source columns that a row and its cancellation share |
| `<kind>.sensitive` | Optional. `{hash: [<columns>], drop: [<columns>]}`. A column under `hash` is replaced by its keyed hash on read; a column under `drop` is never read |

Canonical fields, from brd/07 with the changes listed in REQ-016:

| Kind | Required in the mapping | Optional |
| --- | --- | --- |
| `holdings` | `name`, `currency`, `quantity`, `avg_cost` | `account_ref`, `isin`, `ticker`, `exchange`, `last_price`, `as_of` |
| `transactions` | `trade_date`, `type`, `amount`, `amount_currency` | `account_ref`, `broker_txn_id`, `settle_date`, `booking_date`, `isin`, `ticker`, `name`, `quantity`, `price`, `price_currency`, `fees`, `fees_currency`, `brokerage`, `brokerage_currency`, `fx_rate`, `cost_basis`, `cost_basis_currency`, `realised_result`, `realised_result_currency`, `cancelled_on`, `text` |

Amount fields are `avg_cost`, `last_price`, `amount`, `price`, `fees`, `brokerage`, `cost_basis` and `realised_result`. Dates are `as_of`, `trade_date`, `settle_date`, `booking_date` and `cancelled_on`. Numbers are `quantity`, `fx_rate` and every amount field.

### User Story 1 - Read Nordnet exports into canonical rows (Priority: P1)

The investor's Nordnet holdings and transactions exports become canonical rows, with every amount kept exactly in its own currency and the account number hashed.

**Why this priority**: Nordnet is the investor's broker, and every later slice works on canonical rows.

**Independent Test**: Parse the two synthetic Nordnet samples with `config/brokers/nordnet.yaml` and compare the result with the expected rows stored beside them.

The Nordnet transaction types (open question 5 in the phase file) map as follows. Broker types match regardless of case and surrounding spaces, so `KØBT` and `Købt` are the same type.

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

A full export later showed more types. Their synthetic rows are in `transactions-corporate.csv`.

| Nordnet type | Canonical type |
|---|---|
| Bytte indlæg  VP, Split indlæg  VP | transfer_in |
| Bytte overf. VP, Split overf.  VP, Indløsning overf. VP | transfer_out, with a negative quantity |
| Indløsning værdipapir likvid | corporate_action |
| Annulering af udbytte | dividend, as a reversal |
| Annullering udbytteskat | tax_withheld, as a reversal |

The export's quantities are positive in both directions, so the type keeps the direction. Slice 6 must not read these transfers as shares the investor moved, and must not count the quantity of a redemption's cash row as shares received.

**Acceptance Scenarios**:

1. **Given** the synthetic Nordnet holdings sample, UTF-16 with a byte-order mark, tab-separated, with Danish decimal commas and `.` as thousands separator, **When** it is parsed, **Then** the holding rows equal the expected rows exactly: `Navn`, `Valuta`, `Antal`, `GAK/gns. kurs`, `Seneste kurs`, `ISIN` and `Market` become `name`, `currency`, `quantity`, `avg_cost`, `last_price`, `isin` and `exchange`; a blank `ISIN` stays empty; `as_of` and `account_ref` are empty, because the export has neither.
2. **Given** the synthetic Nordnet transactions sample, UTF-8, tab-separated, with Danish decimal commas and ISO dates, holding at least one row of every type in the table, **When** it is parsed, **Then** the transaction rows equal the expected rows exactly, each with its canonical type.
3. **Given** a sample row with `Beløb` of `-12.345,67` and the `Valuta` that follows it set to `DKK`, **When** it is parsed, **Then** `amount` is exactly `Decimal("-12345.67")` with `amount_currency` `DKK`, and no value passes through a binary floating-point number.
4. **Given** the five `Valuta` columns, **When** the mapping binds them, **Then** each is bound by position and its `header` is `Valuta`. The `Valuta` after `Samlede afgifter`, `Beløb`, `Indkøbsværdi`, `Resultat` and `Kurtage` gives the currency of `fees`, `amount`, `cost_basis`, `realised_result` and `brokerage`. `Kurs` has no `Valuta` of its own, so `price` takes the currency of the `Valuta` after `Resultat`, which holds the trading currency, or else of the one after `Indkøbsværdi`. When both are empty, the row is imported without a price and with a warning; a `buy`, `sell` or `split` that is not a reversal is an error instead. A US purchase with fees and `Beløb` in DKK and `Resultat` in USD keeps DKK on `fees` and `amount` and USD on `price`.
5. **Given** a sale whose `Antal` is positive in the file, **When** it is parsed, **Then** its `quantity` is negative, by the mapping's sign rule for `sell`. A purchase keeps a positive quantity.
6. **Given** a row with `Vekslingskurs`, **When** it is parsed, **Then** `fx_rate` equals the file's value exactly, and the row carries the mapping's direction. No amount is converted.
7. **Given** a sample `Depot` value, **When** a transactions file is parsed with the synthetic hash key, **Then** `account_ref` holds the keyed hash of the account number, equal for every row of the same account, and the account number appears in no row, log record, trace or message.
8. **Given** a sample with a `KØBT` row that has `Makuleringsdato` set and its `ANNULLERET KØB` partner with its own `Id`, the same `Notanummer` and `Verifikationsnummer`, a positive quantity and a later booking date, **When** it is parsed, **Then** both rows are kept: the purchase with type `buy` and `cancelled_on` set; the partner with type `buy`, marked as a reversal, with `cancelled_on` set; and both with the same `pair_ref`, built from the `pair_on` columns. Pairing them is slice 6.

---

### User Story 2 - Stop on a broken mapping (Priority: P1)

A mapping that cannot describe its export correctly stops the app before it does anything, with a message that says which file and key to fix.

**Why this priority**: A wrong column binding or a missing currency would silently corrupt every later number (ADR-0011, consequences).

**Independent Test**: Plant one mistake at a time in a copy of the Nordnet mapping and run `config show` and `health`.

Messages name the mapping file and the key path, for example `config/brokers/nordnet.yaml: transactions.currency_of.amount`, and say what is expected. They never show a header name, a column position, a pattern or any other value from the mapping, and never a stack trace. A broker type in `types` may be named, because it is the broker's vocabulary and not the investor's data.

**Acceptance Scenarios**:

1. **Given** the shipped settings and mappings, **When** any command runs, **Then** the Nordnet mapping is validated first and the command goes on.
2. **Given** each of these mistakes, one at a time, in the enabled mapping, **When** any command runs, **Then** it exits non-zero, does nothing else, and the message names the file and the key:
   - a YAML syntax error, an unknown key, a duplicate key or an empty value
   - `broker` not equal to the file name, or `version` not a whole number of 1 or more
   - a required canonical field not mapped, or an unknown canonical field
   - an amount field without a `currency_of` entry, or bound to a currency field that is not mapped
   - a canonical type that does not exist, or `unclassified` as a target
   - two broker types that differ only in case or surrounding spaces
   - a kind without a header signature, or a signature that is a subset of another enabled signature
   - the same source column bound to two canonical fields, or one column both mapped and listed under `drop`
   - `account_ref` mapped to a column not listed under `sensitive.hash`
   - `fx_rate` mapped without `fx_direction`
   - `dedup: broker_txn_id` without `broker_txn_id` mapped, or a fingerprint without `trade_date`, `type` and `amount`
   - a column listed under `sensitive.hash` that is not bound in `columns`, or a column listed under `sensitive.drop` that the mapping reads

   A column listed under `cancellation.pair_on` or `sensitive.drop` that is missing from the export's header row is checked when an export is read instead, because only the header shows it. It fails that file, and the error names the column.
3. **Given** mistakes in two mappings, **When** a command runs, **Then** one message lists both.
4. **Given** `nordnet` in `brokers.enabled` and no `nordnet.yaml` in either mapping folder, **When** a command runs, **Then** it exits non-zero and names `brokers.enabled` and `nordnet`.
5. **Given** a broken mapping that is not in `brokers.enabled`, **When** a command runs, **Then** it is not read and the command goes on.
6. **Given** `--help`, **When** the enabled mapping is broken, **Then** help still prints.

---

### User Story 3 - Add a broker without code (Priority: P1)

For the maintainer: a second broker, with a different format, imports through a new mapping file only.

**Why this priority**: It proves the parser is generic (NFR-083, ADR-0011), and the phase acceptance requires it.

**Independent Test**: Parse the made-up broker's samples through its mapping, with the code of User Story 1 unchanged.

The made-up broker is `examplebroker`. Its mapping and samples live in `tests/fixtures/synthetic/brokers/examplebroker/`, so no real installation can enable it. Its format differs from Nordnet's in every setting the parser offers:

| Setting | Nordnet | examplebroker |
| --- | --- | --- |
| Encoding | holdings UTF-16 little-endian with BOM; transactions UTF-8 | holdings UTF-8 without BOM (`utf-8`); transactions UTF-16 big-endian with BOM (`auto`) |
| Separator | tab | `;`, with fields in double quotes where they contain `;` |
| Number style | `1.234,56` | `1,234.56` |
| Dates | ISO | `%d/%m/%Y` |
| Header row | 1 | 3, after two lines of preamble |
| Columns | by name, `Valuta` by position | by name only, in another order |
| Transaction id | `Id` | none; de-duplicates on a fingerprint |
| Signs | amount signed in the file | amounts unsigned; the sign comes from the type |
| FX direction | `amount_per_price` | `price_per_amount` |
| Account column | in transactions | in holdings and transactions |

**Acceptance Scenarios**:

1. **Given** the examplebroker samples and mapping, **When** they are parsed, **Then** the rows equal the expected rows exactly.
2. **Given** an examplebroker purchase written with an unsigned amount, **When** it is parsed, **Then** `amount` is negative, by the mapping's sign rule.
3. **Given** two examplebroker transaction rows that are identical in every field, **When** they are parsed, **Then** both are kept, and their `dedup_key` values differ only by the row's occurrence number among identical rows of that file. Any change in a fingerprint field changes the `dedup_key`.
4. **Given** a Nordnet row, **When** it is parsed, **Then** its `dedup_key` is built from the broker and `broker_txn_id`.
5. **Given** the code delivered for User Story 1, **When** examplebroker is added, **Then** no file under `src/` changes; the test that proves this parses the examplebroker samples through the same entry point as Nordnet.

---

### User Story 4 - Use a mapping of my own (Priority: P2)

The investor whose broker is not shipped writes a mapping in `config/local/brokers/` and enables it.

**Why this priority**: It is how a new broker is added without changing the repository, but the maintainer uses Nordnet today.

**Independent Test**: Put a copy of the examplebroker mapping in a temporary `config/local/brokers/`, enable it, and run `config show` under each profile.

**Acceptance Scenarios**:

1. **Given** a valid `config/local/brokers/examplebroker.yaml` and `brokers.enabled: [nordnet, examplebroker]` in `config/local/brokers.yaml`, **When** `config show` runs under `dev` or `prod`, **Then** it exits 0 and lists both brokers with their mapping version and source file.
2. **Given** the same files, **When** a command runs under `demo` or `test`, **Then** `config/local/brokers/` is not read, `config/local/brokers.yaml` is ignored as for every local file (spec 002), and only shipped mappings load.
3. **Given** a local `nordnet.yaml` beside the shipped one, **When** settings load under `dev`, **Then** the local file replaces the shipped one whole, without merging, and `config show` names the local file as the source.
4. **Given** a change to any key of an enabled mapping, **When** settings load, **Then** the settings hash changes. A change to a mapping that is not enabled does not change it.

---

### User Story 5 - See what went wrong in a row (Priority: P1)

A malformed export gives errors the investor can act on, without the export's values appearing on screen, in logs or in traces.

**Why this priority**: A bad row must never become a wrong number, and its values must not leak (T13).

**Independent Test**: Parse synthetic samples with one planted fault each and check the result and every captured log record and span.

**Acceptance Scenarios**:

1. **Given** a sample with a bad number, a bad date, an empty required field, a currency that is not three capital letters, and a row with more or fewer fields than the header, **When** it is parsed, **Then** the result has no canonical rows and lists one error per fault, each with the export kind, the row number and the column (its header name, or its position when the header repeats), and a reason such as "not a number in the mapping's style". No error contains the cell's content.
2. **Given** a `buy`, `sell` or `split` row without `quantity` or `price`, or a `buy`, `sell`, `dividend`, `split` or `corporate_action` row with no `isin`, `ticker` or `name`, **When** it is parsed, **Then** it is a row error naming those fields.
3. **Given** a row whose type the mapping does not list, **When** it is parsed, **Then** it becomes an `unclassified` row with all its other fields, and the result carries a warning with the kind and row number. No row is dropped.
4. **Given** a file whose header row lacks a signature header, a header bound by name, or the expected `header` at a bound position, **When** it is parsed, **Then** it fails as a whole, the error names the kind and the missing or moved header from the mapping, and no data row is read.
5. **Given** a file that is not valid in its encoding, or a fixed `utf-16` file without a byte-order mark, **When** it is parsed, **Then** it fails as a whole with an error that names the kind and the encoding.
6. **Given** any parse, **When** logs and traces are captured, **Then** they hold only the broker, kind, mapping version and counts of rows, warnings and errors.

---

### User Story 6 - Keep real exports out of git (Priority: P1)

For the maintainer: a real export saved by mistake anywhere in the repository is caught before it is committed, and again in CI (threat T5).

**Why this priority**: A committed export would publish real holdings and an account number, and git history keeps it.

**Independent Test**: Plant synthetic files that contain a signature in and outside `tests/fixtures/synthetic/` and run the check on them.

A file **contains a signature** when one of its lines, split by that kind's separator, has every header of the signature as a field, compared after trimming spaces and double quotes. The check reads a file with a byte-order mark in its encoding, so a UTF-16 export is found too. It uses every mapping in `config/brokers/`, and in `config/local/brokers/` when that folder exists, whether enabled or not. The mapping files themselves are not searched.

**Acceptance Scenarios**:

1. **Given** a copy of the synthetic Nordnet holdings sample, UTF-16, saved as `notes/export.csv`, **When** the check runs, **Then** it exits non-zero and names `notes/export.csv`, `nordnet` and `holdings`, and nothing from the file's content.
2. **Given** the same file under `tests/fixtures/synthetic/`, **When** the check runs, **Then** it passes.
3. **Given** the delivered repository, including brd/07, which lists the Nordnet columns in prose, **When** the check runs in CI over every tracked file, **Then** it passes.
4. **Given** the git pre-commit hook installed with the one command the README gives, **When** the maintainer commits a staged file that contains a signature outside `tests/fixtures/synthetic/`, **Then** the commit is refused with the same message. Only staged files are checked.
5. **Given** a signature of a mapping in `config/local/brokers/` planted in a staged file, **When** the hook runs, **Then** the commit is refused, although CI never sees that mapping.

### Edge Cases

- **Empty lines**: a line with nothing on it, or only separators, is skipped. Lines after the header with only spaces count as empty.
- **Empty files or files with only a header**: a file without a header row fails as a whole. A header with no data rows gives no rows and no error.
- **Quoted fields**: a field in double quotes may hold the separator, a line break or a doubled double quote. A line break inside quotes does not change the row number of the row it starts on, but it moves later rows; row numbers then follow the file's lines.
- **Byte-order mark with `utf-8`**: it is removed and the file is read.
- **Numbers**: a leading `-` or `+` is accepted; the thousands separator must split the integer part into groups of three. `1.23,4`, `1,2,3`, `12-`, `(5)`, `1e3`, `NaN` and empty text where a number is required are errors. Values are kept exactly as written, with no rounding.
- **Dates**: an impossible date, such as `2026-02-30`, is an error. Dates have no time and no time zone.
- **Text**: cells are trimmed of surrounding spaces. Text is never interpreted, evaluated or used as a formula (T13).
- **Unknown type text**: the warning for an unlisted type names the type only when it is at most 40 characters of letters, spaces, `-` and `.`, with no digits; otherwise it says "unreadable type". Logs never contain it.
- **Amount without currency**: an amount with a value and an empty currency is a row error. An empty amount needs no currency.
- **Repeated header names**: allowed only when every column with that name that the mapping reads is bound by position. A name-bound column whose header repeats is a file error.
- **Extra columns**: columns the mapping does not read are ignored and never kept.
- **Hash key missing**: parsing a kind that hashes a column fails before reading any row when the key is not set, and the message names `AIR_BROKERS__ACCOUNT_HASH_KEY`. Commands that parse nothing do not need it, so a clean clone still starts.
- **Same account number, different key**: gives a different `account_ref`. The README warns that changing the key later makes slice 2 see a new account.
- **Mapping folder**: a file in a mapping folder that does not end in `.yaml` is ignored; one ending in `.yml` is an error, as in spec 002. Subfolders are not searched.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-007): Each broker MUST be described by one mapping file with the keys in "Mapping keys". Shipped mappings live in the folder `brokers.mappings_folder` (default `config/brokers/`). Under `dev` and `prod`, a mapping in `config/local/brokers/` with the same name replaces the shipped one whole. `demo` and `test` MUST NOT read `config/local/brokers/`.
- **REQ-002** (FR-007): Only brokers in `brokers.enabled` MUST be loaded. An enabled broker without a mapping file is an error.
- **REQ-003** (FR-008): Every command except `--help` MUST validate every enabled mapping before doing anything else, together with the other settings, against every rule in User Story 2. One message MUST list every mistake with the file and key path, and no values from the mapping.
- **REQ-004** (FR-007, NFR-083): `config/brokers/nordnet.yaml` MUST describe both Nordnet exports in brd/07 and map every type in User Story 1, with the five `Valuta` columns bound by position.
- **REQ-005** (FR-003): One generic parser MUST read any delimited export through its mapping, applying encoding, separator, quoting, decimal and thousands style, date format, header row, and columns by name or by position, with the rules in Edge Cases.
- **REQ-006** (FR-003): Before reading any data row, the parser MUST check that the header row holds the signature, every name-bound column and the expected header at every bound position. Otherwise the file fails as a whole.
- **REQ-007** (FR-003, ADR-0005): Every number MUST become an exact `Decimal` read from its text. Every amount MUST carry a currency read from a field named by `currency_of`. An amount without one is an error, unless `drop_without_currency` lists it. Nothing is converted, rounded or inferred.
- **REQ-008** (FR-003): Sign rules MUST apply on read per canonical type and field. `fx_rate` MUST be kept as written, with the mapping's direction on the row.
- **REQ-009** (FR-003): Broker types MUST match the mapping regardless of case and surrounding spaces. An unlisted type MUST become `unclassified` with a warning, and the row is kept.
- **REQ-010** (FR-003): A type marked `reversal` MUST give a row of its canonical type marked as a reversal. Where `cancellation.pair_on` is set, every row MUST carry a `pair_ref` built from those columns, so slice 6 can pair a row with its cancellation.
- **REQ-011** (FR-005 groundwork): Every transaction row MUST carry a `dedup_key`: the broker plus `broker_txn_id`, or a fingerprint of the listed canonical fields after signs and hashing are applied, plus the row's occurrence number among rows of that file with the same fingerprint. The same input MUST always give the same key.
- **REQ-012** (FR-003, brd/09): A column listed under `sensitive.hash` MUST be replaced on read by a keyed hash, using the environment-only secret `brokers.account_hash_key` (`AIR_BROKERS__ACCOUNT_HASH_KEY`, at least 32 characters). The clear value MUST NOT appear in canonical rows, results, logs, traces or messages. A column under `sensitive.drop` MUST NOT be read.
- **REQ-013** (FR-003, T13): Row errors MUST name the export kind, row number and column, and a reason, never the cell's content. A file with any error MUST give no canonical rows, and the result MUST list every error found.
- **REQ-014** (FR-003): Every parse result MUST carry the broker, the export kind and the mapping version, with its rows, warnings and errors. Logs and traces MUST hold only those three and counts.
- **REQ-015** (FR-008, NFR-083): Each mapping MUST ship with synthetic samples of each kind it describes and their expected canonical rows in `tests/fixtures/synthetic/brokers/<broker>/`, and a contract test MUST compare the parsed rows with them field by field. Samples MUST cover every type the mapping lists, an unlisted type, a cancelled pair where the mapping describes one, a blank optional field, more than one currency and a thousands separator.
- **REQ-016** (FR-007): The `examplebroker` mapping and samples MUST meet User Story 3 and parse through the same code as Nordnet.
- **REQ-017** (supporting, T5): A check MUST fail when a file outside `tests/fixtures/synthetic/`, other than a mapping file, contains the header signature of any mapping found, as defined in User Story 6. It MUST name the file, broker and kind only. CI MUST run it over every tracked file, and a git pre-commit hook, installed with one documented command, MUST run it over staged files.
- **REQ-018** (supporting): The effective mappings MUST be part of the settings hash, and `config show` MUST list each enabled broker with its mapping version and source file. The settings version MUST go up, because `brokers` gains a setting.
- **REQ-019** (supporting): brd/07 MUST be updated to the keys in this spec and the canonical field changes: `account_ref` optional where an export has no account column (open question 1), `brokerage` and its currency, every currency field named, the reversal mark, `pair_ref`, `dedup_key`, the FX direction values, the Nordnet type table, case-insensitive matching, and five `Valuta` columns in place of six, also in the phase file. brd/08 MUST list the new environment-only setting and the mapping keys, `.env.example` MUST list the variable, threat T5 in the threat model MUST name the check, and the README MUST explain how to add a mapping and install the hook.

### Key Entities

- **BrokerMapping**: one validated mapping file: broker, version, source file, and one section per export kind. Settings, not domain data.
- **HoldingRow** and **TransactionRow**: canonical rows from brd/07, as changed in REQ-019. Plain values: dates, exact decimals with their currency, text. Not stored in this slice; slice 2 turns them into `PortfolioSnapshot` holdings and `Transaction` (`docs/architecture/domain-model.md`).
- **ParseResult**: broker, kind, mapping version, rows, warnings and errors for one file.
- **RowError** and **RowWarning**: kind, row number, column where there is one, and a reason. Never a cell's content.

## Non-goals *(mandatory)*

- The database, the `import` command, the import folder, `processed/` and `failed/`, the file-size limit, choosing a mapping by header signature for an unknown file, and storing the mapping version with an import (slice 2).
- De-duplication across files and imports, snapshot dates from file times, and the second-account check (slice 2). This slice only computes `dedup_key`.
- Instrument resolution, MIC codes for broker market names and `exchange` beyond the broker's text (slice 3).
- Pairing a cancelled row with its partner, applying reversals, and what `corporate_action` and `unclassified` rows mean for positions (slice 6).
- Code adapters for formats a mapping cannot describe, such as PDF or spreadsheets.
- Fetching anything from the network; the parser reads local files only.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: Real exports hold holdings, amounts and an account number. Only synthetic samples are committed, and the T5 check guards the rest. The account number is hashed with a local key before it reaches a canonical row. Errors, warnings, logs and traces carry no cell content. The hash key is environment-only: masked in `config show`, kept out of the settings hash and of YAML.
- **Sent to models**: None, no model is called.
- **Provenance**: Each result carries the broker, export kind and mapping version. File hashes and import times are slice 2.
- **Settings**: Uses `brokers.enabled` and `brokers.mappings_folder`. Adds the environment-only `brokers.account_hash_key`. Adds the mapping files as validated settings.
- **Running cost**: 0 DKK.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Both Nordnet samples and both examplebroker samples parse to their expected rows with 0 differences in any field.
- **SC-002**: Every mapping mistake in User Story 2 stops every command with a non-zero exit code and a message naming the file and key, with no value from the mapping.
- **SC-003**: Every Nordnet type in User Story 1 maps to its canonical type, and an unlisted type gives an `unclassified` row and a warning. 0 rows are dropped.
- **SC-004**: A planted account number and every planted cell value appear 0 times in canonical rows, errors, warnings, log records and spans. The one exception is an unlisted type's own text in its warning, shown only as the edge case "Unknown type text" allows.
- **SC-005**: Every amount in the expected rows equals its written decimal value exactly and has the currency of its bound column.
- **SC-006**: Adding examplebroker changes 0 files under `src/`.
- **SC-007**: The T5 check fails on a planted UTF-16 and UTF-8 copy of a sample outside `tests/fixtures/synthetic/`, passes on the delivered repository, and refuses a commit through the installed hook.
- **SC-008**: Each planted row fault gives an error with the right kind, row number and column, and the file gives 0 rows.

## Assumptions

- **Keyed hash for the account number.** An account number has few digits, so an unkeyed hash can be reversed by trying every number. A keyed hash with a local secret prevents that. The key is environment-only like the other secrets, because storing it in `data/` or the database would put it next to the hashes it protects. The test profile's tests set a synthetic key. One key serves every account of every broker. It is a random value of at least 32 characters that the investor creates once, never a broker password, and the README shows how to create it. Losing or changing the key makes the same account hash differently, so the README says to keep it with the other secrets in `.env`. Losing it loses no data: from slice 2 on, the import stops with a clear message. A re-key step is left to a later slice, if one is ever needed. Decided by the maintainer on 2026-12-09, in preference to a key the app keeps in `data/`.
- **Five `Valuta` columns, not six.** A real header the maintainer shared on 2026-12-09, with some columns removed, shows `Valuta` after `Samlede afgifter`, after the place of `Beløb`, after `Indkøbsværdi`, after `Resultat` and after `Kurtage`, as brd/07's column list does. Its two rows show fees, amount and brokerage in DKK, and `Indkøbsværdi` and `Resultat` in the instrument's currency (USD for a US stock, EUR for an EUR-quoted fund, with `Vekslingskurs` in DKK per unit of it, so `amount_per_price`). No values from that sample are recorded. "Six" in brd/07 and the phase file is taken as a miscount.
- **Price currency from the `Valuta` after `Resultat`.** In both rows it held the trading currency, also on a sale where `Indkøbsværdi` and its `Valuta` were empty. A full export later showed rows where it is empty. Some purchases still have the `Valuta` after `Indkøbsværdi`; dividends, taxes, redemptions and cancellations can have neither, and their price is not stored.
- **Case-insensitive types.** The export writes types in capitals and the type list in mixed case, so matching ignores case. Two broker types that differ only in case are then a mapping error.
- **The cancellation row keeps its own type.** `ANNULLERET KØB` becomes `buy` marked as a reversal rather than a new canonical type, so the list of canonical types in brd/07 and the domain model stays the same.
- **`account_ref` is optional.** Nordnet's holdings export has no account column, and open question 1 assigns each file to the broker's one account in slice 2.
- **examplebroker lives in the test fixtures**, not in `config/brokers/`, because it is made up and must never be enabled in a real installation.
- **Signature subsets are errors** between enabled mappings, because slice 2 must recognise each file by its header alone.
- **Positions count from 1**, like `header_row` and row numbers, rather than from 0 as in the brd/07 sketch.
- **The pre-commit hook needs a one-time install**, because git does not run hooks from a clone by itself. CI catches anything committed without it.
- **Mappings are part of the settings hash**, because a mapping change can change every imported row.
