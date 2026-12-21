# Contract: filings provider additions

`FilingsProvider` (spec 024) keeps its methods. An adapter may also implement:

```python
class InstrumentLookup(Protocol):
    def lookup_request(self, instrument: FilingsInstrument) -> ProviderRequest: ...
    def parse_lookup(
        self, instrument: FilingsInstrument, response: Response
    ) -> MatchResult: ...


class FactsPerFiling(Protocol):
    def facts_of(self, company_id: str, filing: Filing) -> ProviderRequest | None: ...
```

- With `InstrumentLookup`, the use case asks once per instrument without a fresh stored match, and uses no company directory. The request names its own provider (`gleif`).
- With `FactsPerFiling`, the use case calls `facts_of` for each listed filing with no stored figures and passes each response to `parse_facts`. None means no tagged file.
- Request paths are built from a fixed host and a checked path. A document address on any other host is refused.

## `virk` descriptor

`regions` {dk}, `isin_prefixes` ("DK",), `needs_contact` false, `types_setting` `rules.filing_types_dk`.

## Recorded cases

Match: one, none, several, non-DK register. List: annual, half-year, quarter with year-to-date columns, interim as PDF only, correction, PDF only, another company's CVR number, malformed, 429. Figures: consolidated and solo, comparative year, missing concept, nil value, DTD, over the size limit.
