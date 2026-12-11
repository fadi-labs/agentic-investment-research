# Data and database access

IMPORTANT: coding agents never access the real data or the database. This applies to every checkout and worktree, and to sub-agents.

- Never read, list, search, copy, change or delete anything in `data/`.
- Never connect to the database: no `psql` or other client, no SQL, no `docker exec` or `docker compose exec` into `postgres`, no reading, dumping or removing its volume (`docker compose down --volumes`).
- Never read `.env` or `.env.*`, which hold the database password. `.env.example` is fine.
- Never run the app or the Compose stack against them, including `health`. Ask the maintainer to run the command and to share only output without real data.
- Allowed: the tests, which start their own throwaway database and use synthetic data.

If a task cannot be done without this access, stop and say so.
