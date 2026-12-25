# Recording format, version 1

The replay clients answer provider and model requests from recordings instead of the network (NFR-050, NFR-054, ADR-0010). Both read this one format. Provider and model recordings differ only in what the request and the response contain. This file is the maintained copy of the format; the test strategy is in [test-strategy.md](test-strategy.md).

The code is in `src/agentic_investment_research/infrastructure/replay/`: `ReplayProviderTransport` and `ReplayModelTransport`, which implement the `ProviderTransport` and `ModelTransport` ports in `application/transport.py`.

## Files

- One recording per file, UTF-8 JSON, extension `.json`.
- A replay client is given one folder and loads every file under it, sub-folders included. Any other file type in that folder is refused.
- The fixtures in this repository live under `tests/fixtures/synthetic/recordings/`, with `providers/` and `models/` as separate folders.
- A scenario that needs its own answer to a request that another scenario answers differently has its own sub-folder, such as `providers/twelvedata/price-ok/`, and its own replay client, because one client refuses two files with the same request. The tests that check the fixtures load each folder that holds files on its own, with the client of its kind (`tests/support/recordings_files.py`).
- Every recording is made up. None is copied from a live response ([ADR-0023](../decisions/ADR-0023-hand-written-recordings.md)), and none holds real portfolio data or a credential. The recordings in `tests/fixtures/synthetic/recordings/` are written by hand. The golden-set recordings live next to their case, in `evaluation_datasets/golden/cases/<id>/recordings/`: the answers are written by hand in `answers.json` and `python -m tests.evaluations.record` generates the recordings from them by running the real workflow, so the request side matches the application exactly and a prompt change shows as a stale recording ([test-strategy.md](test-strategy.md), Golden set).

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
| `json` | yes | The Responses API request body as a JSON object (ADR-0014) |

## Response

Either:

| Key | Required | Value |
| --- | --- | --- |
| `status` | yes | HTTP status, 100 to 599 |
| `headers` | no | Object of text to text. Default `{}` |
| `body` | one of `body` and `json` | Text, returned exactly as written |
| `json` | one of `body` and `json` | Any JSON value, returned as compact JSON text (no spaces, keys in the order written, non-ASCII kept) |

or `{"timeout": true}`, and no other key. The client raises `TransportTimeout` at once.

An HTTP error status, such as 429, 500 or a guardrail block (HTTP 400 with error code `content_filter`, ADR-0012), is an ordinary response: the caller gets the status and body as the service would have sent them. A filtered output is an ordinary HTTP 200 response whose body has `"status": "incomplete"` and `"incomplete_details": {"reason": "content_filter"}`.

## Matching

A request matches a recording when their canonical forms are equal. The canonical form is the request as JSON with sorted keys, no spaces and non-ASCII kept. JSON number types are kept, so `1`, `1.0` and `true` differ, and list order matters. For a provider request, `parameters` defaults to `{}` and `body` to `null`. Credentials are not part of a request, so they are never compared: the real transports add them.

### Model requests and the framework

A model recording keeps the whole Responses body, as the framework builds it. The match is on `deployment` and the body without the fields of `FRAMEWORK_OWNED_FIELDS` (`infrastructure/models/request_shape.py`), removed on both sides: from the recorded body when the folder is loaded and from the incoming body when a call is matched. So a recording that still holds a listed field matches, and the fingerprint in errors is computed on the reduced form. The list holds only fields the framework adds for its own use that carry no meaning for the answer, each with a comment; it is empty for `agent-framework-openai` 1.19.1, and a test fails if `model`, `input`, `instructions`, `tools`, `text`, `store`, `reasoning` or `max_output_tokens` is ever added to it. A request with a top-level field that no recording of the deployment has gets a `NoRecording` message that also lists those field **names** (never values). The framework version is pinned in `uv.lock`, and `tests/unit/models/test_model_client.py` checks the exact field names of five representative bodies, so a framework update shows up there first. After an update: add a harmless new field to the list and to the expected names (no recording changes), or fix the client and update the affected recordings by hand (spec 023, `contracts/recording-match.md`).

Fingerprint: the first 12 hexadecimal digits of the SHA-256 of the canonical form. Errors show it instead of the request's content; compare it with the requests in the client's `received` list.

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
| A credential field | `<key path>: credentials must not be recorded` |
| Two files with the same request | `<file>: same request as <other file>` |
| A file that is not `.json` | `not a recording file; only .json files are allowed here` |
| `request.path` with `?` or `#` | `request.path: put query parameters in "parameters", not in the path` |

A credential field is any object key, header name or parameter name in the request or the responses that is, ignoring case, `-` and `_`, one of: `authorization`, `apikey`, `xapikey`, `apitoken`, `token`, `accesstoken`, `password`, `secret`, `clientsecret`, `certificate`, `ocpapimsubscriptionkey`, `cookie`, `setcookie`. A test also checks that no fixture holds a value from the test's fake secrets.

## Errors when replaying

| Error | When | Message |
| --- | --- | --- |
| `NoRecording` | No recording matches | `no recording for <provider> <method> <path>` or `no recording for model deployment <name>`, then `(request <fingerprint>)` |
| `RecordingUsedUp` | A sequence is used up | `recording <file> has <n> responses and all were used` |
| `TransportTimeout` | A `{"timeout": true}` response | `<provider or deployment> timed out (recorded)` |

No message holds a request body, parameter value, prompt or response content. The provider path is shown, because without it a missing recording is hard to find; it may contain an instrument code, such as `/eod/SYNTH.CO`, but never a query string or a credential. A query string or fragment in a request's path is cut from the message, which then shows the path up to the first `?` or `#`, followed by `(query removed)`; the fingerprint still covers the whole request. `NoRecording` and `RecordingUsedUp` derive from `ReplayError`, which is not an `OSError` or `TimeoutError`, so retry code never retries them. A missing recording never falls back to the network.

Each client keeps every request it received, in order, also those that failed, in its `received` property, so a test can check, for example, that no prompt holds a seeded account number. Each client keeps its own place in every sequence: a test that needs a fresh sequence creates a new client.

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
