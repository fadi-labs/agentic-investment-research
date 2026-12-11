# Quickstart: Instruments

Runnable checks that the slice works. Output formats are in [contracts/cli.md](contracts/cli.md), settings in [contracts/settings.md](contracts/settings.md), tables in [data-model.md](data-model.md).

## Prerequisites

As in `specs/009-import-ledger-storage/quickstart.md`: `uv sync`, Docker, `.env` with the database and hash key variables, `docker compose up --wait postgres`, and one Nordnet account in `config/local/portfolio.yaml`.

For the synthetic samples, a local mapping that knows their market names: copy `config/brokers/nordnet.yaml` to `config/local/brokers/nordnet.yaml` and set

```yaml
markets:
  Synthetic Copenhagen: XCSE
  Synthetic Nasdaq: XNAS
  Synthetic Xetra: XETR
```

## Automated

```text
uv run pytest tests/unit -k "instrument or sleeve or isin or settings or broker_mapping"
uv run pytest tests/integration -k "instrument or demo"
uv run pytest -n auto
```

All checks in `CLAUDE.md` must pass.

## By hand (dev profile)

1. `uv run agentic-investment-research config show` → lists `instrument_overrides`; settings version 7.
2. Copy `tests/fixtures/synthetic/brokers/nordnet/holdings.csv` and `transactions.csv` into `data/imports/` and run `import --yes` → the `Instruments:` line with at least one unresolved (the US stock without an ISIN).
3. `status` → `Unresolved` lists `"Synthetic Tech Inc"` with `missing_isin` and an override to copy; held instruments without a type are listed under `No sleeve` with `missing_type`.
4. Add the suggested override, with `isin: US0000000010` and `exchange: XNAS`, an override for the spin-off, `{match: {ticker: SYNSP}, isin: US0000000036, exchange: XNYS, currency: USD, type: stock}`, and type overrides for the other holdings, to `config/local/instrument_overrides.yaml`. The spin-off has no price currency, so its override sets `currency: USD`; without it `status` lists the spin-off as `missing_currency` with `{match: {ticker: SYNSP}, currency: <CCY>}` to copy. Run `status` → nothing unresolved; each held instrument has a sleeve.
5. Run `status` again → same output; the `instrument_resolution` row's `resolved_at` did not change.
6. Put a broken entry in the overrides file (an ISIN with a wrong last digit) and run `status` → exits non-zero, naming the file and `isin`, not the value.
7. Set `markets.benchmark_per_market.XCSE` to a synthetic entry in `config/local/markets.yaml` and run `status` → `1 benchmark` counted, `XCSE` gone from `Markets without a benchmark`.

Afterwards, remove the local files and `data/imports/` contents; nothing real was used.
