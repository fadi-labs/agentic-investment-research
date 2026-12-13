# Contract: settings for the valuation

No new setting and no new area. The slice reads these settings, which are already validated (brd/08):

- `portfolio.base_currency`, `portfolio.currencies` and `portfolio.accounts`;
- `analytics.cost_basis_method` and `analytics.concentration.top_n`;
- `policy.max_data_age_trading_days`;
- `providers.prices.routing`, `providers.fx` and `providers.fx_calendar`;
- `markets.exchange_calendars` and `markets.timezone`.

## Log fields

Two new count fields, accepted only as whole numbers from 0 to 1,000,000, like the other counts (`application/log_fields.py`, `COUNT_FIELDS`):

| Field | Meaning |
| --- | --- |
| `holdings` | Holdings valued in one `status` run |
| `stale` | Values in the valuation that rest on a stale price or rate |

The existing `accounts` and `unavailable` fields are reused.

These changes follow:

- `LogFieldName` and `COUNT_FIELDS` get the two names;
- the shipped `config/logging.yaml` `allowed_fields` lists them, after `matched`;
- one new event, `portfolio_valued`, joins `Event`;
- `SETTINGS_VERSION` becomes **11**, because a log field was added (as in specs 011 and 015);
- `docs/brd/08-configuration.md` gets the fields, the event and version 11.

A local `logging.yaml` that leaves the new fields out still loads. The event is then written without them, as with any narrowed allow-list.
