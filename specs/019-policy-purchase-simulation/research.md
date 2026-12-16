# Research: Policy checks and purchase simulation

Decisions behind [plan.md](plan.md). The amended draft spec records the approved scope expansion to local `status --report` output and shipped market defaults. It retains the independent expected values for policy arithmetic. Repository research confirmed that the required settings, valuation, rebuild, price-history, split, calendar, status, logging, and synthetic-demo patterns already exist. Re-approval of the amended artifacts is pending.

## R1. Keep policy evaluation and simulation transient

**Decision**: Compute evaluations from the current settings and stored portfolio evidence on demand. Do not add a database table or migration.

**Rationale**: The spec explicitly forbids policy-history persistence. Results are deterministic from the existing rebuilt ledger, valuation, prices, rates, settings, and history. This follows the non-persistent valuation pattern in spec 016 and avoids stale stored results or an invalidation policy.

**Alternatives considered**: Persist daily policy snapshots keyed by valuation date and settings hash. Rejected because the slice needs no historical policy consumer and explicitly requires read-only evaluation.

## R2. Pass one immutable policy value to pure domain code

**Decision**: Map the existing `PolicySettings` fields and existing settings hash/version into a frozen `InvestmentPolicy`. Keep research source and critic settings out of it; policy keys/defaults remain unchanged.

**Rationale**: `application/settings_models.py` already validates caps, review bases, data age, and `limit_scope`; the domain must not read configuration. ADR-0005 and constitution principles I and IV require deterministic domain arithmetic and values passed across the layer boundary. Policy setting keys/defaults remain unchanged; shipped market defaults are updated under R9.

**Alternatives considered**: Read `policy.yaml` in the domain or duplicate its defaults in code. Rejected because each violates the architecture/configuration rules and risks divergence from effective settings.

## R3. Reuse existing valuation and rebuild calculations

**Decision**: Evaluate against the existing spec 016 `Valuation` and spec 015 rebuilt positions/open lots. Extend the existing status flow to share its rebuild and valuation results with policy rather than re-reading or rebuilding per section.

**Rationale**: `application/valuation.py` already chooses stored prices/rates and records freshness and coverage; `application/positions.py` owns rebuilt lots/costs. This keeps cap denominators consistent with status, preserves incomplete valuation behavior, and minimizes duplicate work.

**Alternatives considered**: Recalculate values and weights in a policy-specific path. Rejected because it could disagree with the displayed valuation and repeat subtle currency/freshness rules.

## R4. Use one stored, split-consistent history source for recent highs

**Decision**: Reuse the spec 013 history and split values/functions, including `split_adjust`, the configured provider routing, and market-calendar session lists. Select the newest applicable split list and use the same provider as the current price when provider-sourced; never mix series.

**Rationale**: The spec defines entry-to-current coverage, current-price inclusion, split consistency, provider consistency, and explicit unavailable reasons. `application/price_history.py` and `domain/technicals.py` already model stored bars, history states, split lists, and split adjustment. The policy path can consume those values without network access.

**Alternatives considered**: Use only indicator output, raw unadjusted closes without split events, or fetch missing history during evaluation. Rejected because those options cannot prove complete point-in-time input coverage, may mix sources or share bases, or violate the no-provider-call rule.

## R5. Keep purchase simulation a read-only capability

**Decision**: Provide a domain/application simulation function taking one resolved identity and exact positive base-currency `Amount`. It returns complete before and after evaluations and performs no persistence, command-level order handling, affordability check, or provider call.

**Rationale**: This meets REQ-011 through REQ-016 and keeps the later agent/command consumer out of this slice. Top-up purchase-price calculations use the existing valuation price/rate and the spec's single-quotient formulas; the base amount is the only simulated increment to invested value.

**Alternatives considered**: Add an order-like CLI command or persist a simulated transaction. Rejected as explicit non-goals and a risk of confusing a what-if calculation with execution.

## R6. Carry dependencies and unavailable data with each result

**Decision**: Results keep calculated status distinct from stale provenance; missing required inputs produce a stable reason and no numeric value. Aggregate coverage and omitted counts remain visible in terminal `status` and `status --report`. Reuse the existing count-only `status` telemetry and add no policy event or sensitive log field unless a demonstrated need arises.

**Rationale**: The spec requires stale results to retain their arithmetic, prohibits substituted values, and distinguishes dependencies: portfolio caps depend on the shared denominator; purchase-price reviews depend on own-currency price/cost; simulated top-ups also depend on FX conversion. The existing valuation/status architecture already separates terminal output from count-only telemetry.

**Alternatives considered**: Collapse stale into unavailable, drop incomplete holdings from results, or log result details for debugging. Rejected because each hides relevant provenance or violates the stated privacy boundary. Adding a new telemetry schema is unnecessary for this slice and would create avoidable settings/logging churn.

## R7. Extend the shared synthetic demo without changing the second-broker fixture

**Decision**: Extend only the Nordnet demo data/profile and README; preserve the examplebroker demo's rows and planted reconciliation difference.

**Rationale**: The spec requires one shared demo for later end-to-end reuse and explicitly protects the separate examplebroker fixture. Existing demo import integration tests already use isolated throwaway databases and synthetic fixtures.

**Alternatives considered**: Build disconnected test-only fixtures for every integration case. Rejected because they would not prove the reusable end-to-end demo and would duplicate expected outcomes.

## R8. Render policy results in the local status report

**Decision**: Extend only the separate Markdown document written by `status --report` with the same current-policy evaluation shown by terminal `status`. Keep generated research reports unchanged.

**Rationale**: The maintainer explicitly approved this addition. Reusing the same `PolicyStatus` projection prevents a second calculation path and preserves settings provenance, stale inputs, unavailable reasons and coverage.

**Alternatives considered**: Keep policy output terminal-only, or add policy data to research reports. The first is no longer the approved scope; the second remains out of scope.

## R9. Narrow shipped market defaults to configured research markets

**Decision**: Ship research markets XCSE/XNAS, tracked-only XETR, and null benchmark entries only for XCSE/XNAS. Preserve the existing local override contract.

**Rationale**: The maintainer explicitly approved the current defaults change. Tests and the settings guide must state the same values.

**Alternatives considered**: Retain ARCX and unused benchmark entries in shipped defaults. Rejected for this amended slice.

## Sources inspected

- `docs/architecture/context.md`, `docs/architecture/domain-model.md`, `docs/architecture/AGENTS.md`
- `docs/decisions/ADR-0001*`, `docs/decisions/ADR-0005-deterministic-finance.md`
- `docs/brd/02-investment-policy.md`
- `specs/013-price-history-technicals/data-model.md`
- `specs/015-ledger-rebuild-cost-basis/data-model.md`
- `specs/016-valuation-exposure-concentration/{plan.md,data-model.md,research.md}`
- `src/agentic_investment_research/{application/valuation.py,application/price_history.py,application/positions.py,application/status.py,application/settings.py,application/log_fields.py,domain/valuation.py,domain/ledger.py,domain/technicals.py,domain/instruments.py,infrastructure/database/market_data.py,infrastructure/database/price_history.py,interfaces/composition.py,interfaces/cli/main.py,interfaces/cli/status_markdown.py}`
- `config/policy.yaml`, `config/markets.yaml`, `config/profiles/demo.yaml`, `tests/fixtures/synthetic/demo/README.md`
