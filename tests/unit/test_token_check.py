"""The Foundry line of `health` with a sign-in step (spec 023, US7)."""

from collections.abc import Mapping
from pathlib import Path

import pytest

from agentic_investment_research.application.health import (
    check_health,
    foundry_check,
)
from agentic_investment_research.application.models.model_calls import (
    TokenCheck,
    TokenResult,
)
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.infrastructure.settings.loader import load

ENDPOINT = "https://fake-resource.openai.azure.com/openai/v1/"
TOKEN = "TokenMarkerAbCdEf"


@pytest.fixture(autouse=True)
def configured_root(valid_settings_files: Path) -> Path:
    return valid_settings_files


class Fixed:
    def __init__(self, result: TokenResult | BaseException) -> None:
        self.result = result
        self.calls = 0

    def acquire(self) -> TokenResult:
        self.calls += 1
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


def models(root: Path, **variables: str) -> LoadedSettings[Settings]:
    return load(Settings, root, {"AIR_MODELS__ENDPOINT": ENDPOINT, **variables})


def line(root: Path, check: TokenCheck | None, profile: str = "dev") -> str:
    loaded = models(root, AIR_PROFILE=profile)
    result = foundry_check(loaded.settings.models, lambda: check, profile)
    return f"foundry: {result.status}" + (
        f" ({result.detail})" if result.detail else ""
    )


def test_a_signed_in_account_is_ok_and_names_the_credential(root: Path) -> None:
    check = Fixed(TokenResult(True, via="azure_cli"))

    text = line(root, check)

    assert text == "foundry: ok (signed in through azure_cli)"
    assert check.calls == 1


CAUSES: Mapping[str, str] = {
    "not_signed_in": "not signed in; run az login",
    "cli_missing": "the Azure CLI is not installed or not on the path",
    "login_expired": "the az login has expired; run az login again",
    "no_access": (
        "signed in, but the account has no access to the Foundry scope; check the "
        "role (Cognitive Services User) and the tenant"
    ),
    "unknown": "sign-in failed; run az login, then health again",
    "something_new": "sign-in failed; run az login, then health again",
}


@pytest.mark.parametrize("cause", list(CAUSES))
def test_each_cause_has_its_text(root: Path, cause: str) -> None:
    text = line(root, Fixed(TokenResult(False, cause=cause)))

    assert text == f"foundry: failed ({CAUSES[cause]})"


def test_a_timeout_names_the_limit_from_the_settings(root: Path) -> None:
    loaded = models(root, AIR_MODELS__TOKEN_CHECK_TIMEOUT_SECONDS="3")

    result = foundry_check(
        loaded.settings.models,
        lambda: Fixed(TokenResult(False, cause="timeout")),
        "dev",
    )

    assert (result.status, result.detail) == ("failed", "no answer within 3 seconds")


def test_the_recorded_profiles_need_no_sign_in_and_never_ask(root: Path) -> None:
    check = Fixed(TokenResult(True, via="azure_cli"))

    for profile in ("demo", "test"):
        assert line(root, check, profile) == (
            "foundry: not needed (recorded responses, no sign-in)"
        )
    assert check.calls == 0


def test_an_unset_endpoint_stays_not_configured_and_asks_nothing(root: Path) -> None:
    loaded = load(Settings, root, {})
    check = Fixed(TokenResult(True, via="azure_cli"))

    result = foundry_check(loaded.settings.models, lambda: check, "dev")

    assert (result.status, result.detail) == (
        "not configured",
        "AIR_MODELS__ENDPOINT",
    )
    assert check.calls == 0


def test_an_error_in_the_step_fails_only_the_foundry_line(root: Path) -> None:
    loaded = models(root)
    boom = Fixed(RuntimeError(f"planted {TOKEN}"))

    report = check_health(loaded, lambda _: None, lambda: boom)

    foundry = report.checks[-1]
    assert (foundry.name, foundry.status) == ("foundry", "failed")
    assert TOKEN not in foundry.line()
    assert [check.status for check in report.checks[:2]] == ["ok", "ok"]
    assert report.passed  # a failed sign-in never changes the exit code


def test_an_error_building_the_step_is_the_same_failure(root: Path) -> None:
    def build() -> TokenCheck:
        raise ValueError("cannot build")

    report = check_health(models(root), lambda _: None, build)

    assert report.checks[-1].line() == (
        "foundry: failed. sign-in failed; run az login, then health again"
    )


def test_a_failed_database_still_shows_the_foundry_result(root: Path) -> None:
    from agentic_investment_research.application.database import DatabaseError

    def fail(_: object) -> None:
        raise DatabaseError("unreachable", None)

    report = check_health(
        models(root), fail, lambda: Fixed(TokenResult(True, via="azure_cli"))
    )

    assert report.checks[-1].line() == "foundry: ok (signed in through azure_cli)"
    assert not report.passed


def test_the_token_never_reaches_a_line(root: Path) -> None:
    result = TokenResult(True, via="azure_cli")
    report = check_health(models(root), lambda _: None, lambda: Fixed(result))

    assert TOKEN not in "\n".join(check.line() for check in report.checks)
