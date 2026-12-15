# Synthetic demo portfolio

Made-up exports for tests and demos (spec 009, User Story 7). The demo portfolio is the
Nordnet account. The `examplebroker` exports are a separate format test, imported into
their own empty database, never together with Nordnet in one installation. Every
account number, instrument, ISIN, price and amount is invented. The ISINs follow the
pattern of the spec 008 samples (`DK0000000118`) and name no real security.

## Accounts

| Account | Broker | Synthetic number | Files |
|---|---|---|---|
| Nordnet depot | `nordnet` | 23456789 | `nordnet/holdings.csv`, `nordnet/transactions-2026-h1.csv`, `nordnet/transactions-2026-q2-q3.csv` |
| Example account | `examplebroker` | 87654321 | `examplebroker/holdings.csv`, `examplebroker/transactions.csv` |

The `portfolio.accounts` entry the demo test uses:

```yaml
accounts:
  - {id: depot, broker: nordnet, type: regular, label: Demo depot}
```

The separate `examplebroker` test uses its own account in its own settings and database:

```yaml
accounts:
  - {id: pension, broker: examplebroker, type: pension, label: Demo pension}
```

`examplebroker` is not a real broker. Its mapping is
`tests/fixtures/synthetic/brokers/examplebroker/examplebroker.yaml`, which a test gives
to the loaded settings. It is never added to `config/`.

## Instrument overrides

The exports give no instrument type, and the example broker's transactions have a
Synthetic Motors Inc purchase without an ISIN. The synthetic entries in
`config/profiles/demo.yaml` (area `instrument_overrides`), which the `demo` profile
reads, give each instrument below its type (and `etf_kind` for the ETFs) and Motors its ISIN and
exchange. With them importing the demo and the spec 008 samples leaves 0 unresolved
sources, and every held instrument has a sleeve (spec 010, SC-001). Under `demo`,
`status` names that profile file as the one to edit. The shipped
`config/instrument_overrides.yaml` stays empty.

## Nordnet depot

Currency DKK. The holdings export has no date: the import asks for one, and a test gives
30 September 2026.

| File | Period | Encoding |
|---|---|---|
| `transactions-2026-h1.csv` | January to June 2026, ids 200000001 to 200000010 | UTF-8, tab-separated |
| `transactions-2026-q2-q3.csv` | April to September 2026, ids 200000008 to 200000014 | UTF-8, tab-separated |
| `holdings.csv` | as of 30 September 2026 | UTF-16 LE with a byte-order mark |

The two transactions exports overlap by one quarter (ids 200000008 to 200000010), so
importing both stores 14 transactions.

| Instrument | ISIN | Currency | Kind |
|---|---|---|---|
| Synthetic Shipping A/S | DK0000000118 | DKK | stock |
| Synthetic Danish Index ETF | DK0000000126 | DKK | ETF |
| Synthetic Software Inc | US0000000119 | USD | stock |
| Synthetic Europe ETF | IE0000000111 | EUR | ETF |

The `Market` column of the holdings uses market names that the shipped `config/brokers/nordnet.yaml` lists (`Nasdaq Copenhagen A/S`, `Nasdaq`, `Xetra`), so importing the demo gives no unknown market warning. The holdings sample under `brokers/nordnet/` keeps made-up market names on purpose, to test that warning.

The transactions hold:

- deposits of 200,000.00 and 25,000.00 DKK;
- purchases in DKK, USD (rate 6.90) and EUR (rate 7.46);
- a purchase of 10 index ETF units cancelled the next day, and its `ANNULLERET KØB`
  partner, both with the cancellation date and the same note number;
- a dividend of 480.00 DKK with 129.60 DKK tax withheld, and a USD dividend of 51.00 DKK
  with 7.65 DKK withheld;
- a sale of 10 Software shares at 140.00 USD, cost 1,200.00 USD, result 200.00 USD;
- custody interest.

The holdings equal what the transactions add up to, with the cancelled purchase and its
partner left out: Shipping 40, index ETF 100, Software 15, Europe ETF 30. Each average
cost is the purchase price.

## Example account

| File | Period | Encoding |
|---|---|---|
| `transactions.csv` | 1 March to 30 June 2026 | UTF-16 BE with a byte-order mark, `;`-separated |
| `holdings.csv` | as of 30 June 2026 (the export's own date) | UTF-8, `;`-separated |

The transactions repeat every row of the spec 008 sample
(`tests/fixtures/synthetic/brokers/examplebroker/transactions.csv`, March and April),
then add a deposit of 2,000.00 EUR, a purchase of 40 Synthetic Euro Bond Fund units at
98.75 EUR and its distribution of 32.00 EUR in June. The example broker has no ids, so
importing the sample and this file de-duplicates the shared rows on their fingerprint.
The sample's two identical purchases stay two rows.

The holdings equal what the transactions add up to: Synthetic Motors Inc 25 (30 bought,
10 sold, 5 from the merger row, which the mapping does not classify) and Synthetic Euro
Bond Fund 40. The Motors average cost of 168.32 USD spreads the cost of the 20 shares
left from purchases over all 25, the merger shares at no cost.

## The planted difference

The `Merger` row is the one planted difference (spec 015, REQ-019). The mapping does not
classify it, so the ledger rebuild lists it as `unclassified` and counts no shares from
it: it rebuilds Synthetic Motors Inc at 20 against 25 in the holdings, and `status`
flags that line `quantity_difference`. Every other holding of both accounts matches,
and the cancelled index ETF purchase is paired with its `ANNULLERET KØB` partner. The
fixtures do not change.
