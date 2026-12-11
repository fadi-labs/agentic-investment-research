# Data model: ISIN required on import

No table changes. Nothing new is stored: a refused file leaves no record (research R3).

## Domain (`domain/instruments.py`)

| Type | Fields | Notes |
| --- | --- | --- |
| `IsinGapReason` | `missing_isin`, `invalid_isin`, `ambiguous_isin`, `conflicting_overrides` | String enum. `conflicting_overrides`: overrides matching the row by name or ticker set two or more different ISINs; for a holding or a transaction, `fits` is 0 |
| `IsinGap` | `row: int`, `reason: IsinGapReason`, `name: str \| None`, `ticker: str \| None`, `currency: str \| None`, `market_known: bool` | One row of a file being imported. `market_known` is false for a holding whose market text is not in the mapping, so the suggestion adds `exchange: <MIC>` (research R7) |
| `FillCandidate` | `name: str \| None`, `ticker: str \| None`, `isin: str`, `price_currency: str \| None` | A transaction that can fill a holding's ISIN (spec 010 REQ-005); stored or in the batch |
| `MUST_CARRY_ISIN` | `frozenset[TransactionType]`: buy, sell, dividend, split, corporate_action | `# not a setting: brd/07 rule` (research R2) |

Functions (pure):

- `transaction_gaps(rows, overrides) -> tuple[IsinGap, ...]`
- `holding_gaps(rows, overrides, candidates, markets) -> tuple[IsinGap, ...]`, using `fill_isin`
- `group_gaps(gaps) -> tuple[GapGroup, ...]`: by name, ticker and currency as matching text, with the row count, in first-row order

## Application

| Type | Change |
| --- | --- |
| `HeldReason` | New value `isin_gaps` |
| `FileOutcome` | New field `isin_gaps: tuple[IsinGap, ...] = ()`, set only for `held = isin_gaps` |
| `LedgerSession` | New method `fill_candidates(account) -> tuple[FillCandidate, ...]` (research R5) |
| `import_exports(...)` | New arguments `overrides: tuple[OverrideEntry, ...]` and `markets: Mapping[str, Mapping[str, str]]` (per broker); read pass then store pass (research R1) |
| `LogFieldName` | New count field `isin_gaps` (research R9) |

## Settings

| Setting | Type | Default | Validation |
| --- | --- | --- | --- |
| `brokers.lookup_links` | list of `{label, url}` | the five links of research R8 | `label` 1 to 80 characters, no control characters; `url` an absolute `https://` address; at most 20 entries; unknown keys refused |

Settings version 8.
