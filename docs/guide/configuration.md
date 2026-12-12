# Configuration

How settings are layered and how to write them. Every setting and its default is in the [configuration reference](../../config/README.md). Back to the [README](../../README.md).

## Show the settings in use

```shell
uv run agentic-investment-research config show
```

This prints the settings in use, with the profile, settings version and settings hash. Secrets are masked, but the output can contain your accounts, limits and watchlist, so do not share it.

## Where settings come from

The defaults are in `config/*.yaml`. Each source below overrides the ones above it:

| Source | Example |
| --- | --- |
| Profile, `config/profiles/<profile>.yaml` | `policy: {max_single_stock_weight: 0.06}` |
| Your own values, `config/local/<area>.yaml` (git-ignored) | `max_single_stock_weight: 0.05` in `config/local/policy.yaml` |
| `.env` (git-ignored) | `AIR_POLICY__MAX_SINGLE_STOCK_WEIGHT=0.04` |
| Environment variable | `AIR_POLICY__MAX_SINGLE_STOCK_WEIGHT`, set in your shell |

Keep personal values in `config/local/`. The `demo` and `test` profiles ignore that folder, but not `.env` or environment variables.

## Profiles

`AIR_PROFILE` selects the profile: `dev` (the default), `test`, `demo` or `prod`. Set it in `.env` or for the current shell:

```powershell
$env:AIR_PROFILE = "demo"     # PowerShell; undo with: Remove-Item Env:AIR_PROFILE
```

```bash
export AIR_PROFILE=demo       # bash; undo with: unset AIR_PROFILE
```

## Secrets

API keys and the Foundry endpoint and identity can only be set in `.env` or the shell, never in YAML. Fill in what you have in the `.env` you copied from `.env.example` during [set-up](getting-started.md#set-up).

Put secrets in single quotes, such as `AIR_PROVIDERS__EODHD_API_KEY='your-key'`. Without them, text after a space and `#` is lost, and double quotes change backslashes.

## How to write values

In YAML and in variables:

- Write numbers plainly, such as `50` or `0.07`. Forms such as `.5`, `050`, `1_000`, `1.5e+3` and `0x1F` are errors.
- In YAML files, put quotes around text that looks like a number, a time, `null`, or a yes/no word such as `true`, `no` or `on`. For example, `id: "1"`.
- A variable sets one top-level key. Set a nested key with a map, which changes only the keys it names: `AIR_MODELS__RUN={max_research_items: 5}`. In `config/local/models.yaml`, write `run: {max_research_items: 5}`.
- YAML tags such as `!!str` are errors.
- An area in a profile file, and every setting that is a map, such as `sleeve_rules`, need at least one entry. None of them may be `null`. To keep the default, leave the name out or comment it out, instead of leaving it empty.
- Every `.env` line must be blank, a comment or `NAME=value` on one line, with only letters, digits and underscores in the name. `export` may come first.
- A known variable that is empty or holds only a comment, such as `AIR_PROFILE=# demo`, counts as not set. Secrets are plain text, so a secret may start with `#`. An unknown `AIR_` variable is always an error, also when it is blank.
- A key with nothing after it, or only a comment, such as `max_broad_etf_weight: # 0.3`, is an error, even if a later source overrides it. Write `null` or `~` to set null.
- Write `AIR_` names in capitals. On Linux and in `.env`, a name such as `air_profile` is an error.

## Mistakes

Any mistake, including an unknown setting or `AIR_` variable, stops every command with a message that says what to fix. Messages leave out values, and names that could contain a secret or a held instrument. An unknown name in `portfolio`, `watchlist`, `brokers`, `providers` or `models`, or in place of an area, is therefore reported only by its file and parent setting, or its line in `.env`.
