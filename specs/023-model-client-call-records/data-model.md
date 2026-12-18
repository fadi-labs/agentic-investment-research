# Data model: Model client, cost and call records

Names follow `docs/architecture/domain-model.md`. Money is `Decimal`, never `float`. Times are timezone-aware (UTC stored).

## Domain types (`domain/model_calls.py`)

| Type | Values or fields |
| --- | --- |
| `ModelOutcome` | `completed`, `blocked_input`, `filtered_output`, `refused`, `incomplete`, `failed`, `budget_reached` |
| `SafetyOutcome` | `passed`, `annotated`, `blocked_input`, `filtered_output` |
| `FailureReason` | `timeout`, `rate_limit`, `service_error`, `sign_in`, `permission`, `bad_request`, `unreadable_answer`, `no_rate`, `no_price`, `unreachable`, `redirected`. Set only with `failed` |
| `TokenUsage` | `input_tokens`, `output_tokens` (reasoning included, never added again), `reasoning_tokens` (a detail, informational; `None` when the service gave no detail, never 0). All whole numbers, or the usage is `None` |
| `TokenPrice` | `input`, `output`: `Decimal` per million tokens |
| `FxQuote` | `rate` (`Decimal`, price currency to budget currency), `as_of` (date), `source`, `inverted` (bool) |
| `CallCost` | `amount` (`Decimal`, budget currency), `price_currency`, `budget_currency`, `fx` (`FxQuote` or `None` when the currencies are equal) |

`call_cost(usage, price, price_currency, budget_currency, fx) -> CallCost`. It requires `fx` when the currencies differ and raises `ValueError` otherwise, so a missing rate can never become zero.

## `research_runs` (migration 0007)

| Column | Type | Notes |
| --- | --- | --- |
| `id` | `bigint identity` | The `run_id` of the logs |
| `command` | `text` | `run`, `allocate` or `sell-check` (check constraint) |
| `status` | `text` | `running`, `completed`, `failed`, `budget_reached` |
| `period_from`, `period_to` | `date` null | Filled by later phases |
| `gaps` | `jsonb` | `[]` here |
| `started_at` | `timestamptz` | From the `Clock` |
| `finished_at` | `timestamptz` null | Null while `running`; set with the status |
| `cost` | `numeric` null | Budget currency. Sum of the run's call costs, set on close |
| `tokens` | `bigint` null | Sum of input and output tokens of the run's calls, set on close |
| `settings_hash` | `text` | Effective settings hash (NFR-082) |
| `settings_version` | `integer` | |

A run left `running` after a crash keeps `finished_at` null; its calls still count in the spend.

## `agent_calls` (migration 0007)

| Column | Type | Notes |
| --- | --- | --- |
| `id` | `bigint identity` | |
| `run_id` | `bigint` FK `research_runs.id`, not null | A call needs a run |
| `agent` | `text` | A key of `models.agents` |
| `agent_version` | `text` | From the caller |
| `instructions_hash` | `text` | SHA-256 hex, from the caller (it owns its instructions) |
| `model` | `text` | The deployment |
| `schema_version` | `text` null | Null when no schema |
| `input_hash` | `text` | SHA-256 hex of the canonical JSON of the body's `input` |
| `tool_calls` | `jsonb` | Names the model asked for, in order: `["get_news", ...]`. No arguments, no results |
| `input_tokens`, `output_tokens`, `reasoning_tokens` | `bigint` null | Null when no usage was reported (never 0 for "unknown") |
| `cost_budget` | `numeric` null | In `budget.currency`. Null with no usage |
| `price_currency`, `budget_currency` | `text` | |
| `fx_rate` | `numeric` null | Null when the currencies are equal |
| `fx_as_of` | `date` null | |
| `fx_source` | `text` null | |
| `fx_inverted` | `boolean` null | |
| `attempts` | `integer` | At least 1, except `budget_reached`, `no_rate` and `no_price`, which are 0 |
| `latency_ms` | `integer` | Whole call, retries and waits included |
| `outcome` | `text` | A `ModelOutcome` |
| `failure_reason` | `text` null | Only with `failed` |
| `safety_outcome` | `text` | A `SafetyOutcome` |
| `safety_categories` | `text[]` | Names only; letters, digits, underscore, else `unknown` |
| `started_at` | `timestamptz` | The call's month for the cap |

Check constraints: `outcome` and `safety_outcome` in their lists; `failure_reason` not null exactly when `outcome = 'failed'`; `cost_budget` not null only when both token counts are not null; tokens and cost not negative.

Indexes: `(started_at)` for the monthly sum, `(run_id)`.

No column holds a prompt, completion, refusal text, tool argument or tool result. A test fails if a column of either table can hold free text other than the listed names and hashes (`agent`, `model`, `agent_version`, currencies, `fx_source`).

## Application types (`application/model_calls.py`)

| Type | Fields |
| --- | --- |
| `CallContext` | `run_id`, `agent`, `agent_version`, `instructions_hash`, `schema_version` |
| `CallResult` | `outcome`, `safety_outcome`, `categories`, `failure_reason`, `text` (only for `completed`, and for `incomplete` flagged), `tool_calls` (names), `usage`, `cost`, `attempts`, `latency_ms`, `warning` (spend and cap, or `None`) |
| `RetryPolicy` | `max_retries`, `backoff_seconds`, `timeout_seconds`. Built from the settings for one agent |
| `Classified` | what `classify` returns for one raw answer, before cost |

## State transitions

- A run: `running` to `completed`, `failed` or `budget_reached`, once. Closing a closed run is refused.
- A call has no states: it is written once, after its last attempt.

## Validation rules

- The model must be a key of `models.prices_per_million_tokens`; the call's `max_output_tokens` and timeout are the agent's, and a caller cannot raise them.
- A call without an open run is refused before any request.
