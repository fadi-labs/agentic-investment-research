# Data model

No new table. Spec 024's entities are used.

| Entity | For `virk` |
| --- | --- |
| `CompanyMatch` | `source` virk, `company_id` the CVR number (8 digits), `company_name` GLEIF's legal name, `basis` isin |
| `EvidenceItem` | `provider_item_id` the hit's `_id`; `filing_type` `AARSRAPPORT`, `HALVAARSRAPPORT` or `DELAARSRAPPORT`; `url` the XHTML, else the PDF or TIFF; title is type, company name and period end |
| `Fundamental` | `period_type` annual (`fiscal_period` FY) or quarterly (`fiscal_period` none, since the source names no quarter), `fiscal_year` the year of the period end, `source_tag` the tag read |

`Filing` (not stored) gains `facts_name: str | None`, the XBRL file's path.

## Migration 0011

`company_matches.basis_known` accepts `ticker` and `isin`. Downgrade deletes `isin` matches (they are looked up again) and restores the check.

## Store

One read method, `fundamental_filing_ids(instrument_id, source)`.

## Settings

| Setting | Default |
| --- | --- |
| `providers.filings.dk` | `virk` |
| `providers.virk` | 2 per second, timeout 60 s, 3 retries |
| `providers.gleif` | 30 per minute, timeout 15 s, 3 retries |
| `rules.filing_types_dk` | `[AARSRAPPORT, HALVAARSRAPPORT, DELAARSRAPPORT]` |
| `evidence.filing_document_max_mb` | 64 |
| `evidence.filing_data_max_mb` | 32 |

No key or contact. The settings version rises by one.
