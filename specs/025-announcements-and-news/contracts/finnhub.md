# Contract: the Finnhub adapter (`infrastructure/feeds/finnhub.py`)

Every fact here is from Finnhub's published documentation and is **[confirm]** until the maintainer's smoke check runs (research R5).

- **Base**: `https://finnhub.io/api/v1`. **Key**: the `token` parameter, added by the transport from `providers.finnhub_api_key`. The request object carries no key, so it is never in a recording, a log, an error or a stored URL. The adapter's descriptor: name `finnhub`, regions `{"us"}` **[confirm]**, `needs_key = True`, `history_days = 365` **[confirm]**.
- **Request** (`news`): `GET /company-news` with `symbol` (the instrument's ticker, upper-cased, trimmed), `from` and `to` as `YYYY-MM-DD`. `covers` gives `no_ticker` for no ticker, and `not_covered`/`market_not_served` for a market outside the regions, in both cases before any request.
- **Parse** (`parse_news`): the body must be a JSON array of objects; anything else is `invalid_response`. For each object:
  - `id` (integer, read as text) is the provider item id; missing or not an integer is `malformed`. A repeated id keeps the first.
  - `datetime` (Unix seconds, integer) is `published_at` in UTC; missing or out of range keeps the item with `no_publication_time`.
  - `headline`: required, plain text, within `title_limit_chars`, else `malformed`.
  - `url`: stored as text only if `https`; else the item is `malformed`. Never requested.
  - `summary`: plain text cut at `text_limit_chars`; empty means no text and `text_unavailable`.
  - `source`, `related`, `category` and `image` are ignored. `related` is never used to create items for other symbols.
  - Hash: SHA-256 of the object's canonical JSON as received. Language: `en`.
- **Period**: the items whose UTC day is in `[first, last]` are kept; the rest of the answer is dropped.
- **Status mapping**: 401 is `unauthorised` (a wrong key); 403 is `not_covered`/`plan_not_covered`; 429 is `rate_limit` (Phase 2 path); an empty array is `covered` with none in period; 5xx and timeouts follow the Phase 2 retries.
- **Window**: the requested period limited to `history_days` back from today; the part older is the gap (`finnhub_gap`).
- **Terms and enable**: default off until brd/05 records the terms (R8).
