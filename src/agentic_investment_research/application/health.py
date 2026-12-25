"""The checks of `health`: what works and what is missing, without any secret.

A check's detail is built only from the profile, the settings version and hash, the
database name, fixed texts and variable names. The one step beyond the database is the
sign-in to Foundry, which acquires a token and never shows it (spec 023); no model is
called.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, cast

from pydantic import SecretStr

from agentic_investment_research.application.database import DatabaseError
from agentic_investment_research.application.models.model_calls import (
    CLI_MISSING,
    LOGIN_EXPIRED,
    NO_ACCESS,
    NOT_SIGNED_IN,
    TOKEN_TIMEOUT,
    TokenCheck,
)
from agentic_investment_research.application.settings.settings import (
    RECORDED_PROFILES,
    SETTINGS_VERSION,
    LoadedSettings,
    decimal_text,
    settings_hash,
)
from agentic_investment_research.application.settings.settings_models import (
    PRICE_PROVIDERS,
    ModelsSettings,
    Settings,
)

CheckName = Literal[
    "configuration",
    "database",
    "twelvedata key",  # not a setting: the name of a check
    "eodhd key",  # not a setting: the name of a check
    "massive key",  # not a setting: the name of a check
    "finnhub key",  # not a setting: the name of a check
    "foundry",
]
CheckStatus = Literal[
    "ok",
    "failed",
    "set",
    "missing",
    "not needed",
    "configured, not checked",
    "not configured",
]
# The providers that need a key, in the order of their lines
_KEY_CHECKS: tuple[CheckName, ...] = (
    *(cast(CheckName, f"{name} key") for name in PRICE_PROVIDERS),
    "finnhub key",  # not a setting: the name of a check
)
# The providers whose key is needed only when a market's prices are routed to them
_IDENTITY = ("client_id", "tenant_id", "certificate_path")

# What the failed sign-in line says for each cause (contracts/health.md)
_CAUSES = {
    NOT_SIGNED_IN: "not signed in; run az login",
    CLI_MISSING: "the Azure CLI is not installed or not on the path",
    LOGIN_EXPIRED: "the az login has expired; run az login again",
    NO_ACCESS: (
        "signed in, but the account has no access to the Foundry scope; check the "
        "role (Cognitive Services User) and the tenant"
    ),
}
_UNKNOWN_CAUSE = "sign-in failed; run az login, then health again"


def sign_in_failure_text(cause: str | None) -> str:
    """What a failed sign-in says for a cause: `health` and the live check share it."""
    return _CAUSES.get(cause or "", _UNKNOWN_CAUSE)


type DatabaseStep = Callable[[LoadedSettings[Settings]], None]
# Builds the sign-in step, or says there is none. Called inside the Foundry check, so a
# failure to build it belongs to that line alone
type TokenCheckFactory = Callable[[], TokenCheck | None]


@dataclass(frozen=True)
class Check:
    name: CheckName
    status: CheckStatus
    detail: str = ""

    def line(self) -> str:
        """The line that `health` prints."""
        text = f"{self.name}: {self.status}"
        if not self.detail:
            return text
        if self.status in ("ok", "not needed"):
            return f"{text} ({self.detail})"
        if self.status == "failed":
            return f"{text}. {self.detail}"
        return f"{text}, set {self.detail}"


@dataclass(frozen=True)
class HealthReport:
    checks: tuple[Check, ...]

    @property
    def passed(self) -> bool:
        """False only if the database cannot be used. A failed sign-in to Foundry is
        shown but does not change the exit code."""
        return all(
            check.status != "failed" for check in self.checks if check.name != "foundry"
        )


def variable_name(area: str, field: str) -> str:
    """The variable that sets a setting, as in brd/08."""
    return f"AIR_{area}__{field}".upper()


def check_health(
    loaded: LoadedSettings[Settings],
    prepare_database: DatabaseStep,
    token_check: TokenCheckFactory | None = None,
) -> HealthReport:
    """Run the checks in the order of the health contract.

    `prepare_database` brings the database up to date or raises `DatabaseError`. Any
    other error propagates. `token_check` builds the sign-in step; without it the
    Foundry line only says the settings are set, as before spec 023.
    """
    settings = loaded.settings
    configuration = Check(
        "configuration",
        "ok",
        f"profile {loaded.profile}, settings version {SETTINGS_VERSION}, "
        f"settings hash {settings_hash(settings, loaded.broker_mappings)}",
    )
    try:
        prepare_database(loaded)
    except DatabaseError as error:
        database = Check("database", "failed", str(error))
    else:
        database = Check(
            "database", "ok", f"{settings.database.name} is at the latest migration"
        )
    return HealthReport(
        (
            configuration,
            database,
            *(_key_check(settings, name) for name in _KEY_CHECKS),
            foundry_check(settings.models, token_check, loaded.profile),
        )
    )


def _key_check(settings: Settings, name: CheckName) -> Check:
    provider = name.removesuffix(" key")
    field = f"{provider}_api_key"
    value: SecretStr | None = getattr(settings.providers, field)
    if value is not None:
        return Check(name, "set")
    routed = {
        name for names in settings.providers.prices.routing.values() for name in names
    }
    if provider in PRICE_PROVIDERS and provider not in routed:
        return Check(name, "not needed", f"no market is routed to {provider}")
    return Check(name, "missing", variable_name("providers", field))


def foundry_check(
    models: ModelsSettings,
    token_check: TokenCheckFactory | None = None,
    profile: str = "dev",
) -> Check:
    """Whether the settings are enough to sign in, and whether the sign-in works.

    The token is acquired through the same chain as the model client and is never
    shown. An error in this step is this line's failure, and no other line's.
    """
    if profile in RECORDED_PROFILES:
        return Check("foundry", "not needed", "recorded responses, no sign-in")
    if models.endpoint is None:
        return Check("foundry", "not configured", variable_name("models", "endpoint"))
    if "azure_cli" not in models.auth.credential_chain:
        missing = [
            variable_name("models", field)
            for field in _IDENTITY
            if getattr(models, field) is None
        ]
        if missing:
            return Check("foundry", "not configured", ", ".join(missing))
    if token_check is None:
        return Check("foundry", "configured, not checked")
    try:
        check = token_check()
        if check is None:
            return Check("foundry", "configured, not checked")
        result = check.acquire()
    except Exception:  # noqa: BLE001 - its text may hold account details
        return Check("foundry", "failed", _UNKNOWN_CAUSE)
    if result.ok and result.via:
        return Check("foundry", "ok", f"signed in through {result.via}")
    if result.cause == TOKEN_TIMEOUT:
        seconds = decimal_text(models.token_check_timeout_seconds)
        return Check("foundry", "failed", f"no answer within {seconds} seconds")
    return Check("foundry", "failed", sign_in_failure_text(result.cause))
