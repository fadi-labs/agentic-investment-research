# Data model: Ledger rebuild, lots and cost basis

Nothing new is stored (research R1). There are no new tables and no migration. Everything below is a plain domain value (frozen dataclass or `StrEnum`), except the settings models, which are Pydantic in `application/settings_models.py`. Decimals are exact (R3). An amount is the existing `Amount(value, currency)` from `domain/broker_export.py`.

## Inputs

### `LedgerEntry` (domain/ledger.py)

One stored transaction as the rebuild reads it.

| Field | Type | Notes |
| --- | --- | --- |
| `row` | `TransactionRow` | As stored, never changed |
| `instrument` | `Identity \| None` | From the row's instrument link |
| `unresolved` | `Unresolved \| None` | The link's reason. Both fields are None for a row with no instrument field (cash only) |

Rule: `instrument` and `unresolved` are never both set.

### `CostAllocation` (domain/ledger.py)

From one entry of `cost_allocations.yaml`.

| Field | Type | Notes |
| --- | --- | --- |
| `position` | `int` | In the file, from 1, so that `status` can name an unused entry without its values |
| `isin` | `str` | The redemption shares |
| `original_isin` | `str` | The line whose cost is split |
| `on` | `date` | The trade date the redemption shares came in |
| `fraction` | `Decimal` | `0 < fraction < 1` |

### `RebuildConfig` (domain/ledger.py)

| Field | Type | Notes |
| --- | --- | --- |
| `method` | `CostBasisMethod` | `average` or `fifo`, from `analytics.cost_basis_method` |
| `allocations` | `tuple[CostAllocation, ...]` | |

### `HoldingFigure` (domain/reconciliation.py)

One holding row of the current snapshot.

| Field | Type | Notes |
| --- | --- | --- |
| `row_number` | `int` | |
| `instrument` | `Identity \| None` | |
| `unresolved` | `Unresolved \| None` | |
| `quantity` | `Decimal` | |
| `avg_cost` | `Amount` | In the holding's trading currency |

## Enumerations

| Name | Values |
| --- | --- |
| `CostBasisMethod` | `average`, `fifo` |
| `NotAppliedReason` | `corporate_action`, `unclassified`, `instrument_unresolved`, `unpaired_reversal`, `unpaired_cancellation`, `allocation_missing`, `allocation_incomplete`, `cost_unknown`, `transferred_out`, `history_incomplete`, `fx_rate_missing`, `currency_changed`, `mixed_currency`, `quantity_missing` |
| `ReconcileFlag` | `match`, `quantity_difference`, `value_difference`, `held_without_history`, `not_in_holdings`, `instrument_unresolved`, `cost_unavailable` (R12, US6.8) |

The reasons that leave a row out of positions entirely are:

- `corporate_action` and `unclassified`, outside a redemption;
- `instrument_unresolved`;
- `unpaired_reversal` and `unpaired_cancellation`;
- `quantity_missing`: a share-moving row without a quantity.

The other reasons mark a row whose shares were applied but whose cost or result is unavailable or limited:

- `allocation_missing` and `allocation_incomplete`;
- `cost_unknown`;
- `transferred_out`;
- `history_incomplete`;
- `fx_rate_missing`;
- `currency_changed`;
- `mixed_currency`.

## Values the rebuild gives

### `Unavailable`

| Field | Type |
| --- | --- |
| `reason` | `NotAppliedReason` |

`type Figure = Amount | Unavailable`. A figure is never a number with a flag (R10).

### `Lot`

One purchase or block of shares received (REQ-012).

| Field | Type | Notes |
| --- | --- | --- |
| `instrument` | `Identity` | |
| `source` | `str` | `dedup_key` of the row it came from. A carried lot keeps its first source |
| `trade_date` | `date` | The original purchase date, also after an event |
| `quantity` | `Decimal` | As bought |
| `price` | `Amount \| None` | As booked |
| `fees` | `Amount \| None` | As booked |
| `fx_rate`, `fx_direction` | as on the row | |
| `amount` | `Amount` | As booked |
| `cost_trading`, `cost_settlement` | `Figure` | The cost of the lot as acquired |
| `remaining_quantity` | `Decimal` | After sales and events, in today's shares |
| `remaining_cost_trading`, `remaining_cost_settlement` | `Figure` | Lot-book cost of the remaining shares |

Rules:

- `0 ≤ remaining_quantity`.
- A lot with `remaining_quantity` 0 is closed, and is kept for provenance.
- `price per share = remaining cost ÷ remaining quantity`. It is derived and never stored.

### `PositionState`

One instrument at the end of one date.

| Field | Type | Notes |
| --- | --- | --- |
| `instrument` | `Identity` | |
| `on` | `date` | |
| `quantity` | `Decimal` | |
| `cost_trading`, `cost_settlement` | `Figure` | By the configured method |
| `average_cost_trading` | `Figure` | The average book's cost, whatever the method. The reconciliation reads it |

The spec's `DailyPosition` is `PositionState` read on a date. `market_value_base` waits for slice 7 and is not a field yet (constitution IX).

### `CashBalance`

| Field | Type |
| --- | --- |
| `currency` | `str` |
| `on` | `date` |
| `balance` | `Decimal` |

### `RealisedResult`

| Field | Type | Notes |
| --- | --- | --- |
| `instrument` | `Identity` | |
| `source` | `str` | The sale's `dedup_key`. For a redemption, the `corporate_action` row's |
| `trade_date` | `date` | |
| `quantity` | `Decimal` | Shares that left |
| `proceeds_trading`, `proceeds_settlement` | `Figure` | Net of fees |
| `cost_trading`, `cost_settlement` | `Figure` | Cost that left, by the method |
| `result_trading`, `result_settlement` | `Figure` | Unavailable when either side is |
| `method` | `CostBasisMethod` | |

### `NotAppliedRow`

| Field | Type |
| --- | --- |
| `source` | `str` (`dedup_key`) |
| `type` | `TransactionType` |
| `trade_date` | `date` |
| `reason` | `NotAppliedReason` |

The list is sorted by `(trade_date, source, reason)`. A row may appear once per reason.

### `AllocationGap`

An event that needs an entry (`allocation_missing`).

| Field | Type | Notes |
| --- | --- | --- |
| `isin` | `str` | The redemption shares |
| `original_isin` | `str \| None` | None when the original line is unknown (lone arrival, R8) |
| `on` | `date` | |
| `several` | `bool` | The event has two or more incoming lines without an entry (REQ-011) |

### `IncompleteAllocation`

An event whose entries for one original line do not leave a positive rest, or sum to other than 1 when every incoming line has one (`allocation_incomplete`, REQ-007).

| Field | Type | Notes |
| --- | --- | --- |
| `original_isin` | `str` | |
| `on` | `date` | |

### `CostLeft`

Cost that leaves a position without a sale and without carrying over (US5-AS1).

| Field | Type | Notes |
| --- | --- | --- |
| `source` | `str` | The row's `dedup_key` |
| `instrument` | `Identity` | |
| `on` | `date` | |
| `reason` | `transferred_out`, `history_incomplete` | A split to 0 counts as `history_incomplete` |
| `cost_trading`, `cost_settlement` | `Figure` | |

### `Rebuild`

The result of `rebuild(entries, config, until)`.

| Field | Type | Notes |
| --- | --- | --- |
| `method` | `CostBasisMethod` | |
| `until` | `date` | |
| `lots` | `tuple[Lot, ...]` | All lots, sorted by instrument then trade date then source |
| `realised` | `tuple[RealisedResult, ...]` | In application order |
| `not_applied` | `tuple[NotAppliedRow, ...]` | |
| `allocation_gaps` | `tuple[AllocationGap, ...]` | |
| `incomplete_allocations` | `tuple[IncompleteAllocation, ...]` | |
| `cost_left` | `tuple[CostLeft, ...]` | In application order |
| `used_allocations` | `frozenset[int]` | Entry positions that matched an event |
| `applied_to_cash` | `tuple[str, ...]` | `dedup_key`s, for the US5.4 property |

Methods:

- `position_on(instrument, day) -> PositionState | None`
- `positions_on(day) -> tuple[PositionState, ...]` gives quantities above 0, sorted by identity.
- `cash_on(day) -> tuple[CashBalance, ...]` is sorted by currency. Before the first row it is empty, meaning 0 (US1.6).

## Values the reconciliation gives (domain/reconciliation.py)

### `ReconcileLine`

| Field | Type | Notes |
| --- | --- | --- |
| `instrument` | `Identity \| None` | None for an unresolved holding row |
| `row_numbers` | `tuple[int, ...]` | The snapshot's holding rows summed here |
| `flag` | `ReconcileFlag` | |
| `rebuilt_quantity`, `snapshot_quantity` | `Decimal \| None` | |
| `quantity_difference` | `Decimal \| None` | rebuilt − snapshot |
| `rebuilt_cost`, `snapshot_cost` | `Figure \| None` | Trading currency, average book |
| `value_difference_pct` | `Decimal \| None` | |

### `Reconciliation`

| Field | Type | Notes |
| --- | --- | --- |
| `snapshot_id` | `int` | |
| `as_of` | `date` | |
| `quantity_tolerance` | `Decimal` | |
| `value_pct_tolerance` | `Decimal` | |
| `rebuilt_at` | `datetime` | UTC, from the clock: provenance |
| `lines` | `tuple[ReconcileLine, ...]` | Flagged lines first, by flag, then by identity |

`reconcile(holdings, rebuild, as_of, tolerance) -> tuple[ReconcileLine, ...]` is pure. The application adds the snapshot id and the time. An account without a snapshot gives `NoSnapshot` (a marker value), never an error.

## Application values (application/positions.py)

| Name | Fields |
| --- | --- |
| `PositionsConfig` | `method`, `allocations`, `tolerance` (quantity, value_pct), `zone`. Built `from_settings` |
| `SnapshotHoldings` | `snapshot_id`, `as_of`, `holdings: tuple[HoldingFigure, ...]` |
| `AccountReconciliation` | `id`, `label`, `broker`; `reconciliation: Reconciliation \| NoSnapshot`; `not_applied_counts: Mapping[NotAppliedReason, int]`; `to_fix: tuple[FixItem, ...]` |
| `FixItem` | `kind` (`allocation_missing`, `allocation_incomplete`, `held_without_history`, `cost_unknown`, `history_incomplete`), `instrument: Identity \| None`, `name: str \| None`, `on: date \| None`, `entry: str \| None` (the allocation entry to copy, without `cost_fraction`), `several: bool` (the event has two or more incoming lines without an entry) |
| `ReconciliationStatus` | `method`, `accounts: tuple[AccountReconciliation, ...]`, `unused_allocations: tuple[int, ...]`, `empty: bool`, `failed: bool` |

The port:

```python
class PositionsReader(Protocol):
    def ledger_entries(self, broker: str) -> tuple[LedgerEntry, ...]: ...
    def current_holdings(self, broker: str) -> SnapshotHoldings | None: ...
    def instrument_names(self) -> Mapping[Identity, str]: ...  # for the terminal only
```

## Settings (application/settings_models.py)

| Model | Fields | Checks |
| --- | --- | --- |
| `CostAllocationEntry` | `isin: Isin`, `original_isin: Isin`, `date: date`, `cost_fraction: Decimal` | ISINs with check digits; `isin != original_isin`; `0 < cost_fraction < 1`; unknown keys refused |
| `CostAllocationsSettings` | `entries: list[CostAllocationEntry]` | No two entries with the same `(isin, original_isin, date)` |
| `Settings` | gains `cost_allocations: CostAllocationsSettings` | |

Also:

- `LogFieldName` gains `accounts`, `transactions`, `not_applied`, `flagged` and `matched`;
- `SETTINGS_VERSION` becomes 10 ([contracts/settings.md](contracts/settings.md)).

## State over the pass (internal, not exposed)

Per instrument, the pass keeps:

- **average book**: `quantity`, `cost_trading`, `cost_settlement`;
- **lot book**: a deque of lots, oldest first.

Both reset when the quantity reaches 0. Per currency, it keeps the cash balance. Per date, it appends a change record to the timeline whenever a figure changes.
