# Data model: Concentration and caps across listings

All additions are immutable derived domain values. No database table or migration is added. Monetary values and weights use `Decimal` and the established 34-significant-digit context. Existing `Identity`, `HoldingValue`, `Valuation` and policy types retain their meanings.

## Group identity

### `ExposureGroupKey`

Derived stable key for an aggregation unit:

| Variant | Key | Rule |
| --- | --- | --- |
| ISIN group | `isin` | All listing identities with the same non-null ISIN, regardless of MIC or currency. |
| No-ISIN singleton | exact `Identity` | One instrument only; never merge two unresolved identities. |

Order groups by key kind then ISIN; singleton groups by the existing stable identity key. Child listings use the existing stable identity order.

## `ListingExposure`

Projection of a single existing `HoldingValue`, not a new financial position.

| Field | Type | Rule |
| --- | --- | --- |
| `instrument` | `Identity` | Unchanged ISIN + MIC + trading currency. |
| `reference` | existing `ReferenceFields` | Listing-level stock/ETF type, ETF kind, sleeve and other fields. |
| `value_base` | existing `Money` or `Missing` | Existing valuation result and reason. |
| `weight` | existing `Num` or unavailable | Existing listing weight; used for trading-currency and other listing-level analysis. |
| `freshness/provenance` | existing price/rate values | Source, as-of date and freshness remain per listing. |

## `InstrumentExposureGroup`

Derived analytics group; no persistence.

| Field | Type | Rule |
| --- | --- | --- |
| `key` | `ExposureGroupKey` | ISIN group or no-ISIN singleton. |
| `listings` | ordered tuple of `ListingExposure` | Includes available and unavailable component listings. |
| `value_base` | `Money` or `Missing` | Sum available base values. Incomplete coverage accompanies partial sums; if no listing has a value, preserve unavailable reason. |
| `weight` | exact `Decimal` or unavailable | Sum of available listing weights over the valuation's existing denominator. |
| `coverage` | existing coverage form | Omitted listing count and reasons; never zero-fill. |

`Exposure(dimension="instrument")` uses groups. `Exposure(dimension="currency")`, sector and geography continue using their current listing aggregation and denominator rules.

## `Concentration` extension

- Top candidates are `InstrumentExposureGroup`s, ordered by exact group weight descending, then stable group key.
- Top-N weight is the exact sum of the N greatest group weights (or all groups when fewer than N), with coverage and `covered` count.
- Effective holdings is `1 / sum(group_weight²)` under the existing fixed precision.
- Group values use exact, unrounded weights; displayed weights use the existing largest-remainder convention.

## Policy cap group

### `PositionCapGroupResult` (derived extension)

| Field | Type | Rule |
| --- | --- | --- |
| `key` | `ExposureGroupKey` | ISIN group or exact-identity singleton. |
| `listings` | ordered identities and classification | Include type and `etf_kind`, enough to explain disagreement. |
| `applicable_results` | ordered tuple of existing cap results | Evaluate all configured, non-null applicable stock/ETF rules against the same group weight. |
| `governing_rule`, `value`, `limit`, `status`, `severity` | existing policy result concepts | Governing result uses the strictest non-null limit; preserve `limit_scope`, strict `>` comparison and incomplete/unavailable semantics from spec 019. Stable rule order resolves equal limits. |
| `classification_conflict` | bool | True where listings disagree on stock/ETF type or ETF kind; surfaced in status. |
| `coverage/provenance` | existing coverage/provenance | Union of contributing listing inputs; stale if any numerator or shared-denominator input is stale. |

Review-drop `PolicyResult`s remain per listing. Opportunity sleeve aggregation keeps its existing behavior; this slice does not pool or resolve sleeves.

## Purchase simulation

- Candidate remains the exact listing `Identity` from spec 019.
- For non-null candidate ISIN, `kind=top_up` if any group listing has positive rebuilt quantity; otherwise `new_position`.
- Increment only the candidate listing's simulated value, with spec 019's currency conversion and missing-input rules.
- Rebuild the derived ISIN group and its concentration/cap outputs for after-state. Keep listing costs, values, returns and review evidence unchanged except the candidate's existing simulated review behavior.
- No entity is persisted and no transaction/position/cash record is created.
