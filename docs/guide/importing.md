# Importing your portfolio

How to get your broker's exports into the app, check them with `status` and fix what it reports. Do the [set-up](getting-started.md) first. Prices and FX rates, which `import` also fetches, are in [market data](market-data.md).

## `import` and `status`

1. Add your account to `config/local/portfolio.yaml`, one account and one broker, with an `id` you choose, never the account number:

    ```yaml
    accounts:
      - {id: depot, broker: nordnet, type: regular, label: Nordnet depot}
    ```

   This account is required before the first command that loads settings: the shipped empty list is only a template. Empty or multiple accounts fail with `must have exactly one account`, and an account whose broker differs from the one enabled broker fails with `must use the enabled broker`.

2. Set the [account hash key](#account-hash-key) in `.env`.
3. Export the holdings and transactions files from your broker and save them in `data/imports/`. The folder is created on the first import. In Nordnet they are two separate CSV exports, one for holdings and one for transactions.

    The first time, export the transactions from the account's start, its first trade, not just the last year: positions, cost and results are rebuilt from them, and a gap shows up as `held_without_history` or `history_incomplete` under [reconciliation](#positions-and-reconciliation). Later exports only need the period since the last one, and may overlap it: rows already stored are skipped, by the broker's transaction ID.
4. Run the import:

    ```shell
    uv run agentic-investment-research import
    ```

While it works, one line shows the current step, such as `Updating prices 7/23...`. `status` shows its step the same way. The line is written to standard error, only on a terminal, and is removed before any other output. During a wait for a rate limit it counts down, such as `Updating prices 7/23, resuming in 42 s...`.

It prints one line per file, then a summary. Imported files move to `data/imports/processed/`. A file that fails moves to `data/imports/failed/`, with `<name>.error.txt` next to it, which names each bad row and column but never a value; nothing from it is stored. A file of a broker with no account, or of another account, is held back and stays in `data/imports/`. Exporting a period that overlaps the last export is fine: rows already stored are skipped. Files in `processed/` and `failed/` are deleted after `retention.imports_days`; what was imported stays.

Nordnet's holdings export has no date. The import asks for one, with the file's date as the default. Give it with `--as-of 2026-12-08`, or accept each file's date with `--yes`, to run without questions.

The exit code is 0 when every file was imported or was a duplicate, and 1 when any file failed or was held back.

```shell
uv run agentic-investment-research status
```

`status` shows, for each account, when each kind of export was last imported, how many rows were new, the date of the current holdings and any failures since. Its `Market data` section is described in [market data](market-data.md), its `News, filings and announcements` section [below](#what-status-shows-for-them), and its `Positions and reconciliation` section [further down](#positions-and-reconciliation). It never shows an account number. Apart from the `Positions and reconciliation` section, which prints your quantities and amounts to the terminal only (never to logs or traces), it shows no amount or quantity.

`status --report` prints the same and also writes it as Markdown to `status.md` in `reports.folder` (default `data/reports/`), replacing the previous one. The file starts with what needs your attention and the valuation, followed by current investment policy results when a valuation is available and then the returns ([how they are worked out](how-it-works.md)). It also lists each transaction that was not applied, with its effect, and each market's benchmark with the instruments compared with it. It holds your real holdings and amounts, so do not share it; `data/` is git-ignored. Run it on your machine with `uv run`: the Compose container cannot write files.

After the files, `import` prints `Instruments: 14 in use, 2 new, 1 completed, 3 unresolved. Run status for details.` The imported rows are linked to instruments (ISIN, exchange and currency); `status` also runs this when something changed.

## Filings, announcements and news

After the prices, `import` fetches filings and reported figures (SEC EDGAR, US companies), exchange notices (Copenhagen; suspensions, listings and the like, not the companies' own reports) and company news (US companies) for your holdings and watchlist, also when there is no new file. Holdings are asked first, so that a request limit is used on them. It then prints, for example:

```text
Prices and rates: up to each market's last close.
Filings (sec_edgar): 2025-11-19 to 2026-12-24. 3 stored, 1 already current; 41 figures stored.
Announcements (nasdaq_nordic_rss): 2026-12-21 to 2026-12-24. 2 stored.
News (finnhub): 2026-12-10 to 2026-12-24. 12 stored, 4 already current; 1 not fetched (rate limit).
Not checked:
  news (finnhub): 2026-12-04 to 2026-12-09, 2 instruments
```

- **Period.** Each source is asked from the day of its last successful fetch, and at most `rules.max_lookback_days` (14) back. The first filings fetch of an instrument goes `evidence.lookback_days` (400) back, so the first run can take long.
- **Not checked** names the days that were not looked at: those beyond the look-back after a long break, and the part that a feed or news answer did not reach. An empty announcement feed cannot show how far back it goes, so its whole period is named.
- **Funds** have no company filings, so none are asked for an instrument marked `type: etf`. It is counted as `not fetched (funds have no company filings)`. An instrument without a type is asked as a company; its announcements and news are not affected by the type.
- **Nothing is stored twice**, so you can run `import` as often as you like.
- **Failures** do not stop the other sources or change the exit code. The next run asks again from the last success. A kind that stopped unexpectedly reads, for example, `Filings could not be updated.`
- **Settings.** SEC EDGAR needs a contact address and Finnhub a key. Announcements and news send nothing until listed in `evidence.enabled_providers` ([data sources](reference.md#data-sources)).

### What `status` shows for them

`status` and `status --report` have a `News, filings and announcements` section, after the price sections of the terminal output: one table each for filings, announcements and news, with one line for each holding and watchlist instrument, holdings first. It reads stored data and today's settings and sends no request. For example, with made-up names:

```text
News, filings and announcements
  Filings
    Instrument    Source     State        Last fetched  History                       Reason
    Example Corp  sec_edgar  fetched      2026-12-25    12, 2025-11-20 to 2026-11-30
    Demo A/S      none       not covered  never         none                          no filings source
  Announcements
    Instrument    Source             State        Last fetched  History  Reason
    Example Corp  none               not covered  never         none     no announcements source
    Demo A/S      nasdaq_nordic_rss  old          2026-12-01    none     last fetched 24 days ago
  News
    Instrument    Source   State        Last fetched  History                        Reason
    Example Corp  finnhub  failed       2026-12-20    150, 2026-12-11 to 2026-12-20  timeout
    Demo A/S      finnhub  not covered  never         none                           market not served
```

| State | Meaning |
| --- | --- |
| `fetched` | The last fetch succeeded |
| `old` | The last success is more than `rules.max_lookback_days` days ago, with no newer problem |
| `not fetched` | The last run could not fetch it, for example `company not found`, `rate limit` or `no ticker` |
| `failed` | The last request failed; the date of the earlier success is kept |
| `never fetched` | Nothing stands in the way, but no `import` has fetched it yet |
| `off` | The provider is off or lacks its key or contact; the reason names the setting |
| `not covered` | No source serves the market, the plan does not serve the symbol, or the filings are a fund's |

**History** is the number of stored items with the oldest and newest publication date, or `none`. It is shown whatever the state, and does not mean that every day between was checked. A filings line counts filing documents, and a problem with the reported figures appears as its reason.

## When to run it

Prices are end-of-day closes, so run `import` in the morning, before the European markets open. The US and European markets have then all finished their previous day, holidays aside. Running before a market's close is safe: you get its previous close.

## When to export again

Export again only when your holdings change: after a buy or a sell, or anything else that changes a quantity, such as a split, a spin-off or a transfer between accounts. Export both files, holdings and transactions, so they stay in step. Exporting a period that overlaps the last export is fine: rows already stored are skipped.

There is no need to export just to get new prices. Each `import` fetches them for the US exchanges and Copenhagen ([market data](market-data.md)), even when there is no new file. The exception is an instrument on a market no provider covers, such as Xetra: its price is the one in your last holdings export.

## Fixing unresolved instruments

`status` lists, under `Instruments`, each row that has no instrument, with the reason and an entry to copy, and the held instruments that have no sleeve. Copy the entry into the file `status` names (`config/local/instrument_overrides.yaml` under `dev` and `prod`; under `demo`, `config/profiles/demo.yaml`, which holds the synthetic demo entries) and fill in the `<...>` parts:

```yaml
instruments:
  - match: {name: Synthetic Tech Inc}
    isin: US0000000010
    exchange: XNAS
  - match: {isin: IE0000000012}
    type: etf
    etf_kind: broad
```

An entry matches by exactly one of `name`, `ticker` or `isin`, and sets at least one of `isin`, `exchange`, `currency`, `type`, `etf_kind`, `sector`, `country` or `tags`. A `currency` fills the price currency of a transaction that has none (for example a spin-off); it never replaces one the broker gave. For an unknown market, `status` suggests adding the text to the `markets` map of your broker mapping instead. The next `status` or `import` resolves again; nothing is guessed. The keys are in [brd/08](../brd/08-configuration.md#instrument_overridesyaml).

`import` also needs an ISIN. A holdings row, or a buy, sell, dividend, split or corporate action row of a transactions export, without a valid ISIN holds its whole file back: nothing is stored, the file stays in the import folder and the command exits 1. Cash rows (deposits, interest, fees and so on) never block. The message lists each instrument once with the entry to copy. Copy the entries into the overrides file it names, fill in the `<ISIN>` (and `<MIC>`, the exchange code, where it shows one), and run `import` again; do not edit the export. Where the ISIN is not at hand, the message lists lookup links; they are the setting `brokers.lookup_links` in [config/README.md](../../config/README.md). A holding whose ISIN is blank but whose name or ticker and currency match exactly one ISIN in the account's transactions is filled from them; Nordnet holdings give a name and its transactions a ticker, so for Nordnet an override is the fix.

The synthetic demo portfolio in `tests/fixtures/synthetic/demo/` shows what exports look like.

## Positions and reconciliation

`status` rebuilds each account's positions from its imported transactions, on every run, and checks them against the current holdings export. Nothing is stored. The heading names the cost basis method (`analytics.cost_basis_method`: `average` or `fifo`) and says `not a tax calculation`: the costs and results here are for your own review, not for a tax return.

For each account it shows the date of the holdings it checked, `<n> of <m> holdings match`, one line for each holding that does not match, and `not applied: ...`, the number of transactions the rebuild could not fully use, by reason. The check always compares the average cost, whichever method is chosen, within `analytics.reconcile_tolerance`. The flags:

| Flag | Meaning |
| --- | --- |
| `quantity_difference` | The rebuilt quantity differs from the holdings by more than the tolerance. Look for a transaction the export has no row for, or a row that is not classified |
| `value_difference` | The quantities agree, but the average cost differs by more than `value_pct` percent |
| `held_without_history` | The holdings show it, but no transaction bought it |
| `not_in_holdings` | The transactions leave shares that the holdings do not show |
| `cost_unavailable` | The quantities agree, but the rebuilt cost is unknown or in another currency than the holding's. It is neither a match nor a difference |
| `instrument_unresolved` | The holding has no instrument yet. Fix it under `Instruments` first |

`To fix` lists what needs you, grouped by kind:

- **`allocation_missing`**: a split with redemption, or a spin-off (Nordnet `Fission indlæg`: shares received with no cash). The cost of the original line cannot be split without the fraction, and the app never guesses it. Add an entry to the file `status` names (`config/local/cost_allocations.yaml` under `dev` and `prod`), filling in `cost_fraction`, for example from the issuer's notice:

    ```yaml
    entries:
      - {isin: DK0000000035, original_isin: DK0000000019, date: 2026-04-20, cost_fraction: 0.10}
    ```

    `cost_fraction` is above 0 and below 1. When `original_isin` is also empty, the original line could not be told from the export: fill that in too. A spin-off always needs it, because the export does not say which holding the shares came from. With the entry, the received shares take that fraction of the original holding's cost and keep its purchase dates, and the original holding keeps its shares and the rest of its cost. Without one, the received shares still count, but their cost, and the result of selling them, stay unavailable; no other holding's cost changes.

    When an event brings in several lines and none has an entry, `status` asks for an entry for each except the line that carries on. That line keeps the rest of the cost, so its share is never entered. Which line carries on is never guessed from quantities or names.
- **`allocation_incomplete`**: an event where the fractions entered for one original line do not fit. They must sum to exactly 1 when every incoming line has an entry, and to less than 1 otherwise, so that the line without an entry keeps the rest, whatever the number of lines without an entry. `status` shows the sum of your fractions and this rule. The cost from that line stays unavailable on every incoming line, and nothing is dropped. Change the fractions to fit: for example 0.9 and 0.1 when every line has an entry, or 0.6 and 0.3 when one line keeps the rest.
- **`held_without_history`** and **`history_incomplete`** (a sale of more shares than the ledger holds): export the account's transactions from its start and import them.
- **`cost_unknown`**: shares moved in from another broker. Their cost is unknown, so cost basis and realised results for that instrument stay unavailable. Exporting more history cannot fix it.
- **`cost_allocations entry <n> matches no event`**: an entry that no event used. It is not an error.

With no imported transaction or holdings, the section says `nothing to reconcile`. If the section cannot be computed, `status` says so and still exits 0.

## Broker mappings

> **One broker and one account per installation.** For a second one, run another copy of the app with its own database, `config/local/` and `.env`.

Your broker's exports are read through a mapping file, which describes the format of each export: encoding, separator, number and date style, which column holds which value, the transaction types, and the columns to hash or drop. `config/brokers/nordnet.yaml` ships with the app. `config show` lists each mapping in use with its version and file.

To add a broker without changing code:

1. Export the holdings and transactions files from your broker, and look at their format on your own machine. Never commit them, nor copy them into the repository: the hook and CI refuse any file with the header of a known export outside `tests/fixtures/synthetic/`.
2. Write `config/local/brokers/<broker>.yaml`, with `broker: <broker>`. The keys are in [brd/08](../brd/08-configuration.md#broker-mapping-files-configbrokersbrokeryaml), and `config/brokers/nordnet.yaml` and `tests/fixtures/synthetic/brokers/examplebroker/examplebroker.yaml` are examples. A file there named like a shipped one replaces it whole.
3. Set `enabled: [<broker>]` in `config/local/brokers.yaml`, replacing nordnet. One broker only. Switching broker in the same database is unsupported: start a fresh database.
4. Run `uv run agentic-investment-research config show`. A mistake in the mapping stops every command with a message that names the file and the key.

To ship a mapping with the app instead, put it in `config/brokers/`, with synthetic samples and their expected rows in `tests/fixtures/synthetic/brokers/<broker>/` and a case in `tests/contract/test_broker_mappings.py`. The `demo` and `test` profiles read only shipped mappings.

A broker mapping may set `reconciliation.accept_fee_excluded_cost: true` when that
broker's holdings sometimes report acquisition cost without purchase fees. `status`
then accepts either fee-inclusive or fee-exclusive holdings cost, reports which basis
matched, and continues to use fee-inclusive costs for valuation and realised results.

## Account hash key

Account numbers are replaced by a keyed hash as soon as an export is read, so the number itself is never stored, logged or shown. The key is `AIR_BROKERS__ACCOUNT_HASH_KEY`, at least 32 characters. It is a random value you create once, never a broker password:

```shell
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Put the result in `.env` in single quotes, as `AIR_BROKERS__ACCOUNT_HASH_KEY='...'`, and keep it with your other secrets. **Never change or lose it:** with another key, the same account gets another hash, and an import would take it for a different account. Commands that read no export do not need it.
