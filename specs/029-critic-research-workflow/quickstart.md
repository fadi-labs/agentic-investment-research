# Quickstart: validating the critic loop and research workflow

Agents run only the fast checks and single test files by path. `tests/integration` needs Docker and runs in CI. No step here uses the database of the installation, `data/` or `.env`.

## Prerequisites

- `uv sync`
- Docker, only for the integration test

## 1. The decision rule and the schema (no framework, no I/O)

```text
uv run pytest tests/unit/test_critic_loop.py tests/contract/test_critique_schema.py tests/unit/test_critic_instructions.py
```

Expect: every verdict, round and limit (including a limit of 0) gives the step in [contracts/workflow.md](contracts/workflow.md); the critic schema is strict-compatible; one changed word of the instructions changes the hash.

## 2. The critic agent and its input

```text
uv run pytest tests/unit/test_critic_input.py tests/unit/test_critic_agent.py tests/unit/test_research_review_note.py
```

Expect: the four seeded issue types reach the result; an invalid, refused, truncated, filtered or blocked critic answer ends as in the matrix; the review note is a marked document and a revised result is fully checked.

## 3. The workflow and the end states

```text
uv run pytest tests/unit/test_item_facts.py tests/unit/test_item_results.py tests/unit/test_research_run.py
```

Expect: accept; revise then accept; revise twice ending `critic_rejected`; reject; a block of one item with the others running; a filtered output; the budget cap ending the rest with facts and links; an unexpected error ending one item as `workflow_failed`; equal results on a second replay; at most `max_critic_rounds + 1` runs of each agent.

## 4. Spans and fields

```text
uv run pytest tests/unit/test_run_spans.py tests/unit/test_log_fields_extended.py
```

Expect: one tree (`workflow`, `item`, step, `agent_call`, `tool_call`) under the command span; every span ended on every end; only table fields; bad values left out; no framework span exported; no seeded value in any span or line.

## 5. The first end-to-end test (CI, or a single file by path when the change touches it)

```text
uv run pytest tests/integration/test_research_run_e2e.py
```

Expect: the synthetic demo portfolio is imported into a throwaway PostgreSQL container; a Phase 2 rule result becomes a trigger; the item ends Accepted on one recording set and Insufficient evidence (`critic_rejected`) on another, each with facts and links; no seeded value in any captured prompt, log line or span; no network call and no live model.

## 6. The whole fast set

```text
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run lint-imports
uv run python scripts/check_broker_signatures.py
uv run pytest --ignore=tests/integration -n auto
```

`lint-imports` must show the new domain modules stdlib only, and the framework imported in `orchestration/research_run/framework.py` alone.
