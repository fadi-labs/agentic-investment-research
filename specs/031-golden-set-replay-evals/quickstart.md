# Quickstart: check the golden set

Needs `uv sync`. No Docker, network or Azure sign-in.

| Step | Command | Expected |
| --- | --- | --- |
| Run the golden set | `uv run pytest tests/evaluations` | All pass, one test per case, within 60 seconds |
| Stale recordings | Change a word in the research instructions and run again | Every case fails and names the command to record. Undo the change |
| Broken expectation | Change `expect.result` in one `case.json` and run again | That case fails on `expectation`; the manifest test fails too. Undo the change |
| Add a case | Follow `docs/architecture/test-strategy.md` | Picked up without code change |

Formats: [contracts/case-format.md](contracts/case-format.md). Checks: [contracts/checks.md](contracts/checks.md).
