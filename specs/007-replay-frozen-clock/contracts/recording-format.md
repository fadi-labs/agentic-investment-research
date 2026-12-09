# Contract: recording format, version 1

This is the format both replay clients read (REQ-002). The implementer copies it to `docs/architecture/recordings.md`, which `test-strategy.md` links. That copy is the one later phases maintain.

## Files

- One recording per file, UTF-8 JSON, extension `.json`.
- A replay client is given one folder and loads every file under it, sub-folders included. Any other file type in that folder is refused.
- The fixtures in this repository live under `tests/fixtures/synthetic/recordings/`, with `providers/` and `models/` as separate folders.

## Top level

| Key | Required | Value |
| --- | --- | --- |
| `format` | yes | `1` |
| `synthetic` | yes | `true`. Anything else, or a missing key, is refused |
| `kind` | yes | `"provider"` or `"model"`. The provider client refuses `model` files and the other way round |
| `description` | no | Text for people. Not used for matching |
| `request` | yes | See below, by kind |
| `responses` | yes | A list with at least one response. One response answers every time; more than one are served once each, in order |

Any other key is refused, at every level except inside `request.body`, `request.json` and a response's `json`.

## Request, `kind: provider`

| Key | Required | Value |
| --- | --- | --- |
| `provider` | yes | Provider name as in `providers.yaml`, for example `twelvedata` |
| `method` | yes | `GET` or `POST` |
| `path` | yes | Path on the provider's base address, starting with `/`, without `?` or `#`. Query parameters go in `parameters` |
| `parameters` | no | Object of text to text. Default `{}`. Order does not matter |
| `body` | no | Request body as text. Default none |

## Request, `kind: model`

| Key | Required | Value |
| --- | --- | --- |
| `deployment` | yes | Foundry deployment name |
| `json` | yes | The Responses API request body as a JSON object |

## Response

Either:

| Key | Required | Value |
| --- | --- | --- |
| `status` | yes | HTTP status, 100 to 599 |
| `headers` | no | Object of text to text. Default `{}` |
| `body` | one of `body` and `json` | Text, returned exactly as written |
| `json` | one of `body` and `json` | Any JSON value, returned as compact JSON text (no spaces, keys in the order written, non-ASCII kept) |

or `{"timeout": true}`, and no other key. The client raises `TransportTimeout` at once.

## Matching

A request matches a recording when their canonical forms are equal. The canonical form is the request as JSON with sorted keys, no spaces and non-ASCII kept. For a provider request, `parameters` defaults to `{}` and `body` to `null`. Credentials are not part of a request (R2), so they are never compared.

Fingerprint: the first 12 hexadecimal digits of the SHA-256 of the canonical form.

## Refused when loading

Loading is all or nothing: one bad file refuses the folder. Each message names the file.

| Problem | Message (the file path comes first) |
| --- | --- |
| Not valid JSON, or not UTF-8 | `not valid JSON: <parser message without content>` |
| `format` missing or not `1` | `unknown recording format <value>; this version reads format 1` |
| `synthetic` not `true` | `not marked synthetic: recordings must be made up ("synthetic": true)` |
| Wrong `kind` for this client | `is a <kind> recording; this client replays <kind> recordings` |
| Missing, unknown or wrongly typed key | `<key path>: <problem>` |
| Empty `responses` | `responses: at least one response is needed` |
| A response with both or neither of `body` and `json`, or `timeout` with other keys | `responses[<n>]: <problem>` |
| A credential field (research R13) | `<key path>: credentials must not be recorded` |
| Two files with the same request | `<file>: same request as <other file>` |
| A file that is not `.json` | `not a recording file; only .json files are allowed here` |
| `request.path` with `?` or `#` | `request.path: put query parameters in "parameters", not in the path` |

## Errors when replaying

| Error | When | Message |
| --- | --- | --- |
| `NoRecording` | No recording matches | `no recording for <provider> <method> <path>` or `no recording for model deployment <name>`, then `(request <fingerprint>)` |
| `RecordingUsedUp` | A sequence is used up | `recording <file> has <n> responses and all were used` |
| `TransportTimeout` | A `{"timeout": true}` response | `<provider or deployment> timed out (recorded)` |

No message holds a request body, parameter value, prompt or response content. The provider path is shown, because without it a missing recording is hard to find; it may contain an instrument code, such as `/eod/SYNTH.CO`, but never a query string or a credential. If a request sent at replay time has `?` or `#` in its path, the message shows the path only up to that character, followed by `(query removed)`.

## Example: a provider success

```json
{
  "format": 1,
  "synthetic": true,
  "kind": "provider",
  "description": "Made-up daily closes for the made-up ticker SYNTH",
  "request": {
    "provider": "twelvedata",
    "method": "GET",
    "path": "/time_series",
    "parameters": {"symbol": "SYNTH", "interval": "1day", "outputsize": "2"}
  },
  "responses": [
    {
      "status": 200,
      "headers": {"content-type": "application/json"},
      "json": {"meta": {"symbol": "SYNTH"}, "values": [{"datetime": "2026-06-12", "close": "101.25"}]}
    }
  ]
}
```

## Example: a model timeout, then a success

```json
{
  "format": 1,
  "synthetic": true,
  "kind": "model",
  "request": {
    "deployment": "gpt-5-mini",
    "json": {"model": "gpt-5-mini", "store": false, "input": "Summarise the made-up event E1."}
  },
  "responses": [
    {"timeout": true},
    {"status": 200, "json": {"id": "resp_synthetic_1", "status": "completed", "output": []}}
  ]
}
```
