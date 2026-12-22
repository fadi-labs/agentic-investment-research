# Feature Specification: Concentration and caps across listings

**Feature Branch**: `feat/spec-020-concentration-across-listings`

**Created**: 2026-12-17

**Status**: Draft

**Source**: Phase 2, slice 10 in `docs/phases/phase-02-data-foundation.md` | **BRD**: FR-021, FR-054, FR-022, FR-023 (purchases), NFR-030, NFR-031 | **ADR**: ADR-0005

**Input**: User description: “Phase 2, slice 10 ‘Concentration and caps across listings’ from docs/phases/phase-02-data-foundation.md. Count the same ISIN on several listings as one holding in exposure by instrument, top-N weight, effective number of holdings, the single-stock and ETF caps and purchase simulation, with the listings shown under it. Instrument identity, values, costs, returns and exposure by trading currency stay per listing. Settle open question 6 in the phase file. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-021, FR-054, FR-022, FR-023, NFR-030, NFR-031, ADR-0005.”

**Testing**: Tests are explicitly requested by the slice. Every acceptance scenario MUST have an automated test. Hand-calculated multi-listing cases MUST use fixed expected results calculated independently of the implementation; generated portfolios MUST verify grouping invariants. Financial arithmetic remains deterministic domain code using exact decimals per specs 016 and 019.

## User Scenarios & Testing

Terms from specs 016 and 019 retain their meanings: instrument identity is ISIN + MIC + trading currency; listing means one such instrument; valuation, weight, availability, staleness and policy result keep their existing definitions. New here:

- An **ISIN group** contains all valued listings with the same non-null ISIN, across MICs and trading currencies. It does not merge or replace the underlying instruments.
- **ISIN group value** is the sum of the listings' available base-currency market values. Its weight is that sum divided by the valuation's available portfolio value.
- A listing without an ISIN remains its own group, preserving the existing result.
- Listing values and exposures in trading currency remain attached to each listing. Only instrument exposure and the concentration/cap calculations named here use ISIN groups.
- A second-listing purchase candidate is an existing position when any listing with the same non-null ISIN has rebuilt quantity above zero. The simulation adds its amount to the candidate listing, then recomputes group values, weights, caps and concentration.
- Review drops and sleeves remain per listing. For an ISIN group with differing listing types, the combined position is checked against every applicable non-null single-stock/ETF cap; the strictest applicable limit governs the aggregate status. `status` identifies the disagreement and shows the listing metadata and selected limit. No sleeve is inferred or pooled.

### User Story 1 - See instrument exposure consolidated by ISIN (Priority: P1)

As an investor, I want one exposure-by-instrument row per ISIN, so cross-listed exposure is not understated or obscured.

**Acceptance Scenarios**

1. **Given** two listings with the same ISIN and different MICs/currencies, **When** instrument exposure is computed, **Then** there is one ISIN row with the summed available base-currency value and weight, and each listing keeps its own line and value in the holdings section.
2. **Given** those listings have different trading currencies, **When** exposure by trading currency is computed, **Then** each listing contributes to its own currency bucket exactly as before.
3. **Given** one listing's value is unavailable, **When** the ISIN exposure is computed, **Then** the available listing values are summed, the group is marked incomplete with the omitted count/reason, and no full or estimated group value is presented.
4. **Given** two listings without ISINs, **When** instrument exposure is computed, **Then** results match the prior per-instrument behavior.

### User Story 2 - Measure concentration by economic holding (Priority: P1)

As an investor, I want top-N weight and effective holdings to count a shared ISIN once, so separate listings do not make the portfolio appear more diversified.

**Acceptance Scenarios**

1. **Given** a synthetic portfolio with one ISIN on two listings in two trading currencies, **When** concentration is computed, **Then** the group's summed weight is one candidate in top-N ordering and one squared weight in the inverse Herfindahl sum, matching hand-calculated values.
2. **Given** ties at the Nth position, **When** top-N is computed, **Then** stable group identity (ISIN, then stable listing identity for non-ISIN groups) resolves output order without changing the summed selected weight.
3. **Given** an unavailable listing, **When** concentration is computed, **Then** available ISIN-group weights are used, and incomplete coverage and omissions remain visible under spec 016 conventions.

### User Story 3 - Apply position caps to combined ISIN weight (Priority: P1)

As an investor, I want caps to reflect my total exposure to an ISIN across listings, including when listing reference metadata conflicts.

**Acceptance Scenarios**

1. **Given** each of two listings is individually below its stock/ETF cap but their combined ISIN weight is above it, **When** policy is evaluated, **Then** the group is flagged according to `limit_scope` using the combined weight.
2. **Given** listings for one ISIN disagree on stock/ETF type or broad/narrow ETF kind, **When** policy is evaluated, **Then** every applicable non-null single-stock/ETF cap is checked against the combined weight and the strictest limit governs; `status` shows the disagreement and contributing listing types. A missing ETF kind continues to use the narrow ETF cap per spec 019.
3. **Given** a listing has unavailable value, **When** its ISIN cap is evaluated, **Then** the cap result reflects incomplete coverage and does not substitute zero for the missing listing.
4. **Given** review-drop checks for listings in the group, **When** policy is evaluated, **Then** each remains calculated per listing using that listing's own configured sleeve and review basis.

### User Story 4 - Simulate a purchase on another listing of the same ISIN (Priority: P1)

As an investor, I want a purchase on an alternate listing treated as a top-up of the existing ISIN exposure.

**Acceptance Scenarios**

1. **Given** a held ISIN on listing A and a candidate on listing B with a different MIC and/or currency, **When** purchase is simulated, **Then** it is `top_up`; the amount is added to B's listing value, while before/after caps and concentration use the combined ISIN group.
2. **Given** `limit_scope: new_positions`, **When** that simulated top-up ends above a cap, **Then** the existing-position top-up behavior from spec 019 applies; under `all_positions`, it is a breach.
3. **Given** a candidate ISIN not held on any listing, **When** simulated, **Then** it is a new position and existing scope behavior is preserved.
4. **Given** the candidate listing's required value or FX conversion is unavailable, **When** simulated, **Then** the result remains unavailable with the underlying reason and the existing group's coverage is not silently made complete.

## Requirements

### Functional Requirements

- **REQ-001** (FR-021): Instrument exposure MUST emit one row per non-null ISIN, with summed available base-currency value and weight, and MUST NOT repeat the component listings under it. The holdings section shows each listing with its own value and weight. No-ISIN instruments MUST retain individual rows.
- **REQ-002** (FR-054, NFR-030): Top-N and effective number of holdings MUST operate on ISIN-group weights for non-null ISINs and individual weights for no-ISIN instruments. Top-N MUST use the configured N and deterministic ties. Effective number MUST be 1 / sum(group weight squared), at the working precision defined by spec 016.
- **REQ-003** (FR-021, NFR-030): Aggregation MUST sum only available base-currency listing values without intermediate display rounding. Missing listing values MUST be exposed as incomplete coverage and MUST NOT be imputed. Currency exposure MUST remain per listing and use each listing's weight.
- **REQ-004** (FR-022, NFR-030): Single-stock, broad-ETF and narrow-ETF cap rules MUST evaluate the combined ISIN weight. For conflicting listing types/kinds, every applicable non-null position cap MUST be assessed against that weight and the strictest limit MUST govern the group's status. Null limits do not constrain. No cap category may be guessed where metadata is absent beyond spec 019's narrow-cap default for unknown ETF kind.
- **REQ-005** (FR-022): Cap status MUST preserve spec 019's strict-boundary and `limit_scope` semantics: at/below cap is `ok`; above cap under `new_positions` for an existing group is informational `over_limit_existing`; above cap under `all_positions` is `breach`; a simulated new group follows spec 019's new-position status behavior.
- **REQ-006** (FR-023): Purchase simulation MUST classify a candidate as `top_up` if any listing of its non-null ISIN has rebuilt quantity above zero, including when candidate and held listings have different MICs or trading currencies. It MUST add the simulated purchase to the candidate listing and recompute group-level weights and applicable caps. A null-ISIN candidate uses exact listing identity as in spec 019.
- **REQ-007** (FR-023): Simulation MUST return complete before and after evaluations; review drops, cost basis, values, returns, FX effect and trading-currency exposure MUST remain listing-specific. Candidate FX conversion and arithmetic MUST follow spec 019 and spec 016.
- **REQ-008** (FR-021, FR-022, FR-023): Listing disagreements relevant to cap selection MUST be explicit in `status`, including the component listing identities/type or ETF kind and selected strictest applicable limit. Stable ordering MUST be independent of storage order.
- **REQ-009** (NFR-030, NFR-031, ADR-0005): All grouping, value, weight, concentration, cap and simulation arithmetic MUST be deterministic domain logic using `Decimal`, settings passed as values, and spec 016's working precision and display-only rounding. No identity, value, cost, return or position record may be merged or rewritten by this slice.
- **REQ-010** (supporting): Logs and traces MUST follow existing privacy requirements and MUST NOT emit instrument identifiers, ISINs, listing values, quantities, weights or candidate amounts.

## Key Entities

- **ListingExposure** (derived): one instrument's identity, available value/weight and availability provenance.
- **InstrumentExposureGroup** (derived): ISIN or singleton no-ISIN identity, summed available value/weight, listing exposures, and incomplete coverage.
- **Concentration** (extended): top-N and effective number calculated over exposure groups.
- **PolicyEvaluation** (extended): single-stock/ETF cap results grouped by ISIN, with conflicting metadata and selected limit; review results remain listing-level.
- **PurchaseSimulation** (extended): candidate listing and ISIN-group top-up classification, with full listing-level before/after values and group-level policy/concentration results.

## Non-goals

- Grouping different ISINs of one company, including depositary receipts and share classes.
- Resolving rows marked `missing_currency` or `ambiguous_exchange`.
- Pooling or rewriting cost basis across accounts or listings.
- Merging instrument identities or combining listing-level values, costs, returns, currency effects, reconciliation, review drops or trading-currency exposure.
- Simulating sales, execution, affordability, fees or taxes; provider/model calls; storing policy history; changing settings or stored portfolio data.

## Data, Privacy and Cost

- **Sensitive data**: analytics operate on real holdings and values. Logs and traces follow specs 016 and 019; fixtures and expected results are synthetic only.
- **Sent to models**: None.
- **Provenance**: each component listing retains its source, as-of date, freshness and availability reason; aggregate groups retain incomplete coverage and omitted reasons.
- **Settings**: existing valuation, concentration and policy settings only; no new setting or settings-version change.
- **Running cost**: None. No provider or model calls.

## Success Criteria

- **SC-001** (AC 1, 5): Hand-calculated exposure and trading-currency figures match exactly for a multi-listing ISIN case; exposure shows the same ISIN once, and the holdings section shows each unchanged listing.
- **SC-002** (AC 2): Top-N and effective number match hand calculation for a two-listing ISIN case and at least 200 generated portfolios satisfy the group-level concentration invariants.
- **SC-003** (AC 3): Every cap scenario where separate listings are below a limit but combined exposure exceeds it is flagged with correct `limit_scope` status and selected rule/limit.
- **SC-004** (AC 4): A simulated second-listing purchase is always a top-up when that ISIN is held, and its before/after group weight and cap results match independent calculations.
- **SC-005** (AC 5, 6, 7): Listing-specific values, costs, returns, currency effects, review drops, reconciliation and currency exposures are unchanged; unavailable listing values remain incomplete; no-ISIN results remain equivalent to prior behavior.
- **SC-006** (AC 8): BRD and phase documentation state that concentration and caps count an ISIN once.
- **SC-007**: Reordered inputs produce identical grouping and result order; logs/traces contain none of the protected financial fields or identifiers.

## Assumptions

- Specs 016 and 019 are merged and provide per-listing valuation and policy primitives. This slice changes aggregation semantics at specified outputs only.
- A non-null ISIN is the grouping key even across MIC and trading currency; different ISINs remain distinct.
- For conflicting type/kind metadata, the restrictive union of applicable configured caps governs combined exposure. The individual listings' sleeves are not reconciled; sleeve caps and review calculations keep the existing slice 9 semantics.
- Existing incomplete-valuation rules apply: aggregate calculations use available values, explicitly mark omitted listings and never estimate missing value.
