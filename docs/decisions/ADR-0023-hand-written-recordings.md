# ADR-0023: Recorded responses are written by hand and never taken from a live run

- Status: Accepted (2026-12-22). Replaces the one sentence of [ADR-0010](ADR-0010-two-layer-evaluation.md) that lets a passing live run refresh the layer-1 recordings.
- Context: ADR-0010 says a passing live run can refresh the layer-1 recordings. [recordings.md](../architecture/recordings.md) says no recording is copied from a live response. Spec 031 adds the golden set, so one of the two has to change.

## Decision

- **No recorded response is copied or refreshed from a live run**, passing or not. This holds for every recording: providers, models and the golden set.
- **Golden-set answers are written by hand** in each case's `answers.json`. `python -m tests.evaluations.record` generates the recordings from them by running the real workflow without a network, so only the request side comes from the application.
- A live run (layer 2) stores its scores and results, never a recording.

## Consequences

- Layer 1 stays deterministic, and a person chose every recorded answer, including faulty ones that a passing live run would not produce, such as an unsupported claim.
- No live text, and nothing a live model repeated from its input, enters the repository through a recording.
- Recorded answers can drift from what live models answer. Layer 2 measures live behaviour; layer 1 only shows that the application's rules hold whatever the model answers.
- A change to instructions, tools or schemas needs the recordings generated again. A changed output schema also needs the answers edited by hand.
