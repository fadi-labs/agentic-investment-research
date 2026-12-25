"""The credential chain and the token source (spec 023, T007; REQ-004, US1-AS4).

Fake credentials stand in for `azure-identity`'s: no test signs in or opens a
connection. Every token here is made up.
"""

import threading
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from azure.core.exceptions import ClientAuthenticationError
from azure.identity import CredentialUnavailableError

from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.models.credentials import (
    EntraTokenCheck,
    LazyCredential,
    NamedCredential,
    TokenFailed,
    TokenSource,
    build_token_source,
    cause_of,
)

SCOPE = "https://ai.azure.com/.default"
SECRET = "SEEDED-TOKEN-MARKER-9f3a"
NOW = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)


class FakeCredential:
    """Gives a token, or raises the error it was made with."""

    def __init__(
        self, token: str | None = None, error: Exception | None = None
    ) -> None:
        self.token = token
        self.error = error
        self.scopes: list[tuple[str, ...]] = []
        self.calls = 0

    def get_token(self, *scopes: str, **kwargs: Any) -> Any:
        self.calls += 1
        self.scopes.append(scopes)
        if self.error is not None:
            raise self.error
        assert self.token is not None
        return SimpleNamespace(
            token=self.token, expires_on=int((NOW + timedelta(hours=1)).timestamp())
        )


def source(
    *credentials: tuple[str, FakeCredential], clock: FrozenClock | None = None
) -> TokenSource:
    return TokenSource(
        [NamedCredential(name, credential) for name, credential in credentials],
        SCOPE,
        clock or FrozenClock(NOW),
    )


def test_the_first_credential_that_answers_wins_and_its_name_is_known() -> None:
    first = FakeCredential(error=CredentialUnavailableError("not here"))
    second = FakeCredential(SECRET)
    tokens = source(("environment", first), ("azure_cli", second))

    assert tokens.bearer() == SECRET
    assert tokens.answered_by == "azure_cli"
    assert first.calls == 1
    assert second.scopes == [(SCOPE,)]


def test_the_order_is_the_configured_one() -> None:
    first, second = FakeCredential("first"), FakeCredential("second")

    tokens = source(("azure_cli", first), ("environment", second))

    assert tokens.bearer() == "first"
    assert tokens.answered_by == "azure_cli"
    assert second.calls == 0


def test_a_token_is_reused_until_it_is_refreshed() -> None:
    credential = FakeCredential(SECRET)
    tokens = source(("azure_cli", credential))

    tokens.bearer()
    tokens.bearer()
    assert credential.calls == 1

    tokens.refresh()
    tokens.bearer()
    assert credential.calls == 2


def test_an_expiring_token_is_renewed() -> None:
    clock = FrozenClock(NOW)
    credential = FakeCredential(SECRET)
    tokens = source(("azure_cli", credential), clock=clock)
    tokens.bearer()

    clock.advance(timedelta(minutes=56))  # inside the margin before the expiry
    tokens.bearer()

    assert credential.calls == 2


def test_no_credential_means_the_cause_is_not_signed_in() -> None:
    with pytest.raises(TokenFailed) as failed:
        source().bearer()

    assert failed.value.cause == "not_signed_in"


@pytest.mark.parametrize(
    ("error", "cause"),
    [
        (CredentialUnavailableError("Azure CLI not found on path"), "cli_missing"),
        (
            CredentialUnavailableError("Please run 'az login' to set up an account"),
            "not_signed_in",
        ),
        (
            ClientAuthenticationError(
                "AADSTS70043: The refresh token has expired. Please run az login"
            ),
            "login_expired",
        ),
        (ClientAuthenticationError("AADSTS700082: expired"), "login_expired"),
        (ClientAuthenticationError("AADSTS65001: consent"), "no_access"),
        (ClientAuthenticationError("AuthorizationFailed for the scope"), "no_access"),
        (ClientAuthenticationError("something else entirely"), "unknown"),
    ],
)
def test_an_error_text_is_mapped_to_one_cause(error: Exception, cause: str) -> None:
    with pytest.raises(TokenFailed) as failed:
        source(("azure_cli", FakeCredential(error=error))).bearer()

    assert failed.value.cause == cause
    assert cause_of(error) == cause


def test_no_token_or_error_text_is_in_a_failure_or_a_repr() -> None:
    error = ClientAuthenticationError(f"AADSTS70043 {SECRET} user@example.invalid")
    tokens = source(
        ("azure_cli", FakeCredential(error=error)),
        ("environment", FakeCredential(SECRET)),
    )
    good = source(("azure_cli", FakeCredential(SECRET)))
    good.bearer()

    with pytest.raises(TokenFailed) as failed:
        source(("azure_cli", FakeCredential(error=error))).bearer()

    shown = [str(failed.value), repr(failed.value), repr(tokens), repr(good)]
    assert failed.value.__cause__ is None
    assert failed.value.__suppress_context__ is True
    for text in shown:
        assert SECRET not in text
        assert "example.invalid" not in text


def test_the_token_is_not_in_the_cache_repr() -> None:
    tokens = source(("azure_cli", FakeCredential(SECRET)))
    tokens.bearer()

    assert SECRET not in repr(vars(tokens))


def test_the_chain_of_the_settings_skips_an_environment_credential_without_values(
    documented: dict[str, dict[str, Any]],
) -> None:
    settings = Settings.model_validate(documented)

    tokens = build_token_source(settings.models, FrozenClock(NOW))

    assert repr(tokens) == "TokenSource(credentials=['azure_cli'])"


def test_the_chain_of_the_settings_keeps_the_configured_order(
    documented: dict[str, dict[str, Any]], tmp_path: Any
) -> None:
    documented["models"].update(
        {
            "tenant_id": "00000000-0000-0000-0000-000000000001",
            "client_id": "00000000-0000-0000-0000-000000000002",
            "certificate_path": str(tmp_path / "missing.pem"),
        }
    )
    settings = Settings.model_validate(documented)

    tokens = build_token_source(settings.models, FrozenClock(NOW))

    assert repr(tokens) == "TokenSource(credentials=['environment', 'azure_cli'])"
    assert "00000000" not in repr(tokens)


class Blocking:
    """A credential that waits on an event, so a test decides how long it is slow."""

    def __init__(self, release: threading.Event) -> None:
        self.release = release
        self.started = threading.Event()

    def get_token(self, *scopes: str, **kwargs: Any) -> Any:
        self.started.set()
        self.release.wait(5)
        return SimpleNamespace(
            token=SECRET, expires_on=int((NOW + timedelta(hours=1)).timestamp())
        )


def test_a_slow_credential_ends_the_token_check_within_the_limit() -> None:
    release = threading.Event()
    slow = Blocking(release)
    check = EntraTokenCheck(source(("azure_cli", slow)), 0.2)

    began = time.monotonic()
    try:
        result = check.acquire()
        took = time.monotonic() - began
    finally:
        release.set()

    assert slow.started.is_set()
    assert result.ok is False
    assert result.cause == "timeout"
    assert took < 2


def test_a_fast_credential_gives_a_successful_token_check() -> None:
    check = EntraTokenCheck(source(("azure_cli", FakeCredential(SECRET))), 5)

    result = check.acquire()

    assert result.ok is True
    assert result.via == "azure_cli"
    assert result.cause is None
    assert SECRET not in repr(result)


@pytest.mark.parametrize(
    ("error", "cause"),
    [
        (ClientAuthenticationError("AADSTS70043: expired"), "login_expired"),
        (CredentialUnavailableError("Azure CLI not found on path"), "cli_missing"),
    ],
)
def test_a_failed_credential_gives_its_cause_in_the_token_check(
    error: Exception, cause: str
) -> None:
    check = EntraTokenCheck(source(("azure_cli", FakeCredential(error=error))), 5)

    result = check.acquire()

    assert result.ok is False
    assert result.cause == cause


def test_an_unexpected_error_gives_the_unknown_cause_without_its_text() -> None:
    check = EntraTokenCheck(
        source(("azure_cli", FakeCredential(error=RuntimeError(SECRET)))), 5
    )

    result = check.acquire()

    assert result.ok is False
    assert result.cause == "unknown"
    assert SECRET not in repr(result)


def test_an_empty_chain_gives_not_signed_in_in_the_token_check() -> None:
    result = EntraTokenCheck(source(), 5).acquire()

    assert (result.ok, result.cause) == (False, "not_signed_in")


def test_a_credential_that_cannot_be_built_leaves_the_chain_to_the_next() -> None:
    def broken() -> Any:
        raise FileNotFoundError("the certificate is missing: /secret/path.pem")

    good = FakeCredential(SECRET)
    tokens = source(("environment", LazyCredential(broken)), ("azure_cli", good))

    assert tokens.bearer() == SECRET
    assert tokens.answered_by == "azure_cli"
