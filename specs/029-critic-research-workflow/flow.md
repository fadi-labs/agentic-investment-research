# Flow: critic loop and research workflow

Sequence diagrams of spec 029. They follow [plan.md](plan.md), [contracts/workflow.md](contracts/workflow.md), [contracts/critique.md](contracts/critique.md) and [contracts/spans-and-fields.md](contracts/spans-and-fields.md). Names are those of the plan.

## 1. A run over a list of items

`ResearchRun.run` takes the items in order and builds one framework workflow per item. The budget flag and the failure boundary live here, outside the engine.

```mermaid
sequenceDiagram
    autonumber
    participant Caller as Caller (test, later `run`)
    participant Run as ResearchRun
    participant Spans as Spans (traces)
    participant WF as Item workflow (framework)
    participant Facts as ItemFactsReader

    Caller->>Run: run(items, run_id)
    Run->>Spans: open "workflow" (under the command span)
    loop each item, in order
        alt budget flag is set
            Run->>Facts: facts(trigger, profile)
            Facts-->>Run: ItemFacts (figures, links, gaps)
            Run-->>Run: ItemInsufficient(budget_reached), no model call
        else normal
            Run->>Spans: open "item"
            Run->>WF: run(item)
            alt unexpected exception
                WF--xRun: exception
                Run->>Facts: facts(...)
                Run-->>Run: ItemInsufficient(workflow_failed, step), logged without content
            else ends
                WF-->>Run: ItemResult
                opt result ends with budget_reached
                    Run-->>Run: set budget flag
                end
            end
            Run->>Spans: close "item" (item_result, round, reason)
        end
    end
    Run->>Spans: close "workflow" (totals: tokens, cost, calls, failures)
    Run-->>Caller: RunResult(results in order, summary)
```

## 2. One item: research, critic, send-back

The executors only call framework-free step functions. `next_step` is the one rule that decides what follows a verdict. Shown with `max_critic_rounds = 1`.

```mermaid
sequenceDiagram
    autonumber
    participant R as Research executor
    participant RA as ResearchAgent (spec 027)
    participant D as Decide executor
    participant C as Critique executor
    participant CA as CriticAgent
    participant Rule as next_step
    participant F as Finish executor
    participant Facts as ItemFactsReader

    R->>RA: run(trigger, profile) [span: research]
    RA-->>R: Researched(result, evidence_items)
    R->>C: Researched
    C->>CA: run(result, cited evidence) [span: critic, round 1]
    CA-->>C: Critiqued(verdict = revise, issues)
    C->>D: Critiqued
    D->>Rule: next_step(revise, rounds_used=1, max=1)
    Rule-->>D: SEND_BACK
    D->>R: ReviewNote(round 2, issues)
    R->>RA: run(trigger, profile, review note) [span: send_back]
    Note over RA: full spec 027 checks run again on the revised result
    RA-->>R: Researched(revised result)
    R->>C: Researched
    C->>CA: run(revised result, cited evidence) [span: critic, round 2]
    CA-->>C: Critiqued(verdict)
    C->>D: Critiqued
    D->>Rule: next_step(verdict, rounds_used=2, max=1)
    alt accept
        Rule-->>D: ACCEPT
        D->>F: accepted
        F->>Facts: facts(...)
        F-->>F: ItemAccepted(result, critiques, rounds=2, facts, links)
    else revise (counts as reject) or reject
        Rule-->>D: REJECT
        D->>F: rejected
        F->>Facts: facts(...)
        F-->>F: ItemInsufficient(critic_rejected, issue types, no model text)
    end
```

## 3. How each stage can end

Every end except "continue" and "send back" goes through `Finish`, which builds the same facts and links once.

```mermaid
flowchart TD
    S([Item]) --> R[Research]
    R -->|Researched| C[Critique]
    R -->|InsufficientEvidence, spec 027 reason| FI[Finish: Insufficient evidence, stage research]
    R -->|Blocked| FB[Finish: Blocked, stage research]
    C -->|invalid answer| FC1[Finish: Insufficient evidence, critique_invalid]
    C -->|refused, truncated, filtered, failed, timeout| FC2[Finish: Insufficient evidence, matching reason, stage critic]
    C -->|blocked input| FB2[Finish: Blocked, stage critic]
    C -->|Critiqued| D{next_step}
    D -->|ACCEPT| FA[Finish: Accepted]
    D -->|REJECT, or revise at the limit| FR[Finish: Insufficient evidence, critic_rejected]
    D -->|SEND_BACK, send-backs done < max_critic_rounds| R
    R -.->|budget_reached at any call| FBU[Finish: Insufficient evidence, budget_reached]
    C -.->|budget_reached at any call| FBU
    FBU -.-> FLAG[Budget flag set: later items skip both agents]
    FI --> OUT([ItemResult with facts and links])
    FB --> OUT
    FC1 --> OUT
    FC2 --> OUT
    FB2 --> OUT
    FA --> OUT
    FR --> OUT
    FBU --> OUT
```

## 4. Spans and where they come from

Agents are unchanged. Two thin wrappers open the lower spans, so they nest through the current context.

```mermaid
sequenceDiagram
    autonumber
    participant Cmd as Command span
    participant Run as ResearchRun
    participant Step as Step function
    participant TC as TracedModelClient
    participant Client as ModelClient (spec 023)
    participant TT as TracedTools
    participant Tools as ResearchTools (spec 026)

    Cmd->>Run: activate() makes it current
    Run->>Run: span "workflow" > span "item"
    Run->>Step: research / critic / send_back
    Note over Step: span "research", "critic" or "send_back" (round)
    Step->>TC: call(context, request)
    Note over TC: span "agent_call" (one per agent run; later requests add to it)
    TC->>Client: call(...)
    Client-->>TC: CallResult (outcome, tokens, cost)
    TC-->>TC: set agent, model, input_tokens, output_tokens, cost_micro, outcome
    TC-->>Step: CallResult
    Step->>TT: call(tool, arguments)
    Note over TT: span "tool_call" (tool, shortened, outcome)
    TT->>Tools: call(...)
    Tools-->>TT: ToolResult or ToolError
    TT-->>Step: same result
    Note over Cmd,Tools: Only table fields are exported. No prompt, answer, argument, issue detail or tool result is in any span or log line.
```

## 5. The first end-to-end test

```mermaid
sequenceDiagram
    autonumber
    participant T as test_research_run_e2e
    participant DB as Throwaway PostgreSQL
    participant Imp as Import (demo portfolio)
    participant Pol as Phase 2 policy rules
    participant Trg as trigger_from_policy_result
    participant Run as ResearchRun (replayed models, real tools)
    participant Chk as Privacy search

    T->>DB: start container, migrate
    T->>Imp: import synthetic demo portfolio
    Imp->>DB: ledger, positions
    T->>DB: seed public evidence and sensitive values (synthetic)
    T->>Pol: apply rules with FrozenClock
    Pol-->>T: policy results (a rule fired)
    T->>Trg: build Trigger (percentages only)
    T->>Run: run(items) with scripted answers "accept"
    Run-->>T: ItemAccepted + facts and links
    T->>Run: run(items) with scripted answers "reject"
    Run-->>T: ItemInsufficient(critic_rejected) + facts and links
    T->>Chk: search every request body, log line and span
    Chk-->>T: no seeded sensitive value, no NEVER_SENT name
```
