# Data model: Replay clients and frozen clock

Nothing is stored in the database. The entities below are in-memory types and files. Fields and messages: [contracts/ports.md](contracts/ports.md) and [contracts/recording-format.md](contracts/recording-format.md).

## Recording (file)

| Field | Rule |
| --- | --- |
| `format` | `1` |
| `synthetic` | `true` (REQ-010) |
| `kind` | `provider` or `model`, matching the client |
| `request` | A `ProviderRequest` or `ModelRequest`, with no credential fields (REQ-010) |
| `responses` | One or more `RecordedResponse` |
| Source file | Kept in memory for error messages |

Rules: requests are unique within a folder (REQ-003). Loading checks every file before any is used.

## RecordedResponse

Either an HTTP response (`status` 100 to 599, `headers`, body text) or a timeout. It becomes a `Response` or a raised `TransportTimeout` (REQ-005).

## Replay state, per client

| Field | Meaning |
| --- | --- |
| Recordings by canonical request | Built when the client is created |
| Next position per recording | Starts at 0. Only moves for recordings with more than one response |
| Received requests | Every request passed to `send`, in order (REQ-006) |

State changes per recording with a sequence of n responses:

```text
position 0 --send--> serve responses[0], position 1
...
position n-1 --send--> serve responses[n-1], position n
position n --send--> RecordingUsedUp (position stays n)
```

A recording with one response never moves.

## Clock

| Type | State | Changes |
| --- | --- | --- |
| `SystemClock` | None | None |
| `FrozenClock` | One instant, in UTC | `set(at)` replaces it. `advance(by)` adds `by` (0 or more) |

## Network guard attempt (tests only)

| Field | Meaning |
| --- | --- |
| Event | The audit event, such as `socket.connect` or `socket.getaddrinfo` |
| Host and port | As passed. A Unix socket path is never an attempt |
| Process | The test process (in memory) or a child (one line in the report file) |
