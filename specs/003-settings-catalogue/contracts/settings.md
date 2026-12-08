# Settings contract: changes to slice 2

Extends [the CLI contract of slice 2](../../002-typed-settings/contracts/cli.md). Exit codes and everything not listed here stay the same.

## `config show`

Prints 20 areas, with `# settings version: 2`. Environment-only settings print as `'********'` or `null`.

## Messages

```text
Invalid settings:
- config/local/providers.yaml: eodhd_api_key: must be set with AIR_PROVIDERS__EODHD_API_KEY, not in a file
- config/models.yaml: auth.mode: must not be api_key while auth.disable_local_auth is true (config/models.yaml)
- config/local/models.yaml: agents.research.model: must have a price in prices_per_million_tokens (config/models.yaml)
- AIR_MODELS__ENDPOINT (.env): must be https://<resource>.openai.azure.com/openai/v1/
- config/local/privacy.yaml: share_with_models.quantity: unknown setting
- .env: line 4: unknown AIR_ variable
- environment: contains an unknown AIR_ variable
- config/local/portfolio.yaml: contains an unknown setting
- config/local/models.yaml: agents.research: contains an unknown setting
- config/profiles/dev.yaml: contains an unknown setting
- config/local/markets.yaml: benchmark_per_market: contains an invalid market
- config/local/models.yaml: prices_per_million_tokens: contains an incomplete entry
- config/local: cannot be read
- .env: cannot be read
```

- The source of a conflict is the source of the first setting named, and the one in brackets is the source of the second.
- A hidden name gives the closest setting above it, the file, or for `.env` the line.
- A broken link, a denied path and a file where a folder belongs (or the reverse) all give "cannot be read". A path that does not exist keeps the slice 2 rules: "missing file" or "missing folder" if required, and no problem if optional.

## Environment variables

| Variable | Meaning |
| --- | --- |
| `AIR_PROFILE` | As before |
| The nine variables in [spec.md](../spec.md), User Story 2 | Plain text. The only way to set these settings |
| `AIR_<AREA>__<KEY>` | Any other top-level setting. A map changes only the keys it names, such as `AIR_MODELS__RUN={max_research_items: 5}` |

An unknown `AIR_` variable is always an error, also when it is blank.

## `.env.example`

One `NAME=` line for `AIR_PROFILE` and each of the nine variables, grouped with short comments. The first comment says to copy it to `.env` and put secrets in single quotes.

## Marking a value that is not a setting

In `domain/` and `application/`, end the line with `# not a setting: <reason>`. The reason is required.
