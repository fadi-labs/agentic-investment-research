# Model calls

How the app calls the model service, signs in, counts the cost and records each call, and how to check by hand that it all works. Back to the [README](../../README.md). Settings are in [configuration](configuration.md). Creating the Azure side is in [Foundry setup](foundry-setup.md).

No agent exists yet: this is the client that the agents will use. It sends no portfolio data by itself, and nothing in this page calls a model unless you run the live check.

## Signing in

The app calls the Responses API of the resource in `models.endpoint` with a bearer token from Microsoft Entra ID. It never uses a key: key access is turned off on the resource. The token comes from the credentials in `models.auth.credential_chain`, in order. On your machine that is `az login`; the `environment` entry needs `AIR_MODELS__CLIENT_ID`, `AIR_MODELS__TENANT_ID` and `AIR_MODELS__CERTIFICATE_PATH`. The app asks for a token only when it makes a call, and `health` asks once.

In the `demo` and `test` profiles every call is answered from recorded responses. No sign-in, no network and no endpoint are needed.

## The `foundry` line of `health`

| Line | Meaning |
| --- | --- |
| `foundry: ok (signed in through azure_cli)` | A token was obtained. The line names the credential, never the token |
| `foundry: failed. not signed in; run az login` | No credential could sign in. Run `az login` |
| `foundry: failed. the Azure CLI is not installed or not on the path` | Install the Azure CLI, or put it on the path |
| `foundry: failed. the az login has expired; run az login again` | Sign in again |
| `foundry: failed. signed in, but the account has no access to the Foundry scope; check the role (Cognitive Services User) and the tenant` | The account is signed in but has no right to the scope |
| `foundry: failed. no answer within <n> seconds` | `models.token_check_timeout_seconds` passed |
| `foundry: failed. sign-in failed; run az login, then health again` | Any other cause |
| `foundry: not configured, set AIR_MODELS__ENDPOINT` | The endpoint, or the identity of the `environment` credential, is not set |
| `foundry: not needed (recorded responses, no sign-in)` | The `demo` and `test` profiles |

A failed line never changes the exit code of `health`.

## Retries, limits and the cap

A call has the limits of its agent in `models.agents`: the model, `max_output_tokens`, `timeout_seconds` and the reasoning effort. A caller cannot raise them. A timeout, a lost connection, HTTP 429 and HTTP 5xx are tried again, up to `models.max_retries` times, after a wait of `models.retry_backoff_seconds`, doubled each time or the service's `Retry-After`, whichever is longer. A wait that would pass the call's time limit is not made, and the call ends as failed with the reason `timeout`. A guardrail block, a refusal, a bad request, a refused permission and a redirect (HTTP 3xx, which is never followed and ends `failed` with the reason `redirected`) are never repeated. The time limit covers the whole attempt, including getting a token. One extra attempt follows an HTTP 401 after the token is renewed.

Before each attempt the month's recorded cost is checked against `budget.model_monthly_cap`. At the cap nothing is sent and the call ends `budget_reached`. At `budget.model_monthly_warn_at` the call goes ahead with a warning, and the log has a `model_spend_warning` line. The month is the calendar month in `markets.timezone`.

## Cost and the exchange rate

The cost is computed in code, never by the model: `(input tokens x input price + output tokens x output price) / 1,000,000`, from `models.prices_per_million_tokens`, converted from `models.price_currency` to `budget.currency` with a stored rate. Reasoning tokens are part of the output tokens and are counted once.

The rate is the latest stored one on or before the call's day, or the exact inverse of the opposite pair. Prices are in USD and the budget is in DKK by default, so a USD to DKK rate must be stored. The app stores only the rates of the currencies in your portfolio, watchlist and benchmarks, so a portfolio with nothing in USD has no USD rate, and a call then ends as `failed` with the reason `no_rate` before anything is sent. Run `import` with at least one USD instrument, or add one to the watchlist, so that the rate is fetched. A call is never counted as free.

If the database cannot be used while a call is made (the month's spend cannot be read, or the record cannot be written) or the rate cannot be read, the call stops with a clear error that names no prompt, answer or token, instead of ending quietly. This is on purpose: a paid call that is not recorded would escape the monthly cap. When only the record failed, the error still carries the completed result.

## What is recorded

Each call writes one row to `agent_calls`, and each run one row to `research_runs`: the agent, its version, the instructions hash, the model, the schema version, a hash of the input, the names of the tools asked for, tokens, cost with the rate used, attempts, latency, the outcome, the safety outcome and the guardrail category names. Reasoning tokens are empty when the service gave no detail, never 0. No prompt, answer, refusal text, tool argument, header, token or address is stored, logged or put in a trace. The fields are in [the domain model](../architecture/domain-model.md).

The outcomes are `completed`, `blocked_input`, `filtered_output`, `refused`, `incomplete`, `failed` and `budget_reached`.

## The live check

Once, by hand, after `az login` and the [Foundry setup](foundry-setup.md), confirm that a real call works and that key access is refused:

```bash
uv run --env-file .env python scripts/live_model_check.py --live
```

It sends one made-up one-line call with the cheapest agent's limits, through the same client path as the app, with an in-memory store: it never opens the database. Then it sends the same body with a made-up `api-key` header and expects HTTP 401 or 403. It prints the outcome, a `reason:` line when the call failed, the safety outcome, attempts, tokens, the cost in the price currency, the latency and `rate needed: <price currency> to <budget currency>` (the rate is only named, not looked up) and `key access refused: yes` (or `NO: key access is on`, which is an error, or `not checked, the key request failed` after a network error, which also exits 1). If you are signed out of Azure, the reason is the same wording as `health` (for example `not signed in; run az login`), the check shows `attempts: 0 (no request was sent)` and `latency: none`, and it still runs the key check and exits 1. It prints no prompt, answer, token, header, Azure error text or address. Exit status 0 means the call completed and the key was refused, 1 that one of them did not happen, and 2 that the script refused to start: without `--live`, in CI or without `models.endpoint`. It is never run by the tests or in CI.
