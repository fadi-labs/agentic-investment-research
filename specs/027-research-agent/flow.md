# Research agent: flow from trigger to research result

Plain-words companion to `plan.md` and `contracts/agent-flow.md`. The names are the planned ones; the code does not exist yet.

## Sequence

```mermaid
sequenceDiagram
    autonumber
    participant P2 as Phase 2 policy result
    participant C as Caller (workflow, slice 7)
    participant T as trigger_from_policy_result
    participant A as ResearchAgent
    participant AL as Allowlist enforce
    participant M as ModelClient (slice 2)
    participant RT as ResearchTools (slice 5)
    participant E as collect_evidence
    participant K as Checks and end_state

    P2->>T: rule, instrument, value, limit, status
    T-->>C: Trigger with percentages only
    C->>A: run(trigger, profile, run_id)
    A->>A: validate trigger (invalid gives InsufficientEvidence, no model call)
    A->>AL: trigger, profile, instructions
    AL-->>A: prompt holding allowed fields only

    loop until a text answer, a block, or a limit
        A->>A: check deadline (timeout)
        A->>M: call with instructions, ResearchResult schema, six tool definitions
        M-->>A: outcome plus tool requests or text answer
        alt outcome is not completed
            A->>K: end_state with model outcome
            K-->>A: InsufficientEvidence or Blocked
            Note over A: loop stops, nothing is retried
        else tool requests
            alt over max_tool_calls or deadline passed
                A->>K: end_state with tool_limit or timeout
                K-->>A: InsufficientEvidence
                Note over A: over-limit tool call is not executed
            else within limits
                A->>RT: call name, arguments
                RT-->>A: envelope or tool error
                A->>E: envelope (structured fields only)
                E-->>A: evidence added to this item
                A->>M: next call with tool call and tool result items
            end
        else text answer
            Note over A: loop stops, go to validation
        end
    end

    A->>K: parse JSON and ResearchResult schema
    K->>K: claims check (source in this call, as-of, basis)
    K->>K: figures check (numbers, labels, zones)
    K->>K: technical-only, forward-looking, stale or missing
    Note over K: every check runs, findings collected, a crash becomes check_failed
    A->>K: end_state with all findings
    alt completed and no findings
        K-->>A: Researched with result and call record
    else any finding or failed end
        K-->>A: InsufficientEvidence with reasons and tool gaps
    end
    A-->>C: one outcome, not stored by the agent
```

## Reading it

- **Before the agent (lines 1 to 4).** A Phase 2 policy result becomes a trigger, built in code. No model is involved.
- **One item per run.** The caller passes one trigger at a time. The agent keeps no state between items.
- **The prompt.** The trigger and profile go through the allowlist, so only permitted fields reach the model.
- **The loop.** Each round is one model call. Tool calls are run by slice 5's code, and only the structured fields of each result are read as evidence. The deadline is checked before every model and tool call.
- **Limits.** A tool call over `max_tool_calls` is not run. A blocked input or a refusal ends the item without a retry.
- **The checks.** They run only after the model's final text. All of them run, so one failure does not hide another. A check that crashes counts as `check_failed`.
- **`end_state`.** The one function that decides the outcome. Nothing is edited or retried on the way.

## Outcomes

| Outcome | When |
| --- | --- |
| `Researched` | Completed, valid, and no findings |
| `InsufficientEvidence` | Any finding, or a refusal, cut-off output, filter, failed call, budget, tool limit, timeout or invalid JSON. Lists reasons and tool-reported gaps, with no model text |
| `Blocked` | Input caught by a guardrail. Lists categories only, never retried |

Settings come from `models.agents.research`. No limit is set in code.
