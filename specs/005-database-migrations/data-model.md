# Data model: Database and migrations

There are no business tables.

## `DatabaseSettings`

| Field | Type | Rule |
| --- | --- | --- |
| `host` | text | One or more letters, digits, `.`, `-`, `_` and `:` |
| `port` | whole number | 1 to 65535 |
| `name` | text | `[a-z][a-z0-9_]{0,62}`. Ends in `_demo` in the `demo` profile, and only there |
| `connect_timeout_seconds` | whole number | 1 or more |
| `migration_timeout_seconds` | whole number | 1 or more |
| `user`, `password` | secret or null | Environment-only |

Defaults are in [spec.md](spec.md). `SETTINGS_VERSION` goes from 4 to 5.

## Migrations

| Id | Content |
| --- | --- |
| `0001` | Baseline, empty |

Ids are four digits, in order. Alembic keeps the current id in its own table, `alembic_version`.

## Database states

| State | What the start-up step does |
| --- | --- |
| Missing | Creates it, then applies every migration |
| Empty or behind | Applies the missing migrations, all or none |
| Up to date | Nothing |
| Unknown migration | Stops, changes nothing |

A database that was just created stays, empty, if its migrations fail.
