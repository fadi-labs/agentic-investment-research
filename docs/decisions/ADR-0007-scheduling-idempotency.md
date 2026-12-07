# ADR-0007: Local scheduling with catch-up and idempotency

- Status: Accepted (2026-12-04)
- Decision: APScheduler in the app runs the daily workflow at the configured time (default 22:30 Europe/Copenhagen, after US close). On start-up the app checks for missed trading days (up to `max_catch_up_days`) and runs them once. Every run and notification has an idempotency key (run date, event id).
- Consequences: A host that sleeps or goes offline delays but never duplicates or skips reports.
