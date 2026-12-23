# Logs and traces

Back to the [README](../../README.md).

## Logs


Every command writes its logs to standard error, one JSON object per line. They never contain amounts, holdings, account numbers, error messages or command arguments, so you can share them. All lines of one command have the same `run_id`.

To see fewer lines, set `AIR_LOGGING__LEVEL=WARNING` in `.env`. The first line, with the settings hash and version, is always written. To hide everything on standard error, including error messages, add `2>$null` in PowerShell or `2>/dev/null` in bash:

```powershell
uv run agentic-investment-research config show 2>$null
```

The portfolio valuation in `status` writes one `portfolio_valued` line, with four counts and nothing else: `accounts`, `holdings`, `unavailable` and `stale`. The command's span carries the same counts. A valuation that fails writes `unexpected_error` with the error type only, and `status` still exits as before.

The returns in `status` write one `returns_computed` line with `periods`, `computed` and `unavailable`, and one more per reason with `reason` and `unavailable`: never an instrument, date, amount or return. An update that had a year of exchange rates due writes one `rate_history_updated` line with the provider and the counts `fetched` and `failed`.

## Tracing

Tracing is off by default. Turn it on in `.env`:

```text
AIR_LOGGING__TRACING={exporter: console}
```

| Exporter | Where the trace of a command goes |
| --- | --- |
| `none` | Nowhere |
| `console` | Standard error, as one line of JSON |
| `otlp` | The OpenTelemetry receiver at `otlp_endpoint`, by default `http://localhost:4318/v1/traces` |

If the receiver does not answer within `otlp_timeout_seconds`, the command logs `trace_export_failed` and its result stays the same. `OTEL_*` variables have no effect.

## Trace viewer

The Aspire Dashboard shows traces in your browser. A plain `docker compose up` does not start it. Start it with:

```shell
docker compose up -d aspire-dashboard
```

Then open `http://localhost:18888`. It has no sign-in, because only your own machine can connect to it, and traces contain only the allowed log fields.

| Send traces from | How |
| --- | --- |
| Your machine | `AIR_LOGGING__TRACING={exporter: otlp}` in `.env`. The default `otlp_endpoint` reaches the dashboard |
| The app container | `docker compose run --rm -e "AIR_LOGGING__TRACING={exporter: otlp, otlp_endpoint: 'http://aspire-dashboard:18890/v1/traces'}" app health` |

If port 18888 or 4318 is already in use, Docker Compose says so. Choose others in `.env`, such as `DASHBOARD_PORT=18889` for the page and `DASHBOARD_OTLP_PORT=4319` for the traces, and use that port in `otlp_endpoint` on your machine. Stop the dashboard with `docker compose stop aspire-dashboard`.
