# Contract: the checks

All functions are pure, take values and return `tuple[Finding, ...]`. None reads a setting, a clock or the network. `run_checks` calls every check and concatenates the findings; an exception in one becomes `Finding(check_failed, "<check name>")`.

## Claims (`check_claims(shape, evidence)`)

1. Each claim has exactly one of (`source_ref` and `as_of`) or `basis`. Otherwise `bad_claim_shape`, path `claims[i]`.
2. A `source_ref` must be a key of `evidence.references`, compared as equal strings. Otherwise `unsourced_claim`, path `claims[i].source_ref`.
3. `as_of` must equal the reference's as-of at the precision written (a date compares to the date of a timestamp). Otherwise `as_of_mismatch`.
4. `basis` of `inference` or `unknown` passes.
5. Each `claim_indexes` entry must be in range (`bad_claim_shape`, path `bull_points[i]`). A `Point` in `what_happened`, `why_it_matters`, `bull_points` or `bear_points` with no index → `unsourced_claim`.
6. Each `KeyMetric.source_ref` and `as_of` follow rules 2 and 3. The unit of a key metric is read by `fundamental_unit` (`domain/written_figures.py`), the one function that the evidence also uses for a stored fundamental: `USD/shares` is a price in USD, `shares` a count, `%` a percentage.

## Figures (`check_figures(shape, evidence)`)

Run on every text field: `summary`, each `Point.text`, each `Claim.text`, each `unknowns[]` entry, and the `KeyMetric` value and unit.

- **Number**: parse figures ([figures](#matching-rule)); each must match one `Evidenced` of the same unit tag. No match → `unmatched_number`, path of the field. A year is exempt only when written as a date (research R6): four plain digits after `in`, `since`, `during`, `until`, `from`, `by`, `Q1` to `Q4` or `H1`/`H2`, equal to the year of a returned date (a period label's year, `Q3-2025`, `FY2026`, `FY25-26`, must be the year of a returned date by the same rule, else it is a figure). A bare year used as a count or an amount (`2026 stores`, `2,026 staff`, `mid-2026`) is a figure and fails when unmatched. A hyphen never hides a figure: only a closed list is exempt (research R6): a duration (a whole number of one or two digits: `5-year`, `3-month`, `12-week`, `4-quarter`, singular or plural; `777-year` and `1.5-year` are figures), an SEC form name (`10-K`, `10-Q`, `8-K`, `20-F`), `COVID-19`, a period label with a year (`Q3-2025`, `H1-2026`, `FY2025-26`, the year being a returned one), an ISIN, a version and an all-capitals token with digits inside (`A1B`). A currency code or symbol touching a number, before or after, with or without a space (`200DKK`, `DKK200`, `120 DKK`, `$5`, `kr 5`), makes it a figure whatever exemption would apply (`PT200DKK`, `Price v120.5 DKK`, `DKK 120-day`); an ISIN is exempt only whole and with no currency touching it. A currency before a number sets the unit like one after it (`kr 12`, `kr. 93,90`, `$ 12`, `€ 12`; `$ 50-day` is a price, not a duration), and `kr` is `price:KR`, which matches DKK, SEK and NOK. Touching the digits a currency may be followed by more letters (`PT200KR`, `PT200SEKX`). The capitalised-token exemption never applies to a token that starts with `PT` or `TP`. A list-number prefix (`1. The close...`) is not exempt and fails closed. Every other hyphen form is a figure and fails when unmatched (`a 37-percent drop`, `a 900-million USD deal`, `EPS-1.23 USD`, `Q3-99 DKK`, `A-999`, `777-kr`, `Windows-11`).
- **Date**: an ISO date or datetime must be in `evidence.dates` at the precision written. Otherwise `unmatched_number`.
- **Label**: a structure label is any string in the closed list `evidence.labels` names plus any phrase in the field marked by the schema as a label. The schema has no label field in the result, so the check scans each text for the label vocabulary of the tool (`LABELS`, derived from the stored technical structure enum, listed once) and requires that every vocabulary hit is in the evidence labels for the instrument and an as-of the result cites. A hit not in evidence → `unmatched_label`.
- **Zone**: a pair "low–high", "low to high" or "low-high" of two figures (the dash may be any of the minus characters above, with or without spaces: `90−95 DKK` is the same pair as `90 – 95 DKK`), with the price unit on either bound or both (`90 DKK to 120 DKK`, `90 to 120 DKK`, `DKK 90-120`; two different currencies are not a pair), must equal one `ZoneEvidence` under the matching rule, both bounds as one pair; a bound of one zone with a bound of another fails. Otherwise `unmatched_zone`. A single price named as support or resistance must equal one bound of a zone (`unmatched_zone` otherwise). The zone's own as-of must be one of the days the text is about (the dates it writes, or with none the as-of of the claims it cites), as for a label: a zone stored for another as-of fails (REQ-009).

## Matching rule

`matches(figure, evidenced)`: same unit tag, and `evidenced.value.quantize(10^-figure.decimals, ROUND_HALF_UP) == figure.value`. A figure with more decimals than the evidence value has fails because the quantised value then differs from the digits written only when the written value is not the evidence padded with zeros; padding with zeros is a fail too (`decimals > evidenced decimals`). Unit tags: `percent` (the tool's definition says percentage), `price:<currency>`, `count`, `plain`. A fraction is converted to percent in `application/research_evidence.py` only where the tool's field is named a percentage; the check sees percent values only.

Token reading: remove the date tokens first; a number touching a letter is not a figure only inside an exempt identifier (research R6), and a number joined by a hyphen is a figure unless the form is on the closed list; `.` and `,` are decimal when followed by one to two digits or by a non-three-digit group, thousands when followed by exactly three digits and a later group or the end; invisible format characters (U+200B to U+200D, U+2060, U+FEFF, U+200E, U+200F, U+00AD, U+2061 to U+2064, U+202A to U+202E and U+2066 to U+2069) are removed before reading, so `1<U+200B>5.5%` is 15.5%; a minus counts (`-`, U+2212, U+2013, U+2012, U+FF0D, U+2011, U+2010, U+FE63, U+2796, U+02D7, U+207B, U+208B or the em dash U+2014, the one list `_MINUS`) when it directly precedes the number and is not after a letter or digit; a minus directly before a currency symbol, code or word that precedes the number belongs to the number (`-$5`, `−€5`, `(-£5)`, `-USD 5`, `-kr 5`, `-DKK5`, `-DKK 1,234` are negative) under the same not-after-a-letter-or-digit rule, except that a minus with a number to its left (`$90 -$95`, `DKK 90 -DKK 95`, `90 -USD 95`) is the dash of a range, unless the left number has another currency (`90 DKK -USD 5` keeps the sign); a dash of any of these characters between two numbers is a range, and a dash other than the ASCII hyphen never joins a label: `Q3–2025` and `5‑year` (U+2011) are figures); `%` after the number sets `percent`; an ISO code or symbol before or after sets `price:<code>`; `x` or "times" is not recognised (a ratio must come from a tool). Stated in `tests/unit/test_figures.py` as a table.

## Technical-only (`check_technical_only`)

A `Point` in `bull_points` or `bear_points` whose named claims are all sourced from `get_technicals` references, and that names no other sourced claim → `technical_only_basis`.

## Forward-looking (`check_forward_looking`)

A pattern from `FORWARD_PATTERNS` found in `summary`, a `Point.text` or a `Claim.text` → `price_prediction`. Constant, `# not a setting:`.

## Stale or missing (`check_stale_missing`)

For each `evidence.marks` entry (a tool marked a value `unavailable`, `stale` or `missing`; a bar of a price history inherits its history's mark), a claim whose `source_ref` is that value's reference and whose reference is not in `unknowns[]` and that is not `basis: "unknown"` (the words `stale`, `unavailable`, `missing` or `unknown` in its text exempt nothing) → `stale_or_missing_stated`, path `claims[i].text`. The same for a key metric whose `source_ref` is marked (exempt only when the reference is in `unknowns[]`; a word in its name exempts nothing; path `key_metrics[i].value`), and for each statement checked by the figures it states: the summary, `what_happened`, `why_it_matters`, each bull and bear point, each `unknowns[]` entry, the name of each key metric and the text of each claim (whatever source it cites, and not a claim with `basis: "unknown"`), when a figure it states matches only values of marked references and the text neither says so nor lists in `unknowns[]` the reference that the figure rests on (not any marked reference). A claim whose source is marked and whose text states a marked figure has one finding, and so has a key metric whose own source is marked and whose name also states a marked figure: one finding for each metric, at its first affected field (`key_metrics[i].value`). Paths: `summary`, `what_happened.text`, `why_it_matters.text`, `bull_points[i].text`, `bear_points[i].text`, `unknowns[i]`, `key_metrics[i].name`. A reference in `unknowns[]` is matched whole: `evidence:10` does not list `evidence:1`. A figure is exempt only when the exact reference it rests on is listed in `unknowns[]` (the words `stale`, `unknown`, `missing` or `unavailable` do not exempt it) or when it is in a claim with `basis: "unknown"`; the reference of a price history in `unknowns[]` also covers its bars (`prices:X` covers `prices:X:<date>`, on a segment boundary only: not `prices:XY` or `prices:X1`). No word exempts a claim or key metric whose own `source_ref` is marked, with or without a figure: it passes only by its exact reference in `unknowns[]` (with the history coverage above) or, for a claim, by `basis: "unknown"`.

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
