# Contract: the Nasdaq Nordic RSS adapter (`infrastructure/feeds/nasdaq_nordic_rss.py`)

Facts confirmed on 2026-12-19 are in [research.md](../research.md) R1. This adapter is a provider fact table plus pure parsers.

- **Base**: `https://api.news.eu.nasdaq.com`, area none. **Feeds read**: `/news/rss/mainMarketNotices` and `/news/rss/firstNorthNotices`. Both are `GET`, no key, no parameters. No contact or cookie is sent. The adapter's descriptor: name `nasdaq_nordic_rss`, regions `{"dk"}`, `needs_key = False`, rate limit from settings (1 a minute; the provider's own limit is one poll per 30 seconds).
- **Parse** (`parse_feed`): `safe_xml.parse` (R2) then, for each `item`:
  - `title`: required, plain text, at most `title_limit_chars` (longer is `malformed`).
  - `guid`: required; the provider item id is its `id` query value, a 1 to 64 character hex string; otherwise `malformed`.
  - `link`: stored as text; kept only if it is an `https` address on the configured host (`view.news.eu.nasdaq.com`); otherwise the item keeps its `guid` address as its URL. Never requested.
  - `pubDate`: RFC 822 with zone, to UTC. Unreadable: `published_at` none with `no_publication_time`, item kept.
  - `description`: plain text, may be empty.
  - `category` with a domain ending in `/company`: the exchange entity, kept only for the market filter in memory.
  - Text is `title` then `description`, cut at `text_limit_chars`; `truncated` and `original_size` as slice 3's `cut_text`.
  - Hash: R4. Language: the channel's `language`, else `unknown`.
- **Window**: from the `published_at` of every well-formed item, whether or not it passes the filters.
- **Market filter**: `category_entity` equals a Copenhagen entity of a fixed provider-fact list (`Nasdaq Copenhagen A/S`) after `normalise_name`; anything else is counted `other_market` by the use case and left out. Derivatives items (`Derivatives`) and other exchanges fall here.
- **No instrument knowledge in the adapter.** The use case calls `match_notice`.
- **Hostile input**: a `DOCTYPE` or `ENTITY` is `invalid_response`; a cut answer is `invalid_response`; HTML in `title` or `description` is reduced; an item over the title limit is `malformed`; a non-feed XML root is `invalid_response`.
- **Terms and enable**: default off until brd/05 records the terms (R8).
