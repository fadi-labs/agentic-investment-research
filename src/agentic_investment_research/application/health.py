"""The checks of `health`: what works and what is missing, without any secret.

A check's detail is built only from the profile, the settings version and hash, the
database name, fixed texts and variable names. No token is requested, and nothing but
the database step is contacted.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import SecretStr

from agentic_investment_research.application.database import DatabaseError
from agentic_investment_research.application.settings import (
    SETTINGS_VERSION,
    LoadedSettings,
    settings_hash,
)
from agentic_investment_research.application.settings_models import (
    ModelsSettings,
    Settings,
)

CheckName = Literal[
    "configuration",
    "database",
    "twelvedata key",  # not a setting: the name of a check
    "eodhd key",  # not a setting: the name of a check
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
    "twelvedata key",  # not a setting: the name of a check
    "eodhd key",  # not a setting: the name of a check
    "finnhub key",  # not a setting: the name of a check
)
# The providers whose key is needed only when a market's prices are routed to them
_PRICE_PROVIDERS = frozenset({"twelvedata", "eodhd"})  # not a setting: provider names
_IDENTITY = ("client_id", "tenant_id", "certificate_path")

type DatabaseStep = Callable[[LoadedSettings[Settings]], None]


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
        """False only if the database cannot be used."""
        return all(check.status != "failed" for check in self.checks)


def variable_name(area: str, field: str) -> str:
    """The variable that sets a setting, as in brd/08."""
    return f"AIR_{area}__{field}".upper()


def check_health(
    loaded: LoadedSettings[Settings], prepare_database: DatabaseStep
) -> HealthReport:
    """Run the checks in the order of the health contract.

    `prepare_database` brings the database up to date or raises `DatabaseError`. Any
    other error propagates.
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
            foundry_check(settings.models),
        )
    )


def _key_check(settings: Settings, name: CheckName) -> Check:
    provider = name.removesuffix(" key")
    field = f"{provider}_api_key"
    value: SecretStr | None = getattr(settings.providers, field)
    if value is not None:
        return Check(name, "set")
    routed = set(settings.providers.prices.routing.values())
    if provider in _PRICE_PROVIDERS and provider not in routed:
        return Check(name, "not needed", f"no market is routed to {provider}")
    return Check(name, "missing", variable_name("providers", field))


def foundry_check(models: ModelsSettings) -> Check:
    """Whether the settings are enough to try a sign-in. Nothing is contacted."""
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
    return Check("foundry", "configured, not checked")
