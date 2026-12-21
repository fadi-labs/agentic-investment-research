# Data model: Critic loop and research workflow

Nothing is stored in a table. Every type below is a value in memory. Names follow `docs/architecture/domain-model.md` and spec 027's `data-model.md`. Domain types are plain Python with the standard library and the domain only; the agents' schemas are pydantic.

## Domain (`domain/critic_loop.py`, `domain/item_results.py`)

| Type | Fields and rules |
| --- | --- |
| `Verdict` | `accept`, `revise`, `reject` |
| `IssueType` | `unsupported_claim`, `overconfidence`, `missing_bear_case`, `stale_data`, `other` |
| `Step` | `ACCEPT`, `SEND_BACK`, `REJECT` |
| `Stage` | `research`, `critic`, `workflow`: where an item ended |
| `Fact` | `name` (from a fixed list of figure names), `value` (`Decimal` or label text from a tool field), `unit`, `as_of`, `source_ref`. Never text a model wrote |
| `SourceLink` | `kind` (`filing`, `announcement`, `news`), `ref` (the stored source reference), `published_at` or none |
| `ItemFacts` | `trigger` (id, rule, values, kind), `profile`, `facts: tuple[Fact, ...]`, `links: tuple[SourceLink, ...]`, `gaps: tuple[Gap, ...]` (spec 027's `Gap`). Built by one function for every end |
| `ItemAccepted[T]` | `item_id`, `result: T` (the `ResearchResult`), `critiques: tuple[Critique, ...]` (verdict and issues of each round, the last is `accept`), `rounds`, `calls: tuple[CallMeta, ...]`, `facts: ItemFacts` |
| `ItemInsufficient` | `item_id`, `stage`, `reasons: tuple[Finding, ...]` (spec 027's `Finding`: a `Reason` and a path), `issue_types: tuple[IssueType, ...]` (of the last critique, for `critic_rejected`), `rounds`, `calls`, `facts` |
| `ItemBlocked` | `item_id`, `stage`, `categories: tuple[str, ...]`, `calls`, `facts`. Shown as "Blocked by safety filter" |
| `ItemResult` | `ItemAccepted \| ItemInsufficient \| ItemBlocked` (closed) |
| `RunSummary` | `items`, `accepted`, `insufficient`, `blocked`, `duration_ms`, `input_tokens`, `output_tokens`, `cost_micro` (budget currency, millionths), `model_calls`, `tool_calls`, `failures` |
| `RunResult` | `results: tuple[ItemResult, ...]` in the order given, `summary` |

`Critique` is `(verdict, issues)`; an `Issue` is `(type, detail)`. `detail` is model text and lives only in the in-memory result (never logged, spanned or recorded). `ItemInsufficient` never carries it.

**Rules.** An end holds codes, paths, counts and names, never model text (REQ-015, REQ-027). `critic_rejected` carries the issue types, not the details. Every result holds `facts`, built by the same function.

**New reasons** in `domain/research.Reason`: `critic_rejected`, `critique_invalid`, `workflow_failed`. Other reasons come from spec 027 unchanged.

## Agents

| Type | Where | Fields |
| --- | --- | --- |
| `CritiqueResult` | `agents/critic/schema.py` | `schema_version` (`"1"`), `verdict`, `issues[]` of `Issue {type, detail}` ([contracts/critique.md](contracts/critique.md)) |
| `CritiqueOutcome` | `agents/critic/agent.py` | `Critiqued(result, call)` or spec 027's `InsufficientEvidence` or `Blocked` |
| `ReviewNote` | `agents/research/` | `round` (2 or more), `issues: tuple[Issue, ...]`; rendered as one marked document |
| `Researched` (changed) | `domain/research.py` | gains `evidence_items` (repr off), the items the tools returned in the run, for the critic's input |

## State transitions of one item

```text
Research --Researched--> Critique --accept--> Accepted
   ^                        |--reject--> Insufficient evidence (critic_rejected)
   |                        |--revise, send-backs done < max --> Research (with note)
   |                        |--revise, limit reached --> Insufficient evidence (critic_rejected)
   |                        |--blocked input --> Blocked (stage critic)
   |                        |--other end --> Insufficient evidence (stage critic)
   |--InsufficientEvidence--> Insufficient evidence (stage research)
   |--Blocked--> Blocked (stage research)
any step --unexpected error--> Insufficient evidence (workflow_failed)
any step --budget_reached--> Insufficient evidence (budget_reached); later items skip both agents
```

An item has at most `max_critic_rounds + 1` research runs and critic reviews.
