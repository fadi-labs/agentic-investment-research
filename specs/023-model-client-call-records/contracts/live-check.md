# Contract: `scripts/live_model_check.py`

Run by the maintainer only, after `az login` and slice 1's setup:

    uv run --env-file .env python scripts/live_model_check.py --live

Like `scripts/smoke_providers.py`, it needs `--live`, refuses when `CI` or `GITHUB_ACTIONS` is set, and is never run by pytest. It does not open the database.

## Steps

1. Load the settings. Stop and name the setting if `models.endpoint` is missing.
2. Look up the rate for the price and budget currencies in the settings only to say which is needed; it reads no database, so the cost is shown in the price currency.
3. Send one call through the real client path (framework, guard, real transport) with a made-up one-line prompt and the cheapest configured agent's limits, with a recording store in memory instead of the database. Print: outcome, safety outcome, attempts, tokens, cost in the price currency, latency. Print no prompt, answer, token or header.
4. Send the same request body with a made-up `api-key` header through a separate plain HTTP call. Expect HTTP 401 or 403. Print `key access refused: yes` or `NO: key access is on`, the latter exiting with an error.
5. Print the lines to paste into the completion record, without ids or names.

## Exit status

0 when step 3 is `completed` and step 4 is refused; 1 otherwise; 2 when the script refused to start.

## Tests

`test_live_model_check.py`: refuses in CI and without `--live`; prints no marker from a fake token, key or prompt; exits 1 when the fake service accepts the made-up key. Uses `httpx.MockTransport`.
