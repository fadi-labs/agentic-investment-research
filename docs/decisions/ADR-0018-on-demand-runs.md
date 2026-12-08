# ADR-0018: On-demand runs instead of a schedule and email

- Status: Accepted (2026-12-08). Supersedes ADR-0007 and ADR-0008. Amends ADR-0002, ADR-0009, ADR-0011, ADR-0012 and ADR-0013.
- Context: The first design ran every evening and sent a digest and alerts by email. The user checks their portfolio daily anyway, and needs the research most when about to buy or sell. A scheduler, a mail account, alert rules and catch-up runs add work and settings without helping that moment.

## Decision

- **The user starts every run.** There is no scheduler, background process, email, alert or file watcher. Results are a summary in the terminal and a local report.
- **Three commands, one update step.** `run` (what changed), `allocate` (where to invest) and `sell-check` (whether to sell) first import new broker files and fetch what is new since the last update, at most `rules.max_lookback_days` back (FR-085).
- **Events, not dates, prevent duplicates.** `run` can be used several times a day and handles each event once (FR-086).
- **Scores start at the first market close after the recommendation.** A run can start hours after news broke. Scoring from the previous close would credit the system with a move that had already happened. Paper trades use the same close as their entry.
- **Backups happen on use:** once on each day the database is used, before the first update.

## Alternatives considered

- **Keep the schedule and email as an option:** keeps all the code, settings and tests for something the user does not need.
- **A background command that only collects data:** would avoid gaps in news and announcements. Left out because the user runs the app almost daily. It can be added later, because the update step is separate.
- **Use a cloud chat agent instead:** good for open questions, but its calculations, rule checks and past advice are not consistent or measured. It is now the baseline to beat (brd/01).

## Consequences

- Phase 5 is smaller. The settings areas `schedule` and `notifications` and the SMTP credentials are gone (settings version 4).
- Nothing warns the user between runs.
- After a long gap, some news and announcements can be missing. Reports name the period that was not fully checked.
- The track record covers only the days the user ran the app, so it grows more slowly and is not a sample of all days.
- `allocate` and `sell-check` use the same model budget as `run`, so they reuse recent research (FR-059).
