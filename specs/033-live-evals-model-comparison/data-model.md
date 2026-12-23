# Data model

No database tables. All numbers are `Decimal`; times have a zone.

| Entity | Fields | Rules |
| --- | --- | --- |
| EvaluatorRow | case id, query, response, context, system message, tool calls, tool definitions | Built by one function, from golden data and the run's messages; accepted cases only |
| CaseScore | case id, evaluator, score or none, passed or none, rationale, temperature or unknown, not-scored reason | No verdict is never a pass |
| LiveRun | run id, selection (`full`, `smoke`), golden set version, agent models, judge model, instruction hashes, evaluator versions, rubric version, task sentence version, layer-1 results, scores, agent cost and tokens, judge cost (estimate or reported), outcome | Outcome `passed`, `failed` or `stopped` |
| Criterion | evaluator, pass rate over scored cases, calibrated yes or no | Derived from CaseScores |
| CalibrationLabel | case id, evaluator, label, judge verdict, run id, judge model, evaluator version, task sentence version | Valid only for the same judge model, evaluator version and task sentence |
| Baseline | golden set version, selection, models, evaluator, rubric and task sentence versions, pass rate per criterion | One file per selection |

**Agreement** per evaluator: matching labels / valid labels; fewer than 10 valid labels or below `evaluation.judge_min_agreement` means not calibrated.

**Gate**: fail on any layer-1 or live-expectation failure, any case not scored, or a calibrated criterion more than `regression_tolerance_pp` below the baseline. A baseline of another set version or selection is not compared and the run does not pass. With no baseline the run does not fail for that, and writes a candidate.
