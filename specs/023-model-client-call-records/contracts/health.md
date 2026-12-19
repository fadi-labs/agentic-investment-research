# Contract: the `foundry` line of `health`

`foundry_check(models, token_check, profile)` in `application/health.py`. The line is built from fixed texts and variable names only.

| State | Status | Detail |
| --- | --- | --- |
| Endpoint not set | `not configured` | `AIR_MODELS__ENDPOINT` (unchanged) |
| Chain needs identity values that are missing | `not configured` | the variable names (unchanged) |
| Profile uses recordings (`demo` and `test`) | `not needed` | `recorded responses, no sign-in` |
| Token acquired | `ok` | `signed in through azure_cli` (the credential that answered) |
| No token | `failed` | the cause, below |

`CheckStatus` gains no value other than the existing `ok`, `failed` and `not needed`. The old `configured, not checked` is no longer returned by `health`; it stays valid for callers that pass no `TokenCheck`.

## Causes of `failed`

| Cause | Detail text |
| --- | --- |
| `not_signed_in` | `not signed in; run az login` |
| `cli_missing` | `the Azure CLI is not installed or not on the path` |
| `login_expired` | `the az login has expired; run az login again` |
| `no_access` | `signed in, but the account has no access to the Foundry scope; check the role (Cognitive Services User) and the tenant` |
| `timeout` | `no answer within <n> seconds` |
| `unknown` | `sign-in failed; run az login, then health again` |

No token, expiry, claim, tenant or account name is ever in the line. Other lines of `health` are produced as before; an exception in this step becomes `failed` on this line only and never hides the others.

## Port

```python
class TokenCheck(Protocol):
    def acquire(self) -> TokenResult: ...  # ok, via (credential name), cause
```

The implementation runs the chain with `get_token(models.auth.token_scope)` in a worker thread and waits at most `models.token_check_timeout_seconds`.

## Tests

`test_token_check.py`: a fake credential per cause, the first credential answering, none answering, a slow credential; the line holds no token. `test_health.py`: the line for each state, and the other lines unchanged when this step fails. The real run is the maintainer's (US 7).
