# Quickstart: ISIN required on import

Validates the spec end to end with the synthetic samples. Automated equivalents are in `tests/integration/test_isin_gaps.py` (plan, test design).

## Prerequisites

- `uv sync`, the database up (`docker compose up -d db`), migrations at head.
- The `test` profile, the test mapping folder of spec 010, an empty `config/instrument_overrides.yaml` (`instruments: []`).

## Steps

1. Copy `tests/fixtures/synthetic/brokers/nordnet/holdings.csv` and `transactions.csv` to the import folder. Run `uv run agentic-investment-research import --yes`.
   - Expected: both files `held back`; the holdings group for `Synthetic Tech Inc` (`missing_isin`) and the transactions group for `SYNSP` (`missing_isin`, `corporate_action`), each with an override; the lookup links; exit code 1; both files still in the import folder; `status` shows no new import.
2. Check the transactions file's interest, deposit and withdrawal rows are not listed (User Story 2).
3. Add to `config/instrument_overrides.yaml`:
   ```yaml
   instruments:
     - {match: {name: Synthetic Tech Inc}, isin: US0000000010, exchange: XNAS}
     - {match: {ticker: SYNSP}, isin: US0000000036, currency: USD}
   ```
   Run `import --yes` again.
   - Expected: both files imported and moved to `processed/`; exit code 0.
4. Set `brokers.lookup_links: []` in the profile and repeat step 1 with a fresh database.
   - Expected: the same held files, no `Where to look up` block.
5. Search the log output of steps 1 and 4 for `Synthetic Tech`, `SYNSP`, `US0000000010` and the file names.
   - Expected: no match; `import_file_held` lines carry `isin_gaps` counts only.
