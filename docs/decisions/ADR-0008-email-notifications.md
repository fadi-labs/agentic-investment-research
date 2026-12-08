# ADR-0008: Email as the first notification channel

- Status: Superseded by ADR-0018 (2026-12-08). Accepted 2026-12-04
- Decision: SMTP via a user-supplied mail account (any provider, no paid service required) behind a `Notifier` port. Daily digest plus immediate alerts for major holding events, capped per week. Channel, recipients, alert rules and caps are settings.
- Consequences: Zero cost. Other channels (Telegram, Slack) can be added as adapters.
