"""Sign-in to Foundry with the credential chain of `models.auth.credential_chain`.

The chain runs in the configured order (ADR-0015, ADR-0019). Each credential is wrapped
so the code knows which one answered. A token is held in memory only, and never appears
in an exception message, a `repr` or a log: a failure carries one cause from a fixed
list, chosen from the credential's error text, which is not kept or shown.
"""

import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any, Protocol

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.models.model_calls import (
    CLI_MISSING,
    LOGIN_EXPIRED,
    NO_ACCESS,
    NOT_SIGNED_IN,
    TOKEN_TIMEOUT,
    UNKNOWN_CAUSE,
    TokenResult,
)
from agentic_investment_research.application.settings.settings_models import (
    ModelsSettings,
)

if TYPE_CHECKING:
    from azure.core.credentials import AccessToken

# The credentials a chain may name, in the order of `models.auth.credential_chain`
AZURE_CLI = "azure_cli"  # not a setting: the name of a credential
ENVIRONMENT = "environment"  # not a setting: the name of a credential
# Cached tokens are renewed this long before they expire
_RENEW_BEFORE = timedelta(minutes=5)  # not a setting: a technical margin

# The text markers of azure-identity 1.27.1 and Microsoft Entra error codes, in the
# order they are tried (research, "Spike results")
_MARKERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (CLI_MISSING, ("azure cli not found", "'az' is not recognized")),
    (
        LOGIN_EXPIRED,
        ("aadsts70043", "aadsts700082", "aadsts50173", "has expired", "expired"),
    ),
    (NOT_SIGNED_IN, ("az login", "no account", "not logged in")),
    (
        NO_ACCESS,
        (
            "aadsts65001",
            "aadsts50020",
            "aadsts500011",
            "aadsts700016",
            "authorizationfailed",
            "does not have access",
        ),
    ),
)


class TokenFailed(Exception):
    """No credential gave a token. The message is the cause and nothing else."""

    def __init__(self, cause: str) -> None:
        super().__init__(f"no token: {cause}")
        self.cause = cause


class Credential(Protocol):
    def get_token(self, *scopes: str, **kwargs: Any) -> "AccessToken": ...


@dataclass(frozen=True)
class NamedCredential:
    name: str
    credential: Credential


class LazyCredential:
    """Builds a credential on first use. A certificate that cannot be read makes this
    credential unavailable, so the chain goes on to the next one."""

    def __init__(self, build: Callable[[], Credential]) -> None:
        self._build = build
        self._credential: Credential | None = None

    def get_token(self, *scopes: str, **kwargs: Any) -> "AccessToken":
        if self._credential is None:
            from azure.identity import (  # slow, so imported here
                CredentialUnavailableError,
            )

            try:
                self._credential = self._build()
            except Exception:
                raise CredentialUnavailableError(
                    "the certificate of the environment credential cannot be used"
                ) from None
        return self._credential.get_token(*scopes, **kwargs)


def cause_of(error: BaseException) -> str:
    """The cause for an error of the chain. Only the text is read, and it is dropped."""
    text = str(error).lower()
    for cause, markers in _MARKERS:
        if any(marker in text for marker in markers):
            return cause
    return UNKNOWN_CAUSE


@dataclass
class _Cached:
    token: str = field(repr=False)
    expires_at: datetime


class _Answers:
    """Which credential answered last."""

    def __init__(self) -> None:
        self.name: str | None = None


class _Named:
    """A credential that tells the chain's owner when it answered."""

    def __init__(self, named: NamedCredential, answers: _Answers) -> None:
        self._named = named
        self._answers = answers

    def get_token(self, *scopes: str, **kwargs: Any) -> "AccessToken":
        token = self._named.credential.get_token(*scopes, **kwargs)
        self._answers.name = self._named.name
        return token


class TokenSource:
    """Gives a bearer token for the Foundry scope, and the name of the credential."""

    def __init__(
        self, credentials: Sequence[NamedCredential], scope: str, clock: Clock
    ) -> None:
        self._scope = scope
        self._clock = clock
        self._answers = _Answers()
        self._cached: _Cached | None = None
        self._lock = threading.Lock()
        self._names = tuple(named.name for named in credentials)
        self._chain: Credential | None = None
        if credentials:
            from azure.identity import (
                ChainedTokenCredential,
            )

            # The chain logs a warning with the text of every credential's error,
            # which can hold account details: the cause is all that is ever shown
            logging.getLogger("azure.identity").setLevel(logging.CRITICAL + 1)
            wrapped: list[Any] = [_Named(named, self._answers) for named in credentials]
            self._chain = ChainedTokenCredential(*wrapped)

    def __repr__(self) -> str:
        return f"TokenSource(credentials={list(self._names)})"

    @property
    def answered_by(self) -> str | None:
        return self._answers.name

    def bearer(self) -> str:
        """A token, from the cache while it is valid. Raises `TokenFailed`."""
        with self._lock:
            now = self._clock.now()
            if self._cached is not None and now < self._cached.expires_at:
                return self._cached.token
            token = self._fetch()
            expires = datetime.fromtimestamp(token.expires_on, UTC) - _RENEW_BEFORE
            self._cached = _Cached(token.token, expires)
            return token.token

    def refresh(self) -> None:
        """Drop the cached token, so the next call gets a fresh one."""
        with self._lock:
            self._cached = None

    def _fetch(self) -> "AccessToken":
        if self._chain is None:
            raise TokenFailed(NOT_SIGNED_IN)
        try:
            return self._chain.get_token(self._scope)
        except Exception as error:
            raise TokenFailed(cause_of(error)) from None


def build_token_source(models: ModelsSettings, clock: Clock) -> TokenSource:
    """The credentials of `models.auth.credential_chain`, in order.

    `environment` needs `models.client_id`, `models.tenant_id` and
    `models.certificate_path`, and is left out when any is not set (ADR-0019).
    """
    from azure.identity import (
        AzureCliCredential,
        CertificateCredential,
    )

    credentials: list[NamedCredential] = []
    for name in models.auth.credential_chain:
        if name == AZURE_CLI:
            credentials.append(NamedCredential(name, AzureCliCredential()))
        elif (
            name == ENVIRONMENT
            and models.tenant_id is not None
            and models.client_id is not None
            and models.certificate_path is not None
        ):
            tenant = models.tenant_id.get_secret_value()
            client = models.client_id.get_secret_value()
            certificate = models.certificate_path.get_secret_value()
            credentials.append(
                NamedCredential(
                    name,
                    LazyCredential(
                        partial(CertificateCredential, tenant, client, certificate)
                    ),
                )
            )
    return TokenSource(credentials, models.auth.token_scope, clock)


class EntraTokenCheck:
    """The `TokenCheck` of `health`: run the chain in a worker thread, within a limit."""

    def __init__(self, source: TokenSource, timeout_seconds: float) -> None:
        self._source = source
        self._timeout = timeout_seconds

    def acquire(self) -> TokenResult:
        outcome: list[TokenResult] = []

        def work() -> None:
            self._source.refresh()
            try:
                self._source.bearer()
            except TokenFailed as failed:
                outcome.append(TokenResult(False, cause=failed.cause))
            except Exception:  # noqa: BLE001 - its text may hold account details
                outcome.append(TokenResult(False, cause=UNKNOWN_CAUSE))
            else:
                outcome.append(TokenResult(True, via=self._source.answered_by))

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        thread.join(self._timeout)
        if thread.is_alive() or not outcome:
            return TokenResult(False, cause=TOKEN_TIMEOUT)
        return outcome[0]
