# Research: Zone strength

No item was left as NEEDS CLARIFICATION. These are the design decisions, found by reading the code of specs 021, 026 and 031.

## R1. Where the rule lives

- **Decision**: a new module `domain/zone_strength.py` with the rule, its values and one entry point, `assess_zone`. It takes a band, touches as plain values (bar position, low or high, price) and the bars. `domain/structure.py` imports it and calls it from `find_zones`.
- **Rationale**: `domain/structure.py` is already over 500 lines, and strength is a separate responsibility. Plain touch values keep the import one-way, so there is no cycle (`architecture.md`).
- **Alternatives**: add to `structure.py`: rejected for size. Import `SwingPoint` into the new module: rejected, it creates a cycle.

## R2. Rejection is one division

- **Decision**: rejection = move × `atr_sessions` ÷ sum of the true ranges, in the fixed 34-digit context of the indicators. The ATR is not computed first. Each true range comes from one public function, `domain/technicals.true_range`, taken out of `atr`, which calls it too.
- **Rationale**: dividing twice could round a value that is exactly at `rejection_min_atr` to just below it. The margin of a break is compared by multiplying, as in spec 021 R3. One function for the true range keeps the formula in one place (`architecture.md`).
- **Alternatives**: `domain/technicals.atr`: rejected, it is the smoothed indicator, whose value for a day depends on where the window starts (spec 032, Assumptions).

## R3. Results stored under the old rule stay readable

- **Decision**: the five new fields of `StructureParameters` may be `None` but have no default, so every caller must pass them. Only the store's reader fills in `None`, for a row that lacks them. `None` means "computed under the rule of spec 021". A zone read from such a row has no assessment. `structure_parameters_key` leaves out fields that are `None`, so an old row's parameters still give its stored key. Computing with a `None` field is an error.
- **Rationale**: REQ-009. Settings always supply all values, so the current key always has them and an old row is never the current result (REQ-012).
- **Alternatives**: a default of `None`: rejected, a caller that forgets the new values would silently get a key of the old rule, and mypy would not notice. Fill in neutral values on reading: rejected, no values reproduce the old rule, so it would be false provenance. Drop the old rows: rejected, append-only (NFR-022).

## R4. No migration

- **Decision**: the assessment is a new key, `assessment`, in the zone's JSON content. The table does not change.
- **Rationale**: `content` and `parameters` are JSONB without a shape check, written once and read whole (spec 021 R5). Rejections are stored as decimal strings.

## R5. Strength and reasons cannot disagree

- **Decision**: `PriceZone.strength` stays. When a zone has an assessment, its constructor requires `strong` exactly when there are no reasons.
- **Rationale**: the research tools, the figure check and the golden set read `strength`, and none of them changes.

## R6. The agent sees five more parameters, so recordings are generated again

- **Decision**: `get_technicals` returns each result's parameters (spec 026 REQ-002), so the five new settings appear there. The zone fields stay as they are. The assessment is not serialized, and a test asserts that.
- **Consequence**: recorded requests hold the tool results, so the layer-1 and golden-set recordings must be generated again (ADR-0023). Answers and expectations are not edited. If an answer has to change, stop and report it.
- **Alternatives**: hide the new parameters from the agent: rejected, the tool would return incomplete provenance.

## R7. Output

- **Decision**: plain words for the reasons, in one place in `formatting.py`, used by the terminal and the report. The zone line and the zone cell keep their place; no column is added.
- **Decision**: a zone without an assessment shows only what it has, with no made-up reason. It cannot be current, so this is a guard.

## R8. Reference values

- **Decision**: new hand-worked fixtures in `tests/fixtures/synthetic/structure/`, with small settings so that each series is short enough to work out by hand. The existing files gain the five parameters and a hand-worked assessment for each of their zones. Their expected strength may change; bands, touches and roles must not (SC-005).
