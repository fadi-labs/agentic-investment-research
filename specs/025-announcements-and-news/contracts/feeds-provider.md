# Contract: `AnnouncementsProvider` and `NewsProvider` (the ports)

In `application/feeds.py`. Market-neutral (REQ-001): no provider name, feed field or identifier format. Like `FilingsProvider` and the price providers, an adapter builds requests and parses responses; it never sends. The use cases send through `send_with_retries` (the Phase 2 path), so there is one retry, rate-limit and failure mechanism (REQ-017).

```python
class AnnouncementsProvider(Protocol):
    @property
    def descriptor(self) -> FeedsDescriptor: ...

    # One request per feed the provider reads. Feeds are shared by all instruments
    def feeds(self) -> Sequence[FeedRequest]: ...
    def parse_feed(
        self, feed: str, response: Response, limits: FeedLimits
    ) -> ParsedFeed: ...


class NewsProvider(Protocol):
    @property
    def descriptor(self) -> FeedsDescriptor: ...

    def covers(self, instrument: FeedInstrument) -> Coverage | None: ...
    def news(
        self, instrument: FeedInstrument, first: date, last: date
    ) -> ProviderRequest: ...
    def parse_news(
        self, response: Response, first: date, last: date, limits: FeedLimits
    ) -> ParsedNews: ...
```

- `FeedRequest`: `feed` (a name the result shows) and a `ProviderRequest` with `max_bytes` set from `limits`.
- `FeedLimits`: `text_limit_chars`, `title_limit_chars`, `max_response_bytes`, from settings as values.
- `ParsedFeed` and `ParsedNews`: `items: tuple[FeedItem, ...]` (already limited, cleaned and hashed), `malformed: int`, `window: FeedWindow` (from all items read, in or out of the period), `reason: Reason | None` (`invalid_response` when the answer was unreadable or cut; `unauthorised`, `plan_not_covered` as the adapter sees them). Parsers never raise for bad data and never act on text.
- `FeedInstrument`: `id`, `market`, `ticker`, `name` (an instrument's name is a public listing name; no quantity, value or account). The announcements use case reads names for matching only; they are never sent in a request and never logged.
- `FeedsDescriptor.regions` is the set of regions the adapter serves (`{"dk"}` for the Nasdaq adapter, `{"us"}` for Finnhub). A market whose region is not in it is `not_covered` for news and `no_announcements_source` for announcements.
- `covers` returns `None` when the adapter can serve the instrument, else the `Coverage` to report (`not_covered`, `market_not_served`; `not_fetched`, `no_ticker`). It never sends.
- Matching is **not** a port method: it is the one domain function `match_notice` (architecture rule: one business rule, one function), called by the use case after parsing.

## Use cases

```python
class AnnouncementsUpdate:
    def run(
        self,
        instruments: Sequence[FeedInstrument],
        first: date | None = None,
        last: date | None = None,
    ) -> AnnouncementsResult: ...


class NewsUpdate:
    def run(
        self,
        instruments: Sequence[FeedInstrument],
        first: date | None = None,
        last: date | None = None,
    ) -> tuple[NewsResult, ...]: ...
```

- `first` and `last` default to `rules.max_lookback_days` back from today (UTC) and today. A future `last` or `last < first` raises `ValueError` before any request.
- Order for announcements: skip instruments with no source; check enabled; send each feed (own failure boundary per feed); parse; filter to the market; match; compare stored hashes; store; compute the gap; save the attempt; report counts. One failed feed never hides the other's items.
- Order for news, per instrument: enabled, key, `covers`, request, parse, store, gap, attempt. One instrument's failure never stops the next; a 429 marks the run blocked, as in slice 3, so later instruments are `not_fetched`/`rate_limit` without a request.
- Both take ports only (`FeedStore`, `ProviderTransport`, `RequestBudget`, `Sleeper`, `Clock`, `RequestObserver`). `interfaces/composition.py` builds them; no command calls them in this slice.
- Log event per run (`announcements_update`, `news_update`), counts only: stored, unchanged, unmatched, ambiguous, other_market, malformed, changed_upstream, gaps, failed. No name, title, address, text or key.

## `FeedStore` (in `infrastructure/database/evidence.py`)

`add_item(item) -> bool` (`on conflict do nothing`, true when added); `item_hashes(instrument_id, source) -> Mapping[str, str]`; `save_attempt` (slice 3's, widened subjects). The database refuses `update` and `delete` of an item (REQ-003, slice 3's triggers).

## Adding an adapter

A module in `infrastructure/feeds/`, an entry in `ANNOUNCEMENT_ADAPTERS` or `NEWS_ADAPTERS` (name to bases, key parameter and factory), the name in the literal of `providers.announcements.<region>` or `providers.news` in `settings_models.py`, its `ProviderSettings` and `providers.yaml`. A name in those settings with no adapter is a start-up error naming the setting.
