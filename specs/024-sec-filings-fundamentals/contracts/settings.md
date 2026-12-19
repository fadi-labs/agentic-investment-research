# Contract: settings added

Settings version 15 becomes 16 (`SETTINGS_VERSION` in `application/settings.py`).

| Setting | Type, default | Where |
| --- | --- | --- |
| `evidence.text_limit_chars` | positive integer, `200000` | New file `config/evidence.yaml`, new `EvidenceSettings` in `settings_models.py`, row in `config/README.md` and `docs/brd/08-configuration.md` |
| `evidence.lookback_days` | positive integer, `400` | Same file and model; the default period of the use case when the caller gives none (REQ-019) |
| `providers.sec_edgar_contact` | `EnvironmentOnly` (`SecretStr` or none), none | `ProvidersSettings`; env `AIR_PROVIDERS__SEC_EDGAR_CONTACT`; `.env.example`; brd/08 |

`rules.max_lookback_days` (14) is not used here: it is for event detection.

## Behaviour

- `sec_edgar_contact` is masked in `config show` and `settings_hash` leaves it out, as for `twelvedata_api_key` (tests: `test_settings.py`, `test_env_example.py`, `test_config_show` extended).
- The value is never put in a log field: `logging.allowed_fields` has no field that could carry it, and a privacy test seeds a fake contact.
- `evidence.text_limit_chars` and `evidence.lookback_days` are read once by composition and passed to the use case as a value (principle IV). The domain function `cut_text` takes the limit as an argument.
- Start-up errors: `providers.filings.us` naming an adapter that is not in `FILINGS_ADAPTERS` is refused with the setting's name (REQ-001).
- `config/providers.yaml`: `sec_edgar.rate_limit` changes only after the maintainer's check (REQ-022).
