# Contract: the checks

All functions are pure, take values and return `tuple[Finding, ...]`. None reads a setting, a clock or the network. `run_checks` calls every check and concatenates the findings; an exception in one becomes `Finding(check_failed, "<check name>")`.

## Claims (`check_claims(shape, evidence)`)

1. Each claim has exactly one of (`source_ref` and `as_of`) or `basis`. Otherwise `bad_claim_shape`, path `claims[i]`.
2. A `source_ref` must be a key of `evidence.references`, compared as equal strings. Otherwise `unsourced_claim`, path `claims[i].source_ref`.
3. `as_of` must equal the reference's as-of at the precision written (a date compares to the date of a timestamp). Otherwise `as_of_mismatch`.
4. `basis` of `inference` or `unknown` passes.
5. Each `claim_indexes` entry must be in range (`bad_claim_shape`, path `bull_points[i]`). A `Point` in `what_happened`, `why_it_matters`, `bull_points` or `bear_points` with no index → `unsourced_claim`.
6. Each `KeyMetric.source_ref` and `as_of` follow rules 2 and 3.

## Figures (`check_figures(shape, evidence)`)

Run on every text field: `summary`, each `Point.text`, each `Claim.text`, each `unknowns[]` entry, and the `KeyMetric` value and unit.

- **Number**: parse figures ([figures](#matching-rule)); each must match one `Evidenced` of the same unit tag. No match → `unmatched_number`, path of the field.
- **Date**: an ISO date or datetime must be in `evidence.dates` at the precision written. Otherwise `unmatched_number`.
- **Label**: a structure label is any string in the closed list `evidence.labels` names plus any phrase in the field marked by the schema as a label. The schema has no label field in the result, so the check scans each text for the label vocabulary of the tool (`LABELS`, derived from the stored technical structure enum, listed once) and requires that every vocabulary hit is in the evidence labels for the instrument and an as-of the result cites. A hit not in evidence → `unmatched_label`.
- **Zone**: a pair "low–high", "low to high" or "low-high" of two figures with the same price unit must equal one `ZoneEvidence` under the matching rule, both bounds. Otherwise `unmatched_zone`. A single price named as support or resistance must equal one bound of a zone (`unmatched_zone` otherwise).

## Matching rule

`matches(figure, evidenced)`: same unit tag, and `evidenced.value.quantize(10^-figure.decimals, ROUND_HALF_UP) == figure.value`. A figure with more decimals than the evidence value has fails because the quantised value then differs from the digits written only when the written value is not the evidence padded with zeros; padding with zeros is a fail too (`decimals > evidenced decimals`). Unit tags: `percent` (the tool's definition says percentage), `price:<currency>`, `count`, `plain`. A fraction is converted to percent in `application/research_evidence.py` only where the tool's field is named a percentage; the check sees percent values only.

Token reading: remove the date tokens first; a number touching a letter or a hyphen is not a figure; `.` and `,` are decimal when followed by one to two digits or by a non-three-digit group, thousands when followed by exactly three digits and a later group or the end; a leading minus counts; `%` after the number sets `percent`; an ISO code or symbol before or after sets `price:<code>`; `x` or "times" is not recognised (a ratio must come from a tool). Stated in `tests/unit/test_figures.py` as a table.

## Technical-only (`check_technical_only`)

A `Point` in `bull_points` or `bear_points` whose named claims are all sourced from `get_technicals` references, and that names no other sourced claim → `technical_only_basis`.

## Forward-looking (`check_forward_looking`)

A pattern from `FORWARD_PATTERNS` found in `summary`, a `Point.text` or a `Claim.text` → `price_prediction`. Constant, `# not a setting:`.

## Stale or missing (`check_stale_missing`)

For each `evidence.marks` entry (a tool marked a value `unavailable`, `stale` or `missing`), a claim whose `source_ref` is that value's reference and that does not say so in its text or in `unknowns[]` (a claim naming the word `stale`, `unavailable`, `missing` or `unknown`, or `basis: "unknown"`) → `stale_or_missing_stated`.

## End state (`end_state`)

```
end_state(outcome: ModelOutcome, findings, gaps, limit: Reason | None) -> kind
  limit set                  -> InsufficientEvidence(limit)
  blocked_input              -> Blocked
  budget_reached             -> InsufficientEvidence(budget_reached)
  refused                    -> InsufficientEvidence(refused)
  incomplete                 -> InsufficientEvidence(output_truncated)
  filtered_output            -> InsufficientEvidence(safety_filter)
  failed                     -> InsufficientEvidence(model_failed)   # timeout reason maps to `timeout`
  completed, findings        -> InsufficientEvidence(*findings)
  completed, none            -> Researched
```

A new `ModelOutcome` value unknown to this function is a type error (exhaustive match), so a slice 2 change cannot pass silently.
