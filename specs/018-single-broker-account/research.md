# Research: Enforce one broker and one account

## Decision 1: Validate through the existing typed settings path

- **Decision**: Add count checks to the existing broker and portfolio settings validation, and check the account-to-enabled-broker match in the aggregate `Settings` validation.
- **Rationale**: `interfaces.composition.load_settings()` calls the existing settings loader with the aggregate `Settings` model before loading mappings or running commands. The loader already reports validation failures with source/key context and omits rejected values. This provides fail-fast behavior without new infrastructure.
- **Alternatives considered**:
  - Validate only in CLI command handlers: rejected because every command could then implement the same rule differently, and some command-specific work may already have started.
  - Add a startup database check: rejected because configuration validity should not depend on connecting to PostgreSQL, and no schema or persisted state is needed.
  - Add a configurable cardinality setting: rejected because it would allow a runtime switch back to the unsupported multi-broker/account mode.

## Decision 2: Preserve existing error safety and output behavior

- **Decision**: Use fixed custom validation messages and the existing settings-loader formatting. Tests assert setting/source context and ensure seeded broker and account values never appear.
- **Rationale**: `SettingsModel` uses `hide_input_in_errors=True`; `SettingsError` and the loader are explicitly designed to report setting problems without values. Existing CLI behavior sends invalid-settings diagnostics to standard error and exits non-zero without normal output.
- **Alternatives considered**:
  - Include configured names in errors to help identify the mismatch: rejected because IDs and labels are user values and the contract requires value-free errors.
  - Invent a separate validation response format: rejected because it would diverge from established settings contracts.

## Decision 3: Keep broker parsing and the stored model general

- **Decision**: Constrain effective startup settings only. Keep broker mappings, `AccountSettings`, the domain and persistence model, account identifiers, and broker-prefixed deduplication general. Test each broker mapping independently.
- **Rationale**: The MVP decision narrows supported configuration, not the general data model or ADR-0011. Existing schema already retains account and broker information.
- **Alternatives considered**:
  - Remove the synthetic second broker or simplify the data model: rejected because they are useful for format-general parser tests and future expansion, and would create unnecessary migration or refactor work.
  - Enable Nordnet and `examplebroker` together in an integration fixture: rejected because it contradicts the one-broker startup rule.

## Decision 4: Treat an unconfigured account as an invalid runtime setup

- **Decision**: Keep the shipped `portfolio.accounts: []` template, but require the user to configure one account before running any command that loads settings. Update onboarding guidance accordingly.
- **Rationale**: The approved feature spec requires exactly one account. A default account identity would misrepresent a user-specific value, while allowing commands to run without one would violate fail-fast validation.
- **Compatibility impact**: This supersedes the clean-clone `config show` expectation in the earlier typed-settings spec. Help-only invocations remain available without settings.

## Repository evidence

- `application/settings_models.py` defines `BrokersSettings.enabled`, `PortfolioSettings.accounts`, `Settings`, fixed custom errors, and an aggregate `Settings` validator.
- `infrastructure/settings/loader.py` already maps Pydantic errors to setting/source-specific, value-free diagnostics, including cross-setting conflicts.
- `interfaces/composition.py::load_settings()` validates aggregate settings before loading broker mappings or preparing the database.
- Existing model and CLI coverage is in `tests/unit/test_settings.py`, `tests/unit/test_settings_loader.py`, and `tests/unit/test_cli.py`.
- Existing test code includes dual-broker integration helpers and a two-account demo fixture; these must be split into valid single-broker setups without removing general mapping/ledger support.
- ADR-0011 keeps broker mappings as the generic parsing contract.
