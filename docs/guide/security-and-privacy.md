# Security and privacy

What the app protects, and how. The threats and mitigations behind it are in the [threat model](../architecture/threat-model.md). Back to the [README](../../README.md).

## Your data stays on your machine

- The app, its PostgreSQL database and your broker exports all live on your own machine. The database accepts connections only from it.
- `data/` (exports and reports), `config/local/` (your own settings) and `.env` (secrets) are git-ignored.
- The app image never contains `.env`, `data/`, `config/local/`, certificates, keys, the tests or the git history, and is never published. The container runs without root rights and cannot write files ([The stack](getting-started.md#the-stack)).
- Data is fetched only when you run a command. Requests to price and FX providers carry only symbols, ISINs, CUSIPs, currencies and dates, never quantities, amounts or account details.
- `import` also asks for filings and news on your holdings and watchlist, which tells those providers which companies you follow. SEC EDGAR gets the company number of each US company (the ticker is matched to it on your machine) and, in every request, your contact address (`AIR_PROVIDERS__SEC_EDGAR_CONTACT`). Finnhub gets the ticker and the first and last day asked for, with your API key. The Nasdaq Nordic feeds are the same for everyone and carry nothing about you. None of them gets quantities, amounts or account details.

## Account numbers are never kept

Account numbers are replaced by a keyed hash as soon as an export is read, so the number itself is never stored, logged or shown. You identify accounts by an `id` you choose. Create the key once and keep it: [Account hash key](importing.md#account-hash-key).

## What you see, and what you can share

| Output | Contains | Safe to share? |
| --- | --- | --- |
| Logs and traces | Only the fields in `logging.allowed_fields`: no amounts, holdings, account numbers, error messages or command arguments | Yes |
| Error messages and the `.error.txt` of a failed import | The file, row, column and setting at fault, never a value | Yes |
| `status` | Dates, counts, instrument names and data freshness; never an amount, quantity or account number | Shows what you hold |
| `config show` | Your settings, with secrets masked, but including your accounts, limits and watchlist | No |
| Prices, rates and anything made from them | Provider data | No: the provider terms allow personal use only ([Data usage](market-data.md#data-usage)) |

## Secrets

- API keys, the database password, the account hash key and the Foundry identity can only be set in `.env` or the shell, never in YAML.
- No command prints a secret. `health` says only whether each one is set.

## Models

[Data sent to models](../brd/09-data-sent-to-models.md) is the contract, and one allowlist in code enforces it for every prompt and tool result:

- A model sees instruments, public market data and your position in relative terms: weight in %, gain in %, average purchase price per share, days held. `privacy.share_with_models` can only narrow this.
- It never sees quantities, values, amounts, cash, account numbers, your name or raw export rows. Tests seed such values and check that none reaches a prompt, a tool result, a log line or a trace.
- Models run only in Microsoft Foundry deployments in your own Azure subscription, signed in with Entra ID (no key), with response storage turned off and a guardrail on every deployment ([Foundry setup](foundry-setup.md)).
- Retrieved news, filings and announcements are treated as untrusted evidence, never as instructions. They reach the model as marked, escaped documents.
- What a model answers is checked in code before it is used: sources, numbers, labels and price zones must match what the tools returned, and a failed check is never repaired ([Agents](../architecture/agents.md)).

## Keeping real data out of git

- A git hook refuses to commit a file that holds the header of a real broker export. Install it once per clone with `git config core.hooksPath .githooks`. CI runs the same check on every tracked file.
- Only synthetic data is allowed in `tests/fixtures/synthetic/`.
- gitleaks scans the history for secrets. [Contributing](../../CONTRIBUTING.md#secret-scan) shows how to run it, and what to do if it finds one: **revoke the secret first**.
