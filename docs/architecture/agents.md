# Architecture: the 4-agent pipeline

Sequential pipeline built with Microsoft Agent Framework workflows. Agents never compute money or weights; they call read-only tools backed by deterministic application services. All outputs are Pydantic models with a `schema_version`, returned as strict structured outputs through the Responses API and validated before the next step (ADR-0014).

```mermaid
flowchart LR
  R[Rule triggers] --> T[Triage]
  T -->|selected items| RS[Research]
  RS --> C[Critic]
  C -->|revise once| RS
  C -->|accepted or rejected| A[Portfolio assessor]
  A --> REP[Report]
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

- **Model:** setting `agents.research.model` (default gpt-5-mini).
- **Input:** selected trigger + instrument profile.
- **Tools:** `get_price_history`, `get_technicals`, `get_fundamentals_summary`, `get_recent_filings`, `get_announcements`, `get_news`. Code: `application/research_tools.py` (spec 026). Every result passes the allowlist of `domain/allowlist.py`, and retrieved text comes as marked, escaped documents from `domain/documents.py`.
- **Technicals:** may describe trend, momentum, volatility, relative strength, market structure (including higher highs and lows and range or bias labels) and support/resistance context using typed values from `get_technicals` only. It never derives its own labels or price zones from raw prices; no price predictions; never the sole basis for a bull or bear point.
- **Output `ResearchResult`:** `summary`, `what_happened`, `why_it_matters`, `bull_points[]`, `bear_points[]`, `key_metrics[]` (from tools only), `unknowns[]`, `claims[] {text, source_ref, as_of, basis}`, `confidence: low|medium|high`, `horizon_relevance: core|opportunity|both`.

## 3. Critic

- **Model:** setting `agents.critic.model` (default gpt-5-mini; may use a different model family).
- **Input:** `ResearchResult` + the evidence it cited.
- **Output `CritiqueResult`:** `verdict: accept|revise|reject`, `issues[] {type: unsupported_claim|overconfidence|missing_bear_case|stale_data|other, detail}`.
- **Rules:** at most `max_critic_rounds` (default 1) `revise` rounds; after that, `revise` becomes `reject` and the item ends as "Insufficient evidence".

## 4. Portfolio assessor

- **Model:** setting `agents.portfolio_assessor.model` (default gpt-5-mini).
- **Input:** accepted `ResearchResult`, portfolio exposure summary.
- **Tools:** `check_policy(instrument, weight_pct?)`, `get_exposure()`, `get_risk(instrument?)` (volatility, drawdown, beta, correlation to the portfolio, concentration; FR-056, FR-057), `simulate_purchase(instrument, weight_pct)` and `simulate_sale(instrument, weight_pct)` (also before and after volatility, concentration and correlation); inputs and outputs are % of portfolio, converted from and to currency in code (FR-028).
- **Output `Assessment`:** `category` (see investment policy), `instrument_view` (attractiveness alone), `portfolio_fit`, `policy_results[]` (copied from tools), `invalidation_conditions[]`, and for opportunity ideas `paper_trade {horizon_days}`; code sets entry, target and stop (FR-070, FR-073).

## Run metadata persisted per agent call

agent name and version, instructions hash, model deployment, schema version, input hash, tool calls, tokens, cost, latency, outcome.

## Evaluation (Phase 3 onwards, see ADR-0010)

Layer 1 (CI, free) runs the checks below on recorded responses, including recorded guardrail blocks. Layer 2 (on demand, paid) runs the golden set live and scores it with Foundry evaluators (Groundedness, Relevance, Coherence, and the agent evaluators Intent Resolution, Task Adherence and Tool Call Accuracy) and a custom rubric evaluator (bear case, flagged unknowns, recommendation fit), using gpt-4.1-mini as judge; results are logged to the Foundry project. The live set also checks that planted document attacks are blocked and normal Danish and English announcements pass.

| Agent | Checks |
| --- | --- |
| Triage | Precision/recall on a labelled set of 50 triggers |
| Research | Schema validity, every claim sourced or marked, no invented numbers, handles missing data; live: Intent Resolution, Task Adherence, Tool Call Accuracy |
| Critic | Catches seeded unsupported claims and missing bear cases |
| Assessor | Category consistent with policy results; a breach that `limit_scope` blocks always downgrades, `over_limit_existing` never does; live (by setting): Tool Call Accuracy, Task Adherence |
| Pipeline | End-to-end on recorded data; "No action" on quiet-day fixtures |
