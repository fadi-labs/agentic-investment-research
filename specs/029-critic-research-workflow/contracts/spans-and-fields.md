# Contract: spans and the extended field table

## Span names (fixed list `SpanName`)

`workflow`, `item`, `research`, `send_back`, `critic`, `agent_call`, `tool_call`. The root is the command span (`Command`). The rebuilder in `infrastructure/telemetry/traces.py` accepts a name only from `Command` or `SpanName`; anything else becomes `library_span` as before.

## Tree of one replayed run

```text
<command>
└─ workflow            items, tokens, cost, model_calls, tool_calls, failures, duration_ms, outcome
   └─ item             round, item_result, reason (when not accepted), duration_ms, outcome
      ├─ research      outcome, reason
      │  └─ agent_call agent, model, input_tokens, output_tokens, cost_micro, duration_ms, outcome
      │     └─ tool_call tool, shortened, outcome
      ├─ critic        round, verdict, outcome, reason
      │  └─ agent_call ...
      ├─ send_back     round
      │  └─ agent_call, tool_call ...
      └─ tool_call     (the facts function's calls)
```

`send_back` replaces `research` for the second and later research runs, so a reader sees the loop in order. Every span ends on every path.

## New rows for the table in `docs/brd/08-configuration.md`

| Field | Value | Required |
| --- | --- | --- |
| `agent` | `research` or `critic`: the agent of a call, step or span | |
| `model` | The deployment name of the agent's model, exactly as `models.agents.<agent>.model` (or the setting's name of it). Any other value is left out | |
| `input_tokens`, `output_tokens` | Whole numbers, 0 to 2,147,483,647: the tokens of one model request, the sum over the requests of one agent run for an `agent_call` span, or the sum for a workflow span | |
| `cost_micro` | Whole number, 0 to 2,147,483,647: the cost of one model request, an agent run or a workflow run in millionths of `budget.currency`. Never a price, an amount of the portfolio or a balance | |
| `round` | Whole number, 1 to 100: the critic review (or the research run that follows a send-back) of an item | |
| `verdict` | `accept`, `revise` or `reject` | |
| `item_result` | `accepted`, `insufficient_evidence` or `blocked` | |
| `items`, `model_calls`, `tool_calls` | Whole numbers, 0 to 1,000,000 | |

Changed rows: `reason` also takes `critic_rejected`, `critique_invalid` and `workflow_failed` (the list derives from `Reason`); `failed` also counts the failures of a workflow run; `outcome` and `duration_ms` as before. New events: `research_run_item`, `research_run_finished` (names from a fixed list, as for the other events).

The settings version becomes 20. `logging.allowed_fields` can only narrow the table, as now; a name outside it stops start-up. `config/logging.yaml` lists the new names in its default.

## What a span never holds

A prompt, an answer, an issue detail, a tool argument or result, a document text, a name, ticker or ISIN, a quantity, an amount or an account. The rebuilder drops every attribute that is not a table field with a valid value, and tests search every exported span for the seeded values.

## Test seam

`Tracing` takes an optional `sink` (a callable that receives each rebuilt span) so tests read spans without a console or a network. No setting selects it.
