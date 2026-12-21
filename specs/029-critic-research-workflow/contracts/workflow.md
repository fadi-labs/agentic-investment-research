# Contract: the research and critic workflow

`orchestration/research_run/`. Behaviour is in framework-free functions (`steps.py`, `run.py`). `framework.py` is the only file that imports `agent_framework` (ADR-0022).

## Public interface

```text
ResearchRun(research, critic, facts, spans, accumulator, clock, max_rounds)
  async run(items: Sequence[ResearchItem], run_id: int) -> RunResult
ResearchItem = (trigger: Trigger, profile: InstrumentProfile)
```

- `max_rounds` is `policy.max_critic_rounds`, read by composition. A caller cannot pass another value to `run`.
- `run` never raises for what a model, a tool or a step did. It raises only for a programming error or `ModelCallError` (slice 2 could not record a paid call), which stops the whole run on purpose.
- Items are handled in the order given. The result list has the same order and length.

## Graph of one item

| Executor | Input | Output | Notes |
| --- | --- | --- | --- |
| `Research` | `ResearchItem` and an optional `ReviewNote` | `ResearchOutcome` | opens `research` (round 1) or `send_back` (later) span |
| `Critique` | `Researched` | `CritiqueOutcome` | opens `critic` span; only reached after a `Researched` |
| `Decide` | `Critiqued` | `Step` | calls `next_step`; opens no span |
| `Finish` | any end | `ItemResult` | builds facts once, then the typed result |

Edges: `Research → Critique` when the outcome is `Researched`; `Research → Finish` otherwise; `Critique → Decide` when `Critiqued`, else `Critique → Finish`; `Decide → Research` on `SEND_BACK`; `Decide → Finish` on `ACCEPT` and `REJECT`. The engine's own output is the `ItemResult`.

## End-state matrix

| Where | What happened | Item result | Reason or detail |
| --- | --- | --- | --- |
| research | `Researched` | continues to critic | |
| research | `InsufficientEvidence` | Insufficient evidence, stage `research` | spec 027's reasons, unchanged |
| research | `Blocked` | Blocked, stage `research` | categories only |
| critic | `Critiqued`, `accept` | Accepted | issues kept |
| critic | `Critiqued`, `reject` | Insufficient evidence | `critic_rejected`, issue types |
| critic | `Critiqued`, `revise`, limit not reached | send back | |
| critic | `Critiqued`, `revise`, limit reached | Insufficient evidence | `critic_rejected`, issue types |
| critic | invalid answer | Insufficient evidence | `critique_invalid`, field paths |
| critic | refused, incomplete, filtered, failed, timeout | Insufficient evidence | `refused`, `output_truncated`, `safety_filter`, `model_failed`, `timeout` |
| critic | `Blocked` | Blocked, stage `critic` | categories only |
| either | `budget_reached` | Insufficient evidence | `budget_reached`; flag set, later items skip both agents |
| either | unexpected exception | Insufficient evidence | `workflow_failed`, step name |

Every row except "continues" and "send back" attaches `ItemFacts` from the one facts function. A rejected or unreviewed `Researched` result is dropped from the item result.

## Run rules

- **Budget flag.** Set when any call ends `budget_reached`. Items not yet started then skip research and critic and end `budget_reached` with facts and links (REQ-014).
- **Failure boundary.** Each item's workflow runs inside its own `try`. An exception ends that item as `workflow_failed` and is logged with `error_type` and `error_location` only. It never passes as Accepted and never hides another item's result (REQ-017).
- **Block.** A blocked item ends once. The only retry rule is "none" (`retry_on_block` is false).
- **Summary.** `RunSummary` is read from the accumulator of the traced client and from the results.

## Spans

Under the current command span: `workflow` → `item` → `research` / `critic` / `send_back` → `agent_call` → `tool_call`. The facts function's tool calls sit under the `item` span. Fields: [spans-and-fields.md](spans-and-fields.md).
