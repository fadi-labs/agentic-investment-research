# ADR-0025: The golden set holds 20 to 40 cases

- Status: Accepted (2026-12-25). Replaces the size of the golden set in [ADR-0010](ADR-0010-two-layer-evaluation.md).
- Context: ADR-0010 fixes the golden set at 20 to 30 cases. Spec 039 adds cases for the portfolio assessor and its category rules, which brings the set to 35.

## Decision

- The golden set holds **20 to 40 cases**. `tests/evaluations/test_golden_set.py` checks it.
- The rest of ADR-0010, as changed by [ADR-0023](ADR-0023-hand-written-recordings.md) and [ADR-0024](ADR-0024-foundry-cloud-evaluation.md), still applies.

## Consequences

- Layer 1 stays free: it replays recorded answers.
- A full live run over every case costs about 40% more than the 25-case estimate in [brd/06](../brd/06-model-selection.md#evaluation-budget-adr-0010). Layer 2 is not built, and the estimate is redone when it is.
