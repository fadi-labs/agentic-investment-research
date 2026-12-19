# Contract: `FilingsProvider` (the port)

In `application/filings.py`. Market-neutral (REQ-001): no SEC name, form code or identifier format. Like `PriceProvider`, an adapter builds requests and parses responses; it never sends. The use case sends through `send_with_retries` (the Phase 2 path), so there is one retry, rate-limit and failure mechanism (REQ-017).

```python
class FilingsProvider(Protocol):
    @property
    def descriptor(self) -> FilingsDescriptor: ...

    # Reference data. None when the provider matches without a list
    def company_directory(self) -> ProviderRequest | None: ...
    def parse_company_directory(self, response: Response) -> DirectoryResult: ...

    # A pure function over the stored directory. Never a request
    def match(
        self, instrument: FilingsInstrument, directory: CompanyDirectory
    ) -> MatchResult: ...

    def filings(self, company_id: str, first: date, last: date) -> ProviderRequest: ...
    def parse_filings(
        self,
        response: Response,
        company_id: str,
        first: date,
        last: date,
        types: Sequence[str],
    ) -> FilingListResult: ...
    # More requests when the period reaches into older lists; the use case sends them
    # within the budget and passes each answer to `parse_filings` again
    def older_filings(self, listing: FilingListResult) -> Sequence[ProviderRequest]: ...

    def document(self, company_id: str, filing: Filing) -> ProviderRequest: ...
    def parse_document(self, response: Response, limit: int) -> DocumentResult: ...

    def facts(self, company_id: str) -> ProviderRequest: ...
    def parse_facts(
        self,
        response: Response,
        company_id: str,
        published: Mapping[str, datetime | None],
        types: Sequence[str],
    ) -> FactsResult: ...
```

## Rules

- `FilingsDescriptor`: `name` (as in `providers.yaml`), `regions` (for the SEC `{"us"}`), `isin_prefixes` (for the SEC `("US",)`), `needs_contact: bool`, `rate_limit`. A region with no provider gives `no_filings_source`; so does an instrument whose ISIN does not start with one of `isin_prefixes` (REQ-003).
- Parsers return results, never raise for bad data: an unreadable body is `reason = invalid_response`, a missing field is a field-level reason. They read the body as data only and never act on text in it (REQ-023).
- `parse_filings` returns only filings whose type is in `types` (and amendments of them) and whose `published_at` is in the period, plus `older` (the address of an older list when the period reaches into it). A filing with no time carries `published_reason = no_acceptance_time`.
- `parse_document` computes the hash of the body as received, then the plain text, then cuts to `limit`.
- `parse_facts` takes `published` (accession to acceptance time) so the adapter attaches the right `published_at`; an accession missing from the map gives `no_acceptance_time` for its figures.
- A request carries `provider` (`sec_edgar`) and an `area` (`archives` or `data`) that only the real transport reads. It carries no credential or header; the transport adds the User-Agent (contact).
- New adapter: a module in `infrastructure/filings/`, an entry in `FILINGS_ADAPTERS` (name to base addresses and factory), the provider's name in `settings_models.py`'s literal for `providers.filings.<region>`, its `ProviderSettings` and `providers.yaml`. Nothing else changes. A name in `providers.filings` with no adapter is a start-up error naming the setting (`providers.filings.<region>: no adapter`).

## Use case: `FilingsUpdate` (`application/filings_update.py`)

```python
class FilingsUpdate:
    def run(
        self,
        instruments: Sequence[FilingsInstrument],
        first: date | None,
        last: date | None,
    ) -> Sequence[FilingsFetchResult]: ...
```

- `first`/`last` default to `evidence.lookback_days` back from today (UTC) and today. A future `last` or `last < first` raises `ValueError` before any request.
- Per instrument, three sections in order (match, filings, fundamentals); each returns its own state and reason; a failed section never changes another's result. The text of each filing is requested after its list and the filing is stored at once.
- No request is sent when `needs_contact` and the contact is none: every section is `not_fetched`/`no_contact`.
- Takes ports only (`FilingsStore`, `ProviderTransport`, `RequestBudget`, `Sleeper`, `Clock`, `RequestObserver`). `interfaces/composition.py` builds it; no command calls it in this slice.

## `FilingsStore` (implemented in `infrastructure/database/evidence.py`)

`directory(source)` and `replace_directory(source, rows, fetched_at)`; `match(instrument_id, source)` and `save_match`; `filing_ids(instrument_id, source)` (which are stored); `add_filing(item) -> bool` (inserted or not, `on conflict do nothing`); `add_fundamentals(rows) -> int`; `fundamentals(instrument_id, as_of)`; `save_attempt` (the Phase 2 store). The database refuses `update`/`delete` of evidence and fundamentals (REQ-007).
