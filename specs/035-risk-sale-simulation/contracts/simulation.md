# Contract: simulation use cases

Application functions, no command. Slice 3's tools and slice 6 call them. Both read stored data only and write nothing.

| Function (`application/simulation.py`) | Arguments | Returns |
| --- | --- | --- |
| `simulate_purchase_with_effect` | listing, positive base-currency `Amount` | `SimulatedPurchase(policy: PurchaseSimulation, effect)` |
| `simulate_sale_with_effect` | listing held, share in (0, 1] | `SimulatedSale(policy: SaleSimulation, effect)` |

- `effect` is a `TradeEffect`, or a failed marker when only the risk part raised.
- Bad input raises `ValueError` before anything is read for evaluation.
- `interfaces/composition.py` builds the readers and calls these; `simulate_policy_purchase` there is replaced, and its integration tests move to the new name.
