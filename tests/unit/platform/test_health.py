"""The checks of `health`, with a fake database step."""

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import get_args

import pytest

from agentic_investment_research.application.database import (
    DatabaseError,
    DatabaseFailure,
)
from agentic_investment_research.application.health import (
    HealthReport,
    check_health,
)
from agentic_investment_research.application.settings.settings import (
    LoadedSettings,
    settings_hash,
)
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.infrastructure.settings.loader import load
from tests.paths import ROOT
from tests.support.secrets import ENDPOINT

EXAMPLE = ROOT / ".env.example"
KEYS = {
    "twelvedata": "AIR_PROVIDERS__TWELVEDATA_API_KEY",
    "eodhd": "AIR_PROVIDERS__EODHD_API_KEY",
    "massive": "AIR_PROVIDERS__MASSIVE_API_KEY",
    "finnhub": "AIR_PROVIDERS__FINNHUB_API_KEY",
}
IDENTITY = {
    "AIR_MODELS__CLIENT_ID": "fake-client",
    "AIR_MODELS__TENANT_ID": "fake-tenant",
    "AIR_MODELS__CERTIFICATE_PATH": "/fake/cert.pem",
}


# The texts of slice 5's contract
@pytest.fixture(autouse=True)
def configured_root(valid_settings_files: Path) -> Path:
    return valid_settings_files


DATABASE_TEXTS: dict[DatabaseFailure, str] = {
    "not_set": "The database user name or password is not set. Set "
    "AIR_DATABASE__USER and AIR_DATABASE__PASSWORD, for example in .env.",
    "unreachable": 'The database cannot be reached. Start it with "docker compose up '
    '--wait postgres", or check database.host and database.port.',
    "refused": "The database refused the sign-in. Check AIR_DATABASE__USER and "
    "AIR_DATABASE__PASSWORD.",
    "not_allowed": "The database does not exist, and the database user may not "
    "create it. Give the user that right, or check database.name.",
    "migration_failed": "Database migration 0002 failed. No migration was applied.",
    "too_slow": "Preparing the database took too long. No migration was applied. Try "
    "again, or raise database.migration_timeout_seconds.",
    "newer": "The database was made by a newer version of the app. Update the app.",
    "other": "The database could not be prepared. No migration was applied.",
}


class Step:
    """A fake database step that records its calls."""

    def __init__(self, error: BaseException | None = None) -> None:
        self.error = error
        self.calls: list[LoadedSettings[Settings]] = []

    def __call__(self, loaded: LoadedSettings[Settings]) -> None:
        self.calls.append(loaded)
        if self.error:
            raise self.error


def lines(report: HealthReport) -> list[str]:
    return [check.line() for check in report.checks]


def loaded_with(root: Path, **variables: str) -> LoadedSettings[Settings]:
    return load(Settings, root, variables)


def test_all_seven_checks_in_order(root: Path) -> None:
    loaded = loaded_with(
        root,
        AIR_PROFILE="prod",
        AIR_PROVIDERS__TWELVEDATA_API_KEY="fake-key-1",
        AIR_PROVIDERS__FINNHUB_API_KEY="fake-key-3",
        AIR_MODELS__ENDPOINT=ENDPOINT,
    )
    step = Step()

    report = check_health(loaded, step)

    digest = settings_hash(loaded.settings)
    assert re.fullmatch("[0-9a-f]{64}", digest)
    assert lines(report) == [
        f"configuration: ok (profile prod, settings version 26, settings hash {digest})",
        "database: ok (research is at the latest migration)",
        "twelvedata key: set",
        "eodhd key: missing, set AIR_PROVIDERS__EODHD_API_KEY",
        "massive key: missing, set AIR_PROVIDERS__MASSIVE_API_KEY",
        "finnhub key: set",
        "foundry: configured, not checked",
    ]
    assert [check.name for check in report.checks] == [
        "configuration",
        "database",
        "twelvedata key",
        "eodhd key",
        "massive key",
        "finnhub key",
        "foundry",
    ]
    assert report.passed
    assert step.calls == [loaded]


def test_configuration_line_has_the_values_of_config_show(root: Path) -> None:
    loaded = loaded_with(root, AIR_PROFILE="demo")

    configuration = check_health(loaded, Step()).checks[0]

    assert configuration.status == "ok"
    assert configuration.detail == (
        f"profile demo, settings version 26, settings hash "
        f"{settings_hash(loaded.settings)}"
    )


def test_no_keys_are_missing_and_health_still_passes(root: Path) -> None:
    # By default no market is routed to Twelve Data, so its key is not needed
    report = check_health(loaded_with(root), Step())

    assert lines(report)[2:6] == [
        "twelvedata key: not needed (no market is routed to twelvedata)",
        f"eodhd key: missing, set {KEYS['eodhd']}",
        f"massive key: missing, set {KEYS['massive']}",
        f"finnhub key: missing, set {KEYS['finnhub']}",
    ]
    assert report.passed


def test_a_price_key_is_missing_once_a_market_is_routed_to_its_provider(
    root: Path,
) -> None:
    loaded = loaded_with(root, AIR_PROVIDERS__PRICES="{routing: {XNYS: [twelvedata]}}")

    report = check_health(loaded, Step())

    assert lines(report)[2] == f"twelvedata key: missing, set {KEYS['twelvedata']}"


def test_a_key_set_for_a_provider_nothing_is_routed_to_is_still_set(
    root: Path,
) -> None:
    loaded = loaded_with(root, AIR_PROVIDERS__TWELVEDATA_API_KEY="fake-key-1")

    report = check_health(loaded, Step())

    assert lines(report)[2] == "twelvedata key: set"


def test_the_eodhd_key_is_not_needed_when_nothing_is_routed_to_eodhd(
    root: Path,
) -> None:
    routing = "{routing: {XNYS: [twelvedata], XNAS: [twelvedata], ARCX: [twelvedata], XASE: [twelvedata], XCSE: [holdings_export], XETR: [holdings_export], XSTO: [holdings_export]}}"
    loaded = loaded_with(root, AIR_PROVIDERS__PRICES=routing)

    report = check_health(loaded, Step())

    assert lines(report)[3] == "eodhd key: not needed (no market is routed to eodhd)"
    assert (
        lines(report)[4] == "massive key: not needed (no market is routed to massive)"
    )


def test_a_provider_in_any_list_needs_its_key_even_behind_another_one(
    root: Path,
) -> None:
    loaded = loaded_with(
        root, AIR_PROVIDERS__PRICES="{routing: {XNYS: [massive, twelvedata]}}"
    )

    report = check_health(loaded, Step())

    assert lines(report)[2] == f"twelvedata key: missing, set {KEYS['twelvedata']}"
    assert lines(report)[4] == f"massive key: missing, set {KEYS['massive']}"


def test_the_massive_key_is_not_needed_when_no_list_holds_massive(root: Path) -> None:
    routing = "{routing: {XNYS: [eodhd], XNAS: [eodhd], ARCX: [eodhd], XASE: [eodhd]}}"

    report = check_health(loaded_with(root, AIR_PROVIDERS__PRICES=routing), Step())

    assert (
        lines(report)[4] == "massive key: not needed (no market is routed to massive)"
    )


@pytest.mark.parametrize("value", ["", "  ", " # a comment"])
def test_blank_key_counts_as_missing(root: Path, value: str) -> None:
    (root / ".env").write_text(
        f"AIR_PROVIDERS__EODHD_API_KEY={value}\n", encoding="utf-8"
    )

    report = check_health(load(Settings, root, {}), Step())

    assert report.checks[3].status == "missing"


@pytest.mark.parametrize("kind", get_args(DatabaseFailure))
def test_each_database_failure_fails_with_its_text(
    root: Path, kind: DatabaseFailure
) -> None:
    error = DatabaseError(kind, "0002" if kind == "migration_failed" else None)

    report = check_health(loaded_with(root), Step(error))

    assert not report.passed
    assert lines(report)[1] == f"database: failed. {DATABASE_TEXTS[kind]}"
    assert [check.name for check in report.checks] == [
        "configuration",
        "database",
        "twelvedata key",
        "eodhd key",
        "massive key",
        "finnhub key",
        "foundry",
    ]
    assert report.checks[0].status == "ok"


def test_every_failure_kind_has_an_expected_text() -> None:
    assert set(DATABASE_TEXTS) == set(get_args(DatabaseFailure))


def test_other_error_of_the_step_propagates(root: Path) -> None:
    with pytest.raises(ValueError, match="planted"):
        check_health(loaded_with(root), Step(ValueError("planted")))


FOUNDRY_CASES: list[tuple[str, Mapping[str, str], str]] = [
    ("no endpoint", {}, "not configured, set AIR_MODELS__ENDPOINT"),
    (
        "no endpoint, identity set",
        IDENTITY,
        "not configured, set AIR_MODELS__ENDPOINT",
    ),
    ("default chain", {"AIR_MODELS__ENDPOINT": ENDPOINT}, "configured, not checked"),
    (
        "only azure_cli",
        {
            "AIR_MODELS__ENDPOINT": ENDPOINT,
            "AIR_MODELS__AUTH": "{credential_chain: [azure_cli]}",
        },
        "configured, not checked",
    ),
    (
        "azure_cli first",
        {
            "AIR_MODELS__ENDPOINT": ENDPOINT,
            "AIR_MODELS__AUTH": "{credential_chain: [azure_cli, environment]}",
        },
        "configured, not checked",
    ),
    (
        "only environment, all set",
        {
            "AIR_MODELS__ENDPOINT": ENDPOINT,
            "AIR_MODELS__AUTH": "{credential_chain: [environment]}",
            **IDENTITY,
        },
        "configured, not checked",
    ),
]
# Each subset of the identity variables that is missing, in the contract's order
_ORDER = list(IDENTITY)
for _mask in range(1, 8):
    _missing = [name for index, name in enumerate(_ORDER) if _mask & (1 << index)]
    FOUNDRY_CASES.append(
        (
            f"only environment, missing {' '.join(_missing)}",
            {
                "AIR_MODELS__ENDPOINT": ENDPOINT,
                "AIR_MODELS__AUTH": "{credential_chain: [environment]}",
                **{n: v for n, v in IDENTITY.items() if n not in _missing},
            },
            f"not configured, set {', '.join(_missing)}",
        )
    )


@pytest.mark.parametrize(
    ("variables", "expected"),
    [(variables, expected) for _, variables, expected in FOUNDRY_CASES],
    ids=[case for case, _, _ in FOUNDRY_CASES],
)
def test_foundry_line(root: Path, variables: Mapping[str, str], expected: str) -> None:
    report = check_health(loaded_with(root, **variables), Step())

    assert lines(report)[6] == f"foundry: {expected}"
    assert report.passed


def test_every_variable_named_is_in_env_example(root: Path) -> None:
    example = EXAMPLE.read_text(encoding="utf-8")
    listed = set(re.findall(r"^(AIR_\w+)=$", example, re.MULTILINE))
    named = set()
    for variables in (
        {},
        {
            "AIR_MODELS__ENDPOINT": ENDPOINT,
            "AIR_MODELS__AUTH": json.dumps({"credential_chain": ["environment"]}),
        },
        # The Twelve Data key is named only once a market is routed to it
        {"AIR_PROVIDERS__PRICES": "{routing: {XNYS: [twelvedata]}}"},
    ):
        report = check_health(loaded_with(root, **variables), Step())
        for check in report.checks:
            if check.status in ("missing", "not configured"):
                named.update(check.detail.split(", "))

    assert named == {
        *KEYS.values(),
        "AIR_MODELS__ENDPOINT",
        *IDENTITY,
    }
    assert named <= listed
