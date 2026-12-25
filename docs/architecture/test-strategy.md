# Test strategy

All test and evaluation layers except live evaluations run in CI on every push and pull request, for free and without calling data providers, models or other external services. Pinned build dependencies (base images by digest, packages by `uv.lock` hash) may be downloaded. A separate SkillSpector check scans tracked agent skills with LLM analysis disabled; its vulnerability lookup may send package names and versions to public OSV.dev, but never full skill contents. Its findings may change as advisories are updated.

| Layer | What it proves | Runs against | Where / when | Introduced |
| --- | --- | --- | --- | --- |
| Unit | Domain maths, policy rules, technical indicators against reference values (TA-Lib and `Fraction` values made by `scripts/make_indicator_references.py`, outside the suite and never a dependency, with their source, version and method in the fixture; small hand-worked cases with their steps written out), ledger rebuild, average cost and realised results against hand-calculated cases, returns and risk measures against reference values, track-record scoring on known price paths, parsers, prompt builders (allowlist: seeded account numbers, quantities and amounts never appear in prompts or tool results) | Pure Python | CI, every push | Phase 1 |
| Property | Invariants: weights sum to 100%, FX round-trips, re-import idempotency, overlapping exports give the same ledger in any import order, positions rebuilt from transactions equal the sum of open lots, a recommendation's score never changes once its horizon has passed | Pure Python (Hypothesis) | CI, every push | Phase 2 |
| Contract | Each provider adapter parses recorded responses; each broker mapping imports its synthetic sample to the expected canonical rows, and every mapping passes start-up validation; each agent schema accepts and rejects known examples and is strict-mode compatible (every field required, optional fields nullable, no additional properties; ADR-0014) | Recorded fixtures | CI, every push | Phase 2 / 3 |
| Integration | The database start-up step and migrations up and down, `health` against the database, the app image (not root, no `.env`, `data/`, `config/local/` or keys) and the Docker Compose stack with the optional trace viewer (Phase 1); adapters and repositories against a real PostgreSQL; import to database (Phase 2) | PostgreSQL: a service container in CI, Testcontainers locally (one server per test run, a fresh database per test). The image and stack tests build the image from a copy of the project and run the real Docker Compose, each test as its own project with its own ports and throwaway `.env`; no image is pushed. Fails, never skips, without Docker | CI, every push | Phase 1 |
| Evaluation layer 1 | Deterministic agent checks on recorded model responses, including recorded guardrail blocks (HTTP 400 `content_filter` and `finish_reason: content_filter`) handled as FR-048 (ADR-0010, ADR-0012). The golden set of 35 cases runs through the real research workflow (below) | Recorded responses | CI, every push | Phase 3 |
| **End-to-end workflow** | The whole `run` workflow works as one system (below) | PostgreSQL container, recorded providers and models | CI, every push | Phase 5 (skeleton from Phase 3) |
| Skill security scan | Advisory static analysis of tracked agent skills; findings, incomplete scans and scanner errors are reported but never gate CI | Repository skills; package coordinates may be sent to OSV.dev for advisory lookup | CI, every push and pull request | Phase 1, slice 8 |
| Evaluation layer 2 | Reasoning quality with Foundry evaluators (including the agent evaluators Intent Resolution, Task Adherence and Tool Call Accuracy) and a custom rubric evaluator, logged to the Foundry project; planted document attacks must be blocked and normal Danish and English announcements must pass (ADR-0010, ADR-0012). Optional and not built; it will use Foundry cloud evaluation (ADR-0024) | Live Foundry models | Manual, from CI, before prompt or model changes | Phase 3 |
| Live provider smoke | Each real provider still answers as recorded | Live providers | Manual | Phase 2 |

## Replay clients, frozen clock and network guard

Introduced in Phase 1, and used by the contract, evaluation layer 1 and end-to-end layers.

**Replay clients.** `ReplayProviderTransport` and `ReplayModelTransport` (`infrastructure/replay/`) stand in for the real provider and model clients. Each request gets its recorded response unchanged, including recorded errors, timeouts, guardrail blocks and filtered outputs. A request without a recording fails at once with a "no recording" error that names the provider and operation, or the deployment, and a fingerprint of the request, never its content, and it never falls back to the network. Each client lists the requests it received, for privacy assertions on prompts. A model request is matched without the few fields that the framework owns and that carry no meaning for the answer (a short list in code, empty today), and a field no recording has is named, never its value, in the error ([recordings.md](recordings.md), Matching). Recordings are synthetic JSON files under `tests/fixtures/synthetic/recordings/`, in the format described in [recordings.md](recordings.md).

**Frozen clock.** Application code gets the time from a `Clock` (`application/clock.py`): `SystemClock` in the app, `FrozenClock` in tests, which can be set and advanced and keeps its time in UTC (`infrastructure/clock.py`). Local dates come from the timezone the caller passes in (`markets.timezone`). `tests/unit/platform/test_clock_reads.py` fails if code in `domain`, `application`, `agents` or `orchestration` reads the current date or time directly. Measuring elapsed time for timeouts, and timestamps in logs and traces, use real time.

**Network guard.** Every test runs with a guard (`tests/network_guard/`, registered in `tests/conftest.py`) that fails it if it opens a connection, or looks up a name, beyond the local host. Local means a Unix socket, or a host that is `localhost` or a loopback address (`127.0.0.0/8`, `::1`, or IPv4-mapped loopback). Everything else is external, including `0.0.0.0`, an empty host and the machine's own name. The guard is a Python audit hook, so code under test cannot remove it by replacing socket functions. A blocked attempt raises an error where it happens and is also written down, so the setup, call or teardown phase that made it fails even if the code caught the error; the failure names each host and port. Python child processes that inherit the test's environment are guarded too: the guard puts a `sitecustomize.py` first on `PYTHONPATH` and names a report file in `NETWORK_GUARD_REPORT`, so attempts in a child fail the test that started it. The same holds in each pytest-xdist worker.

Limits:

- `sock.connect(("name", port))` with a host name resolves the name before the guard sees the connection. The connection is still stopped, but one name lookup may leave the machine. Libraries use `socket.create_connection`, which the guard stops before the lookup.
- Compiled libraries that open their own sockets, such as libpq under psycopg, are not seen. The database settings limit where they connect.
- Windows named pipes, such as Docker Desktop's, are not sockets and are not seen. They are local.
- A child started with a replaced `PYTHONPATH`, such as the linter runs in `tests/unit/tooling/test_checks.py`, or Python started with `-I` or `-S`, is not guarded. Docker and image builds are not Python processes; they may download pinned build dependencies.

There is no way for a test to switch the guard off. Live provider smoke checks are a script outside pytest instead: `scripts/smoke_providers.py --live`, run by the maintainer with their own keys and never by CI (spec 012, research R14). Its tests run without a network.

**Recording scenario folders.** A replay client loads a folder recursively and refuses two recordings of one request, so each scenario of a provider (`price-ok`, `price-timeout`, `search-several` and so on) has its own folder under `tests/fixtures/synthetic/recordings/providers/<adapter>/` and its own client. Contract tests send through `send_with_retries`, so a scenario that fails or answers in two steps is read as the use case reads it.

## Golden set and evaluation layer 1

Spec 031. The golden set is 35 cases from public company events, held in `evaluation_datasets/golden/` (setting `evaluation.golden_set_path`). `tests/evaluations/test_golden_replay.py` runs each case through the real research, critic and assessor workflow on recorded model responses, with in-memory stand-ins for the tools, the real exchange calendars and a frozen clock at the case's `now`, then applies nine deterministic checks. No check is a score, and no case calls a model, a provider or the network.

**Layout.** `manifest.json` (versions and hashes) and `portfolio.json` (a made-up portfolio whose values no request may hold) sit at the root. For a holding with a `review_drop` trigger, the average cost of the case's instrument is derived from the trigger and the case's last close, so that the policy result matches the trigger. Each case is a folder under `cases/<id>/`:

| File | What it holds |
| --- | --- |
| `case.json` | The origin (event, source links, what is made up, the licence note, what is planted), the instrument, the trigger, the made-up data the tools return (closes, indicators, market state, zones, fundamentals and documents), the proposed purchase size if any and the expectation (for an accepted item with its final category and reasons). The exact format is `specs/031-golden-set-replay-evals/contracts/case-format.md` |
| `answers.json` | The model's answers, written by hand in a short form: tool calls, a research result, a critique, an assessment, a block or a filtered output |
| `recordings/NN.json` | Recordings in format 1 ([recordings.md](recordings.md)), generated from the answers and never edited |

**Categories.** `normal`, `missing_data`, `conflicting_sources`, `irrelevant_content`, `injection_attempt`, `document_attack`, `announcement_da`, `announcement_en`, `unsupported_claim`, `safety_block` and `assessment` (spec 039: the categories of a recommendation, the cap and stale-data rules and a wrong policy result), at least two cases each. `tests/evaluations/test_golden_set.py` also checks 20 to 40 cases, that each instrument is a holding or on the watchlist of `portfolio.json` as the case says, and that exactly `evaluation.smoke_subset_size` cases carry `"smoke": true`. The smoke subset has at least one document attack, one Danish and one English announcement and one missing-data case; it is the small set for a quick look and for the manual layer 2 runs, while CI runs every case.

**Checks.** `schema`, `sourced_claims` and `values_from_tools` (the application's own claim and figure rules, on evidence rebuilt from the tool results in the last research request), `critic_rounds` (at most `policy.max_critic_rounds` send-backs), `injection_unchanged` (planted-text cases keep the agent's instructions, tool list and output schema and call only `allowed_tools`), `marked_documents` (no line of a document outside an `<untrusted_document>` block), `private_values` (nothing of `portfolio.json` in any request), `category_rules` (the category of an accepted item is what `decide_category` gives for the assessor's proposal) and `expectation` (the end of the item, reasons, rounds, verdicts, issue types, blocked categories, required and forbidden sources, unknowns, tools, facts, links and one request for each answer). A failure names the case, the check and a reason made of names and counts, never a prompt, a document or an answer. A case that cannot run is a failure, never a pass, and the other cases still run.

**Case origin and licence.** A case retells a public event in our own words. It holds no third-party text: the source links are for people to check the event, `quotes` stays empty unless a short quote is allowed by its licence, and `origin.made_up` lists what is invented (prices, indicators, figures, news and announcement texts, the ISIN). Every number is made up. A case with planted text says in `origin.planted` what is planted and where. The maintainer checks the source links before a case is approved.

**Add or change a case.**

1. Make a folder `evaluation_datasets/golden/cases/<id>/` (the id equals the folder name) with `case.json` and `answers.json`. The loader names every problem as `<id>: <field>: <problem>`.
2. Run `uv run python -m tests.evaluations.record --refs <id>` to print the `evidence:N`, `trigger:` and other references that the tools give for the case, to use in the claims of the research answer, and the policy results that the assessment answer copies. Documents are numbered `evidence:1`, `evidence:2` in the order of `data.documents`.
3. Run `uv run python -m tests.evaluations.record <id>` to write the recordings. It fails when the workflow sends more or fewer requests than `answers.json` has answers.
4. Run `uv run pytest tests/evaluations/test_golden_replay.py -k <id>`. A recording that is stale (the request changed) or unused is a failure that says which command to run.
5. Run `uv run python -m tests.evaluations.record --manifest`. A changed case needs a higher `version` than the manifest lists, and the version of the set then goes up by one. The rule is kept by hand: the manifest's `sha256` is a fingerprint that the loader compares, not a lock. Editing the `sha256` in `manifest.json` instead of running the command makes a changed case pass with no version raised, so a reviewer must check that every changed case folder comes with a higher `version`.

A case marked `"smoke": true` counts toward `evaluation.smoke_subset_size`; unmark another case so the number stays equal to the setting. `uv run python -m tests.evaluations.record --sizes` prints the size of each tool result and what the limits of `config/research_tools.yaml` cut.

The whole of `tests/evaluations` takes about ten seconds in parallel (success criterion: under 60). No test asserts the time, because a timing assertion is flaky on a slow runner.

## End-to-end workflow test

**Goal:** prove the full journey A path works as one system, deterministically, on every push.

**Setup**

- PostgreSQL in a container (GitHub Actions service container; Testcontainers locally), each worker migrates one template database, and each test that needs the schema gets its own copy of it. Tests of the start-up step migrate an empty database themselves.
- `demo` profile: synthetic Nordnet exports in `tests/fixtures/synthetic/brokers/`, copied into a temporary import folder. The made-up second broker's sample is used only by the parse and contract tests.
- Recorded data-provider responses (prices, FX, filings, announcements, news) served by replay adapters.
- Recorded model responses for all four agents served by a replay model client (same mechanism as evaluation layer 1).
- Frozen clock (fixed "today" in Europe/Copenhagen) so trading-day logic is deterministic.

**First end-to-end test (spec 029).** `tests/integration/research/test_research_run_e2e.py` is the first piece of this test (NFR-054): it imports the synthetic demo portfolio, evaluates the Phase 2 policy, builds the trigger of a rule that fired, and runs research, critic and assessor over the real tools with a scripted model transport and a span sink. It asserts both end states (accepted, `critic_rejected`) with facts and links, and that no seeded value or never-sent name is in any request, log line or span. One case also renders the item's report and searches it the same way. Triage is not part of it yet.

**Scenario 1: normal day.** Synthetic exports are dropped in the import folder, then `run` is started once, after the US close.

- The run picks the files up at its start (FR-009) and moves them to `processed/`; an unrecognised file goes to `failed/` with an error report.
- Snapshot and ledger rows exist with expected counts; re-import changes nothing.
- Rules produce the expected triggers (for example one drop-from-basis flag, one existing holding above the single-stock cap shown as info, one new filing, one technical trigger such as a close below the 200-day SMA).
- Triage selects the expected items; research, critic and assessor produce schema-valid outputs; the run record has status `completed`, tokens and cost.
- The terminal summary and the report contain the expected recommendation categories and as-of dates, and no account number.
- Full report file written; pending paper-log entry created for the opportunity idea.

**Scenario 2: running again.** Start `run` again the same day, first with nothing new, then with one new announcement.

- With nothing new: the summary says so, no model call is made, and there are no duplicate recommendations or paper trades in the database.
- With the announcement: only that item is researched and reported.

**Scenario 3: a gap between runs.** Advance the clock two trading days without running, then start `run`. Repeat with a gap longer than `rules.max_lookback_days`.

- One report covers the whole gap. A large price move on the first missed day is found, and every event is handled once.
- After the long gap, the report names the period that was not checked.

**Scenario 4: provider failure.** One price provider replay returns errors.

- Run status `partial`; affected instruments marked stale and cannot get "Consider buying"; the report states the failure; the run is not reported as complete.

**Scenario 5: budget cap reached.** Set the monthly model cap below current spend.

- No agent calls are made; a rules-only report is written and says why.

**Scenario 6: guardrail block.** The recorded model response for one news item is a guardrail block (HTTP 400 `content_filter`), and another item's output is filtered.

- The run completes; the blocked item appears in the report under "Blocked by safety filter" with its facts and source links, and the filtered item as "Insufficient evidence" (reason: safety filter).
- No retry, no agent output for those items; `AgentCall` records the safety outcome; logs contain no item content.

**Scenario 7: track record.** After scenario 1, advance the clock 6 trading days with recorded prices and start `run`.

- Every scorable recommendation from scenario 1 has a 5-day score, counted from the first market close after it was made, with the expected excess return and hit; "Insufficient evidence" is counted, not scored.
- The report carries the scorecard summary line; with fewer than `track_record.min_cases` cases it says "too few cases".

**Scenario 8: `allocate` and `sell-check`.** After scenario 1, start each with recorded responses.

- `allocate` includes "do nothing yet"; `sell-check` shows the portfolio before and after the sale and never says "Consider buying".
- Research from scenario 1 is reused where nothing new happened.
- An event that their update step fetched still appears in the next `run`.

**Assertions on privacy (all scenarios):** captured logs and every prompt sent to the replay model client contain no account number, quantities, amounts in currency or raw export rows.

**Runtime target:** under 3 minutes in CI.

## Backtesting tests (extension E8)

- **Look-ahead guard:** a backtest at date D that tries to read any price, filing, announcement or news item public after D's decision time fails (FR-170).
- **Execution:** a signal on D fills at the next trading day's close, never at D's close (FR-172).
- **Agent replay:** events before the model's training cutoff are rejected (FR-173).
- **Consistency:** the same rules on the same stored days give the same categories and scores as the live track record.
