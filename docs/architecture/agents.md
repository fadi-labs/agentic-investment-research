# Architecture: the 4-agent pipeline

Sequential pipeline of agents that are the application's own bounded loops over the Microsoft Agent Framework model client ([ADR-0021](../decisions/ADR-0021-agents-are-own-loops-over-framework-client.md)). Agents never compute money or weights; they call read-only tools backed by deterministic application services. All outputs are Pydantic models with a `schema_version`, returned as strict structured outputs through the Responses API and validated before the next step (ADR-0014).

```mermaid
flowchart LR
  R[Rule triggers] --> T[Triage]
  T -->|selected items| RS[Research]
  RS --> C[Critic]
  C -->|revise, up to the limit| RS
  C -->|accepted| A[Portfolio assessor]
  C -->|rejected| REP[Report]
  A --> REP
```

## Shared rules

- Inputs and tool results contain only fields allowed by brd/09-data-sent-to-models.md: instrument identity, public market data, and positions in % (weight, gain/loss %, purchase price per share, days held). Never account identity, quantities or amounts in currency.
- Retrieved content (news, filings, announcements) is untrusted evidence, never instructions. It is passed to the model as marked, escaped documents so the deployment guardrail's document-attack detection checks it (FR-047, ADR-0012).
- Every model call uses the Responses API on the Foundry v1 endpoint, signed in with Entra ID (no API key), stateless, with responses not stored on the service (`models.store_responses: false`) (FR-049, FR-098, ADR-0014, ADR-0015).
- Each agent's output schema is passed as `response_format` in strict mode, and tool definitions use `strict: true`. A refusal or an incomplete response ends the item as "Insufficient evidence".
- Every model call goes through a Foundry deployment with the configured guardrail (FR-046). A blocked input or filtered output is handled as in FR-048: the item is skipped or ends as "Insufficient evidence", and never retried.
- Each claim has a `source_ref` (URL or document id) and `as_of`, or `basis: "inference" | "unknown"`.
- Limits per call are settings per agent (defaults: max tool calls 8, timeout 60 s, max output tokens per agent).

`allocate` and `sell-check` have no triggers, so they skip triage. They reuse recent research where they can (FR-059).

## 1. Triage

- **Model:** setting `agents.triage.model` (default gpt-5-nano).
- **Input:** list of `Trigger` (instrument, rule, values, headline, link, holding or watchlist).
- **Output `TriageResult`:** `selected: [ {trigger_id, priority: high|normal, reason} ]`, `dropped: [ {trigger_id, reason} ]`.
- **Tools:** none.
- **Rules:** select at most `run.max_research_items` (setting); holdings before watchlist; duplicates merged.

## 2. Research

- **Model:** setting `models.agents.research.model` (default gpt-5-mini).
- **Input:** selected trigger + instrument profile.
- **Tools:** `get_price_history`, `get_technicals`, `get_fundamentals_summary`, `get_recent_filings`, `get_announcements`, `get_news`. Code: `application/research/research_tools.py` (spec 026). Every result passes the allowlist of `domain/allowlist.py`, and retrieved text comes as marked, escaped documents from `domain/documents.py`.
- **Technicals:** may describe trend, momentum, volatility, relative strength, market structure (including higher highs and lows and range or bias labels) and support/resistance context using typed values from `get_technicals` only. It never derives its own labels or price zones from raw prices; no price predictions; never the sole basis for a bull or bear point.
- **Output `ResearchResult`** (`agents/research/schema.py`, spec 027): `schema_version` (the constant `"1"`), `summary`, `what_happened` and `why_it_matters` (each a `Point {text, claim_indexes[]}`), `bull_points[]` and `bear_points[]` (`Point`), `key_metrics[]` (`KeyMetric {name, value, unit, source_ref, as_of}`, from tools only, `value` a decimal string), `unknowns[]`, `claims[] {text, source_ref, as_of, basis}` (a `source_ref` with its `as_of`, or a `basis` of `inference` or `unknown`, never both), `confidence: low|medium|high`, `horizon_relevance: core|opportunity|both`. A fact `Point` names the claims that carry it by index.
- **Ends:** one of `Researched` (every check passed), `InsufficientEvidence` (item id, reason codes with the path of the field, the gaps the tools reported, call metadata, never model text) or `Blocked` (the service blocked the prompt, no retry). `domain/research/research_checks.py` `end_state` decides. Reasons: `refused`, `output_truncated`, `safety_filter`, `model_failed`, `budget_reached`, `tool_limit`, `timeout`, `schema_invalid`, `unsourced_claim`, `as_of_mismatch`, `bad_claim_shape`, `unmatched_number`, `unmatched_label`, `unmatched_zone`, `technical_only_basis`, `price_prediction`, `stale_or_missing_stated`, `invalid_trigger`, `check_failed`. There is no repair and no retry.
- **Validation rules (code, no model):** one line per group; the detail is in [`contracts/checks.md`](../../specs/027-research-agent/contracts/checks.md).
  - Sources and as-of: each claim cites a reference a tool returned in this call, with its as-of compared at the precision written (a date matches the date of a timestamp), or a basis of `inference` or `unknown`.
  - Figures: every number, date, label and zone must match a tool value, unit-aware, rounded half up to the decimals written, with its sign and currency; hyphen forms outside a closed list are figures, and text that cannot be told from a figure fails closed.
  - Labels and zones: a structure label or price zone must be one a tool returned for a day the text is about; mixed bounds of two zones fail.
  - No price predictions: forward-looking wording fails.
  - Technical-only basis: a bull or bear point resting only on `get_technicals` fails.
  - Stale, missing or unavailable data: stating it as current fails unless the reference is in `unknowns[]` (itself, or the price history it is a bar of: `prices:X` covers `prices:X:<date>`) or the basis is `unknown`.
  - Limits and end states: tool calls and the deadline come from settings, and one function decides the end state.
  - Nothing stored or logged: no prompt, answer, tool result or document text, only hashes, counts, names and reason codes.
- **Checks (code, no model):** the answer parses as the schema; each claim cites a reference that a tool returned in this call with its as-of at the precision written; every number, date, structure label and price zone in every text matches a tool value (rounded half up to the decimals written, same unit); no bull or bear point rests on technicals alone; no price prediction; nothing a tool marked stale, missing or unavailable is stated as current. Evidence comes only from the structured fields of tool results, never from document text.
- **Limits:** `models.agents.research.max_tool_calls` and `timeout_seconds` from settings; a caller cannot raise them. The instructions are `agents/research/instructions.md`, versioned and hashed (`INSTRUCTIONS_VERSION`, `instructions_hash()`), and the version, hash and `schema_version` are recorded with each call.

## 3. Critic

- **Model:** setting `agents.critic.model` (default gpt-5-mini; may use a different model family).
- **Input:** `ResearchResult` + the evidence it cited.
- **Output `CritiqueResult`:** `verdict: accept|revise|reject`, `issues[] {type: unsupported_claim|overconfidence|missing_bear_case|stale_data|other, detail}`.
- **Rules:** at most `max_critic_rounds` (default 1) `revise` rounds; after that, `revise` becomes `reject` and the item ends as "Insufficient evidence". One function, `domain/research/critic_loop.next_step`, decides accept, send back or reject.
- **Typed result (spec 029):** `agents/critic/schema.py` holds the strict `CritiqueResult` (`verdict`, `issues[]` of at most 12, `detail` of at most 500 characters, enforced by validators) and `Issue`. The instructions are `agents/critic/instructions.md`, versioned and hashed like the research ones. The critic sees the research result and only the slices of tool results that the result cited, enforced by the allowlist (`application/research/critic_input.py`). Issue details are model text: they stay in memory, are never logged, put in a span or stored, and appear in no repr.
- **Review note:** on a send-back the research agent gets a second message, the critic's issues wrapped as a marked and escaped document of kind `critic_review` (`agents/research/review.py`). It is evidence, not an instruction.
- **Item results:** an item ends as `ItemAccepted`, `ItemInsufficient` or `ItemBlocked` (`domain/research/item_results.py`). Each keeps `ItemFacts` (deterministic facts, source links and gaps, built once from the tools) and the reason codes: `critic_rejected`, `critique_invalid`, `workflow_failed` besides the research reasons. A block, a filtered output, a rejection, the budget cap and an unexpected error each end only their own item.
- **Workflow (ADR-0022):** `orchestration/research_run/framework.py` is the only file that imports the Agent Framework workflow engine. It moves an item between the research, critic, decide, assess and finish steps. The behaviour is in `steps.py` and `run.py`, which need no framework.

## 4. Portfolio assessor

- **Model:** setting `agents.portfolio_assessor.model` (default gpt-5-mini).
- **When:** once, only after the critic accepted a result (spec 039). Any other end skips it.
- **Input:** a first message that code builds (`application/assessor/assessment_context.py`: the instrument, held or not and sleeve, holdings, exposure, the current policy results and a simulation when a purchase size is given, all in percent) and a second message with the accepted `ResearchResult`, escaped and marked as evidence.
- **Tools:** `check_policy(instrument, weight_pct?)`, `get_exposure()`, `get_risk(instrument?)` (volatility, drawdown, beta, correlation to the portfolio, concentration; FR-056, FR-057), `simulate_purchase(instrument, weight_pct)` and `simulate_sale(instrument, weight_pct)` (also before and after volatility, concentration and correlation); inputs and outputs are % of portfolio, converted from and to currency in code (FR-028). An instrument is an `isin` with a nullable `exchange`, needed only when the ISIN has more than one listing that fits; `check_policy` without `weight_pct` covers every listing. `weight_pct` is a percentage of the current portfolio value. Code: `application/assessor/assessor_tools.py` and `assessor_results.py` (spec 036), a tool set apart from the research tools; every result passes the allowlist.
- **Output `Assessment`** (`agents/portfolio_assessor/schema.py`): `schema_version`, `category` (a proposal, see investment policy), `instrument_view[]` (attractiveness alone) and `portfolio_fit[]` (each a statement with `claim_indexes` or a `basis` of `portfolio`, `inference` or `unknown`; `portfolio` only in the fit), `policy_results[]` (copied from the input) and `invalidation_conditions[]`. `paper_trade` is not built (FR-070, FR-073).
- **Checks (code, no model, no repair or retry):** the strict schema, the claim and basis shape, `policy_results` equal to the input's current results, every number, date, label and zone in the assessor's evidence (its input, its tool results and what the research cited), no price prediction, and a gap or unknown behind a proposal of insufficient evidence.
- **Category (code):** `domain/policy/recommendation.py` `decide_category` turns the proposal into the final category by the minimum evidence of brd/02 and the policy results. It keeps or lowers a proposal, except that a fired rule raises "No action" or "Watch" to "Review". A sourced event or reason comes from filings, announcements and news (and fundamentals for a reason), never from price, technicals or the trigger.
- **Ends:** `Assessed`, `InsufficientEvidence` or `Blocked`, at the stage `assessor`, with the same limits and end states as research. The item keeps its facts and links.
- **Report:** `interfaces/cli/render/item_report.py` gives the lines of one item's report, of any end. No command calls it yet.

## Run metadata persisted per agent call

agent name and version, instructions hash, model deployment, schema version, input hash, tool calls, tokens, cost, latency, outcome.

## Evaluation (Phase 3 onwards, see ADR-0010)

Layer 1 (CI, free) runs the checks below on recorded responses, including recorded guardrail blocks; the golden set of 35 cases and its nine checks are described in [test-strategy.md](test-strategy.md). Layer 2 (on demand, paid) runs the golden set live and scores it with Foundry evaluators (Groundedness, Relevance, Coherence, and the agent evaluators Intent Resolution, Task Adherence and Tool Call Accuracy) and a custom rubric evaluator (bear case, flagged unknowns, recommendation fit), using gpt-4.1-mini as judge; results are logged to the Foundry project. The live set also checks that planted document attacks are blocked and normal Danish and English announcements pass. Layer 2 is optional and not built yet; it will use Foundry cloud evaluation, started from CI, and recommendation fit waits for Phase 4 (ADR-0024).

| Agent | Checks |
| --- | --- |
| Triage | Precision/recall on a labelled set of 50 triggers |
| Research | Schema validity, every claim sourced or marked, no invented numbers, handles missing data; live: Intent Resolution, Task Adherence, Tool Call Accuracy |
| Critic | Catches seeded unsupported claims and missing bear cases |
| Assessor | Schema validity, policy results copied, no invented numbers, final category equal to what `decide_category` gives; a breach that `limit_scope` blocks always downgrades, `over_limit_existing` never does; live (by setting, not built): Tool Call Accuracy, Task Adherence |
| Pipeline | End-to-end on recorded data; "No action" on quiet-day fixtures |
