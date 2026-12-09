# Quickstart: check the slice

Run from the repository root on a clone with `uv sync` done. Docker must be running for the full suite, as for slice 6.

## 1. All checks

```text
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run lint-imports
uv run pytest -n auto
```

Expected: all pass. The full suite now runs with the network guard on, which proves no existing test reaches the network (US5.7).

## 2. The slice's tests on their own

```text
uv run pytest tests/unit/test_replay.py tests/unit/test_recordings.py tests/unit/test_clock.py tests/unit/test_clock_reads.py tests/unit/test_network_guard.py
```

Expected: all pass. They cover US1 to US6.

## 3. See the guard stop a test

Save this as a scratch file in a temporary folder outside the repository, then run it with the guard plugin from the repository root:

```python
import socket


def test_reaches_out() -> None:
    try:
        socket.create_connection(("192.0.2.1", 443), timeout=1)
    except Exception:
        pass
```

```text
uv run python -m pytest -p tests.network_guard.plugin <temp folder>/test_scratch.py
```

Expected: the test fails with `external network connection blocked: 192.0.2.1:443 (socket.getaddrinfo)` although the error was caught. 192.0.2.1 is a documentation address that is never routed, so nothing is sent even if the guard is broken.

## 4. Replay a recording by hand

```text
uv run python -c "from pathlib import Path; from agentic_investment_research.infrastructure.replay import ReplayModelTransport as R; from agentic_investment_research.application.transport import ModelRequest as M; c = R(Path('tests/fixtures/synthetic/recordings/models')); print(c.send(M('gpt-5-mini', {'model': 'gpt-5-mini', 'store': False, 'input': 'nothing recorded'})))"
```

Expected: `NoRecording: no recording for model deployment gpt-5-mini (request <12 hex digits>)`, with no prompt text and no connection.

## 5. Documentation

- `docs/architecture/recordings.md` exists and matches [contracts/recording-format.md](contracts/recording-format.md).
- `docs/architecture/test-strategy.md` describes the network guard and links the recording format.
