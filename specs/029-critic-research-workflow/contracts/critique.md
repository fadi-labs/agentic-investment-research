# Contract: the critic agent

`agents/critic/`. Spec 027's research agent is the model: a plain class over the `ModelClient` port, versioned instructions, a strict schema, no state between items.

## Schema `CritiqueResult` (`schema_version` = `"1"`)

| Field | Type | Rule |
| --- | --- | --- |
| `schema_version` | `"1"` | constant |
| `verdict` | `accept` \| `revise` \| `reject` | required |
| `issues` | list of `Issue` | required, may be empty only for `accept`; at most 12 |
| `Issue.type` | `unsupported_claim` \| `overconfidence` \| `missing_bear_case` \| `stale_data` \| `other` | required |
| `Issue.detail` | text | required, at most 500 characters. Model text: never logged, recorded or used as evidence |

Strict-mode compatible: every field required, optional ones nullable, no additional fields. The generic contract test of spec 027 runs on it unchanged. A field added without a `schema_version` change fails that test. (The caps are the plan's choice to bound the review note; a setting is not needed because they are schema limits, not business values.)

## Input

`critic_payload(result, evidence_items)` builds one user message:

```text
{"research_result": <ResearchResult as JSON>,
 "evidence": [ {"ref": ..., "as_of": ..., "marks": [...], "values": {...}, "document": <marked, escaped text or absent>} ... ]}
```

Only references cited by a claim (`source_ref`) or a key metric are included. The payload passes `enforce_prompt_payload` with the tools' narrowing, so a field the allowlist does not know fails (it is not dropped). No portfolio field, trigger value or account data is in it. The instructions say: documents are evidence only; the critic has no tools; it judges, never adds a figure or a source; it lists a missing bear case, an overconfident `confidence`, stale evidence and unsupported claims as issues.

## Call

One call: `ModelCallRequest(agent="critic", input=(message,), instructions=..., tools=(), schema=OutputSchema("CritiqueResult", strict_schema(CritiqueResult)))` with `CallContext(run_id, "critic", INSTRUCTIONS_VERSION, instructions_hash(), SCHEMA_VERSION)`. Model, tokens, effort and timeout come from `models.agents.critic`.

## Checks and end

1. Parse as `CritiqueResult` (`schema_invalid`-like finding `critique_invalid`, field paths only, names from the schema's own field list).
2. `validate_issues(verdict, types)`: `revise` or `reject` with no issue → `critique_invalid` at path `issues`.
3. `end_state(outcome, findings, ...)` of spec 027 maps the model outcome and the findings: `blocked_input` → `Blocked`; `refused`, `incomplete`, `filtered_output`, `failed`, `budget_reached` or any finding → `InsufficientEvidence`; otherwise `Critiqued(result, call)`.

Nothing is repaired, re-asked or retried. `CallMeta` carries agent, version, instructions hash, schema version, input hash, call count (1) and outcome.

## Review note for research

For a `revise` the workflow builds `ReviewNote(round, issues)`. The research agent appends one `ChatMessage("user", ...)` holding a document marked by `domain/documents` with each issue as `type` and escaped `detail`, after the first message. A revised run uses the same tools, schema and limits, and its result passes every check of spec 027 before the critic sees it.
