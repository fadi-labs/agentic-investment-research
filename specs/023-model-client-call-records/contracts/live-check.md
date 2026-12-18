# Contract: `scripts/live_model_check.py`

Run by the maintainer only, after `az login` and slice 1's setup:

    uv run --env-file .env python scripts/live_model_check.py --live

Like `scripts/smoke_providers.py`, it needs `--live`, refuses when `CI` or `GITHUB_ACTIONS` is set, and is never run by pytest. It does not open the database.

## Steps

1. Load the settings. Stop and name the setting if `models.endpoint` is missing.
2. Name the rate that would be needed (`rate needed: <price currency> to <budget currency>`, or none when they are equal), from the settings only; it reads no database and looks nothing up, so the cost is shown in the price currency.
3. Send one call through the real client path (framework, guard, real transport) with a made-up one-line prompt and the cheapest configured agent's limits, with a recording store in memory instead of the database. Print: outcome, a `reason:` line when it failed, safety outcome, attempts, tokens, cost in the price currency, latency. Print no prompt, answer, token or header. When signing in failed, the reason uses the wording `health` uses for the same cause (`not_signed_in`, `cli_missing`, `login_expired`, `no_access`, else the unknown wording), never the text of the Azure SDK error, and since no request was sent the script prints `attempts: 0 (no request was sent)` and `latency: none`. The stored call record is not changed by this: it still holds the attempt that failed to get a token (`attempts` 1), as in `data-model.md`. Any other failure prints the failure reason name.
4. Send the same request body with a made-up `api-key` header through a separate plain HTTP call. Expect HTTP 401 or 403. Print `key access refused: yes` or `NO: key access is on`, the latter exiting with an error. A network error on this request prints `not checked, the key request failed`, never `NO: key access is on`, and also exits 1.
5. Print the lines to paste into the completion record, without ids or names.

## Exit status

0 when step 3 is `completed` and step 4 is refused; 1 otherwise; 2 when the script refused to start.

## Tests

`test_live_model_check.py`: refuses in CI and without `--live`; prints no marker from a fake token, key or prompt; with a signed-out credential prints the `health` wording, no SDK text (also not in the logs), `attempts: 0` and `latency: none`, still prints the key line and exits 1; exits 1 when the fake service accepts the made-up key. Uses `httpx.MockTransport`.
