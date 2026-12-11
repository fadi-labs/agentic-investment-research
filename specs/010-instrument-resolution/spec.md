# Feature Specification: Instruments

**Feature Branch**: `feat/spec-010-instrument-resolution`

**Created**: 2026-12-10

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 2, slice 3 in `docs/phases/phase-02-data-foundation.md` | **BRD**: FR-006, FR-021 (reference data part), FR-081 (instruments part of `status`), NFR-055, NFR-081 | **ADRs**: ADR-0005, ADR-0011

**Input**: User description: "Phase 2, slice 3 "Instruments" from docs/phases/phase-02-data-foundation.md. Resolve holdings, transactions, watchlist entries and benchmarks to canonical instruments (ISIN + exchange + currency), fill missing ISINs from transactions, add config/instrument_overrides.yaml for manual mapping and reference fields, assign sleeves from portfolio.sleeve_rules, and list unresolved instruments in status. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-006, FR-021, brd/07."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: instrument identity and id stability, filling an ISIN only when exactly one candidate exists (never guessing), the order of sleeve rules, idempotent re-resolution, and leaving imported rows unchanged. Resolution and its storage are tested against a real PostgreSQL (NFR-055).

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation. Terms from specs 008 and 009 keep their meaning: **mapping**, **canonical row**, **holding row**, **transaction**, **current snapshot**, **ledger**. New here:

- An **instrument** is one listing of a security: an ISIN, an exchange given as its MIC (such as `XCSE`), and a trading currency. Those three are its **identity**. Its id never changes and is never reused. The ticker and name are only hints.
- A **past instrument** is an instrument known only from transactions, such as a position sold long ago: it has an ISIN and a currency, but nothing gives its exchange yet. It has an id like any instrument. It is **completed** once, when its exchange becomes known, and keeps its id (User Story 5). It is the only instrument without a full identity.
- A **source** is anything that refers to an instrument: a stored holding row, a stored transaction that needs an instrument (below), a watchlist entry, or a benchmark in `markets.benchmark_per_market`.
- A transaction **needs an instrument** when its type is buy, sell, dividend, split or corporate_action, or when it carries an ISIN, ticker or name.
- **Resolution** links each source to an instrument. A source that cannot be linked is **unresolved**, with a reason. Resolution never changes a stored holding row or transaction (spec 009); links are kept beside them.
- An **override** is an entry in the new settings file `config/instrument_overrides.yaml`.
- **Reference fields** are the instrument type (`stock` or `etf`), `etf_kind` (`broad` or `narrow`), `sector`, `country` and `tags` (open question 2 of the phase file).
- **Matching text** compares two names or two tickers regardless of case, surrounding spaces and repeated inner spaces. Nothing else is fuzzy: no partial matches, no similarity scores.
- A **held instrument** is one linked to a row of an account's current snapshot.

### User Story 1 - Every holding points to an instrument (Priority: P1)

After `import`, each row of the current holdings snapshot is linked to an instrument built from its ISIN, its market and its currency. Running resolution again gives the same instruments with the same ids.

**Why this priority**: Prices (slice 4), cost basis (slice 6) and valuation (slice 7) all key on instruments. A holding without one cannot be valued.

**Independent Test**: Import a synthetic holdings export with a test mapping whose `markets` map covers its market names, then read back instruments and links; run resolution again and compare.

**Acceptance Scenarios**:

1. **Given** a holding row with ISIN `DK0000000001`, market text `Synthetic Copenhagen` mapped to `XCSE`, and currency `DKK`, **When** resolution runs, **Then** the row is linked to an instrument with identity `DK0000000001` + `XCSE` + `DKK`, and the broker's name is kept as the instrument's name.
2. **Given** two holding rows (in two snapshots, or of two accounts) with the same ISIN, market and currency, **When** resolution runs, **Then** both link to the same instrument.
3. **Given** the same ISIN listed on `XCSE` in `DKK` and on `XETR` in `EUR`, **When** resolution runs, **Then** there are two instruments.
4. **Given** instruments already resolved, **When** resolution runs again with no new rows and no changed settings, **Then** no instrument, id or link changes, and nothing is written.
5. **Given** a holding row whose market text is not in the mapping's `markets` map, **When** resolution runs, **Then** the row is unresolved with reason `unknown_market`, and other rows still resolve.
6. **Given** a holding row with an ISIN whose check digit is wrong, **When** resolution runs, **Then** it is treated as a row without an ISIN (User Story 2), and `status` says the broker's ISIN was not valid. When an override supplies the ISIN, `status` does not show the not-valid note; the note `override_replaced_isin` records the replacement instead, and `status` lists it under `Overrides that replaced a broker ISIN`.
7. **Given** a Nordnet holdings export with a row whose market text `Synthetic Paris` is not in the mapping's `markets` map, **When** `import` runs, **Then** the file is still imported, its line counts `1 warning`, and the warning `holdings, row 4: market Synthetic Paris is not in the mapping; the holding has no instrument until it is added` is listed under the file and stored with the import record, like the warning for a price without a currency. A row with an empty market gets no warning; `status` lists it (`missing_market`), because an override, not the mapping, fixes it.

---

### User Story 2 - Fill a missing ISIN from transactions (Priority: P1)

Some holding rows come without an ISIN (Nordnet leaves it blank for some US stocks). The system looks for the ISIN in the same account's transactions, matched by name or ticker, and takes it only when exactly one ISIN fits.

**Why this priority**: Without this, every such holding needs a manual override (FR-006).

**Independent Test**: Import a synthetic holdings export with a blank ISIN and transactions that do or do not carry a matching name or ticker.

**Acceptance Scenarios**:

1. **Given** a holding `Synthetic Tech Inc` in `USD` without an ISIN, and transactions of the same account with name `synthetic tech inc`, ISIN `US0000000001` and price currency `USD`, **When** resolution runs, **Then** the holding uses `US0000000001`, and the instrument records that its ISIN came from the transactions.
2. **Given** a holding with ticker `SYNT` and no ISIN, and transactions with ticker `SYNT` and one ISIN, **When** resolution runs, **Then** the holding uses that ISIN.
3. **Given** matching transactions that carry two different ISINs, **When** resolution runs, **Then** no ISIN is chosen and the holding is unresolved with reason `ambiguous_isin`.
4. **Given** no matching transaction, or matching transactions only in another currency or another account, **When** resolution runs, **Then** the holding is unresolved with reason `missing_isin`.
5. **Given** a holding matched by name to transactions and by ticker to other transactions with another ISIN, **When** resolution runs, **Then** it is `ambiguous_isin`.

---

### User Story 3 - Fix the gaps with an overrides file (Priority: P1)

The investor adds an entry to `config/local/instrument_overrides.yaml` that matches an instrument by name, ticker or ISIN and sets its ISIN and exchange, the price currency of a transaction that has none, and reference fields such as the type, `etf_kind`, sector and country. The next resolution applies it.

**Why this priority**: Every gap the data cannot fill must have a manual fix, or the holding can never be valued.

**Independent Test**: Load settings with synthetic override files, valid and invalid, and resolve synthetic rows before and after adding an override.

**Acceptance Scenarios**:

1. **Given** the unresolved holding of User Story 2, scenario 4, **When** an override `{match: {name: Synthetic Tech Inc}, isin: US0000000001, exchange: XNAS}` is added and resolution runs, **Then** the holding links to `US0000000001` + `XNAS` + `USD`, and the instrument records that its ISIN and exchange came from an override.
2. **Given** an override `{match: {isin: IE0000000001}, type: etf, etf_kind: broad, sector: Diversified, country: IE}`, **When** resolution runs, **Then** every instrument with that ISIN has those reference fields. When the override also sets another `isin`, the instrument that its matched rows link to has them too.
3. **Given** an override whose ISIN differs from the ISIN the broker gave for a matched row, whether the broker's was valid or not, **When** resolution runs, **Then** the override wins and `status` shows that it replaced the broker's ISIN.
4. **Given** an override file with an unknown key, an ISIN with a wrong check digit, an exchange that is not four capital letters or digits, a currency that is not three capital letters, a type not in `markets.instrument_types`, `etf_kind` with `type: stock`, an entry with no field to set, a `match` with none or more than one of `name`, `ticker` and `isin`, or two entries with the same match, **When** any command starts, **Then** it exits non-zero and the message names the file and the key, never an entry's name, ticker or ISIN (NFR-081).
5. **Given** an override that matches no source, **When** `status` runs, **Then** it lists the override as unused, by its position in the file.
6. **Given** the `demo` or `test` profile and a `config/local/instrument_overrides.yaml`, **When** settings load, **Then** the local file is ignored, as for every other local file.
7. **Given** the new settings, **When** `config show` runs, **Then** it lists `instrument_overrides` and the settings version is 7.
8. **Given** a transaction with ticker `SYNSP`, an ISIN and no price currency, and an override `{match: {ticker: SYNSP}, exchange: XNYS, currency: USD}`, **When** resolution runs, **Then** the transaction links to its ISIN + `XNYS` + `USD`. **Given** the same transaction with price currency `EUR`, **Then** it links with `EUR`: an override's currency fills a missing price currency and never replaces one the broker gave. Two matching overrides with different currencies conflict (`conflicting_overrides`), but only for a transaction that needs a currency, and a holding row keeps its own currency whatever an override says.

---

### User Story 4 - Watchlist entries and benchmarks are instruments too (Priority: P1)

Watchlist entries and the benchmarks in `markets.benchmark_per_market` become instruments, so prices and analytics in later slices treat them like holdings. Instruments listed on a tracked-only market are marked tracked-only.

**Why this priority**: Slice 4 fetches prices for watchlist instruments and benchmarks, and relative strength and the track record need the benchmarks (brd/08).

**Independent Test**: Resolve with a synthetic watchlist and synthetic benchmarks, some on `XETR`.

**Acceptance Scenarios**:

1. **Given** a watchlist entry with ISIN, exchange `XNYS` and currency `USD`, **When** resolution runs, **Then** it links to the instrument with that identity, the same one a holding with that identity links to.
2. **Given** a watchlist entry with `type: etf` and `etf_kind: narrow`, **When** resolution runs, **Then** its instrument has those reference fields.
3. **Given** `benchmark_per_market.XCSE` set to `{name: Synthetic Denmark Index ETF, isin: DK0000000003, exchange: XCSE, currency: DKK}`, **When** resolution runs, **Then** it links to the instrument with that identity, which is recorded as the benchmark of `XCSE`. **Given** a benchmark of `null`, **Then** no instrument is made and `status` says the market has no benchmark yet.
6. **Given** a benchmark entry as text (the old form), without `isin`, `exchange` or `currency`, with an invalid ISIN, or with an unknown key, **When** any command starts, **Then** it exits non-zero and the message names `markets.benchmark_per_market` and the key, never the entry's name or ISIN.
7. **Given** a benchmark whose exchange is not the market it is the benchmark of (an index ETF listed elsewhere), **When** resolution runs, **Then** it is accepted as given.
4. **Given** an instrument on `XETR`, which is in `markets.tracked_only_markets`, **When** resolution runs, **Then** it is marked tracked-only. **Given** `XETR` moves to `research_markets` in the settings, **Then** the next resolution clears the mark.
5. **Given** an instrument on a MIC in neither `research_markets` nor `tracked_only_markets`, **When** `status` runs, **Then** it is listed as on a market that is not in the settings.

---

### User Story 5 - Transactions point to instruments (Priority: P1)

Every transaction that needs an instrument is linked to one, so slice 6 can build lots and cost basis per instrument.

**Why this priority**: Cost basis and realised results come from the transactions (brd/07).

**Independent Test**: Resolve the synthetic Nordnet transactions next to the synthetic holdings, with and without overrides.

**Acceptance Scenarios**:

1. **Given** a buy with ISIN `DK0000000001` and price currency `DKK`, and a holding resolved to `DK0000000001` + `XCSE` + `DKK`, **When** resolution runs, **Then** the buy links to that instrument.
2. **Given** a deposit with no ISIN, ticker or name, **When** resolution runs, **Then** it is not linked and not listed as unresolved.
3. **Given** a dividend with ticker `SYNT` and no ISIN, and an override matching ticker `SYNT`, **When** resolution runs, **Then** the dividend links to the override's instrument.
4. **Given** a sell with ISIN `DK0000000009` and price currency `DKK`, and no holding, watchlist entry, benchmark or override with that ISIN and currency, **When** resolution runs, **Then** the sell links to a past instrument `DK0000000009` + `DKK` without an exchange, and every other transaction with that ISIN and currency links to the same one. It is not listed as unresolved; `status` counts it under past instruments.
5. **Given** two listings with the transaction's ISIN and currency (on two exchanges), and no override, **When** resolution runs, **Then** the transaction is unresolved with reason `ambiguous_exchange`.
6. **Given** that past instrument, **When** an override `{match: {isin: DK0000000009}, exchange: XCSE}` is added, or a later holding resolves to `DK0000000009` + `XCSE` + `DKK`, **Then** the next resolution completes the past instrument with exchange `XCSE`, it keeps its id, and the transactions and the holding link to it. No second instrument is made.
7. **Given** a completed instrument, **When** settings change again, **Then** its exchange never changes; a different exchange from a later override makes a new instrument, as for any instrument (User Story 8, scenario 4).
8. **Given** a past instrument and two new listings with its ISIN and currency on two exchanges, **When** resolution runs, **Then** it stays a past instrument, and `status` lists it with the override that would choose the exchange.
9. **Given** a transaction that needs an instrument but has neither an ISIN nor a name or ticker that an override matches, **When** resolution runs, **Then** it is unresolved with reason `missing_isin`; no past instrument is made without an ISIN and a currency.

---

### User Story 6 - Every held instrument gets a sleeve (Priority: P1)

Each held instrument gets a sleeve (`core`, `core_stock` or `opportunity`) from `portfolio.sleeve_rules`, matched first by instrument, then by tag, then by instrument type.

**Why this priority**: The opportunity-sleeve cap and the review rules in slice 8 work per sleeve (brd/02).

**Independent Test**: Assign sleeves to synthetic held instruments under several `sleeve_rules` settings.

**Acceptance Scenarios**:

1. **Given** the default rules `{broad_etf: core, stock: core_stock}`, a held instrument of type `etf` with `etf_kind: broad` and one of type `stock`, **When** resolution runs, **Then** they get `core` and `core_stock`.
2. **Given** the rules also hold `US0000000001: opportunity` and that held instrument is a stock, **When** resolution runs, **Then** it gets `opportunity`: an instrument rule beats a type rule.
3. **Given** rules `{ai: opportunity, stock: core_stock}` and a held stock tagged `ai`, **When** resolution runs, **Then** it gets `opportunity`: a tag rule beats a type rule.
4. **Given** a held stock tagged `ai` and `energy`, with rules `{ai: opportunity, energy: core_stock}`, **When** resolution runs, **Then** it gets no sleeve and `status` lists it as `conflicting_sleeve_rules`, naming the two tags.
5. **Given** a held ETF without `etf_kind`, **When** resolution runs, **Then** it is treated as narrow (the stricter cap), matched by the key `narrow_etf`, and `status` lists it as missing `etf_kind`. With the default rules it gets no sleeve and is listed as `no_sleeve_rule`.
6. **Given** a held instrument whose type neither an override nor the watchlist sets, **When** resolution runs, **Then** its type stays unknown and is never guessed: an ISIN or tag rule can still give it a sleeve; otherwise it gets no sleeve, and `status` lists it as `missing_type` with an override to copy, such as `{match: {isin: US0000000001}, type: <stock or etf>}`.
7. **Given** `sleeve_rules` changes, **When** resolution runs next, **Then** the sleeves follow the new rules, and instruments and their ids do not change.

---

### User Story 7 - See what is unresolved, and how to fix it (Priority: P2)

`status` gets an instruments section: how many instruments there are, and every unresolved source with the name and ticker the broker gave, the reason, and the override that would resolve it.

**Why this priority**: The investor needs to know what to add, but resolution works without it.

**Independent Test**: Run `status` on an empty database, then after importing synthetic exports with planted gaps.

**Acceptance Scenarios**:

1. **Given** an empty database, **When** `status` runs, **Then** the instruments section says there are none and it exits 0.
2. **Given** the unresolved holding of User Story 2, scenario 4, **When** `status` runs, **Then** it shows the broker, kind, the broker's name `Synthetic Tech Inc`, its ticker if any, its currency, the reason `missing_isin`, and an override to copy, such as `{match: {name: Synthetic Tech Inc}, isin: <ISIN>, exchange: <MIC>}`, with only the missing fields left as placeholders (`currency: <CCY>` for `missing_currency`).
3. **Given** the same unresolved instrument referred to by one holding row and twelve transactions, **When** `status` runs, **Then** it is listed once, with the number of rows that refer to it.
4. **Given** held instruments with no sleeve or no type, ETFs without `etf_kind`, past instruments, unused overrides, instruments on a market not in the settings, and markets without a benchmark, **When** `status` runs, **Then** each is listed under its own heading.
5. **Given** everything resolves, **When** `status` runs, **Then** the section shows the counts and says nothing is unresolved.
6. **Given** `status` runs with unresolved instruments, **When** its log lines and span are read, **Then** they hold only counts, never a name, ticker, ISIN or market text.

---

### User Story 8 - Resolution runs by itself (Priority: P2)

Resolution runs at the end of every `import`, and again when its settings change, so the investor never runs it by hand.

**Why this priority**: Stale links would value the wrong instrument, but the stories above already give correct results when resolution runs.

**Independent Test**: Run `import` and `status` with and without new files, and with changed overrides.

**Acceptance Scenarios**:

1. **Given** new files are imported, **When** `import` ends, **Then** resolution has run over the new rows and the command's summary gives the number of new instruments and of unresolved sources. That number counts the rows of current snapshots and the transactions, not rows of older snapshots (Edge Case "An older snapshot").
2. **Given** an override is added and no export is new, **When** `import` (with an empty import folder) or `status` runs, **Then** resolution runs again and the affected sources are linked.
3. **Given** neither the stored rows nor the settings resolution reads have changed since it last ran, **When** `import` or `status` runs, **Then** resolution does not write anything.
4. **Given** an override changes a source's ISIN, **When** resolution runs, **Then** the source links to the new instrument, and the old instrument keeps its id and stays stored.

### Edge Cases

- **Two sources disagree on reference fields**: an override wins over a benchmark entry, a benchmark entry over a watchlist entry, and an override by ISIN over one by ticker or name, field by field, and `status` lists the instrument and field with the kinds of source that differ.
- **A watchlist entry or benchmark is removed**: its instrument stays stored and still counts as a known listing, so the transactions that linked to it keep that instrument and no past instrument is made beside it.
- **An override that chose between two listings is removed**: both listings stay stored and known, so the transactions it settled become `ambiguous_exchange` again and `status` lists them until an override names the exchange once more. The same applies when a mistaken exchange override is corrected: the instrument it created stays stored and known, so transactions of that ISIN and currency stay `ambiguous_exchange` (listed by `status`) until an override names the exchange.
- **A holding's ISIN matches a watchlist entry on another exchange**: they are two instruments; the watchlist entry does not lend its exchange to the holding.
- **Broker market text that means several exchanges** (such as a market name for all US exchanges): the mapping leaves it out, the rows are `unknown_market`, and an override sets the exchange.
- **A transaction's price currency is missing**: it takes the currency of an override that matches it; else the currency of the one known listing with its ISIN; with none or several, it is unresolved (`missing_currency`) and `status` offers `{match: …, currency: <CCY>}`. An override's currency never replaces a price currency the broker gave: a currency is part of an instrument's identity, and one override can match transactions in several currencies. A currency an override gives also counts as a known currency of that ISIN for the other transactions without one.
- **An override matches rows of several accounts or brokers**: it applies to all of them.
- **An override matched by name also sets `isin`, and the broker gave none**: the override fills it; transactions are not searched.
- **An older snapshot**: its rows are resolved too, but only rows of current snapshots count as held, are listed in `status` and are counted as unresolved in the `import` summary and the logs. A gap in an old snapshot, such as a sold holding without an ISIN, is therefore never counted, and one gap seen in twelve monthly snapshots counts once.
- **A source changes its instrument** (after an override): only its link changes; instruments are never merged, renamed or deleted, so ids in later slices stay valid.
- **Database down**: `status` shows the database message from `health`, as in spec 009; `import` stops before touching any file.
- **A broker is disabled**: that stops new imports only. Its history stays resolved: the last `markets` map used for it is remembered, so rows linked through it keep their instruments in `import` and `status`, and are never turned into `unknown_market` because the mapping is not loaded, whatever overrides came and went in between. A row of that broker that was never resolved stays unresolved, but when its market text is in the remembered map it resolves as soon as an override or a transaction gives it an ISIN; with a text that is not in that map it is `unknown_market`.
- **Changed `markets` map in a mapping**: rows of that broker resolve again on the next run. Warnings already stored with earlier imports stay as they were; `status` shows the current state.
- **Unknown market fixed by an override instead of the mapping**: the holding resolves, but each new import of that export still warns that the market is not in the mapping, because the warning describes the mapping.
- **A past instrument becomes held again** (bought back on a known exchange): it is completed with that exchange, so the old and new transactions share one instrument.
- **A past instrument's ISIN gets a listing in another currency**: that is another instrument; the past instrument stays as it was.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-006): The domain MUST have `Instrument` (id, ISIN, exchange MIC, currency, name, ticker, type, `etf_kind`, sector, country, tags, tracked-only mark, and where its ISIN and exchange came from: broker, transactions, mapping, watchlist, benchmark or override) and `InstrumentOverride`, as in `docs/architecture/domain-model.md`. Identity MUST be ISIN + exchange + currency, and no two instruments MUST share one. A past instrument MUST have an ISIN and a currency, no exchange, and be unique on those two among past instruments.
- **REQ-002** (FR-006): An instrument's id MUST never change or be reused. Resolution MUST NOT delete, merge or change the identity of a stored instrument, except to complete a past instrument once with its exchange (REQ-006).
- **REQ-003** (FR-006, FR-007): Every broker mapping MUST have a `markets` map from the broker's market text to a MIC, matched as matching text. The shipped Nordnet mapping MUST map the market names of the Nordnet holdings export, and its version MUST go up. A mapping without the map, or with a value that is not a MIC, MUST fail start-up validation (FR-008). On import, each holding row whose market text is not empty and not in the map MUST get a row warning (User Story 1, scenario 7), which names the text only when it is plain broker vocabulary (at most 60 characters, each a letter of any alphabet, an ASCII digit, a space or one of `.`, `-`, `/`, `&`, and at least one letter, so a text of digits only is never shown), else says `unreadable market`, as type warnings do (spec 008).
- **REQ-004** (FR-006): A holding row MUST resolve to the instrument of its ISIN, its market's MIC and its currency, each taken in this order: an override matching the row (for the ISIN and the exchange, not the currency: a holding keeps its own, REQ-007); the row itself (with the market through the mapping); for the ISIN only, the same account's transactions (REQ-005). A row whose ISIN, exchange or currency stays unknown MUST be unresolved with a reason.
- **REQ-005** (FR-006): A missing or invalid ISIN MUST be filled from the same account's transactions whose name or ticker matches the row's as matching text and whose price currency equals the row's currency, only when exactly one ISIN fits. Otherwise the row MUST be unresolved (`missing_isin` or `ambiguous_isin`).
- **REQ-006** (FR-006): A transaction that needs an instrument MUST resolve with the ISIN from an override or the row, the currency from the row's price currency, else from an override's `currency`, and the exchange from an override or the one known listing with that ISIN and currency. With no override and no listing, it MUST link to the past instrument of its ISIN and currency, made on first need. A past instrument MUST be completed with an exchange, keeping its id, as soon as an override or exactly one listing gives it; with two or more listings and no override it MUST stay past and be listed. Past instruments MUST NOT be held, get a sleeve or be marked tracked-only.
- **REQ-007** (FR-006, FR-021): A new settings area `instrument_overrides` in `config/instrument_overrides.yaml` MUST hold a list of entries, each with a `match` of exactly one of `name`, `ticker` or `isin`, and at least one of `isin`, `exchange`, `currency`, `type`, `etf_kind`, `sector`, `country` and `tags`. `currency` MUST be a three-capital-letter code, MUST apply only to a transaction whose price currency is missing or not a code (it MUST NOT replace one the broker gave, and MUST NOT change a holding row's currency), and MUST come before the currency that listings and other transactions give. It MUST be validated at start-up as in User Story 3, scenario 4, take local and profile overrides like other areas, be hidden from error messages like `portfolio` and `watchlist` (and so MUST `markets`, which now holds instruments too), appear in `config show`, and count in the settings hash. The settings version MUST become 7.
- **REQ-008** (FR-021): Watchlist entries MUST accept the optional reference fields `type`, `etf_kind`, `sector` and `country`, validated as for overrides. Each watchlist entry MUST resolve to the instrument of its ISIN, exchange and currency.
- **REQ-009** (supporting, brd/08 `markets.benchmark_per_market`): Each benchmark in `markets.benchmark_per_market` that is not null MUST resolve to an instrument recorded as that market's benchmark. Each value MUST be `null` or an entry with `name`, `isin`, `exchange` and `currency`, plus the optional reference fields of REQ-008, validated at start-up like a watchlist entry (User Story 4, scenario 6). The defaults stay `null`. The exchange MAY differ from the market.
- **REQ-010** (FR-006): Instruments on a MIC in `markets.tracked_only_markets` MUST be marked tracked-only, and the mark MUST follow the settings on each resolution.
- **REQ-011** (FR-021): Reference fields MUST come from overrides, then the watchlist and benchmark entries, field by field. A type that none of them sets MUST stay unknown, never be guessed from a name, and be listed in `status` for held instruments (`missing_type`). An ETF without `etf_kind` MUST be treated as narrow and listed in `status`. No reference field MUST come from a provider or a model.
- **REQ-012** (supporting, brd/02): Each held instrument MUST get its sleeve from `portfolio.sleeve_rules` in this order: a key equal to its ISIN; then a key equal to one of its tags; then its type key (`stock`, `broad_etf` or `narrow_etf`). The first step with a match decides. Tags of one instrument that map to different sleeves MUST give no sleeve and be listed. An instrument no step matches MUST get no sleeve and be listed.
- **REQ-013** (FR-006, FR-009): Resolution MUST run at the end of every `import`, also when no file was new, and before `status` reports, whenever stored rows or the settings it reads (overrides, watchlist, benchmarks, market lists, sleeve rules, mapping `markets` maps) changed since it last ran. With no change it MUST write nothing.
- **REQ-014** (FR-001, FR-002): Resolution MUST NOT change any stored import record, holding row or transaction. Links from sources to instruments MUST be stored apart from them.
- **REQ-015** (FR-081): `status` MUST show an instruments section as in User Story 7: counts, each unresolved instrument once with the broker's name, ticker and currency, the reason, the number of sources and an override to copy; held instruments without a sleeve or a type; ETFs without `etf_kind`; past instruments (count, and each that two listings make ambiguous); unused overrides by position; instruments on markets not in the settings; and markets without a benchmark. It MUST work on an empty database.
- **REQ-016** (brd/09, NFR-081): Logs and traces of resolution MUST hold only counts and outcomes, never a name, ticker, ISIN, market text or account reference.
- **REQ-017** (NFR-055): Resolution and its storage MUST have integration tests against a real PostgreSQL, and identity and idempotency MUST have a property test (any order of the same sources gives the same instruments and links).
- **REQ-018** (supporting): brd/07 (instrument mapping rules, the `markets` key), brd/08 (`instrument_overrides.yaml`, new watchlist fields, the benchmark entry form, sleeve rule keys and order, settings version 7), the domain model and the README MUST be updated to match this spec. The demo portfolio (spec 009) MUST resolve fully with its own synthetic overrides.

### Key Entities

- **Instrument**: id, identity (ISIN, MIC, currency), name, ticker, type, `etf_kind`, sector, country, tags, tracked-only mark, and the source of its ISIN and exchange. Never deleted; identity never changes, except that a past instrument (no exchange) is completed once.
- **InstrumentOverride**: a settings entry: match (name, ticker or ISIN) and the fields it sets. Not stored in the database.
- **Instrument link**: one per source: the holding row, transaction, watchlist entry or benchmark, and its instrument, or its unresolved reason. Replaced when resolution finds another answer.
- **Holding** (from the domain model): gains its sleeve, derived from the instrument and `portfolio.sleeve_rules` for held instruments.
- **BrokerMapping**: gains the `markets` map.

## Non-goals *(mandatory)*

- Reference data from a provider (`ReferenceDataProvider`), and ISINs from anywhere but the broker, transactions and settings (phase non-goal; open question 2).
- Prices, FX, symbol lookup at providers and the provider routing of instruments (slice 4).
- Positions, lots, cost basis, pairing cancellations and reconciliation (slice 6).
- Exposure by sector and country, valuation and the weights the sleeves feed (slice 7), and the sleeve caps and review rules (slice 8).
- Corporate actions that change an ISIN, and mergers of instruments.
- Fuzzy name matching, and any model call.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: Instruments, links and overrides describe what the investor holds. They stay in the local database and `config/local/`, which is git-ignored. `status` prints broker names and tickers of unresolved instruments to the investor's own terminal only, as the phase file allows; logs and traces get counts only. Error messages for `instrument_overrides`, `watchlist` and `markets` never name an entry. Fixtures and the demo's overrides are synthetic, with made-up ISINs.
- **Sent to models**: None, no model is called.
- **Provenance**: Each instrument records where its ISIN and exchange came from (broker row, transactions, mapping, watchlist, benchmark or override). Each link points to its source row, so the import file and mapping version behind it stay traceable.
- **Settings**: Adds `config/instrument_overrides.yaml` (area `instrument_overrides`), optional watchlist reference fields, benchmark entries in `markets.benchmark_per_market` in the form of a watchlist entry instead of text, and a required `markets` map in each broker mapping; settings version 7. Uses `portfolio.sleeve_rules`, `watchlist.instruments`, `markets.benchmark_per_market`, `markets.research_markets`, `markets.tracked_only_markets` and `markets.instrument_types`.
- **Running cost**: 0 DKK.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: The synthetic Nordnet and examplebroker samples and the demo portfolio, with their synthetic overrides, resolve with 0 unresolved sources (counted over current snapshots and transactions), and every held instrument has a sleeve.
- **SC-002**: Running resolution twice in a row writes 0 rows the second time, and every instrument id is the same after each run, in a property test over any order of the same sources.
- **SC-003**: Every planted gap (no ISIN, two candidate ISINs, unknown market, invalid ISIN, two listings for a transaction, no type, ETF without `etf_kind`, conflicting tag rules, no sleeve rule) is listed in `status` with its reason and an override to copy, and 0 of them get a guessed value.
- **SC-004**: Each invalid override file in User Story 3, scenario 4 stops start-up with a message naming the file and key, and 0 planted names, tickers or ISINs appear in the message.
- **SC-005**: After resolution, every stored import record, holding row and transaction is byte-for-byte as before.
- **SC-006**: Planted names, tickers, ISINs and market texts appear 0 times in log records and spans of `import` and `status`.
- **SC-007**: Adding the override that `status` suggests for each planted gap (where the gap is a missing ISIN, exchange or currency) resolves it on the next `status` or `import`, with no other step.

## Assumptions

- **A failure in resolution inside `status` is an unexpected error.** `import` keeps the stored files and prints `Instruments could not be resolved.`, but `status` has no partial result worth printing, so such a failure ends the command with the unexpected-error message (type and run id only, exit code 1), as any other failure outside the database check.
- **Exact matching only.** Names and tickers match as matching text. A near miss is listed, never guessed (ADR-0005: numbers and identities are deterministic).
- **Nordnet often needs an override for a blank ISIN.** Nordnet's holdings export gives a name but no ticker, and its transactions export gives a ticker (`Værdipapirer`) but no name, so name-to-name and ticker-to-ticker matches will often fail for Nordnet. Matching a name to a ticker is not done, because it is a guess. The examplebroker samples test the fill.
- **The Nordnet `markets` map is filled from the maintainer's export.** Only the market names (such as the text of the `Market` column) go into `config/brokers/nordnet.yaml`, never a holding. The synthetic samples under `tests/fixtures/synthetic/brokers/` use made-up market names, mapped in test mappings, not in the shipped file, which also keeps the unknown market warning tested. The demo portfolio's Nordnet holdings use market names that the shipped mapping lists, so importing the demo gives no market warning (decided by the maintainer on 2026-12-10).
- **The source order is override, then broker row, then inference.** The override is the investor's own correction, so it beats the broker, and the broker's own data beats what the system infers from transactions.
- **Sleeve rule keys need no prefix.** An ISIN has a fixed form (two letters, nine letters or digits, a check digit), so it cannot be mistaken for a tag or type key. A tag named `stock`, `broad_etf` or `narrow_etf` is refused, so the steps never overlap. This decides the point spec 002 left open ("how rules match instruments is decided in Phase 2").
- **There is no default rule for narrow ETFs.** brd/02 does not say which sleeve a narrow ETF belongs to, so it is listed until the investor adds a rule.
- **`status` says nothing when an override's `currency` or `exchange` is ignored because the broker's value wins** (a holding's currency, a transaction's price currency). This is intentional for now; a note for it is a possible follow-up.
- **Old snapshots are resolved but neither listed nor counted as unresolved.** Their rows need instruments for history, but only the current snapshot's gaps are actionable (decided by the maintainer on 2026-12-10).
- **Resolution runs inside the commands that already exist.** No new command is added; `import` and `status` run it when needed (REQ-013).
- **Market warnings at import** were asked for by the maintainer on 2026-12-10, so a new exchange shows up when the export is imported, not only in `status`.
- **Decided by the maintainer on 2026-12-10** (clarification questions on this spec):
  - **Q1, unknown type**: the type stays unknown and is listed, never defaulted to `stock` or guessed from the name.
  - **Q2, benchmark form**: a benchmark is an entry like a watchlist entry, `{name, isin, exchange, currency}`, or `null`. This changes the setting's form from text; settings version 7 covers it.
  - **Q3, instruments only in transactions**: they become past instruments without an exchange, so realised results of old positions work without an override per position; one is completed, keeping its id, when its exchange becomes known.
