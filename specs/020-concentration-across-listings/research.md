# Research: Concentration and caps across listings

## Existing implementation

- Spec 016's `domain/valuation.py` derives `HoldingValue` per exact `Identity`, then calculates all four exposure dimensions and `Concentration`. `ExposureGroup` currently has one optional instrument identity; instrument concentration order/ties use identity keys.
- `Identity` is ISIN + MIC + currency (`domain/instruments.py`); therefore using `Identity` itself as the economic-group key would fail to consolidate cross-listings.
- Spec 019's `domain/investment_policy.py` emits cap/review results per exact identity and simulates a candidate by exact identity. `PolicyEvaluationInput` contains the valuation and listing-level reference fields and sleeves, so aggregation can remain deterministic in the domain.
- Application valuation and policy paths already read instrument details and rebuild positions. The group is derived and needs no schema or migration unless status rendering is missing a display field.
- `status` and `status --report` are separate local renderers. Both may display the investor's own portfolio values; telemetry must continue to contain counts and reason codes only.

## Decisions

### R1: Group key

Use the non-null ISIN string across MIC and currency. For a missing ISIN, use the exact instrument identity as an independent singleton, preserving current behavior. Never group different ISINs based on issuer/name.

**Rationale**: This is the slice's specified economic holding boundary and does not alter canonical instrument identity.

### R2: Aggregation and missing values

Use already-valued base-currency listing amounts and the portfolio denominator from the valuation. Sum available listing values without display rounding. Keep unavailable children and omission counts/reasons in the group. Do not interpret an unavailable listing as zero or change the denominator policy established by spec 016.

**Rationale**: Cross-listing FX has already been resolved per listing; aggregation must not convert or price again.

### R3: Concentration versus currency exposure

Calculate top-N and effective holdings over one weight per ISIN group (and one per no-ISIN singleton). Keep exposure by trading currency calculated from each listing weight. Instrument exposure is one group row with listing children.

**Rationale**: This repairs duplicated concentration while retaining actionable listing/currency information.

### R4: Conflicting classifications and caps

For every listing in a group, classify its applicable position-cap rule using spec 019 semantics, including unknown ETF kind as narrow ETF. Evaluate every applicable non-null configured cap against the group weight. The strictest limit governs group status; preserve the rule(s), component classifications and conflict marker for display. Sleeve caps and review results are not merged; review remains per listing.

**Rationale**: This resolves phase open question 6 with conservative deterministic behavior and avoids guessing a shared sleeve/type.

**Open design detail for implementation**: For a group that mixes a stock and ETF, preserve all per-rule results in the domain result and define the single displayed governing result as the minimum non-null limit; ties use stable rule order (`single_stock_cap`, `narrow_etf_cap`, `broad_etf_cap`). This ensures no applicable rule is hidden and status output is deterministic.

### R5: Purchase simulation

For a candidate with non-null ISIN, determine top-up status from any positive rebuilt position with that ISIN. Add the hypothetical value to the candidate listing only, and recompute group weights/caps from resulting listing values. Keep its review basis, costs, FX conversion and review results on the candidate listing as spec 019 defines.

**Rationale**: This applies the user's selected listing while measuring the economic concentration of the shared security.

### R6: Storage and external dependencies

Add no table, migration, setting, provider/model call or external dependency. Keep aggregation pure and computed on demand.

**Rationale**: All required identity, value and reference evidence is already loaded by specs 016 and 019.

## Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Existing type-specific consumers expect one cap per `Identity` | Preserve per-listing review results and keep group cap results explicitly grouped; update application and renderer contracts together. |
| Missing listing value makes group appear complete | Carry omission count/reasons; apply existing valuation coverage rules and never zero-fill. |
| Mixed stock/ETF metadata has no single rule | Evaluate every applicable configured cap; retain each rule result and show the governing strictest limit and conflict. |
| Display rounding can change apparent cap result | Compare exact unrounded group weight; use display rounding only after status selection. |
| Sorting changes between input orders | Sort by ISIN then exact listing identity; test permutations. |
| Telemetry accidentally exposes ISIN or values | Keep log schemas count/reason only and extend seeded privacy tests. |

## References inspected

- `specs/016-valuation-exposure-concentration/spec.md`, `plan.md`
- `specs/019-policy-purchase-simulation/spec.md`, `plan.md`, `data-model.md`, `contracts/status.md`
- `src/agentic_investment_research/domain/valuation.py`
- `src/agentic_investment_research/domain/investment_policy.py`
- `src/agentic_investment_research/application/valuation.py`
- `src/agentic_investment_research/application/policy.py`
- `docs/architecture/domain-model.md`, `docs/architecture/context.md`
