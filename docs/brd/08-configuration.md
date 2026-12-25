# 08 Configuration and settings

**Rule: nothing business-relevant is hard-coded.** Limits, budgets, markets, currencies, brokers, providers, models and rules are settings with documented defaults. Code reads them through a typed settings layer; the domain receives them as values (for example an `InvestmentPolicy` object), never by reading files itself.

## How settings work

- **Files:** `config/*.yaml`, one file per area (below), checked into the repository with the defaults shown here.
- **Profiles:** `dev`, `test`, `demo`, `prod`. A profile file (`config/profiles/<name>.yaml`) overrides only what differs. The `demo` profile uses the synthetic portfolio, a separate database and recorded responses. Each profile has its own database (`database.name`), so development code never changes real data. In the `demo` profile the name must end in `_demo`, and in every other profile it must not, whichever source sets it; a violation stops start-up.
- **Local overrides:** `config/local/*.yaml` (git-ignored) for the user's own values, for example their watchlist and policy limits. The `demo` and `test` profiles ignore this folder, so real accounts and limits cannot show up in a demo or affect a test.
- **Secrets:** environment variables or a `.env` file (git-ignored) only: data-provider API keys and the database user name and password. Never in YAML. There is no Foundry key: the app signs in with Entra ID (ADR-0015). The Foundry endpoint and the service principal's client id, tenant id and certificate path are environment variables; the certificate file itself is mounted read-only from outside the repository. The client id, tenant id and certificate path are unused by default: the app signs in with `az login` on the host (ADR-0019). The key that hashes broker account numbers is one too. These sixteen settings are **environment-only** (table below): an error in any YAML file, masked in `config show`, left out of the settings hash and null when not set. `.env.example` lists them.
- **Precedence:** defaults < profile < local overrides < environment variables. A process variable wins over the same one in `.env`. Maps merge key by key; lists and single values are replaced. An area in a profile file, and a setting that is a map, needs at least one entry in every source that sets it, so a map cannot be emptied or replaced by another kind of value. This holds at every depth. No map may be null.
- **Environment variables:** `AIR_PROFILE` selects the profile (`dev` when unset). `AIR_<AREA>__<KEY>` sets one setting, for example `AIR_POLICY__MAX_SINGLE_STOCK_WEIGHT=0.05`, with the value written as in YAML, except that environment-only settings are plain text. Nested keys are set with a map, such as `AIR_MODELS__RUN={max_research_items: 5}`. A known variable that is empty or holds only a comment counts as not set. Names are in capitals; an `AIR_` name with small letters is an error. An unknown `AIR_` variable is always an error, even if it is blank, holds only a comment or is repeated in `.env`, because it can be a mistyped secret or a secret joined to its name.
- **`.env` format:** every line is blank, a comment or `NAME=value` on one line, with only letters, digits and underscores in the name and optionally `export` first. Any other line is an error. Secrets belong in single quotes, because unquoted text after a space and `#` is a comment, and double quotes change backslashes.
- **Empty values:** a key with nothing after it, or only a comment, is an error in every source, even if a later source overrides it. Only a written `null` or `~` sets null. An empty or comment-only profile or local file changes nothing.
- **Number format:** numbers are written plainly, such as `50` or `0.07`, and load exactly. Other forms, such as `.5`, `050`, `1_000`, `1:30` or `1.5e+3`, are errors, so text that looks like a number needs quotes.
- **Validation:** all settings are Pydantic models, validated at start-up; an invalid value stops the app with a clear message. Unknown keys, `AIR_` variables and file names are errors. A settings file or folder, or `.env`, that exists but cannot be read is an error too, also if it is a broken link.
- **Error messages:** they contain no values and no part of a secret. An unknown name is shown only inside an area that holds neither environment-only settings nor instruments. It is hidden in `portfolio`, `watchlist`, `markets`, `instrument_overrides`, `cost_allocations`, `brokers`, `providers`, `models` and `database`, and where an area name belongs. The message then gives the source and the closest setting, or the line in `.env`. Entries of maps whose keys the user chooses are never named.
- **Locked settings:** "only" in the tables below marks a setting that accepts a single value, because an FR, NFR or ADR requires it. Changing one needs a decision and a code change.
- **Hard-coded values:** a test searches `domain/` and `application/` for numbers, times and the names used in `config/`. A value that is not a setting gets `# not a setting: <reason>` at the end of its line.
- **Traceability:** each run records a hash and version of the effective settings (secrets excluded), so results can be reproduced.
- **Visibility:** `config show` prints the effective settings with secrets masked.

## Environment-only settings

| Setting | Variable |
| --- | --- |
| `providers.twelvedata_api_key` | `AIR_PROVIDERS__TWELVEDATA_API_KEY` |
| `providers.eodhd_api_key` | `AIR_PROVIDERS__EODHD_API_KEY` |
| `providers.massive_api_key` | `AIR_PROVIDERS__MASSIVE_API_KEY`. Needed only when a routing list holds `massive` (spec 028) |
| `providers.finnhub_api_key` | `AIR_PROVIDERS__FINNHUB_API_KEY` |
| `providers.sec_edgar_contact` | `AIR_PROVIDERS__SEC_EDGAR_CONTACT`. The contact (an e-mail address) the SEC requires in the User-Agent of every request. With none, no SEC request is sent (spec 024) |
| `models.endpoint` | `AIR_MODELS__ENDPOINT`, only `https://<resource>.openai.azure.com/openai/v1/` |
| `models.client_id` | `AIR_MODELS__CLIENT_ID` |
| `models.tenant_id` | `AIR_MODELS__TENANT_ID` |
| `models.certificate_path` | `AIR_MODELS__CERTIFICATE_PATH` |
| `models.subscription_id` | `AIR_MODELS__SUBSCRIPTION_ID`. The subscription the Foundry setup may change (spec 022) |
| `models.resource_group` | `AIR_MODELS__RESOURCE_GROUP` |
| `models.resource_name` | `AIR_MODELS__RESOURCE_NAME`. Letters, digits and hyphens; also the start of the endpoint |
| `models.project_name` | `AIR_MODELS__PROJECT_NAME` |
| `budget.alert_recipient` | `AIR_BUDGET__ALERT_RECIPIENT`. E-mail address of the budget alert |
| `evaluation.github_repository` | `AIR_EVALUATION__GITHUB_REPOSITORY`. `owner/name` of the repository that runs `live-evals` |
| `database.user` | `AIR_DATABASE__USER` |
| `database.password` | `AIR_DATABASE__PASSWORD` |
| `brokers.account_hash_key` | `AIR_BROKERS__ACCOUNT_HASH_KEY`, at least 32 characters. The key of the hash that replaces account numbers on import. Create it once and never change it: a new key makes the same account look like another |

## Settings catalogue (defaults)

Accepted values and the rules between settings are in `specs/002-typed-settings/spec.md` and `specs/003-settings-catalogue/spec.md`, except where this page differs: ADR-0018 removed the `schedule` and `notifications` areas and changed a few settings (settings version 4). Slice 5 added `database.yaml` (settings version 5; `specs/005-database-migrations/spec.md`). Spec 008 added `brokers.account_hash_key` and the broker mapping files (settings version 6; `specs/008-broker-mapping-files/spec.md`). Spec 010 added `instrument_overrides.yaml`, the new watchlist and benchmark fields and the `markets` key of the broker mappings (settings version 7; `specs/010-instrument-resolution/contracts/settings.md`). Spec 011 added `brokers.lookup_links` and the log field `isin_gaps` (settings version 8; `specs/011-strict-isin-import/contracts/settings.md`). Spec 012 added `providers.fx_calendar`, the `symbols` key of override entries and the market data log fields (settings version 9; `specs/012-prices-fx/contracts/settings.md`). Spec 015 added `cost_allocations.yaml` and the reconciliation log fields (settings version 10; `specs/015-ledger-rebuild-cost-basis/contracts/settings.md`). Spec 016 added the valuation log fields (settings version 11; `specs/016-valuation-exposure-concentration/contracts/settings.md`). Fee-basis reconciliation in broker mappings is settings version 12. Spec 021 added `technicals.structure` (settings version 13; `specs/021-market-structure-levels/contracts/settings.md`). Spec 022 added `models.deployment_capacity` and six environment-only values for the Foundry setup (settings version 14; `specs/022-foundry-setup-as-code/contracts/settings.md`). Spec 023 added `models.max_retries`, `models.retry_backoff_seconds` and `models.token_check_timeout_seconds` (settings version 15; `specs/023-model-client-call-records/contracts/settings.md`). Spec 024 added `evidence.yaml`, `providers.sec_edgar_contact` and the filings log fields (settings version 16; `specs/024-sec-filings-fundamentals/contracts/settings.md`). Spec 026 added `research_tools.yaml` (settings version 18; `specs/026-research-tools-allowlist/contracts/settings.md`). Spec 037 added the optional `ticker` of a watchlist entry (settings version 25; `specs/037-shared-update-step/data-model.md`). Spec 039 added the log field `category` (settings version 26; `specs/039-portfolio-assessor/data-model.md`).

### `portfolio.yaml`

| Setting | Default |
| --- | --- |
| `base_currency` | DKK |
| `currencies` | [DKK, USD, EUR] |
| `accounts` | list of {id, broker, type, label}; type examples: regular, tax-advantaged, pension. Exactly one account, whose `broker` equals the one entry in `brokers.enabled`. Empty or multiple entries fail with `must have exactly one account`; a mismatch fails with `must use the enabled broker`. The shipped empty list is a template: configure one account before the first command that loads settings. The `id` can be renamed later without losing the imported history |
| `sleeve_rules` | map of instrument or tag to sleeve (core, core_stock, opportunity); default `{broad_etf: core, stock: core_stock}`. Keys are tried in this order for a held instrument: its ISIN (checked like any ISIN), its tags, then its type key (`stock`, `broad_etf` or `narrow_etf`). The first match decides; tags that map to different sleeves, or no match, give no sleeve and are listed by `status` |

### `policy.yaml`

| Setting | Default |
| --- | --- |
| `max_single_stock_weight` | 0.07 |
| `max_broad_etf_weight` | null (no cap) |
| `max_narrow_etf_weight` | 0.15 |
| `opportunity_sleeve_cap` | 0.15 |
| `opportunity_sleeve_mode` | paper (paper or live) |
| `review_drop_threshold` | 0.10 |
| `review_drop_basis` | {core: purchase_price, core_stock: purchase_price, opportunity: recent_high} |
| `max_data_age_trading_days` | 1 |
| `min_sources_per_material_claim` | 1 |
| `max_critic_rounds` | 1 |
| `limit_scope` | new_positions (caps block only new positions that would start above them; top-ups allowed with an info note; existing holdings above a cap are info only, no alert). Option: all_positions (see brd/02) |

### `markets.yaml`

| Setting | Default |
| --- | --- |
| `research_markets` | [XCSE (Nasdaq Copenhagen), XNAS, ARCX (NYSE Arca)] |
| `tracked_only_markets` | [XETR] |
| `instrument_types` | [stock, etf] |
| `exchange_calendars` | {XCSE: XCSE, XNYS: XNYS, XNAS: XNAS, ARCX: XNYS, XASE: XNYS, XETR: XETR} (market to the name of its calendar in a calendar library; every listed market needs one) |
| `timezone` | Europe/Copenhagen (display) |
| `benchmark_per_market` | {XCSE: null, XNYS: null, XNAS: null, ARCX: null, XASE: null} (user-set index ETF per research market; null means not chosen yet, otherwise a map with `name`, `isin`, `exchange` and `currency`, and optionally `type`, `etf_kind`, `sector` and `country`; the ETF may be listed on another exchange than the market); used by relative strength, analytics and the track record; prices fetched like holdings |

### `watchlist.yaml`

| Setting | Default |
| --- | --- |
| `instruments` | [] (list of {name, isin, exchange, currency, tags} and optionally `type` (stock or etf), `etf_kind` (broad or narrow, for an etf), `sector`, `country` and `ticker`, which are never guessed; `type: etf` stops company filings for the instrument; `ticker` is used for filings and news when no broker file names the instrument, and a broker file's ticker wins; the ISIN has a check digit; tags are free-form but not `stock`, `broad_etf` or `narrow_etf`, for example sector or theme; example list for demo to follow; user list in `config/local/`) |
| `max_size` | 40 |

### `instrument_overrides.yaml`

Manual corrections and reference data for instruments the exports cannot give (spec 010). An entry may also have `symbols: {twelvedata: <text>, eodhd: <text>}`, the symbol each price provider uses for the instrument (spec 012). It beats a symbol found by search, counts as something to set, and `status` suggests it where a search found no symbol. Put your own entries in `config/local/instrument_overrides.yaml`; the shipped file is empty. The synthetic entries for the demo portfolio are in `config/profiles/demo.yaml`, which the `demo` profile reads. `status` names the file that supplies the overrides under the profile: the local file under `dev` and `prod`, the profile file under `demo`, and the shipped file under `test`.

| Setting | Default |
| --- | --- |
| `instruments` | [] (list of entries; each has `match` with exactly one of `name`, `ticker` or `isin`, and at least one of `isin`, `exchange` (MIC), `currency` (three capital letters), `type`, `etf_kind`, `sector`, `country` or `tags`; no two entries with the same match; an override beats the broker's row, except `currency`, which only fills the price currency of a transaction that has none) |

`status` lists each gap with the entry to copy, and reports entries that conflict or match nothing. Messages name the file and key, never an entry's value. Unknown names inside this area are not shown.

### `cost_allocations.yaml`

The fraction of the original line's cost that goes to the shares of one split with redemption (spec 015). The broker's export does not say it, and it is never guessed: without an entry, the cost of the redemption shares stays unavailable (`allocation_missing`) and `status` lists the event under `To fix`, with the entry to copy. An entry has `isin` (the redemption shares), `original_isin` (the line whose cost is split), `date` (the trade date the redemption shares came in) and `cost_fraction` (above 0 and below 1, such as `0.10`). All four are required, and unknown keys are refused. No two entries may have the same `isin`, `original_isin` and `date`. An entry that matches no event is not an error: `status` reports it by its position. Put your own entries in `config/local/cost_allocations.yaml`; the shipped file is empty, and the demo portfolio needs none. `status` names the file that supplies the entries under the profile, as it does for the overrides.

| Setting | Default |
| --- | --- |
| `entries` | [] (list of {isin, original_isin, date, cost_fraction}) |

### `brokers.yaml`

| Setting | Default |
| --- | --- |
| `enabled` | [nordnet]. Exactly one broker; empty, multiple or duplicate entries fail with `must have exactly one broker` |
| `mappings_folder` | config/brokers (one mapping file per broker, below) |
| `import_folder` | data/imports |
| `processed_folder` | data/imports/processed |
| `failed_folder` | data/imports/failed |
| `max_file_mb` | 20 (larger files go to `failed/` unread) |
| `stale_after_days` | 7 (stale-portfolio warning in reports and `status`) |
| `lookup_links` | A list of `{label, url}`: public pages for looking up an ISIN or an exchange, shown by `import` when it holds a file back for ISIN gaps, in this order. Defaults: the Nasdaq-listed and other US-listed symbol lists (no ISINs), ESMA's register of instruments (ISINs, EU and Denmark), Nasdaq Nordic shares and the Xetra instrument lists. `label` is 1 to 80 characters without control characters, `url` an absolute `https://` address, at most 20 entries; `[]` shows none. A list is replaced as a whole |
| `account_hash_key` | environment-only, null when not set. Needed only to parse an export with a hashed column |

#### Broker mapping files (`config/brokers/<broker>.yaml`)

One file per broker; it describes how that broker's exports map to the canonical model in brd/07-broker-import.md. Shipped default: `nordnet.yaml`, in the folder `mappings_folder`. Under `dev` and `prod`, a file with the same name in `config/local/brokers/` replaces the shipped one whole, without merging; `demo` and `test` never read that folder. Only the broker in `enabled` is read, and an enabled broker without a file is an error. Every enabled mapping is validated at start-up with the other settings, and is part of the settings hash; `config show` lists each with its version and file. A file ending in `.yml` is an error; other files and subfolders are ignored.

Every key not marked optional is required, and unknown keys are errors. Positions and row numbers count from 1.

| Key | Accepted |
| --- | --- |
| `broker` | Lower-case letters, digits and `_`, equal to the file name without `.yaml` |
| `version` | Whole number, 1 or more |
| `holdings`, `transactions` | One section per export kind. At least one of the two |
| `<kind>.detect.headers` | Header signature: at least two distinct header names, all in the header row of every file of this kind. No signature may be part of another enabled one |
| `<kind>.detect.file_name` | Optional. A file-name pattern with `*` and `?` |
| `<kind>.encoding` | `auto` (byte-order mark decides; UTF-8 without one), `utf-8` or `utf-16` (needs a byte-order mark) |
| `<kind>.separator` | `"\t"`, `";"`, `","` or `"\|"` |
| `<kind>.decimal` | `","` or `"."` |
| `<kind>.thousands` | `"."`, `","`, `" "` or `null`. Not equal to `decimal` or `separator` |
| `<kind>.date_format` | `iso`, or `%d`, `%m` and `%Y` once each with one separator, such as `%d-%m-%Y` |
| `<kind>.header_row` | Whole number, 1 or more. Lines before it are skipped unread |
| `<kind>.columns` | Canonical field to source column: a header name, or `{position: <n>, header: <name>}` where a name repeats. Every required field is bound; no column is bound twice |
| `<kind>.currency_of` | Each bound amount field to the bound currency field that holds its currency, or a list of them: the first one the row fills is used |
| `<kind>.drop_without_currency` | Optional. Amount fields in `currency_of`, other than required ones, to leave out with a warning when the row fills none of their currencies. A `buy`, `sell` or `split` that is not a reversal still needs its price |
| `<kind>.types` | `transactions` only. Broker type to a canonical type (not `unclassified`), or to `{type: <canonical type>, reversal: true}`. Matched regardless of case and surrounding spaces |
| `<kind>.signs` | Optional, `transactions` only. Canonical type to number field to `as_is`, `negate`, `positive` or `negative` |
| `<kind>.fx_direction` | `transactions` only, required exactly when `fx_rate` is bound: `amount_per_price` or `price_per_amount` |
| `<kind>.dedup` | `transactions` only. `broker_txn_id` (bound), or `{fingerprint: [<bound canonical fields>]}` with at least `trade_date`, `type` and `amount` |
| `<kind>.cancellation` | Optional, `transactions` only. `{pair_on: [<columns>]}`: the columns a row and its cancellation share |
| `markets` | Required, at least one entry (spec 010). The text of the holdings `Market` column to its exchange code (MIC), matched regardless of case and spaces. No two keys equal as matching text. A text that means several exchanges is left out |
| `reconciliation.accept_fee_excluded_cost` | Optional, `true` or `false` (default `false`). Accepts a holdings cost matching either the normal fee-inclusive rebuilt cost or a second rebuild with purchase fees excluded. The main ledger and valuation remain fee-inclusive; `status` reports which basis matched |
| `<kind>.sensitive` | Optional. `{hash: [<columns>], drop: [<columns>]}`. A `hash` column is bound and replaced by its keyed hash on read; `account_ref` must be one. A `drop` column is never read |

### `providers.yaml`

| Setting | Default |
| --- | --- |
| `prices.routing` | {XCSE: [eodhd], XNYS: [massive], XNAS: [massive], XETR: [eodhd], XSTO: [eodhd], ARCX: [massive], XASE: [massive], fallback: [holdings_export]}. Each market has an ordered list of price providers, asked in turn: a later one is asked when an earlier one has no budget left, does not know the symbol or fails, but never after a rejected key (`unauthorised`). Each list has 1 or more entries, no name twice, `holdings_export` only last, and `fallback` is required. A single name instead of a list is refused. US markets go to Massive so that EODHD's 20 calls a day are used for Copenhagen, Xetra and Stockholm only; Twelve Data's free plan does not allow displaying its data; ARCX and XASE are NYSE Arca and NYSE American (spec 028) |
| `prices.max_wait_seconds` | 300. The most a run waits in total for per-second and per-minute limits before the next provider or `not fetched (rate limit)`; 0 never waits. A day limit is never waited for (spec 028) |
| `prices.split_list_max_age_days` | 1. A whole number of at least 1. A source whose price answers cannot signal a split (Massive) has the split list of a holding or benchmark fetched again when it was retrieved this many days or more before the newest price, and a return needs a list retrieved less than this many days before the date of the newest price it uses, else it is `splits_pending` (spec 034). A day without an import hides no figure. At the default this costs up to one more request a day for each such instrument. Instruments sold inside a return period get a list too. A list that is only old still serves the indicators. Higher saves requests and risks reading a split as a price move |
| `fx` | frankfurter |
| `fx_calendar` | ECB (the working days and 16:00 Berlin close of the ECB's reference rates; or any market calendar name). Every calendar name in `markets.exchange_calendars` and here must be one the calendar library knows, or any command stops at start-up naming the setting |
| `filings.us` | sec_edgar |
| `announcements.dk` | nasdaq_nordic_rss |
| `news` | finnhub |
| `<provider>.rate_limit` | {requests, per}, with `per` as second, minute or day. twelvedata: {requests: 8, per: minute}, eodhd: {requests: 20, per: day}, massive: {requests: 5, per: minute}, frankfurter: {requests: 10, per: minute}, sec_edgar: {requests: 5, per: second}, nasdaq_nordic_rss: {requests: 1, per: minute}, finnhub: {requests: 30, per: minute}. Twelve Data's free plan allows 8 a minute and 800 a day; only the minute limit is set, because one user's imports never reach the daily one. EODHD's 20 a day is its free plan's. Frankfurter publishes no quota, so its value is a polite limit. All three were checked on 2026-12-11. The sec_edgar and finnhub values are cautious guesses, to confirm in the Phase 3 terms check |
| `<provider>.timeout_seconds` | 15 |
| `<provider>.max_retries` | 3 |
| `cache_ttl` | {prices_hours: 12, reference_data_days: 7} |
| `sec_edgar_contact` | environment-only, null when not set |

### `models.yaml`

| Setting | Default |
| --- | --- |
| `deployment_type` | global_standard (prompts may be processed in any Azure region; option: eu_data_zone, which needs updated `prices_per_million_tokens`; ADR-0017) |
| `resource_region` | swedencentral (option: francecentral; see brd/06, Region) |
| `agents.triage.model` | gpt-5-nano |
| `agents.research.model` | gpt-5-mini |
| `agents.critic.model` | gpt-5-mini |
| `agents.portfolio_assessor.model` | gpt-5-mini |
| `agents.<name>.max_output_tokens` | per call: triage 6000, research 8000, critic 4000, portfolio_assessor 4000 |
| `agents.<name>.reasoning_effort` | low for triage, medium for others (null for a model without reasoning) |
| `agents.<name>.timeout_seconds` | 60 |
| `agents.<name>.max_tool_calls` | 8 |
| `run.max_research_items` | 8 |
| `prices_per_million_tokens` | {gpt-5-nano: {input: 0.05, output: 0.40}, gpt-5-mini: {input: 0.25, output: 2.00}, gpt-4.1-mini: {input: 0.40, output: 1.60}} (Global Standard prices from brd/06, used for cost tracking; every agent's model needs one) |
| `price_currency` | USD |
| `deployment_capacity` | 50 (thousands of tokens per minute, for every deployment the `infra/foundry/` setup creates; an upper bound that costs nothing while idle; spec 022) |
| `api` | responses (chat_completions only as a fallback for a model without Responses support; ADR-0014) |
| `store_responses` | false (only; responses not stored on the service, NFR-018) |
| `structured_output.strict` | true (strict JSON-schema output and `strict: true` tool definitions) |
| `max_retries` | 2 (retries of a timeout, a lost connection, 429 or a 5xx answer; whole number 0 to 10; a block, refusal or other error is never retried; spec 023) |
| `retry_backoff_seconds` | 2 (the first wait, doubled for each retry; a longer `Retry-After` wins; a number above 0; spec 023) |
| `token_check_timeout_seconds` | 10 (the limit of the token step of `health`; a number above 0; spec 023) |
| `auth.mode` | entra (api_key only as a troubleshooting fallback; refused while `disable_local_auth` is true; ADR-0015) |
| `auth.credential_chain` | [environment, azure_cli] (tried in this order) |
| `auth.token_scope` | https://ai.azure.com/.default (only, ADR-0015) |
| `auth.role` | Cognitive Services User (only, ADR-0015; on the Foundry resource, assigned by the `infra/foundry/` setup script) |
| `auth.disable_local_auth` | true (the setup script turns key access off; Entra ID is the only access) |

### `budget.yaml`

| Setting | Default |
| --- | --- |
| `currency` | DKK |
| `model_monthly_cap` | 50 |
| `model_monthly_warn_at` | 40 |
| `data_monthly_cap` | 50 |
| `live_eval_monthly_runs` | 3 |
| `on_cap_reached` | rules_only_report |

### `technicals.yaml`

| Setting | Default |
| --- | --- |
| `history_days` | 260 trading days. Start-up fails, naming this setting and the indicator, when it is below what a configured count-based indicator needs (for example 200 for `sma: [200]`); the 52-week range is a span of dates and is not checked |
| `use_adjusted_prices` | true: split-only adjustment, worked out in code from the split list; dividends are not adjusted. A provider with no split list gives `unavailable (splits_pending)` indicators while it is on. Off, split lists are fetched only for holdings, benchmarks and instruments sold inside a return period; either way a return is `splits_pending` without a stored list (spec 034) |
| `indicators.sma` | [20, 50, 200] |
| `indicators.ema` | [12, 26] |
| `indicators.macd` | {fast: 12, slow: 26, signal: 9} |
| `indicators.rsi` | {period: 14} |
| `indicators.atr` | {period: 14} |
| `indicators.range_52w` | true (distance from 52-week high and low) |
| `indicators.volume_ratio` | {period: 20} |
| `indicators.relative_strength` | {lookback_days: 63} against `markets.benchmark_per_market` |
| `triggers.close_below_sma` | {enabled: true, period: 200, applies_to: holdings} |
| `triggers.rsi_extreme` | {enabled: true, overbought: 70, oversold: 30, applies_to: watchlist} |
| `paper_trade.stop_atr_multiple` | 2.0 |
| `paper_trade.target_atr_multiple` | 3.0 |

Market structure (Phase 2, slice 11; definitions in `specs/021-market-structure-levels/spec.md`) is set under `structure`. Every definition, threshold and tolerance is a setting, never hard-coded. Percentages are in percent. Start-up fails, naming the keys, when a count is below 1 (`range.min_touches`, `zones.min_touches` and `zones.strong.min_touches` below 2), a percentage is negative, `zones.strong.rejection_min_atr` is not above 0, `min_sessions` is below `swing.left_bars + swing.right_bars + 1` or above `history_days`, or `zones.strong.min_touches` is below `zones.min_touches`.

| Setting | Default |
| --- | --- |
| `structure.min_sessions` | 60 (fewest sessions for any result) |
| `structure.swing.left_bars` | 5 (sessions before a swing point that it must exceed) |
| `structure.swing.right_bars` | 5 (sessions after it that confirm it) |
| `structure.swing.equal_tolerance_pct` | 1.0 (two prices this close count as equal) |
| `structure.state.swing_comparisons` | 1 (newest high and low comparisons that must all agree for a trend) |
| `structure.range.min_touches` | 2 (equal swing highs, and equal swing lows, that make a range) |
| `structure.range.min_width_pct` | 3.0 (narrowest band that is a range) |
| `structure.zones.width_pct` | 1.5 (widest a zone may be, from its lowest price) |
| `structure.zones.min_touches` | 2 (fewest swing points that make a zone) |
| `structure.zones.strong.min_touches` | 3 (separate touches a strong zone needs) |
| `structure.zones.strong.max_age_sessions` | 120 (the newest touch since the last break is at most this old) |
| `structure.zones.strong.min_gap_sessions` | 10 (fewest sessions between two separate touches) |
| `structure.zones.strong.break_margin_pct` | 1.0 (how far beyond the zone a close must be to break it, in percent) |
| `structure.zones.strong.rejection_sessions` | 10 (sessions after a touch in which the move away is measured) |
| `structure.zones.strong.rejection_min_atr` | 2.0 (smallest typical move away, in ATR; above 0) |
| `structure.zones.strong.atr_sessions` | 14 (sessions before a touch over which the ATR is averaged) |

The `strong` rule of spec 032 (`specs/032-zone-strength/spec.md`) replaces the one of spec 021: only touches after the zone's last break count, touches closer than `min_gap_sessions` count once, and the typical move away must reach `rejection_min_atr`. A zone that is not strong carries its reasons. A change of any of these keys gives new results at the next `import` and sends no request.

### `analytics.yaml`

| Setting | Default |
| --- | --- |
| `cost_basis_method` | average (Danish method for shares; options: average, fifo) |
| `reconcile_tolerance` | {quantity: 0, value_pct: 0.5} |
| `risk_window_days` | 252 daily returns; fewer are used when there are fewer |
| `min_history_days` | 60 daily returns (below this, risk measures are "unavailable") |
| `return_periods` | [1m, 3m, ytd, 1y, since_start] |
| `concentration.top_n` | 5 |

### `track_record.yaml`

| Setting | Default |
| --- | --- |
| `horizons` | [5, 20, 60] trading days |
| `large_move_pct` | 5 (absolute excess return that counts as a large move) |
| `min_cases` | 20 (below this, a figure is shown as "too few cases") |
| `confidence_interval` | {method: bootstrap, level: 0.9, resamples: 1000} |
| `scorecard.frequency` | monthly |
| `report_summary` | true (one track-record line in every report) |

### `rules.yaml` (event detection)

| Setting | Default |
| --- | --- |
| `price_move_day_threshold` | 0.05 |
| `price_move_from_basis_threshold` | null (use `policy.review_drop_threshold`) |
| `filing_types_us` | [8-K, 10-Q, 10-K] |
| `max_lookback_days` | 14 (calendar days, 1 or more; an update looks back to the last successful fetch, but no further than this, also on the first fetch of announcements and news; the first fetch of filings uses `evidence.lookback_days`) |

### `evaluation.yaml`

| Setting | Default |
| --- | --- |
| `judge.model` | gpt-4.1-mini |
| `evaluators` | [groundedness, relevance, coherence, rubric] (Foundry built-ins plus the custom rubric evaluator) |
| `agent_evaluators` | {research: [intent_resolution, task_adherence, tool_call_accuracy], portfolio_assessor: [], triage: [], critic: []}; options per agent: intent_resolution, task_adherence, tool_call_accuracy |
| `thresholds` | {groundedness: 3, relevance: 3, coherence: 3, intent_resolution: 3, tool_call_accuracy: 3} on the 1 to 5 scale (task_adherence is pass/fail); tuned during calibration |
| `rubric_path` | evaluation_datasets/rubric |
| `log_to_foundry` | true (golden-set results only, NFR-017) |
| `golden_set_path` | evaluation_datasets/golden |
| `smoke_subset_size` | 8 |
| `regression_tolerance_pp` | 10 |
| `judge_min_agreement` | 0.8 |

### `guardrails.yaml`

The guardrail itself lives in Azure on each Foundry deployment (ADR-0012); these settings describe the expected configuration, which the setup script in `infra/foundry/` applies, and how the app handles a block.

| Setting | Default |
| --- | --- |
| `guardrail_name` | research-guardrail (based on Microsoft.DefaultV2) |
| `content_filters.severity` | medium (hate, sexual, violence, self-harm; input and output; option: the stricter low) |
| `prompt_shields.user_prompt_attack` | block (only, FR-046) |
| `prompt_shields.document_attack` | block (only, FR-046; off in Microsoft's default; turned on here) |
| `prompt_shields.spotlighting` | false (preview; adds tokens) |
| `evidence_as_documents` | true (only; news, filings and announcements are passed as marked documents, FR-047) |
| `on_input_blocked` | skip_item (only; shown as "Blocked by safety filter" with facts and links, FR-048) |
| `on_output_filtered` | insufficient_evidence (only, FR-048) |
| `retry_on_block` | false (only, FR-048) |

### `privacy.yaml`

| Setting | Default |
| --- | --- |
| `share_with_models.purchase_price_per_share` | true |
| `share_with_models.unrealised_gain_pct` | true |
| `share_with_models.days_held` | true |
| `share_with_models.weights` | true |

These settings can only narrow what is sent; fields outside the allowlist in brd/09-data-sent-to-models.md cannot be enabled.

### `database.yaml`

| Setting | Default |
| --- | --- |
| `host` | 127.0.0.1 (host name or IP address; not `localhost`, which can be slow on Windows) |
| `port` | 5432 (whole number, 1 to 65535; set it as `AIR_DATABASE__PORT` in `.env`, which Docker Compose reads too) |
| `name` | research, used by `prod`; `research_dev` in `dev`, `research_demo` in `demo`, `research_test` in `test` (1 to 63 lowercase letters, digits and underscores, starting with a letter; ends in `_demo` in `demo` and only there) |
| `connect_timeout_seconds` | 5 (whole number, 1 or more) |
| `migration_timeout_seconds` | 60 (whole number, 1 or more; everything after connecting, including waiting for another start-up step) |
| `user`, `password` | environment-only, null when not set |

### `evidence.yaml`

| Setting | Default |
| --- | --- |
| `evidence.text_limit_chars` | 200000 (whole number, 1 or more; characters of plain text kept per filing) |
| `evidence.lookback_days` | 400 (whole number, 1 or more; calendar days that the first filings and fundamentals fetch of an instrument covers; later fetches go back at most `rules.max_lookback_days`) |
| `evidence.enabled_providers` | [] (names of the announcements and news adapters that may send requests: `nasdaq_nordic_rss`, `finnhub`; no repeats, unknown names refused; empty means every adapter reports `disabled`; filled in after the terms check in `docs/brd/05-data-sources.md`) |
| `evidence.feed_max_response_bytes` | 1048576 (whole number, 1 or more; the largest answer read from a feed or news request; more is cut and the answer is `invalid_response`) |
| `evidence.feed_title_limit_chars` | 300 (whole number, 1 or more; the longest title or headline; a longer one makes the item `malformed`) |

### `research_tools.yaml`

| Setting | Default |
| --- | --- |
| `research_tools.max_price_bars` | 120 (whole number, 1 or more; most bars one `get_price_history` returns) |
| `research_tools.max_documents` | 10 (whole number, 1 or more; most documents one filings, announcements or news tool returns) |
| `research_tools.max_fundamental_periods` | 8 (whole number, 1 or more; most periods per concept and period type that `get_fundamentals_summary` returns, newest first) |
| `research_tools.max_document_chars` | 4000 (whole number, 1 or more; most characters of text per document, before escaping) |
| `research_tools.max_holdings` | 50 (whole number, 1 or more; most holding rows, and most listings in the correlation matrix, of one assessor tool result) |
| `research_tools.default_period_days` | 30 (whole number, 1 or more; the period when `days` is null; not above `max_period_days`) |
| `research_tools.max_period_days` | 90 (whole number, 1 or more; the largest `days` accepted) |

### `reports.yaml`, `logging.yaml` and `retention.yaml`

| Setting | Default |
| --- | --- |
| `reports.folder` | data/reports |
| `reports.format` | [markdown, html] |
| `reports.disclaimer` | "Research and decision support only. This is not financial or tax advice, and results are not guaranteed. You make your own investment decisions." |
| `logging.level` | INFO |
| `logging.allowed_fields` | [timestamp, level, logger, event, run_id, correlation_id, command, profile, settings_hash, settings_version, duration_ms, outcome, instruments, instruments_new, instruments_completed, instruments_unresolved, links_changed, skipped, isin_gaps, accounts, transactions, not_applied, flagged, matched, holdings, stale, companies_matched, filings_stored, filings_unchanged, stored, unmatched, ambiguous, other_market, malformed, changed_upstream, gaps, tool, shortened, periods, refused_path, provider, reason, attempt, requests, fetched, unchanged, not_fetched, failed, backfilled, extended, pending, split_lists, splits_signalled, computed, unavailable, already_stored, waited_ms, error_type, agent, model, input_tokens, output_tokens, cost_micro, round, verdict, item_result, category, items, model_calls, tool_calls, error_location] (explicit allow-list; can only narrow the field table below) |
| `logging.tracing.exporter` | none (or console, otlp) |
| `logging.tracing.otlp_endpoint` | http://localhost:4318/v1/traces (http or https address without user name, password, query or fragment) |
| `logging.tracing.otlp_timeout_seconds` | 5 (whole number, 1 or more) |
| `retention.reports_days` | 365 |
| `retention.imports_days` | 365 |
| `retention.backups_days` | 14 (whole number, 1 or more) |

**Log fields.** Logs and traces contain only the fields in this table, which is fixed in code, at every level. `logging.allowed_fields` chooses from it and can only narrow it. A name outside the table, or a missing required field, stops start-up. A value that does not fit is left out, or becomes `unknown_event` if it is the event.

| Field | Value | Required |
| --- | --- | --- |
| `timestamp` | UTC time with offset | yes |
| `level` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` | |
| `logger` | The app's module name, or the first part of a library's logger name if that is an imported module, `root` or `py` (Python warnings). Otherwise left out | |
| `event` | A name from a fixed list in code. Never free text | yes |
| `run_id` | Random id, new for each command | yes |
| `correlation_id` | Random id of one piece of work. For now, it equals `run_id` | yes |
| `command` | One of the app's commands, without arguments | |
| `profile` | `dev`, `test`, `demo` or `prod` | |
| `settings_hash`, `settings_version` | As in `config show`. Only on the first log line of a command, and in its span | yes |
| `duration_ms` | Whole number, 0 or more. Measured by the app's logging code | |
| `outcome` | `ok`, `failed`, `not_implemented` or `blocked` (`blocked`: an item, step or agent call whose input a content filter stopped, specs 027 and 029) | |
| `instruments`, `instruments_new`, `instruments_completed`, `instruments_unresolved`, `links_changed` | Counts from instrument resolution (`instruments_resolved`): whole numbers, 0 or more. Never a name, ticker, ISIN or market text | |
| `skipped` | 1 when resolution found nothing changed and wrote nothing, else 0 | |
| `isin_gaps` | Whole number, 0 to 1,000,000: the rows of a file held back by `import` for a missing, invalid or ambiguous ISIN (on `import_file_held`), and the total of the run (in the `import` span). Never a name, ticker, ISIN or file name | |
| `accounts`, `transactions`, `not_applied`, `flagged`, `matched` | Whole numbers, 0 to 1,000,000: the counts of one `status` run's positions section (`positions_reconciled`): accounts, ledger rows, rows not fully applied, flagged holdings and matching holdings. Never an instrument, quantity, price, amount, cost, result or account number | |
| `holdings`, `stale` | Whole numbers, 0 to 1,000,000: with `accounts` and `unavailable`, the counts of one `status` run's portfolio valuation (`portfolio_valued`, spec 016): accounts, holdings valued, figures that are unavailable and values that are stale. Never a reason, instrument, quantity, price, rate, value, weight or return | |
| `companies_matched`, `filings_stored`, `filings_unchanged` | Whole numbers, 0 to 1,000,000: the counts of one filings update (`filings_update`, spec 024), with `not_fetched` and `failed`. Never a ticker, company number, URL, contact or text | |
| `stored`, `unmatched`, `ambiguous`, `other_market`, `malformed`, `changed_upstream`, `gaps` | Whole numbers, 0 to 1,000,000: the counts of one announcements update (`announcements_update`) or news update (`news_update`, spec 025), with `unchanged`, `not_fetched` and `failed`. Never a ticker, name, headline, URL, text or key | |
| `tool`, `shortened`, `refused_path` | One research tool call (`research_tool_call`, spec 026) or one assessor tool call (`assessor_tool_call`, spec 036): the tool name from a fixed list in code, the number of items its result left out (0 to 1,000,000), and the path of a field the allowlist refused (lower-case field names, dots and `[]` only, at most 200 characters). Never an argument, a value, a text or an ISIN | |
| `periods`, `computed`, `unavailable` | Whole numbers, 0 to 1,000,000: the return periods, figures computed and figures unavailable of one `status` run (`returns_computed`, spec 034); one more line per reason holds `reason` and `unavailable`. Never an instrument, date, amount or return | |
| `agent` | `research`, `critic` or `portfolio_assessor`: the agent of a call, step or span (specs 029 and 039) | |
| `model` | The deployment name of an agent's model, exactly as `models.agents.<agent>.model` of the settings. Any other value is left out, whatever its form | |
| `input_tokens`, `output_tokens` | Whole numbers, 0 to 2,147,483,647: the tokens of one model call; on an `agent_call` span, the sum over the requests of one agent run, and for the `workflow` span and the `research_run_finished` line the totals of the run (spec 029) | |
| `cost_micro` | Whole number, 0 to 2,147,483,647: the cost of one model call, of one agent run (the sum over its requests, on an `agent_call` span) or of a whole run (on the `workflow` span and the `research_run_finished` line), in millionths of `budget.currency`. Never a price, an amount of the portfolio or a balance | |
| `round` | Whole number, 1 to 100: the critic review of an item, or the research run that follows a send-back | |
| `verdict` | `accept`, `revise` or `reject`: the critic's verdict | |
| `item_result` | `accepted`, `insufficient_evidence` or `blocked`: how an item of a research run ended | |
| `category` | `no_action`, `watch`, `review`, `consider_buying`, `consider_reducing` or `insufficient_evidence`: the final category of an assessed item, on its `assessor` span (spec 039) |
| `items`, `model_calls`, `tool_calls` | Whole numbers, 0 to 1,000,000: the counts of one research run (`research_run_item`, `research_run_finished`, spec 029). Never a name, text or ISIN | |
| `provider` | `twelvedata`, `eodhd`, `massive`, `frankfurter`, `holdings_export` or `sec_edgar`: the source of a market data or filings event | |
| `reason` | The reason of a failed or skipped request, from a fixed list in code (`timeout`, `rate_limit`, `no_api_key`, `no_contact`, `company_not_found` and so on; for a research run also `critic_rejected`, `critique_invalid` and `workflow_failed`; for returns `price_missing`, `ledger_incomplete` and the other return reasons) | |
| `attempt`, `requests`, `fetched`, `unchanged`, `not_fetched`, `failed` | Whole numbers, 0 to 1,000,000: the attempt number of a request (`market_data_request`, DEBUG) and the counts of one source in one update (`market_data_updated`). Never a symbol, ISIN, name, price or address | |
| `waited_ms` | Whole number, 0 to 1,000,000: the milliseconds one market data update waited for rate-limit windows (`market_data_updated`, spec 028). Never an instrument, symbol or key | |
| `backfilled`, `extended`, `pending`, `split_lists`, `splits_signalled`, `computed`, `unavailable`, `already_stored` | Whole numbers, 0 to 1,000,000: the counts of one provider's histories (`price_history_updated`), of the indicator values of one update (`indicators_computed`) and of one provider's structure results (`structure_computed`). Never a name, symbol, price, volume, split ratio or indicator value | |
| `error_type` | Class name of a real exception | |
| `error_location` | Module and line number of the last step in the app's own code | |

Settings are at version 26: spec 039 added the `category` log field, the `portfolio_assessor` value of `agent` and the `assessor` span at version 26; spec 037 added the optional watchlist `ticker` at version 25; spec 036 added `research_tools.max_holdings` at version 24; spec 034 added `providers.prices.split_list_max_age_days` at version 23, and the `periods` log field, the events `rate_history_updated` and `returns_computed` and the return reasons at version 22; spec 032 added the five keys `structure.zones.strong.min_gap_sessions`, `break_margin_pct`, `rejection_sessions`, `rejection_min_atr` and `atr_sessions` at version 21; spec 029 added the log fields of the research run (`agent`, `model`, `input_tokens`, `output_tokens`, `cost_micro`, `round`, `verdict`, `item_result`, `items`, `model_calls` and `tool_calls`), the events `research_run_item` and `research_run_finished`, and the reasons `critic_rejected`, `critique_invalid` and `workflow_failed` at version 20; spec 028 changed `providers.prices.routing` to an ordered list per market, added `providers.prices.max_wait_seconds`, `providers.massive.*`, `providers.massive_api_key` and the `waited_ms` log field at version 19; spec 026 added the `research_tools.*` settings (five size limits and the default period) and the `tool`, `shortened` and `refused_path` log fields at version 18; spec 025 added `evidence.enabled_providers`, `evidence.feed_max_response_bytes` and `evidence.feed_title_limit_chars` at version 17; spec 024 added `evidence.text_limit_chars`, `evidence.lookback_days`, `providers.sec_edgar_contact` and three filings log fields at version 16; spec 016 added the `holdings` and `stale` log fields at version 11, fee-basis reconciliation added an optional broker-mapping rule at version 12, and spec 021 added `technicals.structure` at version 13, spec 022 added `models.deployment_capacity` and six environment-only values at version 14, and spec 023 added the three model retry and token-check settings at version 15. An older `logging.allowed_fields` list stays valid. It does not name the log fields added after it was written (`holdings`, `stale`, the filings and feeds fields, `tool`, `shortened`, `periods`, `refused_path`, `waited_ms`, the fields of the research run and `category`), so those are not written until the list is extended; the shipped `config/logging.yaml` names them all.

Besides these fields, a trace has only its name, ids, start and end time, kind and status, a fixed service name, and the name, language and version of the tracing library.
