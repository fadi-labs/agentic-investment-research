import _thread
import io
import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import FrameType
from typing import Any, get_args

import pytest
from pydantic import SecretStr

from agentic_investment_research.application import log_fields
from agentic_investment_research.application.database import (
    DatabaseError,
    DatabaseFailure,
)
from agentic_investment_research.application.market.structure import StructureStatus
from agentic_investment_research.application.models.model_calls import TokenResult
from agentic_investment_research.application.portfolio.instruments import (
    Disagreement,
    InstrumentLine,
    InstrumentStatus,
    InvalidIsinGroup,
    KindGap,
    PastGap,
    ResolutionSummary,
    SleeveGap,
    StatusFiles,
    UnresolvedGroup,
)
from agentic_investment_research.application.portfolio.positions import (
    NOT_TAX,
    AccountReconciliation,
    FixItem,
    FixKind,
    NotAppliedDetail,
    ReconciliationStatus,
)
from agentic_investment_research.application.progress import Progress, no_progress
from agentic_investment_research.application.settings.settings import (
    LoadedSettings,
    masked,
)
from agentic_investment_research.application.settings.settings_models import (
    LoggingSettings,
    ModelsSettings,
    Settings,
    SettingsModel,
)
from agentic_investment_research.application.status.status import (
    AccountStatus,
    KindStatus,
    StatusReport,
)
from agentic_investment_research.application.update import update_step
from agentic_investment_research.application.update.importing import (
    EMPTY_SNAPSHOT,
    AsOfAnswer,
    FileOutcome,
    HeldReason,
    ImportRunning,
    ImportSummary,
    Note,
    Outcome,
    RetentionResult,
)
from agentic_investment_research.domain.portfolio.broker_export import (
    Amount,
    ExportKind,
    RowWarning,
    TransactionType,
)
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    IsinGap,
    IsinGapReason,
    SleeveProblem,
    Unresolved,
)
from agentic_investment_research.domain.portfolio.ledger import (
    CostBasisMethod,
    NotAppliedReason,
    Unavailable,
)
from agentic_investment_research.domain.portfolio.portfolio import (
    AsOfSource,
    FailureReason,
)
from agentic_investment_research.domain.portfolio.reconciliation import (
    NoSnapshot,
    ReconcileFlag,
    ReconcileLine,
    Reconciliation,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.settings.yaml_values import parse_yaml
from agentic_investment_research.infrastructure.telemetry import logs
from agentic_investment_research.interfaces import composition
from agentic_investment_research.interfaces.cli.main import main
from tests.paths import TESTS
from tests.support.secrets import ENDPOINT, FAKE_SECRETS, assert_no_secret
from tests.unit.conftest import VALID_ACCOUNT_INLINE

DEFAULTS = """\
portfolio:
  currencies:
  - DKK
  - USD
  - EUR
  base_currency: DKK
  accounts:
  - id: main
    broker: nordnet
    type: regular
    label: Synthetic
  sleeve_rules:
    broad_etf: core
    stock: core_stock
policy:
  max_single_stock_weight: 0.07
  max_broad_etf_weight: null
  max_narrow_etf_weight: 0.15
  opportunity_sleeve_cap: 0.15
  opportunity_sleeve_mode: paper
  review_drop_threshold: 0.10
  review_drop_basis:
    core: purchase_price
    core_stock: purchase_price
    opportunity: recent_high
  max_data_age_trading_days: 1
  min_sources_per_material_claim: 1
  max_critic_rounds: 1
  limit_scope: new_positions
budget:
  currency: DKK
  model_monthly_cap: 50
  model_monthly_warn_at: 40
  data_monthly_cap: 50
  live_eval_monthly_runs: 3
  on_cap_reached: rules_only_report
"""


@pytest.fixture(autouse=True)
def configured_root(valid_settings_files: Path) -> Path:
    """Run CLI tests with a valid synthetic one-account installation."""
    return valid_settings_files


@pytest.fixture(autouse=True)
def isolated(
    root: Path, monkeypatch: pytest.MonkeyPatch, restored_process: None
) -> None:
    """Run in a folder with only the defaults, without the machine's own settings."""
    monkeypatch.chdir(root)
    for name in list(os.environ):
        if name.upper().startswith("AIR_"):
            monkeypatch.delenv(name)


class DatabaseStep:
    """Replaces the start-up step, so that `health` needs no PostgreSQL."""

    def __init__(self) -> None:
        self.failure: DatabaseFailure | None = None
        self.calls = 0

    def __call__(self, loaded: LoadedSettings[Settings]) -> None:
        self.calls += 1
        if self.failure:
            migration = "0002" if self.failure == "migration_failed" else None
            raise DatabaseError(self.failure, migration)


@pytest.fixture(autouse=True)
def database(monkeypatch: pytest.MonkeyPatch) -> DatabaseStep:
    """A step that succeeds. Set `failure` to make it raise that kind."""
    step = DatabaseStep()
    monkeypatch.setattr(f"{main.__module__}.prepare_database", step)
    return step


@pytest.fixture(autouse=True)
def no_sign_in(monkeypatch: pytest.MonkeyPatch) -> None:
    """`health` signs in to Foundry (spec 023). No test may: the step is left out, so the
    Foundry line says `configured, not checked`, as before."""
    monkeypatch.setattr(
        f"{main.__module__}.make_token_check", lambda loaded, clock: None
    )


# 21:15 in Copenhagen
NOW = datetime(2026, 12, 9, 20, 15, tzinfo=UTC)


class ImportStep:
    """Replaces the import, so that `import` needs no PostgreSQL.

    It asks `confirm_as_of` each planted question, and returns the planted summary.
    """

    def __init__(self) -> None:
        self.summary = ImportSummary(())
        self.error: BaseException | None = None
        self.questions: list[tuple[str, date]] = []
        self.answers: list[AsOfAnswer | None] = []
        self.calls = 0
        self.on_wait: Callable[[str, int], None] | None = None
        self.retry_failed: bool | None = None
        self.on_progress: Progress = no_progress

    def __call__(
        self,
        loaded: LoadedSettings[Settings],
        confirm_as_of: Callable[[str, date], AsOfAnswer | None],
        clock: object,
        *,
        on_wait: Callable[[str, int], None] | None = None,
        sleeper: object = None,
        retry_failed: bool = False,
        on_progress: Progress = no_progress,
    ) -> ImportSummary:
        self.calls += 1
        self.on_wait = on_wait
        self.on_progress = on_progress
        self.retry_failed = retry_failed
        if self.error is not None:
            raise self.error
        self.answers = [confirm_as_of(name, day) for name, day in self.questions]
        return self.summary


@pytest.fixture(autouse=True)
def importer(monkeypatch: pytest.MonkeyPatch) -> ImportStep:
    step = ImportStep()
    monkeypatch.setattr(f"{main.__module__}.run_update", step)
    return step


class StatusStep:
    """Replaces the status reads, so that `status` needs no PostgreSQL."""

    def __init__(self) -> None:
        self.report = StatusReport((), 0, no_accounts=True)
        self.calls = 0

    def __call__(self, loaded: LoadedSettings[Settings], clock: object) -> StatusReport:
        self.calls += 1
        return self.report


@pytest.fixture(autouse=True)
def status_step(monkeypatch: pytest.MonkeyPatch) -> StatusStep:
    step = StatusStep()
    monkeypatch.setattr(f"{main.__module__}.read_status", step)
    return step


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> FrozenClock:
    frozen = FrozenClock(NOW)
    monkeypatch.setattr(f"{main.__module__}.make_clock", lambda: frozen)
    return frozen


# The output of `health` with the defaults, a ready database and nothing else set
HEALTH = re.compile(
    r"configuration: ok \(profile dev, settings version 26, settings hash "
    r"[0-9a-f]{64}\)\n"
    r"database: ok \(research_dev is at the latest migration\)\n"
    r"twelvedata key: not needed \(no market is routed to twelvedata\)\n"
    r"eodhd key: missing, set AIR_PROVIDERS__EODHD_API_KEY\n"
    r"massive key: missing, set AIR_PROVIDERS__MASSIVE_API_KEY\n"
    r"finnhub key: missing, set AIR_PROVIDERS__FINNHUB_API_KEY\n"
    r"foundry: not configured, set AIR_MODELS__ENDPOINT\n"
)


def run(monkeypatch: pytest.MonkeyPatch, *arguments: str) -> int:
    monkeypatch.setattr("sys.argv", ["agentic-investment-research", *arguments])
    return main()


def plant(monkeypatch: pytest.MonkeyPatch, step: Callable[[], None]) -> None:
    """Make `config show` take an extra step while it runs."""

    def masked_after_step(settings: SettingsModel) -> object:
        step()
        return masked(settings)

    monkeypatch.setattr(f"{main.__module__}.masked", masked_after_step)


def log_lines(error_output: str, command: str = "") -> list[dict[str, Any]]:
    """Return the log lines, after checking that only a stub's message is left."""
    lines = error_output.splitlines()
    if command in STUBS:
        lines.remove(f"{command} is not implemented yet")
    return [json.loads(line) for line in lines]


def test_health_prints_six_lines_and_returns_zero(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    database: DatabaseStep,
) -> None:
    assert run(monkeypatch, "health") == 0

    output = capsys.readouterr()
    assert HEALTH.fullmatch(output.out)
    assert database.calls == 1
    lines = log_lines(output.err)
    assert [line["event"] for line in lines] == ["command_started", "command_finished"]
    assert lines[-1]["outcome"] == "ok"


def test_health_shows_the_hash_of_config_show(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AIR_PROFILE", "prod")
    run(monkeypatch, "config", "show")
    shown = capsys.readouterr().out.splitlines()[:3]

    run(monkeypatch, "health")

    first = capsys.readouterr().out.splitlines()[0]
    assert shown == [
        "# profile: prod",
        "# settings version: 26",
        f"# settings hash: {first.split()[-1].rstrip(')')}",
    ]
    assert first.startswith("configuration: ok (profile prod, settings version 26, ")


def test_health_with_keys_and_foundry_set(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_secrets: dict[str, str],
) -> None:
    for name, value in fake_secrets.items():
        monkeypatch.setenv(name, value)

    assert run(monkeypatch, "health") == 0

    assert capsys.readouterr().out.splitlines()[2:] == [
        "twelvedata key: set",
        "eodhd key: set",
        "massive key: set",
        "finnhub key: set",
        "foundry: configured, not checked",
    ]


@pytest.mark.parametrize("failure", get_args(DatabaseFailure))
def test_health_fails_when_the_database_cannot_be_used(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    database: DatabaseStep,
    failure: DatabaseFailure,
) -> None:
    database.failure = failure
    text = str(DatabaseError(failure, "0002"))

    assert run(monkeypatch, "health") == 1

    output = capsys.readouterr()
    first, line, *others = output.out.splitlines()
    assert first.startswith("configuration: ok (profile dev, ")
    assert line == f"database: failed. {text}"
    assert others == [
        "twelvedata key: not needed (no market is routed to twelvedata)",
        "eodhd key: missing, set AIR_PROVIDERS__EODHD_API_KEY",
        "massive key: missing, set AIR_PROVIDERS__MASSIVE_API_KEY",
        "finnhub key: missing, set AIR_PROVIDERS__FINNHUB_API_KEY",
        "foundry: not configured, set AIR_MODELS__ENDPOINT",
    ]
    lines = log_lines(output.err)
    assert [line["event"] for line in lines] == ["command_started", "command_finished"]
    assert lines[-1]["outcome"] == "failed"
    assert "error_type" not in lines[-1]


WEIGHT = "AIR_POLICY__MAX_SINGLE_STOCK_WEIGHT"
TYPO = "AIR_POLICY__MAX_SINGLE_STOCK_WIEGHT"
WEIGHT_RANGE = "must be a number from 0 to 1"


@pytest.mark.parametrize(
    ("source", "line", "problem"),
    [
        (
            "yaml",
            "max_single_stock_weight: 7",
            f"max_single_stock_weight: {WEIGHT_RANGE}",
        ),
        (
            "yaml",
            "max_single_stock_wieght: 0.05",
            "max_single_stock_wieght: unknown setting",
        ),
        (".env", f"{WEIGHT}=7", f"{WEIGHT} (.env): {WEIGHT_RANGE}"),
        (".env", f"{TYPO}=0.05", f"{TYPO} (.env): unknown setting"),
        ("variable", f"{WEIGHT}=7", f"{WEIGHT}: {WEIGHT_RANGE}"),
        ("variable", f"{TYPO}=0.05", f"{TYPO}: unknown setting"),
    ],
    ids=[
        "invalid in yaml",
        "unknown in yaml",
        "invalid in .env",
        "unknown in .env",
        "invalid variable",
        "unknown variable",
    ],
)
def test_invalid_settings_stop_health_before_the_database(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    database: DatabaseStep,
    source: str,
    line: str,
    problem: str,
) -> None:
    if source == "yaml":
        (root / "config/local").mkdir(exist_ok=True)
        (root / "config/local/policy.yaml").write_text(line, encoding="utf-8")
        problem = f"config/local/policy.yaml: {problem}"
    elif source == ".env":
        (root / ".env").write_text(line, encoding="utf-8")
    else:
        monkeypatch.setenv(*line.split("="))

    assert run(monkeypatch, "health") == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == f"Invalid settings:\n- {problem}\n"
    assert database.calls == 0


@pytest.mark.parametrize(
    ("failure", "invalid"),
    [
        (None, {}),
        *((failure, {}) for failure in get_args(DatabaseFailure)),
        (None, {WEIGHT: "7"}),
        # Without the fixed parts of an endpoint, which the message names
        (
            None,
            {"AIR_MODELS__ENDPOINT": ENDPOINT.split(".")[0].removeprefix("https://")},
        ),
    ],
    ids=[
        "ready",
        *get_args(DatabaseFailure),
        "invalid setting",
        "invalid endpoint",
    ],
)
def test_health_shows_no_secret(
    monkeypatch: pytest.MonkeyPatch,
    fake_secrets: dict[str, str],
    failure: DatabaseFailure | None,
    invalid: dict[str, str],
) -> None:
    fake_secrets.update(invalid)
    for name, value in fake_secrets.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("AIR_LOGGING__LEVEL", "DEBUG")
    monkeypatch.setenv("AIR_LOGGING__TRACING", "{exporter: console}")

    result = run_process("health", failure=failure)

    assert_no_secret(result.stdout + result.stderr, fake_secrets.values())
    if invalid:
        assert result.returncode == 1
        assert result.stderr.startswith("Invalid settings:\n")
        return
    assert result.returncode == (1 if failure else 0)
    assert len(result.stdout.splitlines()) == 7
    started, span, finished = log_lines(result.stderr)
    assert span["name"] == "health"
    assert finished["outcome"] == ("failed" if failure else "ok")


def test_health_with_the_real_step_writes_only_its_own_log_lines() -> None:
    real_step = (
        "from agentic_investment_research.interfaces import composition\n"
        "cli.prepare_database = composition.prepare_database"
    )

    # Without credentials, so the step stops before it connects
    result = run_process("health", setup=real_step)

    assert result.returncode == 1
    assert result.stdout.splitlines()[1].startswith(
        "database: failed. The database user name or password is not set."
    )
    events = [line["event"] for line in log_lines(result.stderr)]
    assert events == ["command_started", "command_finished"]


def test_health_contacts_nothing_but_the_database_step(
    monkeypatch: pytest.MonkeyPatch, fake_secrets: dict[str, str]
) -> None:
    for name, value in fake_secrets.items():
        monkeypatch.setenv(name, value)
    refuse_connections = """
import socket
def refuse(*arguments, **options):
    print("connection attempt", file=sys.stderr)
    raise ConnectionRefusedError
socket.getaddrinfo = socket.create_connection = refuse
socket.socket.connect = socket.socket.connect_ex = refuse
"""

    result = run_process("health", setup=refuse_connections)

    assert result.returncode == 0
    assert "connection attempt" not in result.stderr
    assert result.stdout.splitlines()[-1] == "foundry: configured, not checked"
    events = [line["event"] for line in log_lines(result.stderr)]
    assert events == ["command_started", "command_finished"]


def test_config_show_prints_valid_one_account_settings(
    documented: dict[str, dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run(monkeypatch, "config", "show") == 0

    output = capsys.readouterr().out
    header = (
        "# profile: dev\n# settings version: 26\n# settings hash: [0-9a-f]{64}\n"
        "# broker mapping: nordnet, version 3, config/brokers/nordnet[.]yaml\n"
    )
    assert re.match(header + re.escape(DEFAULTS), output)
    assert parse_yaml(output) == documented
    assert len(documented) == 23
    for name in (
        "twelvedata_api_key",
        "eodhd_api_key",
        "finnhub_api_key",
        "sec_edgar_contact",
        "endpoint",
        "client_id",
        "tenant_id",
        "certificate_path",
        "subscription_id",
        "resource_group",
        "resource_name",
        "project_name",
        "alert_recipient",
        "github_repository",
        "user",
        "password",
    ):
        assert f"\n  {name}: null\n" in output


def test_config_show_has_no_sec_contact_and_its_hash_does_not_change(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    contact = FAKE_SECRETS["AIR_PROVIDERS__SEC_EDGAR_CONTACT"]
    assert run(monkeypatch, "config", "show") == 0
    without = capsys.readouterr().out
    monkeypatch.setenv("AIR_PROVIDERS__SEC_EDGAR_CONTACT", contact)

    assert run(monkeypatch, "config", "show") == 0

    shown = capsys.readouterr().out
    assert_no_secret(shown, [contact])
    assert "\n  sec_edgar_contact: '********'\n" in shown
    # A contact is not a setting of the run, so it is not in the hash
    hashed = "# settings hash: "
    assert [x for x in shown.splitlines() if x.startswith(hashed)] == [
        x for x in without.splitlines() if x.startswith(hashed)
    ]


def test_config_show_lists_the_instrument_overrides(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(monkeypatch, "config", "show") == 0

    output = capsys.readouterr().out
    assert "\n# settings version: 26\n" in output
    assert "\ninstrument_overrides:\n  instruments: []\n" in output


def test_config_show_masks_secrets(
    documented: dict[str, dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    class SecretSettings(SettingsModel):
        logging: LoggingSettings
        models: ModelsSettings
        limit: Decimal
        same_limit: Decimal
        password: SecretStr | None
        other_password: SecretStr | None

    limit = Decimal("0.10")
    settings = SecretSettings(
        logging=LoggingSettings.model_validate(documented["logging"]),
        models=ModelsSettings.model_validate(documented["models"]),
        limit=limit,
        same_limit=limit,
        password=SecretStr("fake-secret-123"),
        other_password=None,
    )
    monkeypatch.setattr(
        "agentic_investment_research.interfaces.cli.main.load_settings",
        lambda: LoadedSettings(settings=settings, profile="dev"),
    )

    assert run(monkeypatch, "config", "show") == 0

    output = capsys.readouterr().out
    assert output.endswith(
        "limit: 0.10\nsame_limit: 0.10\npassword: '********'\nother_password: null\n"
    )
    assert "fake-secret-123" not in output


def test_config_show_escapes_characters_the_output_cannot_show(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (root / "config/local/portfolio.yaml").unlink()
    file = root / "config" / "portfolio.yaml"
    account = "[{id: main, broker: nordnet, type: regular, label: Løn Ł}]"
    text = file.read_text(encoding="utf-8")
    file.write_text(
        text.replace(f"accounts: {VALID_ACCOUNT_INLINE}", f"accounts: {account}"),
        encoding="utf-8",
    )
    output = io.BytesIO()
    stdout = io.TextIOWrapper(output, encoding="cp1252")
    monkeypatch.setattr("sys.stdout", stdout)

    assert run(monkeypatch, "config", "show") == 0

    stdout.flush()
    assert "label: Løn \\u0141" in output.getvalue().decode("cp1252")


STUBS = ["run", "report", "allocate", "sell-check", "scorecard"]
COMMANDS = [
    ("config", "show"),
    ("health",),
    ("import",),
    ("status",),
    *((stub,) for stub in STUBS),
]


@pytest.mark.parametrize("command", COMMANDS, ids=" ".join)
def test_unknown_profile_stops_every_command(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: tuple[str, ...],
) -> None:
    monkeypatch.setenv("AIR_PROFILE", "staging")

    assert run(monkeypatch, *command) == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == (
        "Invalid settings:\n- AIR_PROFILE: must be dev, test, demo or prod\n"
    )


@pytest.mark.parametrize("command", COMMANDS, ids=" ".join)
def test_invalid_settings_stop_every_command(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: tuple[str, ...],
) -> None:
    (root / "config/local").mkdir(exist_ok=True)
    policy = root / "config/local/policy.yaml"
    policy.write_text("max_single_stock_weight: 7", encoding="utf-8")
    retention = root / "config/local/retention.yaml"
    retention.write_text("reports_dayz: 7", encoding="utf-8")

    assert run(monkeypatch, *command) == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == (
        "Invalid settings:\n"
        "- config/local/policy.yaml: max_single_stock_weight: "
        "must be a number from 0 to 1\n"
        "- config/local/retention.yaml: reports_dayz: unknown setting\n"
    )


CARDINALITY_ERRORS = [
    ("brokers", "enabled: []", "enabled: must have exactly one broker"),
    (
        "brokers",
        "enabled: [nordnet, examplebroker]",
        "enabled: must have exactly one broker",
    ),
    ("portfolio", "accounts: []", "accounts: must have exactly one account"),
    (
        "portfolio",
        "accounts: [{id: main, broker: nordnet, type: regular, label: One},"
        " {id: second, broker: nordnet, type: regular, label: Two}]",
        "accounts: must have exactly one account",
    ),
]


@pytest.mark.parametrize("command", COMMANDS, ids=" ".join)
@pytest.mark.parametrize(("area", "text", "problem"), CARDINALITY_ERRORS)
def test_invalid_cardinality_stops_every_command_before_work(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    database: DatabaseStep,
    importer: ImportStep,
    status_step: StatusStep,
    command: tuple[str, ...],
    area: str,
    text: str,
    problem: str,
) -> None:
    (root / f"config/local/{area}.yaml").write_text(text, encoding="utf-8")

    assert run(monkeypatch, *command) == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == (f"Invalid settings:\n- config/local/{area}.yaml: {problem}\n")
    assert (database.calls, importer.calls, status_step.calls) == (0, 0, 0)


@pytest.mark.parametrize("command", [(), ("config",), *COMMANDS], ids=" ".join)
def test_help_works_with_invalid_cardinality(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: tuple[str, ...],
) -> None:
    (root / "config/local/brokers.yaml").write_text("enabled: []", encoding="utf-8")

    with pytest.raises(SystemExit) as stopped:
        run(monkeypatch, *command, "--help")

    assert stopped.value.code == 0
    assert capsys.readouterr().out.startswith("usage: ")


@pytest.mark.parametrize("case", ["broker_count", "account_count", "mismatch"])
def test_cli_cardinality_and_mismatch_diagnostics_hide_all_account_values(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    database: DatabaseStep,
    account_secrets: dict[str, str],
    case: str,
) -> None:
    enabled = account_secrets["enabled_broker"]
    other_broker = account_secrets["account_broker"]
    account = (
        f"{{id: {account_secrets['account_id']}, broker: {other_broker}, "
        f"type: regular, label: {account_secrets['account_label']}}}"
    )
    second = "{id: SecondConfidentialId, broker: nordnet, type: regular, label: SecondConfidentialLabel}"
    brokers = (
        f"enabled: [{enabled}, {other_broker}]"
        if case == "broker_count"
        else f"enabled: [{enabled}]"
    )
    accounts = (
        f"accounts: [{account}, {second}]"
        if case == "account_count"
        else f"accounts: [{account}]"
    )
    (root / "config/local/brokers.yaml").write_text(brokers, encoding="utf-8")
    (root / "config/local/portfolio.yaml").write_text(accounts, encoding="utf-8")

    assert run(monkeypatch, "health") == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err.startswith("Invalid settings:\n")
    expected = {
        "broker_count": "enabled: must have exactly one broker",
        "account_count": "accounts: must have exactly one account",
        "mismatch": "accounts: must use the enabled broker",
    }[case]
    assert expected in output.err
    for value in account_secrets.values():
        assert value not in output.err
    assert database.calls == 0


@pytest.mark.parametrize("command", [(), ("config",), *COMMANDS], ids=" ".join)
def test_help_works_with_invalid_settings(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: tuple[str, ...],
) -> None:
    monkeypatch.setenv("AIR_PROFILE", "staging")

    with pytest.raises(SystemExit) as stopped:
        run(monkeypatch, *command, "--help")

    assert stopped.value.code == 0
    assert capsys.readouterr().out.startswith("usage: ")


def test_secret_in_a_file_stops_the_command_without_showing_it(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (root / "config/local").mkdir(exist_ok=True)
    file = root / "config/local/providers.yaml"
    file.write_text("eodhd_api_key: fake-key-123", encoding="utf-8")

    assert run(monkeypatch, "config", "show") == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == (
        "Invalid settings:\n"
        "- config/local/providers.yaml: eodhd_api_key: "
        "must be set with AIR_PROVIDERS__EODHD_API_KEY, not in a file\n"
    )


def test_api_key_mode_stops_the_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AIR_MODELS__AUTH", "{mode: api_key}")

    assert run(monkeypatch, "health") == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == (
        "Invalid settings:\n- AIR_MODELS__AUTH: mode: must not be api_key "
        "while auth.disable_local_auth is true (config/models.yaml)\n"
    )


def test_secret_joined_to_a_name_is_not_shown(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    errors = set()
    for secret in ("ZmFrZQ", "ZmFrZQ" * 5):
        line = f"AIR_PROVIDERS__EODHD_API_KEY{secret}=="
        (root / ".env").write_text(line, encoding="utf-8")

        assert run(monkeypatch, "health") == 1

        output = capsys.readouterr()
        assert output.out == ""
        for part in ("ZmFr", "mFrZ", "FrZQ"):
            assert part not in output.err
        errors.add(output.err)
    # The same for a longer secret
    assert errors == {"Invalid settings:\n- .env: line 1: unknown AIR_ variable\n"}


def test_unreadable_path_stops_the_command_without_a_stack_trace(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (root / "config/local/portfolio.yaml").unlink()
    (root / "config/local").rmdir()
    (root / "config/local").write_text("", encoding="utf-8")

    assert run(monkeypatch, "health") == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == "Invalid settings:\n- config/local: cannot be read\n"


@pytest.mark.parametrize("command", COMMANDS, ids=" ".join)
def test_every_line_is_json_with_the_ids_of_its_run(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: tuple[str, ...],
) -> None:
    run_ids = []
    for _ in range(2):
        run(monkeypatch, *command)

        lines = log_lines(capsys.readouterr().err, command[0])
        assert lines
        for line in lines:
            written = datetime.fromisoformat(line["timestamp"])
            assert written.utcoffset() == timedelta(0)
            assert line["correlation_id"] == line["run_id"]
        (run_id,) = {line["run_id"] for line in lines}
        assert re.fullmatch("[0-9a-f]{32}", run_id)
        run_ids.append(run_id)
    assert run_ids[0] != run_ids[1]


@pytest.mark.parametrize("level", ["DEBUG", "INFO", "WARNING", "ERROR"])
@pytest.mark.parametrize("command", COMMANDS, ids=" ".join)
def test_first_line_has_the_settings_at_every_level(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: tuple[str, ...],
    level: str,
) -> None:
    monkeypatch.setenv("AIR_PROFILE", "demo")
    monkeypatch.setenv("AIR_LOGGING__LEVEL", level)
    run(monkeypatch, "config", "show")
    shown = capsys.readouterr().out

    run(monkeypatch, *command)

    first, *others = log_lines(capsys.readouterr().err, command[0])
    assert first["event"] == "command_started"
    assert first["level"] == "INFO"
    assert first["logger"] == main.__module__
    assert first["command"] == " ".join(command)
    assert first["profile"] == "demo"
    assert shown.startswith(
        "# profile: demo\n"
        f"# settings version: {first['settings_version']}\n"
        f"# settings hash: {first['settings_hash']}\n"
    )
    for line in others:
        assert not line.keys() & {"settings_version", "settings_hash"}


def test_library_message_during_start_up_is_not_the_first_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def log_at_each_step(frame: FrameType, event: str, arg: object) -> Any:
        """Do what another thread could do between any two steps."""
        if frame.f_globals.get("__name__") not in (logs.__name__, "logging"):
            return None
        logging.getLogger("yaml").warning("text")
        return log_at_each_step

    previous = sys.gettrace()
    sys.settrace(log_at_each_step)
    try:
        run(monkeypatch, "health")
    finally:
        sys.settrace(previous)

    events = [line["event"] for line in log_lines(capsys.readouterr().err)]
    assert events[0] == "command_started"
    assert "library_message" in events


@pytest.mark.parametrize("command", COMMANDS, ids=" ".join)
def test_last_line_has_the_outcome(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: tuple[str, ...],
) -> None:
    run(monkeypatch, *command)

    _, last = log_lines(capsys.readouterr().err, command[0])
    assert last["event"] == "command_finished"
    assert last["level"] == "INFO"
    assert last["logger"] == main.__module__
    assert last["command"] == " ".join(command)
    assert last["outcome"] == ("not_implemented" if command[0] in STUBS else "ok")
    assert type(last["duration_ms"]) is int
    assert last["duration_ms"] >= 0


def test_duration_is_the_time_the_command_took(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    plant(monkeypatch, lambda: time.sleep(0.2))
    before = time.perf_counter()

    run(monkeypatch, "config", "show")

    total = (time.perf_counter() - before) * 1000
    # A sleep can end slightly early
    assert 150 < log_lines(capsys.readouterr().err)[-1]["duration_ms"] <= total


def test_library_warning_has_the_ids_but_not_its_text(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_values: dict[str, str],
) -> None:
    def warn() -> None:
        logging.getLogger("yaml").warning("bought %s", fake_values["amount"])

    def warn_twice() -> None:
        warn()
        thread = threading.Thread(target=warn)
        thread.start()
        thread.join()

    plant(monkeypatch, warn_twice)

    run(monkeypatch, "config", "show")

    output = capsys.readouterr().err
    assert "bought" not in output
    assert fake_values["amount"] not in output
    first, *messages, last = log_lines(output)
    assert last["event"] == "command_finished"
    assert len(messages) == 2
    for line in messages:
        assert line["event"] == "library_message"
        assert line["level"] == "WARNING"
        for name in ("run_id", "correlation_id"):
            assert line[name] == first[name]


def test_duration_removed_from_the_setting_is_not_written(
    documented: dict[str, dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fields = documented["logging"]["allowed_fields"]
    fields.remove("duration_ms")
    monkeypatch.setenv("AIR_LOGGING__ALLOWED_FIELDS", json.dumps(fields))

    run(monkeypatch, "health")

    lines = log_lines(capsys.readouterr().err)
    assert [line["event"] for line in lines] == ["command_started", "command_finished"]
    for line in lines:
        assert "duration_ms" not in line


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ("", "the following arguments are required: command"),
        ("unknown", "argument command: invalid choice: 'unknown' (choose from "),
        ("config", "the following arguments are required: config_command"),
        ("health extra", "unrecognized arguments: extra"),
        ("config show --extra", "unrecognized arguments: --extra"),
    ],
)
def test_wrong_usage_gives_only_the_usage_message(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    arguments: str,
    message: str,
) -> None:
    with pytest.raises(SystemExit) as stopped:
        run(monkeypatch, *arguments.split())

    assert stopped.value.code == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err.startswith("usage: ")
    assert f": error: {message}" in output.err.splitlines()[-1]
    assert "run_id" not in output.err


# The child process replaces the start-up step as the `database` fixture does
STEP = f"""
from {DatabaseError.__module__} import DatabaseError
def step(loaded):
    if {{failure!r}}:
        raise DatabaseError({{failure!r}}, "0002")
cli.prepare_database = step
cli.make_token_check = lambda loaded, clock: None
"""


def run_process(
    *command: str,
    setup: str = "",
    stdout: int = subprocess.PIPE,
    failure: DatabaseFailure | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a command in its own process, after changing its code with `setup`."""
    lines = [
        f"import sys, {main.__module__} as cli",
        STEP.format(failure=failure),
        setup,
        "sys.exit(cli.main())",
    ]
    return subprocess.run(
        [sys.executable, "-c", "\n".join(lines), *command],
        check=False,
        stdout=stdout,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        timeout=60,
    )


def test_process_writes_only_log_lines_to_standard_error() -> None:
    result = run_process("health")

    assert result.returncode == 0
    assert HEALTH.fullmatch(result.stdout)
    events = [line["event"] for line in log_lines(result.stderr)]
    assert events == ["command_started", "command_finished"]


def fail_in(place: str, error: BaseException, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make `config show` fail while it runs, or while its settings load."""

    def fail() -> None:
        raise error

    if place == "command":
        plant(monkeypatch, fail)
    else:
        monkeypatch.setattr(f"{main.__module__}.load_settings", fail)


both_places = pytest.mark.parametrize("place", ["command", "settings"])


@both_places
@pytest.mark.parametrize("kind", [ValueError, SystemExit])
def test_unexpected_error_shows_only_its_type_and_the_run_id(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_values: dict[str, str],
    place: str,
    kind: type[BaseException],
) -> None:
    text = " ".join(fake_values.values())
    error = kind(text)
    error.add_note(text)
    error.__cause__ = KeyError(text)
    fail_in(place, error, monkeypatch)

    assert run(monkeypatch, "config", "show") == 1

    output = capsys.readouterr()
    assert output.out == ""
    for value in fake_values.values():
        assert value not in output.err
    lines = output.err.splitlines()
    (plain,) = [line for line in lines if not line.startswith("{")]
    message = re.fullmatch(r"Unexpected error: (\w+) \(run id ([0-9a-f]{32})\)", plain)
    assert message
    assert message[1] == kind.__name__
    if place == "settings":
        assert lines == [plain]
        return
    started, logged, finished = map(json.loads, (lines[0], lines[1], lines[3]))
    assert started["run_id"] == message[2]
    assert logged["event"] == "unexpected_error"
    assert logged["level"] == "ERROR"
    assert logged["error_type"] == kind.__name__
    assert logged["error_location"].startswith(f"{main.__module__}:")
    assert finished["event"] == "command_finished"
    assert finished["outcome"] == "failed"


@both_places
def test_error_with_a_private_class_name_is_shown_as_exception(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_values: dict[str, str],
    place: str,
) -> None:
    kind = type(f"{fake_values['token']}\nsecond line", (Exception,), {})
    fail_in(place, kind(), monkeypatch)

    assert run(monkeypatch, "config", "show") == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert fake_values["token"] not in output.err
    lines = output.err.splitlines()
    (plain,) = [line for line in lines if not line.startswith("{")]
    assert re.fullmatch(r"Unexpected error: Exception \(run id [0-9a-f]{32}\)", plain)


@both_places
def test_ctrl_c_gives_130_without_a_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], place: str
) -> None:
    fail_in(place, KeyboardInterrupt(), monkeypatch)

    assert run(monkeypatch, "config", "show") == 130

    output = capsys.readouterr()
    assert output.out == ""
    lines = log_lines(output.err)
    if place == "settings":
        assert lines == []
        return
    assert [line["event"] for line in lines] == ["command_started", "command_finished"]
    assert lines[-1]["outcome"] == "failed"


@pytest.mark.parametrize(
    ("argument", "code", "outcome"), [(None, 0, "ok"), (0, 0, "ok"), (3, 3, "failed")]
)
def test_exit_with_a_code_keeps_it(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    argument: int | None,
    code: int,
    outcome: str,
) -> None:
    fail_in("command", SystemExit(argument), monkeypatch)

    assert run(monkeypatch, "config", "show") == code

    lines = log_lines(capsys.readouterr().err)
    assert [line["event"] for line in lines] == ["command_started", "command_finished"]
    assert lines[-1]["outcome"] == outcome


@pytest.fixture
def closed_pipe() -> Iterator[int]:
    """The end to write to, of a pipe that nothing reads."""
    reader, writer = os.pipe()
    os.close(reader)
    yield writer
    os.close(writer)


# The last one does not fit in Python's buffer, so `print` itself fails
@pytest.mark.parametrize(
    ("command", "label_size"),
    [(("health",), 0), (("config", "show"), 0), (("config", "show"), 20_000)],
    ids=["health", "config show", "large config show"],
)
def test_output_to_a_closed_pipe_is_an_unexpected_error(
    closed_pipe: int,
    monkeypatch: pytest.MonkeyPatch,
    command: tuple[str, ...],
    label_size: int,
) -> None:
    monkeypatch.setenv("AIR_LOGGING__TRACING", "{exporter: console}")
    account = {
        "id": "main",
        "broker": "nordnet",
        "type": "regular",
        "label": "x" * label_size or "synthetic",
    }
    monkeypatch.setenv("AIR_PORTFOLIO__ACCOUNTS", json.dumps([account]))

    result = run_process(*command, stdout=closed_pipe)

    assert result.returncode == 1
    first, second, plain, *others = result.stderr.splitlines()
    started, logged, span, finished = map(json.loads, (first, second, *others))
    assert started["event"] == "command_started"
    assert logged["event"] == "unexpected_error"
    # Windows has no error type of its own for this
    assert logged["error_type"] in ("BrokenPipeError", "OSError")
    run_id = started["run_id"]
    assert plain == f"Unexpected error: {logged['error_type']} (run id {run_id})"
    assert span["status"] == {"status_code": "ERROR"}
    assert span["attributes"]["error_type"] == logged["error_type"]
    assert finished["event"] == "command_finished"
    assert finished["outcome"] == "failed"


def test_ctrl_c_with_output_left_for_a_closed_pipe_gives_130(closed_pipe: int) -> None:
    setup = """
def stop(settings):
    print("part of the output")
    raise KeyboardInterrupt
cli.masked = stop
"""

    result = run_process("config", "show", setup=setup, stdout=closed_pipe)

    assert result.returncode == 130
    lines = log_lines(result.stderr)
    assert [line["event"] for line in lines] == ["command_started", "command_finished"]
    assert lines[-1]["outcome"] == "failed"


@pytest.mark.parametrize("command", COMMANDS, ids=" ".join)
def test_without_standard_output_only_a_command_that_needs_it_fails(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: tuple[str, ...],
) -> None:
    monkeypatch.setattr("sys.stdout", None)

    assert run(monkeypatch, *command) == 1

    lines = capsys.readouterr().err.splitlines()
    outcome = "not_implemented" if command[0] in STUBS else "failed"
    assert json.loads(lines[-1])["outcome"] == outcome


def test_help_lists_every_command_with_a_description(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def listed(*command: str) -> list[str]:
        with pytest.raises(SystemExit) as stopped:
            run(monkeypatch, *command, "--help")
        assert stopped.value.code == 0
        output = capsys.readouterr().out
        usage = re.search(r"{(.+?)}", output)
        assert usage
        names = usage[1].split(",")
        for name in names:
            assert re.search(rf"^    {name} +\w+", output, re.MULTILINE)
        return names

    names = listed()
    assert sorted(names) == sorted([*STUBS, "import", "status", "health", "config"])
    names.remove("config")
    names += [f"config {name}" for name in listed("config")]
    # Logs and traces may name exactly these commands
    assert sorted(names) == sorted(log_fields.COMMANDS)


def files_in(folder: Path) -> dict[Path, tuple[int, bytes]]:
    return {
        path: (path.stat().st_mtime_ns, path.read_bytes() if path.is_file() else b"")
        for path in folder.rglob("*")
    }


@pytest.mark.parametrize("stub", STUBS)
def test_stub_says_it_is_not_implemented_and_changes_nothing(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    stub: str,
) -> None:
    before = files_in(root)

    assert run(monkeypatch, stub) == 1

    assert files_in(root) == before
    output = capsys.readouterr()
    assert output.out == ""
    first, message, last = output.err.splitlines()
    assert json.loads(first)["event"] == "command_started"
    assert message == f"{stub} is not implemented yet"
    assert json.loads(last)["outcome"] == "not_implemented"


@pytest.mark.parametrize(
    "arguments",
    [
        "allocate 20000",
        "scorecard -5 --x=1 y",
        "run -- z",
        "sell-check --hel",
        "report --",
    ]
    + ["allocate --help=20000", "allocate -h20000"],
)
def test_stub_ignores_its_arguments(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], arguments: str
) -> None:
    stub, *ignored = arguments.split()

    assert run(monkeypatch, stub, *ignored) == 1

    output = capsys.readouterr()
    assert output.out == ""
    first, message, last = output.err.splitlines()
    assert message == f"{stub} is not implemented yet"
    started, finished = json.loads(first), json.loads(last)
    assert finished["outcome"] == "not_implemented"
    assert started["command"] == finished["command"] == stub
    # The ids, times and hash are random, so a short argument can be part of them
    for line in (started, finished):
        assert not {str(value) for value in line.values()} & set(ignored)


def test_private_argument_of_a_stub_is_not_shown(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_values: dict[str, str],
) -> None:
    values = [value.removesuffix(" DKK") for value in fake_values.values()]

    assert run(monkeypatch, "allocate", *values, f"--to={values[0]}") == 1

    output = capsys.readouterr()
    assert output.out == ""
    for value in values:
        assert value not in output.err


@pytest.mark.parametrize("command", COMMANDS, ids=" ".join)
def test_every_command_gives_one_span(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: tuple[str, ...],
) -> None:
    monkeypatch.setenv("AIR_LOGGING__TRACING", "{exporter: console}")

    run(monkeypatch, *command)

    # Written between the last two log lines, and the only one
    started, span, finished = log_lines(capsys.readouterr().err, command[0])
    assert started["event"] == "command_started"
    assert finished["event"] == "command_finished"
    assert span["name"] == " ".join(command)
    assert span["attributes"] == {
        "run_id": started["run_id"],
        "correlation_id": started["correlation_id"],
        "command": started["command"],
        "profile": started["profile"],
        "settings_hash": started["settings_hash"],
        "settings_version": started["settings_version"],
        "outcome": finished["outcome"],
    }
    code = "OK" if finished["outcome"] == "ok" else "ERROR"
    assert span["status"] == {"status_code": code}


@pytest.mark.parametrize(
    ("kind", "code"), [(ValueError, 1), (SystemExit, 1), (KeyboardInterrupt, 130)]
)
def test_span_of_a_failed_command_has_only_the_type_and_location(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_values: dict[str, str],
    kind: type[BaseException],
    code: int,
) -> None:
    monkeypatch.setenv("AIR_LOGGING__TRACING", "{exporter: console}")
    fail_in("command", kind(" ".join(fake_values.values())), monkeypatch)

    assert run(monkeypatch, "config", "show") == code

    output = capsys.readouterr().err
    for value in fake_values.values():
        assert value not in output
    *_, span, finished = (
        json.loads(line) for line in output.splitlines() if line.startswith("{")
    )
    assert finished["outcome"] == span["attributes"]["outcome"] == "failed"
    assert span["status"] == {"status_code": "ERROR"}
    assert span["events"] == []
    assert span["attributes"]["error_type"] == kind.__name__
    assert span["attributes"]["error_location"].startswith(f"{main.__module__}:")


def test_span_of_a_command_that_exits_normally_has_no_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AIR_LOGGING__TRACING", "{exporter: console}")
    fail_in("command", SystemExit(0), monkeypatch)

    assert run(monkeypatch, "config", "show") == 0

    _, span, _ = log_lines(capsys.readouterr().err)
    assert span["status"] == {"status_code": "OK"}
    assert "error_type" not in span["attributes"]


@pytest.fixture
def silent_receiver() -> Iterator[socket.socket]:
    """A receiver that gets a connection and never answers."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        yield server


def send_traces_to(
    receiver: socket.socket, seconds: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    endpoint = f"http://127.0.0.1:{receiver.getsockname()[1]}/v1/traces"
    tracing = {"exporter": "otlp", "otlp_endpoint": endpoint}
    tracing["otlp_timeout_seconds"] = seconds
    monkeypatch.setenv("AIR_LOGGING__TRACING", json.dumps(tracing))


def test_process_ends_in_time_when_the_receiver_never_answers(
    silent_receiver: socket.socket, monkeypatch: pytest.MonkeyPatch
) -> None:
    times = []
    for exporter in ("none", "otlp"):
        if exporter == "otlp":
            send_traces_to(silent_receiver, 1, monkeypatch)
        before = time.perf_counter()
        result = run_process("health")
        times.append(time.perf_counter() - before)

    assert times[1] - times[0] < 2
    assert result.returncode == 0
    assert HEALTH.fullmatch(result.stdout)
    _, failed, finished = log_lines(result.stderr)
    assert failed["event"] == "trace_export_failed"
    assert finished["event"] == "command_finished"
    assert finished["outcome"] == "ok"
    # Without the wait for the receiver
    assert finished["duration_ms"] < 500


@pytest.mark.parametrize("place", ["start_command_span", "export"])
def test_ctrl_c_while_tracing_still_writes_the_last_line(
    silent_receiver: socket.socket,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    place: str,
) -> None:
    def interrupt(*arguments: object) -> None:
        raise KeyboardInterrupt

    def interrupt_export() -> None:
        connection, _ = silent_receiver.accept()
        with connection:
            _thread.interrupt_main()
            finished.wait(10)

    finished = threading.Event()
    if place == "export":
        send_traces_to(silent_receiver, 8, monkeypatch)
        threading.Thread(target=interrupt_export, daemon=True).start()
    else:
        monkeypatch.setattr(f"{main.__module__}.{place}", interrupt)

    assert run(monkeypatch, "health") == 130

    finished.set()
    output = capsys.readouterr()
    if place == "export":
        assert HEALTH.fullmatch(output.out)
    else:
        assert output.out == ""
    lines = log_lines(output.err)
    assert [line["event"] for line in lines] == ["command_started", "command_finished"]
    assert lines[-1]["outcome"] == "failed"


def test_default_exporter_writes_no_span_and_opens_no_connection(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = []

    def refuse(*arguments: object, **options: object) -> None:
        calls.append(arguments)
        raise ConnectionRefusedError

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)

    assert run(monkeypatch, "health") == 0

    events = [line.get("event") for line in log_lines(capsys.readouterr().err)]
    assert events == ["command_started", "command_finished"]
    assert calls == []


def test_failed_export_does_not_change_the_result(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with socket.socket() as closed:
        # Bound but not listening, so nothing else can use the port
        closed.bind(("127.0.0.1", 0))
        send_traces_to(closed, 1, monkeypatch)

        assert run(monkeypatch, "health") == 0

    output = capsys.readouterr()
    assert HEALTH.fullmatch(output.out)
    _, failed, finished = log_lines(output.err)
    assert failed["event"] == "trace_export_failed"
    assert finished["event"] == "command_finished"
    assert finished["outcome"] == "ok"


def test_private_argument_of_a_stub_is_not_in_the_span(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_values: dict[str, str],
) -> None:
    monkeypatch.setenv("AIR_LOGGING__TRACING", "{exporter: console}")
    values = [value.removesuffix(" DKK") for value in fake_values.values()]

    assert run(monkeypatch, "allocate", *values, f"--to={values[0]}") == 1

    output = capsys.readouterr().err
    _, span, _ = log_lines(output, "allocate")
    assert span["name"] == "allocate"
    for value in values:
        assert value not in output


def test_invalid_opentelemetry_variable_prints_no_stack_trace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OTEL_PYTHON_CONTEXT", "nonsense")

    result = run_process("health")

    assert result.returncode == 0
    assert HEALTH.fullmatch(result.stdout)
    events = [line["event"] for line in log_lines(result.stderr)]
    assert events == ["command_started", "command_finished"]


@pytest.mark.parametrize("command", COMMANDS, ids=" ".join)
def test_demo_with_another_database_stops_every_command(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: tuple[str, ...],
) -> None:
    monkeypatch.setenv("AIR_PROFILE", "demo")
    monkeypatch.setenv("AIR_DATABASE__NAME", "research")

    assert run(monkeypatch, *command) == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == (
        "Invalid settings:\n"
        "- AIR_DATABASE__NAME: must end in _demo in the demo profile\n"
    )


# Broker mappings at start-up (spec 008)

MAPPING = "config/brokers/nordnet.yaml"


def break_mapping(root: Path) -> None:
    """Leave out the column of the amount, as quickstart step 3 does."""
    path = root / MAPPING
    text = path.read_text(encoding="utf-8")
    assert "\n    amount: Beløb\n" in text
    path.write_text(text.replace("\n    amount: Beløb\n", "\n"), encoding="utf-8")


def test_config_show_lists_the_mapping_after_the_hash(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(monkeypatch, "config", "show") == 0

    lines = capsys.readouterr().out.splitlines()
    assert lines[2].startswith("# settings hash: ")
    assert lines[3] == "# broker mapping: nordnet, version 3, " + MAPPING
    assert not lines[4].startswith("#")
    assert "  account_hash_key: null" in lines


@pytest.mark.parametrize("command", [("health",), ("config", "show")], ids=" ".join)
def test_broken_mapping_stops_the_command(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    database: DatabaseStep,
    command: tuple[str, ...],
) -> None:
    break_mapping(root)

    assert run(monkeypatch, *command) == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == (
        "Invalid settings:\n"
        f"- {MAPPING}: transactions.columns: must bind amount\n"
        f"- {MAPPING}: transactions.currency_of.amount: must be an amount field that "
        "is bound in columns\n"
    )
    assert "Beløb" not in output.err
    assert database.calls == 0


@pytest.mark.parametrize("command", [(), ("health",), ("config", "show")], ids=" ".join)
def test_help_works_with_a_broken_mapping(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: tuple[str, ...],
) -> None:
    break_mapping(root)

    with pytest.raises(SystemExit) as stopped:
        run(monkeypatch, *command, "--help")

    assert stopped.value.code == 0
    assert capsys.readouterr().out.startswith("usage: ")


def test_hash_of_health_includes_the_mapping(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run(monkeypatch, "health")
    before = capsys.readouterr().out.splitlines()[0]
    path = root / MAPPING
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("version: 3", "version: 4"), encoding="utf-8")

    run(monkeypatch, "health")

    after = capsys.readouterr().out.splitlines()[0]
    assert before.startswith("configuration: ok")
    assert after.startswith("configuration: ok")
    assert after != before


def enable_example(root: Path) -> None:
    """A copy of the made-up broker's mapping, enabled in config/local/."""
    folder = root / "config/local/brokers"
    folder.mkdir(parents=True)
    example = TESTS / "fixtures/synthetic/brokers/examplebroker"
    (folder / "examplebroker.yaml").write_text(
        (example / "examplebroker.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (root / "config/local/brokers.yaml").write_text(
        "enabled: [examplebroker]\n", encoding="utf-8"
    )
    (root / "config/local/portfolio.yaml").write_text(
        "accounts: [{id: main, broker: examplebroker, type: regular, label: Synthetic}]\n",
        encoding="utf-8",
    )


def shown_mappings(output: str) -> list[str]:
    return [line for line in output.splitlines() if line.startswith("# broker mapping")]


@pytest.mark.parametrize("profile", ["dev", "prod"])
def test_config_show_lists_a_local_mapping(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    profile: str,
) -> None:
    monkeypatch.setenv("AIR_PROFILE", profile)
    run(monkeypatch, "config", "show")
    before = capsys.readouterr().out.splitlines()[2]
    enable_example(root)

    assert run(monkeypatch, "config", "show") == 0

    output = capsys.readouterr().out
    assert shown_mappings(output) == [
        "# broker mapping: examplebroker, version 1, "
        "config/local/brokers/examplebroker.yaml",
    ]
    assert output.splitlines()[2] != before


@pytest.mark.parametrize("profile", ["demo", "test"])
def test_demo_and_test_load_only_shipped_mappings(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    profile: str,
) -> None:
    enable_example(root)
    (root / "config/local/brokers/nordnet.yaml").write_text("broker: [\n")
    monkeypatch.setenv("AIR_PROFILE", profile)

    assert run(monkeypatch, "config", "show") == 0

    assert shown_mappings(capsys.readouterr().out) == [
        "# broker mapping: nordnet, version 3, config/brokers/nordnet.yaml"
    ]


# import (specs/009-import-ledger-storage/contracts/cli.md)


class Terminal(io.StringIO):
    """Standard input that is a terminal, with the lines the user types."""

    def isatty(self) -> bool:
        return True


class NoTerminal(io.StringIO):
    def isatty(self) -> bool:
        return False

    def readline(self, size: int | None = -1, /) -> str:
        raise AssertionError("nothing may be read without a terminal")


FILE_DATE = date(2026, 12, 8)


def import_output(capsys: pytest.CaptureFixture[str]) -> tuple[str, list[str]]:
    """Standard output, and standard error without the log lines."""
    output = capsys.readouterr()
    errors = [line for line in output.err.splitlines() if not line.startswith("{")]
    return output.out, errors


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--as-of", "2026-12-01", "--yes"], "not allowed with argument"),
        (["--yes", "--as-of", "2026-12-01"], "not allowed with argument"),
        (["--as-of", "01-12-2026"], "argument --as-of: must be a date as YYYY-MM-DD"),
        (["--as-of", "2026-13-01"], "argument --as-of: must be a date as YYYY-MM-DD"),
        (["--as-of"], "expected one argument"),
        (["--yes=1"], "ignored explicit argument"),
        (["--other"], "unrecognized arguments: --other"),
    ],
)
def test_usage_errors_stop_before_anything_runs(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    database: DatabaseStep,
    importer: ImportStep,
    arguments: list[str],
    message: str,
) -> None:
    with pytest.raises(SystemExit) as stopped:
        run(monkeypatch, "import", *arguments)

    assert stopped.value.code == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert message in output.err
    assert (database.calls, importer.calls) == (0, 0)


def test_retry_failed_is_passed_on_and_is_off_by_default(
    monkeypatch: pytest.MonkeyPatch, importer: ImportStep
) -> None:
    assert run(monkeypatch, "import") == 0
    assert importer.retry_failed is False

    assert run(monkeypatch, "import", "--retry-failed") == 0
    assert importer.retry_failed is True


def test_retry_failed_can_be_given_with_as_of_or_yes(
    monkeypatch: pytest.MonkeyPatch, importer: ImportStep
) -> None:
    importer.questions = [("a.csv", FILE_DATE)]

    assert run(monkeypatch, "import", "--retry-failed", "--yes") == 0
    assert importer.retry_failed is True
    assert importer.answers == [AsOfAnswer(FILE_DATE, AsOfSource.FILE_TIME)]

    assert run(monkeypatch, "import", "--as-of", "2026-12-01", "--retry-failed") == 0
    assert importer.retry_failed is True
    assert importer.answers == [AsOfAnswer(date(2026, 12, 1), AsOfSource.USER)]


def test_retry_failed_takes_no_value_and_belongs_to_import_only(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    with pytest.raises(SystemExit) as stopped:
        run(monkeypatch, "import", "--retry-failed=1")
    assert stopped.value.code == 2
    with pytest.raises(SystemExit) as other:
        run(monkeypatch, "status", "--retry-failed")
    assert other.value.code == 2
    assert importer.calls == 0
    assert "ignored explicit argument" in capsys.readouterr().err


def test_a_future_as_of_date_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    database: DatabaseStep,
    importer: ImportStep,
) -> None:
    assert run(monkeypatch, "import", "--as-of", "2026-12-10") == 2

    output = capsys.readouterr()
    assert "argument --as-of: must not be after today" in output.err
    assert output.out == ""
    assert (database.calls, importer.calls) == (0, 0)


def test_today_is_in_the_markets_timezone(
    monkeypatch: pytest.MonkeyPatch, clock: FrozenClock, importer: ImportStep
) -> None:
    # 00:30 on 10 December in Copenhagen
    clock.set(datetime(2026, 12, 9, 23, 30, tzinfo=UTC))
    importer.questions = [("holdings.csv", FILE_DATE)]

    assert run(monkeypatch, "import", "--as-of", "2026-12-10") == 0

    assert importer.answers == [AsOfAnswer(date(2026, 12, 10), AsOfSource.USER)]


def test_as_of_answers_every_question_without_asking(
    monkeypatch: pytest.MonkeyPatch, importer: ImportStep
) -> None:
    monkeypatch.setattr("sys.stdin", NoTerminal())
    importer.questions = [("a.csv", FILE_DATE), ("b.csv", date(2026, 11, 1))]

    assert run(monkeypatch, "import", "--as-of", "2026-12-01") == 0

    assert importer.answers == [AsOfAnswer(date(2026, 12, 1), AsOfSource.USER)] * 2


def test_yes_accepts_each_file_date_without_asking(
    monkeypatch: pytest.MonkeyPatch, importer: ImportStep
) -> None:
    monkeypatch.setattr("sys.stdin", NoTerminal())
    importer.questions = [("a.csv", FILE_DATE), ("b.csv", date(2026, 11, 1))]

    assert run(monkeypatch, "import", "--yes") == 0

    assert importer.answers == [
        AsOfAnswer(FILE_DATE, AsOfSource.FILE_TIME),
        AsOfAnswer(date(2026, 11, 1), AsOfSource.FILE_TIME),
    ]


PROMPT = "Snapshot date for holdings.csv [2026-12-08]: "
INVALID = "Give a date as YYYY-MM-DD, not after today.\n"


@pytest.mark.parametrize(
    ("typed", "answer", "shown"),
    [
        ("\n", AsOfAnswer(FILE_DATE, AsOfSource.FILE_TIME), PROMPT),
        ("  \n", AsOfAnswer(FILE_DATE, AsOfSource.FILE_TIME), PROMPT),
        ("2026-12-01\n", AsOfAnswer(date(2026, 12, 1), AsOfSource.USER), PROMPT),
        ("2026-12-09\n", AsOfAnswer(date(2026, 12, 9), AsOfSource.USER), PROMPT),
        (
            "yesterday\n2026-12-01\n",
            AsOfAnswer(date(2026, 12, 1), AsOfSource.USER),
            PROMPT + INVALID + PROMPT,
        ),
        (
            "2026-12-10\n\n",
            AsOfAnswer(FILE_DATE, AsOfSource.FILE_TIME),
            PROMPT + INVALID + PROMPT,
        ),
        ("", None, PROMPT + "\n"),
        ("bad\n", None, PROMPT + INVALID + PROMPT + "\n"),
    ],
    ids=[
        "enter",
        "spaces",
        "a date",
        "today",
        "a bad date, then a date",
        "a future date, then enter",
        "end of input",
        "a bad date, then end of input",
    ],
)
def test_a_terminal_asks_for_the_snapshot_date(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
    typed: str,
    answer: AsOfAnswer | None,
    shown: str,
) -> None:
    monkeypatch.setattr("sys.stdin", Terminal(typed))
    importer.questions = [("holdings.csv", FILE_DATE)]

    run(monkeypatch, "import")

    assert importer.answers == [answer]
    output, _ = import_output(capsys)
    assert output.startswith(shown)


def test_without_a_terminal_nothing_is_asked(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    monkeypatch.setattr("sys.stdin", NoTerminal())
    importer.questions = [("holdings.csv", FILE_DATE)]

    run(monkeypatch, "import")

    assert importer.answers == [None]
    assert "Snapshot date" not in capsys.readouterr().out


def warning(row: int) -> RowWarning:
    return RowWarning(ExportKind.TRANSACTIONS, row, "type Gave is not in the mapping")


EVERY_OUTCOME = (
    FileOutcome(
        name="holdings.csv",
        outcome=Outcome.IMPORTED,
        broker="nordnet",
        kind=ExportKind.HOLDINGS,
        rows_new=14,
    ),
    FileOutcome(
        name="transactions.csv",
        outcome=Outcome.IMPORTED,
        broker="nordnet",
        kind=ExportKind.TRANSACTIONS,
        rows_new=120,
        rows_duplicate=37,
        warnings=(warning(7),),
    ),
    FileOutcome(
        name="copy.csv",
        outcome=Outcome.DUPLICATE,
        broker="nordnet",
        kind=ExportKind.TRANSACTIONS,
    ),
    FileOutcome(
        name="notes.txt",
        outcome=Outcome.FAILED,
        reason=FailureReason.UNRECOGNISED,
        report="data/imports/failed/notes.txt.error.txt",
    ),
    FileOutcome(
        name="big.csv",
        outcome=Outcome.FAILED,
        reason=FailureReason.TOO_LARGE,
        report="data/imports/failed/big.csv.error.txt",
    ),
    FileOutcome(
        name="bad.csv",
        outcome=Outcome.FAILED,
        broker="nordnet",
        kind=ExportKind.TRANSACTIONS,
        reason=FailureReason.INVALID_ROWS,
        error_count=3,
        report="data/imports/failed/bad.csv.error.txt",
    ),
    FileOutcome(
        name="other.csv",
        outcome=Outcome.HELD,
        broker="nordnet",
        kind=ExportKind.HOLDINGS,
        held=HeldReason.NO_ACCOUNT,
    ),
    FileOutcome(
        name="old.csv",
        outcome=Outcome.IMPORTED,
        broker="nordnet",
        kind=ExportKind.HOLDINGS,
        rows_new=9,
        notes=(Note.NOT_CURRENT,),
    ),
    FileOutcome(
        name="mine.csv",
        outcome=Outcome.HELD,
        broker="nordnet",
        kind=ExportKind.TRANSACTIONS,
        held=HeldReason.OTHER_ACCOUNT,
        account_id="depot",
    ),
    FileOutcome(
        name="undated.csv",
        outcome=Outcome.HELD,
        broker="nordnet",
        kind=ExportKind.HOLDINGS,
        held=HeldReason.NO_SNAPSHOT_DATE,
    ),
    FileOutcome(
        name="empty.csv",
        outcome=Outcome.IMPORTED,
        broker="nordnet",
        kind=ExportKind.HOLDINGS,
        warnings=(RowWarning(ExportKind.HOLDINGS, None, EMPTY_SNAPSHOT), warning(4)),
    ),
    FileOutcome(
        name="stuck.csv",
        outcome=Outcome.DUPLICATE,
        broker="nordnet",
        kind=ExportKind.TRANSACTIONS,
        notes=(Note.NOT_MOVED,),
    ),
    # Review finding 3
    FileOutcome(name="locked.csv", outcome=Outcome.HELD, held=HeldReason.UNREADABLE),
    FileOutcome(
        name="broken.csv",
        outcome=Outcome.FAILED,
        broker="nordnet",
        kind=ExportKind.TRANSACTIONS,
        reason=FailureReason.INTERNAL_ERROR,
        report="data/imports/failed/broken.csv.error.txt",
    ),
    # Review finding 5
    FileOutcome(
        name="unreported.txt",
        outcome=Outcome.FAILED,
        reason=FailureReason.UNRECOGNISED,
        notes=(Note.NO_REPORT,),
    ),
)


def test_each_file_gets_a_line_and_the_run_a_summary(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    importer.summary = ImportSummary(EVERY_OUTCOME, retention=RetentionResult(2, 0))

    assert run(monkeypatch, "import") == 1

    output, errors = import_output(capsys)
    assert output == (
        "holdings.csv: nordnet holdings, imported, 14 new\n"
        "transactions.csv: nordnet transactions, imported, 120 new, 37 duplicate, "
        "1 warning\n"
        "  transactions, row 7: type Gave is not in the mapping\n"
        "copy.csv: nordnet transactions, duplicate file\n"
        "notes.txt: failed, matched no enabled mapping; report "
        "data/imports/failed/notes.txt.error.txt\n"
        "big.csv: failed, larger than 20 MB; report "
        "data/imports/failed/big.csv.error.txt\n"
        "bad.csv: nordnet transactions, failed, 3 errors; report "
        "data/imports/failed/bad.csv.error.txt\n"
        "other.csv: nordnet holdings, held back: no account for nordnet in "
        "portfolio.accounts\n"
        "old.csv: nordnet holdings, imported, 9 new; not the current snapshot, a "
        "later one exists\n"
        "mine.csv: nordnet transactions, held back: the export belongs to another "
        "nordnet account (account depot), which is not supported yet, or "
        "AIR_BROKERS__ACCOUNT_HASH_KEY has changed\n"
        "undated.csv: nordnet holdings, held back: no snapshot date: run in a "
        "terminal, or give --as-of or --yes\n"
        "empty.csv: nordnet holdings, imported, 0 new, 2 warnings\n"
        "  holdings: no holdings: the snapshot is empty, so the account holds "
        "nothing\n"
        "  transactions, row 4: type Gave is not in the mapping\n"
        "stuck.csv: nordnet transactions, duplicate file; could not be moved; the "
        "next import records it again\n"
        "locked.csv: held back: could not be read (open in another program?)\n"
        "broken.csv: nordnet transactions, failed, internal error; report "
        "data/imports/failed/broken.csv.error.txt\n"
        "unreported.txt: failed, matched no enabled mapping; moved to failed, but "
        "its error report could not be written\n"
        "Imported 4, duplicate 2, failed 5, held back 4. Deleted 2 old files.\n"
    )
    assert errors == []


@pytest.mark.parametrize(
    "outcomes",
    [EVERY_OUTCOME[:3], EVERY_OUTCOME[2:3], ()],
    ids=["imported and duplicate", "duplicate only", "no files"],
)
def test_exit_zero_when_every_file_was_imported_or_a_duplicate(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
    outcomes: tuple[FileOutcome, ...],
) -> None:
    importer.summary = ImportSummary(outcomes, retention=RetentionResult(0, 3))

    assert run(monkeypatch, "import") == 0

    output, _ = import_output(capsys)
    assert output.endswith("Could not delete 3 old files.\n")


@pytest.mark.parametrize("index", [3, 4, 5, 6, 8, 9, 12, 13])
def test_exit_one_when_a_file_failed_or_was_held_back(
    monkeypatch: pytest.MonkeyPatch, importer: ImportStep, index: int
) -> None:
    importer.summary = ImportSummary((EVERY_OUTCOME[0], EVERY_OUTCOME[index]))

    assert run(monkeypatch, "import") == 1


def test_nothing_to_import(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    importer.summary = ImportSummary((), retention=RetentionResult(0, 0))

    assert run(monkeypatch, "import") == 0

    output, _ = import_output(capsys)
    assert output == "Nothing to import in data/imports. Deleted 0 old files.\n"


def test_a_created_import_folder_says_where_to_save_exports(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    importer.summary = ImportSummary((), folder_created=True)

    assert run(monkeypatch, "import") == 0

    output, _ = import_output(capsys)
    assert output == (
        "Created data/imports. Save your broker exports there, then run import "
        "again.\nNothing to import in data/imports.\n"
    )


def test_a_file_name_cannot_control_the_terminal(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    name = "a\x1b[2Jb\n.csv"
    importer.summary = ImportSummary((FileOutcome(name=name, outcome=Outcome.FAILED),))

    run(monkeypatch, "import")

    output, _ = import_output(capsys)
    assert output.splitlines()[0] == "a\\x1b[2Jb\\n.csv: failed"


@pytest.mark.parametrize("failure", get_args(DatabaseFailure))
def test_a_database_problem_stops_before_any_file(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    database: DatabaseStep,
    importer: ImportStep,
    failure: DatabaseFailure,
) -> None:
    database.failure = failure

    assert run(monkeypatch, "import") == 1

    output, errors = import_output(capsys)
    assert output == ""
    assert errors == [str(DatabaseError(failure, "0002"))]
    assert importer.calls == 0


def test_a_running_import_stops_the_second(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    importer.error = ImportRunning()

    assert run(monkeypatch, "import") == 1

    output, errors = import_output(capsys)
    assert (output, errors) == ("", ["Another import is running."])


def test_a_missing_hash_key_stops_before_any_file(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """With the real import step: the shipped Nordnet mapping hashes a column."""
    monkeypatch.undo()  # the real run_update, and no planted stand-ins
    monkeypatch.chdir(root)
    for name in list(os.environ):
        if name.upper().startswith("AIR_"):
            monkeypatch.delenv(name)
    step = DatabaseStep()
    monkeypatch.setattr(f"{main.__module__}.prepare_database", step)
    export = root / "data/imports/transactions.csv"
    export.parent.mkdir(parents=True)
    export.write_bytes(b"synthetic")
    before = files_in(root / "data")

    assert run(monkeypatch, "import", "--yes") == 1

    output, errors = import_output(capsys)
    assert output == ""
    assert errors == [
        "AIR_BROKERS__ACCOUNT_HASH_KEY must be set to hash account numbers."
    ]
    assert files_in(root / "data") == before


# status (specs/009-import-ledger-storage/contracts/cli.md)


def test_status_shows_each_account_and_kind(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    last = datetime(2026, 12, 8, 21, 14)  # noqa: DTZ001  shown as it is given
    status_step.report = StatusReport(
        (
            AccountStatus(
                "nordnet",
                "Nordnet depot",
                "regular",
                "nordnet",
                (
                    KindStatus(
                        ExportKind.HOLDINGS, last, 1, 14, 0, date(2026, 12, 8), 0
                    ),
                    KindStatus(ExportKind.TRANSACTIONS, last, 1, 120, 37, None, 1),
                ),
            ),
            AccountStatus(
                "examplebroker",
                "Example account",
                "pension",
                "examplebroker",
                (
                    KindStatus(ExportKind.HOLDINGS, None, None, 0, 0, None, 0),
                    KindStatus(ExportKind.TRANSACTIONS, None, None, 0, 0, None, 2),
                ),
            ),
        ),
        2,
    )

    assert run(monkeypatch, "status") == 0

    output, errors = import_output(capsys)
    assert output == (
        "Imports\n"
        "  nordnet (Nordnet depot, regular)\n"
        "    holdings      last 2026-12-08 21:14, 1 day ago, 14 new, 0 duplicate, "
        "snapshot as of 2026-12-08\n"
        "    transactions  last 2026-12-08 21:14, 1 day ago, 120 new, 37 duplicate, "
        "1 failed since\n"
        "  examplebroker (Example account, pension)\n"
        "    holdings      no imports yet\n"
        "    transactions  no imports yet, 2 failed\n"
        "  2 files failed before their broker was known since the last import.\n"
    )
    assert errors == []


@pytest.mark.parametrize(
    ("days", "shown"), [(0, "today"), (1, "1 day ago"), (12, "12 days ago")]
)
def test_status_shows_the_age_in_days(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
    days: int,
    shown: str,
) -> None:
    last = datetime(2026, 12, 8, 21, 14)  # noqa: DTZ001
    kind = KindStatus(ExportKind.TRANSACTIONS, last, days, 1, 0, None, 0)
    status_step.report = StatusReport(
        (AccountStatus("a", "A", "regular", "nordnet", (kind,)),), 1
    )

    run(monkeypatch, "status")

    output, _ = import_output(capsys)
    assert f"21:14, {shown}, 1 new" in output
    assert output.endswith(
        "  1 file failed before its broker was known since the last import.\n"
    )


def test_status_without_accounts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(monkeypatch, "status") == 0

    output, _ = import_output(capsys)
    assert output == "Imports\n  No accounts in portfolio.accounts.\n"


@pytest.mark.parametrize("failure", get_args(DatabaseFailure))
def test_status_stops_with_the_health_database_text(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    database: DatabaseStep,
    status_step: StatusStep,
    failure: DatabaseFailure,
) -> None:
    database.failure = failure

    assert run(monkeypatch, "status") == 1

    output, errors = import_output(capsys)
    assert output == ""
    assert errors == [str(DatabaseError(failure, "0002"))]
    assert status_step.calls == 0


def test_the_prompt_escapes_what_the_console_cannot_show(
    monkeypatch: pytest.MonkeyPatch, importer: ImportStep
) -> None:
    """Review finding 7: a cp1252 console and a name with a character outside it."""
    console = io.BytesIO()
    stdout = io.TextIOWrapper(console, encoding="cp1252", errors="strict")
    monkeypatch.setattr("sys.stdout", stdout)
    monkeypatch.setattr("sys.stdin", Terminal("bad\n\n"))
    importer.questions = [("holdings-✓.csv", FILE_DATE)]

    run(monkeypatch, "import")
    stdout.flush()

    assert importer.answers == [AsOfAnswer(FILE_DATE, AsOfSource.FILE_TIME)]
    shown = console.getvalue().decode("cp1252")
    prompt = "Snapshot date for holdings-\\u2713.csv [2026-12-08]: "
    assert shown.startswith(prompt + INVALID.replace("\n", os.linesep) + prompt)


# Spec 010: the Instruments line of `import` (contracts/cli.md)


def instruments_summary(**changes: int | bool) -> ResolutionSummary:
    values: dict[str, Any] = {
        "in_use": 14,
        "new": 2,
        "completed": 1,
        "unresolved": 3,
        "links_changed": 9,
        "changed": True,
    }
    return ResolutionSummary(**{**values, **changes})


@pytest.mark.parametrize(
    ("changes", "line"),
    [
        (
            {},
            "Instruments: 14 in use, 2 new, 1 completed, 3 unresolved. Run status for details.\n",
        ),
        (
            {"new": 0, "completed": 0},
            "Instruments: 14 in use, 0 new, 0 completed, 3 unresolved. Run status for details.\n",
        ),
        (
            {"unresolved": 0},
            "Instruments: 14 in use, 2 new, 1 completed.\n",
        ),
        (
            {
                "new": 0,
                "completed": 0,
                "unresolved": 0,
                "links_changed": 0,
                "changed": False,
            },
            "Instruments: 14 in use, no changes.\n",
        ),
        (
            {
                "new": 0,
                "completed": 0,
                "unresolved": 3,
                "links_changed": 0,
                "changed": False,
            },
            "Instruments: 14 in use, no changes, 3 unresolved. Run status for details.\n",
        ),
    ],
    ids=["all", "zeros", "none unresolved", "no changes", "no changes, unresolved"],
)
def test_the_instruments_line_follows_the_file_lines(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
    changes: dict[str, int | bool],
    line: str,
) -> None:
    importer.summary = ImportSummary(
        EVERY_OUTCOME[:1],
        retention=RetentionResult(0, 0),
        instruments=instruments_summary(**changes),
    )

    assert run(monkeypatch, "import") == 0

    output, _ = import_output(capsys)
    assert output == (
        "holdings.csv: nordnet holdings, imported, 14 new\n"
        f"{line}"
        "Imported 1, duplicate 0, failed 0, held back 0. Deleted 0 old files.\n"
    )


def test_the_instruments_line_is_shown_without_files(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    importer.summary = ImportSummary(
        (),
        retention=RetentionResult(0, 0),
        instruments=instruments_summary(
            unresolved=0, changed=False, new=0, completed=0
        ),
    )

    assert run(monkeypatch, "import") == 0

    output, _ = import_output(capsys)
    assert output == (
        "Instruments: 14 in use, no changes.\n"
        "Nothing to import in data/imports. Deleted 0 old files.\n"
    )


def test_a_failed_resolution_is_said_and_gives_exit_one(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    importer.summary = ImportSummary(
        EVERY_OUTCOME[:1], retention=RetentionResult(0, 0), instruments_failed=True
    )

    assert run(monkeypatch, "import") == 1

    output, _ = import_output(capsys)
    assert output == (
        "holdings.csv: nordnet holdings, imported, 14 new\n"
        "Instruments could not be resolved.\n"
        "Imported 1, duplicate 0, failed 0, held back 0. Deleted 0 old files.\n"
    )


def test_the_counts_of_the_run_are_on_the_span(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
    documented: dict[str, dict[str, Any]],
) -> None:
    tracing = {**documented["logging"]["tracing"], "exporter": "console"}
    monkeypatch.setenv("AIR_LOGGING__TRACING", json.dumps(tracing))
    importer.summary = ImportSummary(
        (),
        retention=RetentionResult(0, 0),
        instruments=instruments_summary(skipped=True),
    )

    assert run(monkeypatch, "import") == 0

    spans = [
        json.loads(line)
        for line in capsys.readouterr().err.splitlines()
        if "event" not in json.loads(line)
    ]
    (span,) = spans
    attributes = span["attributes"]
    assert {
        name: attributes[name]
        for name in (
            "instruments",
            "instruments_new",
            "instruments_completed",
            "instruments_unresolved",
            "links_changed",
            "skipped",
        )
    } == {
        "instruments": 14,
        "instruments_new": 2,
        "instruments_completed": 1,
        "instruments_unresolved": 3,
        "links_changed": 9,
        "skipped": 1,
    }


# status: the instruments section (specs/010-instrument-resolution/contracts/cli.md)


def show_instruments(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
    found: InstrumentStatus,
) -> str:
    status_step.report = StatusReport((), 0, no_accounts=True, instruments=found)
    assert run(monkeypatch, "status") == 0
    output, errors = import_output(capsys)
    assert errors == []
    assert output.startswith("Imports\n  No accounts in portfolio.accounts.\n")
    return output.removeprefix("Imports\n  No accounts in portfolio.accounts.\n")


def test_status_on_an_empty_database_says_there_are_no_instruments_yet(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    shown = show_instruments(
        monkeypatch, capsys, status_step, InstrumentStatus(empty=True, files=FILES)
    )

    assert shown == "Instruments\n  none yet\n"  # US7-AS1


def test_status_with_everything_resolved_shows_only_the_counts(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    found = InstrumentStatus(
        empty=False, files=FILES, held=12, on_watchlist=4, benchmarks=1, past=6
    )

    shown = show_instruments(monkeypatch, capsys, status_step, found)

    assert shown == (
        "Instruments\n  12 held, 4 on the watchlist, 1 benchmark, 6 past instruments\n"
    )  # US7-AS5


FILES = StatusFiles(
    overrides="config/local/instrument_overrides.yaml",
    mappings_folder="config/brokers",
    mappings={"nordnet": "config/brokers/nordnet.yaml"},
)
BANK = InstrumentLine("Synthetic Bank A/S", "DK0000000019", "XCSE", "DKK")
THEME = InstrumentLine("Synthetic Theme ETF", "IE0000000111", "XETR", "EUR")
OVERRIDE = "{match: {name: Synthetic Tech Inc}, isin: <ISIN>, exchange: <MIC>}"


def test_status_shows_each_gap_under_its_own_heading(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    found = InstrumentStatus(
        empty=False,
        files=FILES,
        held=12,
        on_watchlist=4,
        benchmarks=2,
        past=6,
        unresolved=(
            UnresolvedGroup(
                "nordnet",
                "holdings",
                "Synthetic Tech Inc",
                None,
                "USD",
                Unresolved.MISSING_ISIN,
                1,
                12,
                None,
                OVERRIDE,
            ),
            UnresolvedGroup(
                "nordnet",
                "holdings",
                "Synthetic Fund",
                None,
                "EUR",
                Unresolved.UNKNOWN_MARKET,
                1,
                0,
                "Synthetic Paris",
                "{match: {name: Synthetic Fund}, exchange: <MIC>}",
            ),
            UnresolvedGroup(
                "nordnet",
                "transactions",
                None,
                "SYNSP",
                None,
                Unresolved.MISSING_CURRENCY,
                0,
                1,
                None,
                "{match: {ticker: SYNSP}, currency: <CCY>}",
            ),
        ),
        invalid_isins=(InvalidIsinGroup("nordnet", "holdings", "Synthetic Fund"),),
        replaced_isins=(BANK,),
        no_sleeve=(
            SleeveGap(
                BANK,
                SleeveProblem.MISSING_TYPE,
                (),
                None,
                "{match: {isin: DK0000000019}, type: <stock or etf>}",
            ),
            SleeveGap(THEME, SleeveProblem.NO_SLEEVE_RULE, (), "narrow_etf", None),
            SleeveGap(
                BANK,
                SleeveProblem.CONFLICTING_SLEEVE_RULES,
                ("ai", "energy"),
                None,
                None,
            ),
        ),
        etf_without_kind=(
            KindGap(
                THEME, "{match: {isin: IE0000000111}, etf_kind: <broad or narrow>}"
            ),
        ),
        past_needing_exchange=(
            PastGap(
                "DK0000000092",
                "DKK",
                ("XCSE", "XSTO"),
                "{match: {isin: DK0000000092}, exchange: <MIC>}",
            ),
        ),
        conflicting_overrides=(1, 2),
        unused_overrides=(3,),
        disagreements=(Disagreement(BANK, "sector", ("isin override", "watchlist")),),
        unlisted_markets=(("XLON", 1), ("XASE", 3)),
        markets_without_benchmark=("XNAS", "XNYS"),
    )

    shown = show_instruments(monkeypatch, capsys, status_step, found)

    assert shown == (
        "Instruments\n"
        "  12 held, 4 on the watchlist, 2 benchmarks, 6 past instruments\n"
        "  Unresolved (3):\n"
        '    nordnet holdings  "Synthetic Tech Inc"  USD  missing_isin'
        "  (1 holding row, 12 transactions)\n"
        "      add to config/local/instrument_overrides.yaml:\n"
        "        - {match: {name: Synthetic Tech Inc}, isin: <ISIN>, exchange: <MIC>}\n"
        '    nordnet holdings  "Synthetic Fund"  EUR  unknown_market "Synthetic Paris"\n'
        '      add "Synthetic Paris" to the markets map of config/brokers/nordnet.yaml,'
        " or:\n"
        "        - {match: {name: Synthetic Fund}, exchange: <MIC>}\n"
        "    nordnet transactions  SYNSP  missing_currency\n"
        "      add to config/local/instrument_overrides.yaml:\n"
        "        - {match: {ticker: SYNSP}, currency: <CCY>}\n"
        "  Not valid ISIN from the broker (1):\n"
        '    nordnet holdings  "Synthetic Fund"\n'
        "  Overrides that replaced a broker ISIN (1):\n"
        '    "Synthetic Bank A/S"  DK0000000019 XCSE\n'
        "  No sleeve (3):\n"
        '    "Synthetic Bank A/S"  DK0000000019 XCSE  missing_type\n'
        "        - {match: {isin: DK0000000019}, type: <stock or etf>}\n"
        '    "Synthetic Theme ETF"  IE0000000111 XETR  no_sleeve_rule:'
        " add narrow_etf to portfolio.sleeve_rules\n"
        '    "Synthetic Bank A/S"  DK0000000019 XCSE  conflicting_sleeve_rules:'
        " ai and energy\n"
        "  ETF without etf_kind, treated as narrow (1):\n"
        '    "Synthetic Theme ETF"  IE0000000111 XETR\n'
        "        - {match: {isin: IE0000000111}, etf_kind: <broad or narrow>}\n"
        "  Past instruments that need an exchange (1):\n"
        "    DK0000000092 DKK  listed on XCSE and XSTO\n"
        "        - {match: {isin: DK0000000092}, exchange: <MIC>}\n"
        "  Overrides that conflict (2): entry 1, entry 2\n"
        "  Overrides that match nothing (1): entry 3\n"
        "  Fields that two sources set differently (1):\n"
        '    "Synthetic Bank A/S"  DK0000000019 XCSE  sector: isin override differs'
        " from watchlist\n"
        "  Markets not in the settings (2): XLON (1 instrument), XASE (3 instruments)\n"
        "  Markets without a benchmark: XNAS, XNYS\n"
    )  # US7-AS4


def test_status_names_every_source_that_differs_from_the_one_that_decides(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    found = InstrumentStatus(
        empty=False,
        files=FILES,
        held=1,
        disagreements=(
            Disagreement(BANK, "sector", ("benchmark", "watchlist")),
            Disagreement(
                THEME, "type", ("isin override", "name override", "watchlist")
            ),
        ),
    )

    shown = show_instruments(monkeypatch, capsys, status_step, found)

    assert shown.splitlines()[2:] == [
        "  Fields that two sources set differently (2):",
        '    "Synthetic Bank A/S"  DK0000000019 XCSE  sector: benchmark differs from'
        " watchlist",
        '    "Synthetic Theme ETF"  IE0000000111 XETR  type: isin override differs'
        " from name override and watchlist",
    ]


def test_status_names_the_files_that_were_read_and_not_fixed_paths(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    files = StatusFiles(
        overrides="settings/overrides.yaml",
        mappings_folder="maps/",
        mappings={"nordnet": "config/local/brokers/nordnet.yaml"},
    )

    def unknown(broker: str) -> UnresolvedGroup:
        return UnresolvedGroup(
            broker,
            "holdings",
            "Synthetic Fund",
            None,
            "EUR",
            Unresolved.UNKNOWN_MARKET,
            1,
            0,
            "Synthetic Paris",
            "{match: {name: Synthetic Fund}, exchange: <MIC>}",
        )

    missing = UnresolvedGroup(
        "nordnet",
        "holdings",
        "Synthetic Tech Inc",
        None,
        "USD",
        Unresolved.MISSING_ISIN,
        1,
        0,
        None,
        OVERRIDE,
    )
    found = InstrumentStatus(
        empty=False,
        files=files,
        held=1,
        # An enabled broker (its loaded file), and one that is not enabled
        unresolved=(unknown("nordnet"), unknown("oldbroker"), missing),
    )

    shown = show_instruments(monkeypatch, capsys, status_step, found)

    assert (
        'add "Synthetic Paris" to the markets map of config/local/brokers/nordnet.yaml,'
        " or:" in shown
    )
    assert "maps/oldbroker.yaml" not in shown  # not enabled: the override only
    assert "add to settings/overrides.yaml:" in shown
    assert "config/brokers" not in shown
    assert "config/local/instrument_overrides" not in shown


NOTE = (
    "    Entries added to config/profiles/demo.yaml go under "
    "instrument_overrides: instruments:"
)


def test_status_tells_where_entries_go_in_a_profile_file_only(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    group = UnresolvedGroup(
        "nordnet",
        "holdings",
        "Synthetic Tech Inc",
        None,
        "USD",
        Unresolved.MISSING_ISIN,
        1,
        0,
        None,
        OVERRIDE,
    )
    profile = StatusFiles(
        overrides="config/profiles/demo.yaml",
        mappings_folder="config/brokers",
        mappings={"nordnet": "config/brokers/nordnet.yaml"},
    )

    other = replace(group, name="Synthetic Bank B", currency="DKK")
    third = replace(group, name="Synthetic Fund", currency="EUR")

    shown = show_instruments(
        monkeypatch,
        capsys,
        status_step,
        InstrumentStatus(empty=False, files=profile, held=3, unresolved=(group,)),
    )

    assert shown.splitlines()[3:] == [
        '    nordnet holdings  "Synthetic Tech Inc"  USD  missing_isin',
        "      add to config/profiles/demo.yaml:",
        f"        - {OVERRIDE}",
        NOTE,
    ]
    several = show_instruments(
        monkeypatch,
        capsys,
        status_step,
        InstrumentStatus(
            empty=False, files=profile, held=3, unresolved=(group, other, third)
        ),
    )
    assert several.count("instrument_overrides: instruments:") == 1
    assert several.count("      add to config/profiles/demo.yaml:") == 3
    assert several.splitlines()[-1] == NOTE  # after the last group
    local = show_instruments(
        monkeypatch,
        capsys,
        status_step,
        InstrumentStatus(
            empty=False, files=FILES, held=3, unresolved=(group, other, third)
        ),
    )
    assert "instrument_overrides: instruments:" not in local


def test_status_leaves_out_the_profile_note_when_no_group_has_an_add_to_line(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    profile = StatusFiles(
        overrides="config/profiles/demo.yaml",
        mappings_folder="config/brokers",
        mappings={"nordnet": "config/brokers/nordnet.yaml"},
    )
    unknown = UnresolvedGroup(
        "nordnet",
        "holdings",
        "Synthetic Fund",
        None,
        "EUR",
        Unresolved.UNKNOWN_MARKET,
        1,
        0,
        "Synthetic Paris",
        "{match: {name: Synthetic Fund}, exchange: <MIC>}",
    )
    conflict = replace(
        unknown,
        name="Synthetic Tech Inc",
        reason=Unresolved.CONFLICTING_OVERRIDES,
        market=None,
        override=None,
    )

    shown = show_instruments(
        monkeypatch,
        capsys,
        status_step,
        InstrumentStatus(
            empty=False, files=profile, held=2, unresolved=(unknown, conflict)
        ),
    )

    assert "add to config/profiles/demo.yaml:" not in shown
    assert "instrument_overrides: instruments:" not in shown


def test_status_offers_a_disabled_broker_only_the_override_and_says_when_it_applies(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    group = UnresolvedGroup(
        "oldbroker",
        "holdings",
        "Synthetic Fund",
        None,
        "EUR",
        Unresolved.UNKNOWN_MARKET,
        1,
        0,
        "Synthetic Paris",
        "{match: {name: Synthetic Fund}, exchange: <MIC>}",
    )
    found = InstrumentStatus(empty=False, files=FILES, held=1, unresolved=(group,))

    shown = show_instruments(monkeypatch, capsys, status_step, found)

    assert shown.splitlines()[3:] == [
        '    oldbroker holdings  "Synthetic Fund"  EUR  unknown_market "Synthetic Paris"',
        "      add to config/local/instrument_overrides.yaml:",
        "        - {match: {name: Synthetic Fund}, exchange: <MIC>}",
        "      oldbroker is not enabled: its mapping applies once it is enabled again",
    ]
    assert "markets map" not in shown


def test_status_leaves_out_every_heading_with_nothing_under_it(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    found = InstrumentStatus(
        empty=False,
        files=FILES,
        held=1,
        unused_overrides=(2,),
        markets_without_benchmark=("XNAS",),
    )

    shown = show_instruments(monkeypatch, capsys, status_step, found)

    assert shown == (
        "Instruments\n"
        "  1 held, 0 on the watchlist, 0 benchmarks, 0 past instruments\n"
        "  Overrides that match nothing (1): entry 2\n"
        "  Markets without a benchmark: XNAS\n"
    )


def test_status_notes_that_an_import_is_running(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    found = InstrumentStatus(empty=False, files=FILES, held=1, import_running=True)

    shown = show_instruments(monkeypatch, capsys, status_step, found)

    assert shown.splitlines()[:2] == [
        "Instruments",
        "  Import running: instruments may be out of date.",
    ]


def test_status_shows_a_broker_text_with_its_control_characters_escaped(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    group = UnresolvedGroup(
        "nordnet",
        "holdings",
        "Fund\x1b[31m red",
        "T\x07CK",
        "EUR",
        Unresolved.UNKNOWN_MARKET,
        1,
        0,
        "Mark\x1b[2Jet",
        None,
    )
    found = InstrumentStatus(empty=False, files=FILES, held=1, unresolved=(group,))

    shown = show_instruments(monkeypatch, capsys, status_step, found)

    assert "\x1b" not in shown
    assert "\x07" not in shown
    assert "Fund\\x1b[31m red" in shown
    assert "Mark\\x1b[2Jet" in shown


# What `import` hands to the use case and to the message (spec 011, T009)


class RecordingLedger:
    """Stands in for the PostgreSQL ledger: only the lock, which asks for no server."""

    def __init__(self, settings: object) -> None:
        pass

    @contextmanager
    def exclusive(self) -> Iterator[None]:
        yield


def test_import_gives_the_use_case_the_overrides_and_markets_of_the_settings(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.undo()  # the real run_update
    monkeypatch.chdir(root)
    for name in list(os.environ):
        if name.upper().startswith("AIR_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv(
        "AIR_BROKERS__ACCOUNT_HASH_KEY", "synthetic-hash-key-for-tests-0001"
    )
    overrides = root / "config/local/instrument_overrides.yaml"
    overrides.parent.mkdir(parents=True, exist_ok=True)
    overrides.write_text(
        "instruments:\n"
        "  - {match: {name: Synthetic Tech Inc}, isin: US0000000010}\n"
        "  - {match: {ticker: SYNSP}, isin: US0000000036, exchange: XNYS}\n",
        encoding="utf-8",
    )
    loaded = composition.load_settings()
    given: dict[str, Any] = {}

    def record(**arguments: Any) -> ImportSummary:
        given.update(arguments)
        return ImportSummary(())

    summary = ResolutionSummary(0, 0, 0, 0, 0, False)
    monkeypatch.setattr(
        "agentic_investment_research.infrastructure.database.ledger.PostgresLedger",
        RecordingLedger,
    )
    monkeypatch.setattr(update_step, "import_exports", record)
    monkeypatch.setattr(update_step, "resolve_instruments", lambda *a, **k: summary)

    composition.run_update(loaded, lambda name, day: None, FrozenClock(NOW))

    assert [(o.match_on, o.match, o.isin, o.exchange) for o in given["overrides"]] == [
        ("name", "Synthetic Tech Inc", "US0000000010", None),
        ("ticker", "SYNSP", "US0000000036", "XNYS"),
    ]
    # Each enabled mapping's market text to MIC map: the shipped Nordnet mapping
    assert set(given["markets"]) == {"nordnet"}
    assert given["markets"]["nordnet"]["Nasdaq"] == "XNAS"
    assert given["markets"]["nordnet"] == dict(
        loaded.broker_mappings[0].mapping.markets
    )


def test_a_provider_with_no_adapter_is_named_and_no_file_is_touched(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Spec 037, research R7: the adapters are built before the step starts."""
    monkeypatch.undo()  # the real run_update
    monkeypatch.chdir(root)
    for name in list(os.environ):
        if name.upper().startswith("AIR_"):
            monkeypatch.delenv(name)
    monkeypatch.setattr(f"{main.__module__}.prepare_database", DatabaseStep())
    monkeypatch.setattr(
        "agentic_investment_research.infrastructure.feeds.registry.NEWS_ADAPTERS", {}
    )
    export = root / "data" / "imports" / "transactions.csv"
    export.parent.mkdir(parents=True)
    export.write_bytes(b"synthetic")

    assert run(monkeypatch, "import") == 1

    _, errors = import_output(capsys)
    assert "providers.news: no adapter" in "\n".join(errors)
    assert export.read_bytes() == b"synthetic"


@pytest.mark.parametrize(
    ("profile", "file"),
    [
        ("dev", "config/local/instrument_overrides.yaml"),
        ("prod", "config/local/instrument_overrides.yaml"),
        ("test", "config/instrument_overrides.yaml"),
        ("demo", "config/profiles/demo.yaml"),
    ],
)
def test_the_files_to_edit_are_those_the_settings_are_read_from(
    monkeypatch: pytest.MonkeyPatch, profile: str, file: str
) -> None:
    monkeypatch.setenv("AIR_PROFILE", profile)
    loaded = composition.load_settings()

    found = composition.status_files(loaded)

    assert found.overrides == file
    assert found.mappings == {"nordnet": "config/brokers/nordnet.yaml"}
    assert found.mappings_folder == "config/brokers"


# Files held back for ISIN gaps (spec 011, contracts/cli.md)


def held(name: str, kind: ExportKind, *gaps: IsinGap, broker: str = "nordnet") -> Any:
    return FileOutcome(
        name=name,
        outcome=Outcome.HELD,
        broker=broker,
        kind=kind,
        held=HeldReason.ISIN_GAPS,
        isin_gaps=gaps,
    )


def gap_of(row: int, **changes: Any) -> IsinGap:
    values: dict[str, Any] = {
        "row": row,
        "reason": IsinGapReason.MISSING_ISIN,
        "name": "Synthetic Tech Inc",
        "currency": "USD",
        "market_known": True,
    }
    values.update(changes)
    return IsinGap(**values)


def test_a_held_holdings_file_lists_each_instrument_once_with_its_override(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    importer.summary = ImportSummary(
        (
            held(
                "holdings-2026-12.csv",
                ExportKind.HOLDINGS,
                gap_of(2, market_known=False),
                gap_of(
                    4,
                    name="Synthetic Fund",
                    currency="EUR",
                    reason=IsinGapReason.INVALID_ISIN,
                ),
                gap_of(
                    5,
                    name="Synthetic Fund",
                    currency="EUR",
                    reason=IsinGapReason.INVALID_ISIN,
                ),
            ),
        )
    )

    assert run(monkeypatch, "import") == 1

    output, errors = import_output(capsys)
    # The closing lines are those of the tests below
    assert output.endswith("Imported 0, duplicate 0, failed 0, held back 1.\n")
    assert output.split("\n\nAdd these")[0] + "\n" == (
        "holdings-2026-12.csv: nordnet holdings, held back: 3 rows need an ISIN\n"
        '  "Synthetic Tech Inc"  USD  missing_isin\n'
        "    - {match: {name: Synthetic Tech Inc}, isin: <ISIN>, exchange: <MIC>}\n"
        '  "Synthetic Fund"  EUR  invalid_isin  (2 rows)\n'
        "    - {match: {name: Synthetic Fund}, isin: <ISIN>}\n"
    )
    assert errors == []


def test_a_held_transactions_file_names_the_type_and_matches_on_the_ticker(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    spin_off = gap_of(
        3,
        name=None,
        ticker="SYNSP",
        currency=None,
        type=TransactionType.CORPORATE_ACTION,
    )
    importer.summary = ImportSummary(
        (held("transactions.csv", ExportKind.TRANSACTIONS, spin_off),)
    )

    assert run(monkeypatch, "import") == 1

    output, _ = import_output(capsys)
    assert output.splitlines()[:3] == [
        "transactions.csv: nordnet transactions, held back: 1 row needs an ISIN",
        "  SYNSP  missing_isin  (corporate_action)",
        "    - {match: {ticker: SYNSP}, isin: <ISIN>}",
    ]


def test_a_group_with_several_rows_and_types_shows_both(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    rows = [
        gap_of(2, type=TransactionType.BUY),
        gap_of(3, type=TransactionType.DIVIDEND),
        gap_of(4, type=TransactionType.BUY),
    ]
    importer.summary = ImportSummary(
        (held("transactions.csv", ExportKind.TRANSACTIONS, *rows),)
    )

    run(monkeypatch, "import")

    output, _ = import_output(capsys)
    assert output.splitlines()[1] == (
        '  "Synthetic Tech Inc"  USD  missing_isin  (3 rows, buy, dividend)'
    )


def test_an_ambiguous_isin_says_how_many_fit_and_that_the_override_decides(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    ambiguous = gap_of(
        2,
        name="Synthetic Motors Inc",
        reason=IsinGapReason.AMBIGUOUS_ISIN,
        fits=2,
    )
    importer.summary = ImportSummary(
        (held("holdings.csv", ExportKind.HOLDINGS, ambiguous, broker="examplebroker"),)
    )

    run(monkeypatch, "import")

    output, _ = import_output(capsys)
    assert output.splitlines()[:3] == [
        "holdings.csv: examplebroker holdings, held back: 1 row needs an ISIN",
        '  "Synthetic Motors Inc"  USD  ambiguous_isin: 2 ISINs fit; the override '
        "decides",
        "    - {match: {name: Synthetic Motors Inc}, isin: <ISIN>}",
    ]
    # No candidate ISIN is shown
    assert "US00" not in output


def test_conflicting_overrides_show_a_hint_instead_of_a_suggestion(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    conflict = gap_of(2, reason=IsinGapReason.CONFLICTING_OVERRIDES)
    importer.summary = ImportSummary(
        (held("holdings.csv", ExportKind.HOLDINGS, conflict),)
    )

    run(monkeypatch, "import")

    output, _ = import_output(capsys)
    assert output.splitlines()[:3] == [
        "holdings.csv: nordnet holdings, held back: 1 row needs an ISIN",
        '  "Synthetic Tech Inc"  USD  conflicting_overrides',
        "    overrides that match it give different ISINs: keep one",
    ]
    assert "{match:" not in output


def test_a_row_with_no_name_and_no_ticker_says_nothing_can_be_matched(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    nothing = gap_of(2, name=None, ticker=None, type=TransactionType.BUY)
    importer.summary = ImportSummary(
        (held("transactions.csv", ExportKind.TRANSACTIONS, nothing),)
    )

    run(monkeypatch, "import")

    output, _ = import_output(capsys)
    assert output.splitlines()[1:3] == [
        "  USD  missing_isin  (buy)",
        "    nothing to match an override on: no name and no ticker",
    ]


def test_a_name_that_yaml_would_misread_is_quoted_in_the_override(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    odd = gap_of(2, name="Synthetic: Fund #1")
    importer.summary = ImportSummary((held("holdings.csv", ExportKind.HOLDINGS, odd),))

    run(monkeypatch, "import")

    output, _ = import_output(capsys)
    assert '    - {match: {name: "Synthetic: Fund #1"}, isin: <ISIN>}' in output


def test_text_in_a_gap_cannot_control_the_terminal(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    sneaky = gap_of(2, name="Synthetic\x1b[2J Inc", ticker="SY\nNT")
    importer.summary = ImportSummary(
        (held("holdings.csv", ExportKind.HOLDINGS, sneaky),)
    )

    run(monkeypatch, "import")

    output, _ = import_output(capsys)
    assert "\x1b" not in output
    assert "\\x1b[2J" in output


def test_the_held_file_line_counts_rows_not_groups(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    rows = [gap_of(n, name=f"Synthetic {n}") for n in range(2, 6)]
    importer.summary = ImportSummary(
        (held("holdings.csv", ExportKind.HOLDINGS, *rows),)
    )

    run(monkeypatch, "import")

    output, _ = import_output(capsys)
    assert output.splitlines()[0].endswith("held back: 4 rows need an ISIN")


# The closing lines (spec 011, User Story 3, contracts/cli.md)

DEFAULT_LINKS = [
    "  Nasdaq-listed US symbols (no ISINs)  "
    "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt",
    "  Other US-listed symbols (no ISINs)  "
    "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt",
    "  ESMA register of instruments (ISINs, EU and Denmark)  "
    "https://registers.esma.europa.eu/publication/searchRegister?core=esma_registers_firds",
    "  Nasdaq Nordic shares  https://www.nasdaqomxnordic.com/shares",
    "  Xetra instrument lists  https://www.xetra.com/xetra-en/instruments",
]
NOTHING_STORED = "The files stay in the import folder; nothing from them was stored."


def held_summary(importer: ImportStep) -> None:
    importer.summary = ImportSummary(
        (
            held("holdings.csv", ExportKind.HOLDINGS, gap_of(2)),
            held("transactions.csv", ExportKind.TRANSACTIONS, gap_of(3)),
        )
    )


@pytest.mark.parametrize(
    ("profile", "file", "note"),
    [
        ("dev", "config/local/instrument_overrides.yaml", False),
        ("test", "config/instrument_overrides.yaml", False),
        ("demo", "config/profiles/demo.yaml", True),
    ],
)
def test_the_closing_lines_name_the_overrides_file_of_the_profile(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
    profile: str,
    file: str,
    note: bool,
) -> None:
    """US3-AS2: once per run, after all held files, with the file `status` names."""
    monkeypatch.setenv("AIR_PROFILE", profile)
    held_summary(importer)

    assert run(monkeypatch, "import") == 1

    lines = import_output(capsys)[0].splitlines()
    closing = lines.index(f"Add these to {file} and run import again.")
    assert closing > max(i for i, line in enumerate(lines) if line.startswith("    - "))
    assert sum(line.startswith("Add these to") for line in lines) == 1
    after = lines[closing + 1 :]
    expected = [NOTHING_STORED]
    if note:
        expected.insert(
            0, f"Entries added to {file} go under instrument_overrides: instruments:"
        )
    assert after[: len(expected)] == expected
    assert lines[closing - 1] == ""


def test_the_lookup_links_follow_the_gaps_once_each_in_order(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    """US3-AS3 and US3-AS4: the shipped defaults."""
    held_summary(importer)

    run(monkeypatch, "import")

    lines = import_output(capsys)[0].splitlines()
    start = lines.index("Where to look up an ISIN or exchange:")
    assert lines[start - 1] == ""
    assert lines[start + 1 : start + 6] == DEFAULT_LINKS
    assert start > lines.index(NOTHING_STORED)
    assert all(lines.count(link) == 1 for link in DEFAULT_LINKS)


def test_a_changed_list_of_links_is_shown_as_set(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    """US3-AS5."""
    links = [
        {"label": "Synthetic list B", "url": "https://example.test/b"},
        {"label": "Synthetic list A", "url": "https://example.test/a"},
    ]
    monkeypatch.setenv("AIR_BROKERS__LOOKUP_LINKS", json.dumps(links))
    held_summary(importer)

    run(monkeypatch, "import")

    lines = import_output(capsys)[0].splitlines()
    start = lines.index("Where to look up an ISIN or exchange:")
    assert lines[start + 1 : start + 3] == [
        "  Synthetic list B  https://example.test/b",
        "  Synthetic list A  https://example.test/a",
    ]
    assert not any("nasdaqtrader" in line for line in lines)


def test_an_empty_list_of_links_leaves_the_block_out(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    """US3-AS5."""
    monkeypatch.setenv("AIR_BROKERS__LOOKUP_LINKS", "[]")
    held_summary(importer)

    run(monkeypatch, "import")

    output = import_output(capsys)[0]
    assert NOTHING_STORED in output
    assert "Where to look up" not in output


def test_no_closing_lines_without_a_gap(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    importer.summary = ImportSummary(
        (FileOutcome(name="a.csv", outcome=Outcome.IMPORTED, rows_new=1),)
    )

    run(monkeypatch, "import")

    output = import_output(capsys)[0]
    assert "Add these" not in output
    assert "Where to look up" not in output


def test_config_show_lists_the_fx_calendar_and_the_symbols_of_overrides(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (root / "config/local").mkdir(exist_ok=True)
    (root / "config/local/instrument_overrides.yaml").write_text(
        "instruments: [{match: {isin: DK0000000001}, symbols: {eodhd: SYN.CO}}]",
        encoding="utf-8",
    )

    assert run(monkeypatch, "config", "show") == 0

    output = capsys.readouterr().out
    assert "\n# settings version: 26\n" in output
    assert "\n  fx_calendar: ECB\n" in output
    assert "\n      eodhd: SYN.CO\n" in output


# status: the market data section (specs/012-prices-fx/contracts/cli.md)

from agentic_investment_research.application.market.market_status import (  # noqa: E402
    FxRow,
    MarketDataStatus,
    MissingKey,
    PriceRow,
)
from agentic_investment_research.domain.market.market_data import (  # noqa: E402
    FetchState,
    Freshness,
    Group,
    Reason,
)

HEADING = "Market data (fresh = at most 1 trading day old)\n"


def price_row(**changes: Any) -> PriceRow:
    values: dict[str, Any] = {
        "instrument_id": 1,
        "name": "Synthetic Bank A/S",
        "isin": "DK0000000019",
        "market": "XCSE",
        "group": Group.HOLDING,
        "benchmark_markets": (),
        "routed_source": "eodhd",
        "as_of": date(2026, 12, 10),
        "source": "eodhd",
        "freshness": Freshness.FRESH,
        "attempt_state": None,
        "attempt_reason": None,
    }
    return PriceRow(**{**values, **changes})


def fx_row(base: str = "USD", **changes: Any) -> FxRow:
    values: dict[str, Any] = {
        "base": base,
        "quote": "DKK",
        "as_of": date(2026, 12, 10),
        "source": "frankfurter",
        "freshness": Freshness.FRESH,
        "attempt_state": None,
        "attempt_reason": None,
    }
    return FxRow(**{**values, **changes})


def market_status(**changes: Any) -> MarketDataStatus:
    values: dict[str, Any] = {
        "max_age_days": 1,
        "prices": (),
        "fx": (),
        "benchmarks_not_chosen": (),
        "currencies_without_rate": (),
        "missing_keys": (),
    }
    return MarketDataStatus(**{**values, **changes})


def show_market_data(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
    found: MarketDataStatus,
) -> str:
    status_step.report = StatusReport(
        (),
        0,
        no_accounts=True,
        instruments=InstrumentStatus(empty=True, files=FILES),
        market_data=found,
    )
    assert run(monkeypatch, "status") == 0
    output, errors = import_output(capsys)
    assert errors == []
    return output.split("Instruments\n  none yet\n", 1)[1]


def test_status_without_market_data_in_the_report_prints_no_section(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    assert run(monkeypatch, "status") == 0

    assert "Market data" not in import_output(capsys)[0]


def test_an_empty_market_data_status_says_none_yet(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    shown = show_market_data(
        monkeypatch,
        capsys,
        status_step,
        market_status(
            fx=(fx_row(as_of=None, source=None, freshness=Freshness.MISSING),)
        ),
    )

    assert shown == "Market data\n  none yet\n"


def test_a_fresh_price_and_a_stale_price_with_a_failed_attempt(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    rows = (
        price_row(),
        price_row(
            instrument_id=2,
            name="Synthetic Tech Inc",
            market="XNAS",
            routed_source="twelvedata",
            source="twelvedata",
            as_of=date(2026, 12, 9),
            freshness=Freshness.STALE,
            attempt_state=FetchState.FAILED,
            attempt_reason=Reason.TIMEOUT,
        ),
    )

    shown = show_market_data(
        monkeypatch, capsys, status_step, market_status(prices=rows)
    )

    assert shown == (
        HEADING
        + "  Prices (2):\n"
        + '    "Synthetic Bank A/S"  XCSE  2026-12-10  eodhd       fresh\n'
        + '    "Synthetic Tech Inc"  XNAS  2026-12-09  twelvedata  stale'
        + "  last attempt failed: timeout\n"
    )


def test_the_holdings_export_is_named_with_a_space(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    row = price_row(
        market="XETR",
        routed_source="holdings_export",
        source="holdings_export",
    )

    shown = show_market_data(
        monkeypatch, capsys, status_step, market_status(prices=(row,))
    )

    assert "  holdings export  fresh\n" in shown


def test_a_missing_price_shows_a_dash_and_why_it_was_not_fetched(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    row = price_row(
        group=Group.BENCHMARK,
        benchmark_markets=("XCSE",),
        name="Synthetic Index ETF",
        as_of=None,
        source=None,
        freshness=Freshness.MISSING,
        attempt_state=FetchState.NOT_FETCHED,
        attempt_reason=Reason.RATE_LIMIT,
    )

    shown = show_market_data(
        monkeypatch, capsys, status_step, market_status(prices=(row,))
    )

    assert shown == (
        HEADING
        + "  Prices (1):\n"
        + '    "Synthetic Index ETF"  XCSE  —  —  missing'
        + "  not fetched: rate_limit  (benchmark XCSE)\n"
    )


@pytest.mark.parametrize("reason", [Reason.SYMBOL_NOT_FOUND, Reason.NOT_FOUND])
def test_a_missing_symbol_shows_the_override_to_add(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
    reason: Reason,
) -> None:
    row = price_row(
        group=Group.WATCHLIST,
        name="Synthetic Watch Co",
        isin="DK0000000027",
        as_of=None,
        source=None,
        freshness=Freshness.MISSING,
        attempt_state=FetchState.FAILED,
        attempt_reason=reason,
    )

    shown = show_market_data(
        monkeypatch, capsys, status_step, market_status(prices=(row,))
    )

    assert shown == (
        HEADING
        + "  Prices (1):\n"
        + f'    "Synthetic Watch Co"  XCSE  —  —  missing  failed: {reason.value}'
        + "  (watchlist)\n"
        + f"        add to {FILES.overrides}:\n"
        + "          - {match: {isin: DK0000000027}, symbols: {eodhd: <symbol>}}\n"
    )


def test_a_waiting_failure_names_retry_failed_and_the_day_the_wait_ends(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    row = price_row(
        group=Group.WATCHLIST,
        name="Synthetic Watch Co",
        isin="DK0000000027",
        as_of=None,
        source=None,
        freshness=Freshness.MISSING,
        attempt_state=FetchState.FAILED,
        attempt_reason=Reason.SYMBOL_NOT_FOUND,
        retry_after=date(2026, 12, 18),
    )

    shown = show_market_data(
        monkeypatch, capsys, status_step, market_status(prices=(row,))
    )

    assert shown == (
        HEADING
        + "  Prices (1):\n"
        + '    "Synthetic Watch Co"  XCSE  \u2014  \u2014  missing'
        + "  failed: symbol_not_found  (watchlist)\n"
        + f"        add to {FILES.overrides}:\n"
        + "          - {match: {isin: DK0000000027}, symbols: {eodhd: <symbol>}}\n"
        + "        or run import --retry-failed to try again now"
        + " (otherwise on 2026-12-18)\n"
    )


def test_a_failure_that_does_not_wait_has_no_retry_line(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    rows = (
        price_row(
            instrument_id=1,
            attempt_state=FetchState.FAILED,
            attempt_reason=Reason.SYMBOL_NOT_FOUND,
        ),
        price_row(
            instrument_id=2,
            name="Synthetic Tech Inc",
            attempt_state=FetchState.FAILED,
            attempt_reason=Reason.TIMEOUT,
        ),
        price_row(
            instrument_id=3,
            name="Synthetic Theme ETF",
            attempt_state=FetchState.NOT_FETCHED,
            attempt_reason=Reason.RATE_LIMIT,
        ),
    )

    shown = show_market_data(
        monkeypatch, capsys, status_step, market_status(prices=rows)
    )

    assert "--retry-failed" not in shown


def test_no_source_says_why_for_an_unheld_instrument_and_a_holding(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    unheld = price_row(
        group=Group.WATCHLIST,
        name="Synthetic Xetra Watch",
        market="XETR",
        routed_source="holdings_export",
        as_of=None,
        source=None,
        freshness=Freshness.MISSING,
        attempt_state=FetchState.NOT_FETCHED,
        attempt_reason=Reason.NO_SOURCE,
    )
    held = price_row(
        instrument_id=3,
        name="Synthetic Theme ETF",
        market="XETR",
        routed_source="holdings_export",
        as_of=None,
        source=None,
        freshness=Freshness.MISSING,
        attempt_state=FetchState.NOT_FETCHED,
        attempt_reason=Reason.NO_SOURCE,
    )

    shown = show_market_data(
        monkeypatch, capsys, status_step, market_status(prices=(held, unheld))
    )

    assert (
        '"Synthetic Xetra Watch"  XETR  —  —  missing'
        "  no_source: not held, and XETR has no provider  (watchlist)\n"
    ) in shown
    assert (
        '"Synthetic Theme ETF"    XETR  —  —  missing'
        "  no_source: the holdings export has no price\n"
    ) in shown
    assert "add to" not in shown


def test_a_market_its_provider_does_not_serve_asks_for_another_route(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    # A symbol override cannot help a market the routed provider does not serve
    arca = price_row(
        name="Synthetic Arca ETF",
        market="ARCX",
        routed_source="twelvedata",
        as_of=None,
        source=None,
        freshness=Freshness.MISSING,
        attempt_state=FetchState.NOT_FETCHED,
        attempt_reason=Reason.NO_SOURCE,
    )

    shown = show_market_data(
        monkeypatch, capsys, status_step, market_status(prices=(arca,))
    )

    assert (
        "  no_source: twelvedata does not serve ARCX, add a provider for ARCX "
        "to providers.prices.routing\n"
    ) in shown
    assert "add to" not in shown


def test_fx_rows_and_the_lists_under_them(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    found = market_status(
        prices=(price_row(),),
        fx=(
            fx_row("USD"),
            fx_row(
                "EUR",
                as_of=None,
                source=None,
                freshness=Freshness.MISSING,
                attempt_state=FetchState.FAILED,
                attempt_reason=Reason.TIMEOUT,
            ),
        ),
        benchmarks_not_chosen=("XNYS", "XNAS"),
        currencies_without_rate=(("SEK", 1), ("NOK", 3)),
        missing_keys=(
            MissingKey("AIR_PROVIDERS__EODHD_API_KEY", 3),
            MissingKey("AIR_PROVIDERS__TWELVEDATA_API_KEY", 1),
        ),
    )

    shown = show_market_data(monkeypatch, capsys, status_step, found)

    assert shown == (
        HEADING
        + "  Prices (1):\n"
        + '    "Synthetic Bank A/S"  XCSE  2026-12-10  eodhd  fresh\n'
        + "  Benchmarks not chosen: XNYS, XNAS\n"
        + "  FX rates (2):\n"
        + "    USD→DKK  2026-12-10  frankfurter  fresh\n"
        + "    EUR→DKK  —           —            missing  failed: timeout\n"
        + "  Currencies without a configured rate: SEK (1 instrument), NOK (3 instruments)\n"
        + "  Missing API keys: AIR_PROVIDERS__EODHD_API_KEY in .env (3 instruments),"
        + " AIR_PROVIDERS__TWELVEDATA_API_KEY in .env (1 instrument)\n"
    )


def test_headings_with_nothing_under_them_are_left_out(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    shown = show_market_data(
        monkeypatch,
        capsys,
        status_step,
        market_status(fx=(fx_row(),)),
    )

    assert (
        shown
        == HEADING + "  FX rates (1):\n    USD→DKK  2026-12-10  frankfurter  fresh\n"
    )


def test_a_name_with_control_characters_is_escaped(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    row = price_row(name="Evil\x1b[31m Co")

    shown = show_market_data(
        monkeypatch, capsys, status_step, market_status(prices=(row,))
    )

    assert "\x1b" not in shown


# import: the market data lines (specs/012-prices-fx/contracts/cli.md)

from agentic_investment_research.application.market.market_data import (  # noqa: E402
    MarketDataSummary,
    SourceSummary,
    StructureSummary,
)


def market_summary(**sources: SourceSummary) -> MarketDataSummary:
    return MarketDataSummary(sources)


def import_with_market_data(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
    summary: ImportSummary,
) -> tuple[int, str]:
    importer.summary = summary
    code = run(monkeypatch, "import")
    return code, import_output(capsys)[0]


def test_each_source_has_a_line_with_its_counts_in_order(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    found = market_summary(
        frankfurter=SourceSummary(fetched=2),
        twelvedata=SourceSummary(fetched=5, unchanged=3, failed=1),
        eodhd=SourceSummary(fetched=3, not_fetched={Reason.RATE_LIMIT: 2}),
        holdings_export=SourceSummary(fetched=2, unchanged=1),
    )
    summary = ImportSummary((), retention=RetentionResult(0, 0), market_data=found)

    code, output = import_with_market_data(monkeypatch, capsys, importer, summary)

    assert code == 0
    assert output == (
        "Market data:\n"
        "  frankfurter      2 fetched\n"
        "  twelvedata       5 fetched, 3 already current, 1 failed\n"
        "  eodhd            3 fetched, 2 not fetched (rate limit)\n"
        "  holdings export  2 stored, 1 already current\n"
        "Price history: nothing to fetch.\n"
        "Run status for details.\n"
        "Nothing to import in data/imports. Deleted 0 old files.\n"
    )


def test_the_waited_time_is_said_only_after_a_wait_with_the_cap(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    found = MarketDataSummary(
        {
            "frankfurter": SourceSummary(fetched=2),
            "massive": SourceSummary(fetched=12),
            "eodhd": SourceSummary(fetched=4),
        },
        waited_seconds=250,
        wait_cap_seconds=300,
    )
    summary = ImportSummary((), retention=RetentionResult(0, 0), market_data=found)

    _, output = import_with_market_data(monkeypatch, capsys, importer, summary)

    assert output.splitlines()[:5] == [
        "Market data:",
        "  frankfurter  2 fetched",
        "  massive      12 fetched",
        "  eodhd        4 fetched",
        "  Waited 4 min 10 s for rate limits (cap 5 min).",
    ]


def test_a_cap_that_was_used_up_is_said_with_what_is_not_fetched(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    found = MarketDataSummary(
        {"massive": SourceSummary(fetched=10, not_fetched={Reason.RATE_LIMIT: 2})},
        waited_seconds=300,
        wait_cap_seconds=300,
        wait_refused=True,
    )
    summary = ImportSummary((), retention=RetentionResult(0, 0), market_data=found)

    _, output = import_with_market_data(monkeypatch, capsys, importer, summary)

    assert output.splitlines()[:3] == [
        "Market data:",
        "  massive  10 fetched, 2 not fetched (rate limit)",
        "  Waited 5 min for rate limits (cap 5 min used up, the rest is not fetched)",
    ]
    assert "Run status for details." in output


def test_no_waited_line_without_a_wait(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    found = MarketDataSummary(
        {"massive": SourceSummary(fetched=5, not_fetched={Reason.RATE_LIMIT: 7})},
        wait_cap_seconds=0,
        wait_refused=True,
    )
    summary = ImportSummary((), retention=RetentionResult(0, 0), market_data=found)

    _, output = import_with_market_data(monkeypatch, capsys, importer, summary)

    assert "Waited" not in output


def test_market_data_follows_the_instruments_line(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    summary = ImportSummary(
        (),
        retention=RetentionResult(0, 0),
        instruments=instruments_summary(
            unresolved=0, changed=False, new=0, completed=0
        ),
        market_data=market_summary(frankfurter=SourceSummary(fetched=2)),
    )

    _, output = import_with_market_data(monkeypatch, capsys, importer, summary)

    assert output == (
        "Instruments: 14 in use, no changes.\n"
        "Market data:\n"
        "  frankfurter  2 fetched\n"
        "Price history: nothing to fetch.\n"
        "Nothing to import in data/imports. Deleted 0 old files.\n"
    )


def test_a_count_of_zero_is_left_out_and_every_reason_has_its_own_count(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    found = market_summary(
        eodhd=SourceSummary(
            unchanged=1, not_fetched={Reason.RATE_LIMIT: 2, Reason.NO_API_KEY: 1}
        ),
    )
    summary = ImportSummary((), retention=RetentionResult(0, 0), market_data=found)

    _, output = import_with_market_data(monkeypatch, capsys, importer, summary)

    assert output.startswith(
        "Market data:\n"
        "  eodhd  1 already current, 2 not fetched (rate limit), "
        "1 not fetched (no api key)\n"
        "Price history: nothing to fetch.\n"
        "Run status for details.\n"
    )


def test_nothing_to_fetch_is_one_line_and_no_status_hint(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    summary = ImportSummary(
        (), retention=RetentionResult(0, 0), market_data=market_summary()
    )

    _, output = import_with_market_data(monkeypatch, capsys, importer, summary)

    assert output == (
        "Market data: nothing to fetch.\n"
        "Price history: nothing to fetch.\n"
        "Nothing to import in data/imports. Deleted 0 old files.\n"
    )


def test_no_hint_when_everything_was_fetched_or_current(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    found = market_summary(eodhd=SourceSummary(fetched=1, unchanged=1))
    summary = ImportSummary((), retention=RetentionResult(0, 0), market_data=found)

    _, output = import_with_market_data(monkeypatch, capsys, importer, summary)

    assert "Run status" not in output


def test_a_failed_update_is_said_and_the_exit_code_stays(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    summary = ImportSummary(
        EVERY_OUTCOME[:1], retention=RetentionResult(0, 0), market_data_failed=True
    )

    code, output = import_with_market_data(monkeypatch, capsys, importer, summary)

    assert code == 0
    assert "Market data could not be updated.\n" in output
    assert "Market data:" not in output


def test_a_wait_for_a_minute_limit_is_said_while_it_lasts(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    importer.summary = ImportSummary((), retention=RetentionResult(0, 0))
    run(monkeypatch, "import")
    assert importer.on_wait is not None
    capsys.readouterr()

    importer.on_wait("frankfurter", 40)

    assert import_output(capsys)[0] == (
        "  frankfurter: rate limit reached, waiting 40 s before the next call\n"
    )


@pytest.mark.parametrize(
    ("seconds", "said"),
    [
        (0, "0 s"),
        (1, "1 s"),
        (59, "59 s"),
        (60, "1 min"),
        (80, "1 min 20 s"),
        (300, "5 min"),
        (310, "5 min 10 s"),
    ],
)
def test_a_wait_is_said_in_seconds_under_a_minute_and_minutes_above(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
    seconds: int,
    said: str,
) -> None:
    importer.summary = ImportSummary((), retention=RetentionResult(0, 0))
    run(monkeypatch, "import")
    assert importer.on_wait is not None
    capsys.readouterr()

    importer.on_wait("massive", seconds)

    assert import_output(capsys)[0] == (
        f"  massive: rate limit reached, waiting {said} before the next call\n"
    )


def test_a_wait_is_flushed_before_the_pause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentic_investment_research.interfaces.cli.render import import_summary

    flushed: list[bool] = []
    real_print = print

    def spy(*args: object, **kwargs: Any) -> None:
        flushed.append(bool(kwargs.get("flush")))
        real_print(*args, **kwargs)

    monkeypatch.setattr("builtins.print", spy)

    import_summary.say_wait("massive", 60)

    assert flushed == [True]


def test_a_summary_without_market_data_prints_no_line_for_it(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    importer.summary = ImportSummary((), retention=RetentionResult(0, 0))

    run(monkeypatch, "import")

    assert "Market data" not in import_output(capsys)[0]


# Price history and indicators (specs/013-price-history-technicals/contracts/cli.md)

from agentic_investment_research.application.market.market_data import (  # noqa: E402
    HistorySummary,
    IndicatorSummary,
)
from agentic_investment_research.application.market.price_history import (  # noqa: E402
    PriceHistoryRow,
    PriceHistoryStatus,
)
from agentic_investment_research.domain.market.technicals import HistoryState  # noqa: E402
from agentic_investment_research.interfaces.cli.status_markdown import (  # noqa: E402
    _price_history,
)


def history_summary(
    history: dict[str, HistorySummary],
    indicators: dict[str, IndicatorSummary],
    **changes: Any,
) -> MarketDataSummary:
    return MarketDataSummary(
        {"eodhd": SourceSummary(fetched=1)}, history, indicators, **changes
    )


def test_import_prints_a_history_line_per_provider_and_the_indicator_totals(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    # US7-AS1
    found = history_summary(
        {
            "eodhd": HistorySummary(
                backfilled=12,
                extended=3,
                pending={Reason.RATE_LIMIT: 2},
                failed=1,
                split_lists=13,
                splits_signalled=1,
            ),
            "twelvedata": HistorySummary(extended=5),
        },
        {
            "eodhd": IndicatorSummary(computed=100, unavailable=20, already_stored=5),
            "twelvedata": IndicatorSummary(
                computed=80, unavailable=6, already_stored=7
            ),
        },
    )
    summary = ImportSummary((), retention=RetentionResult(0, 0), market_data=found)

    _, output = import_with_market_data(monkeypatch, capsys, importer, summary)

    assert output == (
        "Market data:\n"
        "  eodhd  1 fetched\n"
        "Price history:\n"
        "  eodhd       12 backfilled, 3 extended, 2 pending (rate limit), 1 failed\n"
        "              split lists: 13 fetched, 1 after a split signal\n"
        "  twelvedata  5 extended\n"
        "Indicators: 180 computed, 26 unavailable, 12 already stored\n"
        "Run status for details.\n"
        "Nothing to import in data/imports. Deleted 0 old files.\n"
    )


def test_a_pending_history_with_no_reason_waits_for_its_split_list(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    found = history_summary(
        {"eodhd": HistorySummary(pending={None: 1})},
        {"eodhd": IndicatorSummary(computed=1)},
    )
    summary = ImportSummary((), retention=RetentionResult(0, 0), market_data=found)

    _, output = import_with_market_data(monkeypatch, capsys, importer, summary)

    assert "  eodhd  1 pending (split list)\n" in output
    assert "Indicators: 1 computed\n" in output
    assert "Run status for details.\n" in output


def test_a_complete_update_has_no_status_hint(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    found = history_summary(
        {"eodhd": HistorySummary(extended=1)},
        {"eodhd": IndicatorSummary(already_stored=14)},
    )
    summary = ImportSummary((), retention=RetentionResult(0, 0), market_data=found)

    _, output = import_with_market_data(monkeypatch, capsys, importer, summary)

    assert "Indicators: 14 already stored\n" in output
    assert "Run status" not in output


def test_a_failed_history_or_indicator_step_is_said_and_does_not_fail_the_command(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    # US7-AS5, REQ-017
    found = history_summary({}, {}, history_failed=True, indicators_failed=True)
    summary = ImportSummary((), retention=RetentionResult(0, 0), market_data=found)

    code, output = import_with_market_data(monkeypatch, capsys, importer, summary)

    assert code == 0
    assert "Price history could not be updated.\n" in output
    assert "Indicators could not be computed.\n" in output


def history_row(**changes: Any) -> PriceHistoryRow:
    values: dict[str, Any] = {
        "instrument_id": 1,
        "name": "Synthetic Bank A/S",
        "isin": "DK0000000019",
        "market": "XCSE",
        "group": Group.HOLDING,
        "benchmark_markets": (),
        "source": "eodhd",
        "state": HistoryState.COMPLETE,
        "reason": None,
        "sessions": 260,
        "oldest": date(2025, 11, 24),
        "newest": date(2026, 12, 10),
        "missing_sessions": 0,
        "ok": 13,
        "unavailable": 0,
        "unavailable_reason": None,
    }
    return PriceHistoryRow(**{**values, **changes})


def show_history(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
    found: PriceHistoryStatus,
) -> str:
    status_step.report = StatusReport(
        (),
        0,
        no_accounts=True,
        instruments=InstrumentStatus(empty=True, files=FILES),
        price_history=found,
    )
    assert run(monkeypatch, "status") == 0
    output, errors = import_output(capsys)
    assert errors == []
    return output.split("Instruments\n  none yet\n", 1)[1]


def test_status_without_a_history_report_prints_no_section(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    assert run(monkeypatch, "status") == 0

    assert "Price history" not in import_output(capsys)[0]


def test_no_history_and_no_target_says_none_yet(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    shown = show_history(monkeypatch, capsys, status_step, PriceHistoryStatus(260, ()))

    assert shown == "Price history and indicators\n  none yet\n"


def test_each_history_state_has_its_row_and_hint(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    # US7-AS2 to US7-AS4
    rows = (
        history_row(),
        history_row(
            instrument_id=2,
            name="Synthetic Shipping",
            state=HistoryState.LIMITED,
            sessions=249,
            oldest=date(2025, 12, 11),
            ok=12,
            unavailable=1,
            unavailable_reason="insufficient_history",
        ),
        history_row(
            instrument_id=3,
            name="Synthetic Tech Inc",
            market="XNAS",
            newest=date(2026, 12, 9),
            oldest=date(2025, 12, 1),
            missing_sessions=1,
            ok=12,
            unavailable=1,
            unavailable_reason="no_benchmark",
        ),
        history_row(
            instrument_id=4,
            name="Synthetic Index ETF",
            group=Group.BENCHMARK,
            benchmark_markets=("XCSE",),
            state=HistoryState.PENDING,
            reason=Reason.RATE_LIMIT,
            sessions=0,
            oldest=None,
            newest=None,
            ok=0,
            unavailable=13,
            unavailable_reason="no_history",
        ),
        history_row(
            instrument_id=8,
            name="Synthetic Old Watch",
            group=Group.WATCHLIST,
            state=HistoryState.PENDING,
            reason=None,
            sessions=1,
            oldest=date(2026, 12, 10),
            newest=date(2026, 12, 10),
            ok=0,
            unavailable=13,
            unavailable_reason="insufficient_history",
        ),
        history_row(
            instrument_id=5,
            name="Synthetic Watch Co",
            group=Group.WATCHLIST,
            state=HistoryState.PENDING,
            reason=None,
            ok=0,
            unavailable=13,
            unavailable_reason="splits_pending",
            splits_wait=True,
        ),
        history_row(
            instrument_id=6,
            name="Synthetic Theme ETF",
            market="XETR",
            source="holdings_export",
            state=HistoryState.NO_SOURCE,
            reason=Reason.NO_SOURCE,
            sessions=0,
            oldest=None,
            newest=None,
            ok=0,
            unavailable=13,
            unavailable_reason="no_history",
        ),
    )

    shown = show_history(
        monkeypatch, capsys, status_step, PriceHistoryStatus(260, rows)
    )

    def squeezed(text: str) -> str:
        """Columns are padded to the widest cell, so compare them one gap wide."""
        return re.sub(r"(?<=\S) {2,}(?=\S)", "  ", text)

    assert squeezed(shown) == (
        "Price history and indicators (window = 260 sessions)\n"
        '    "Synthetic Theme ETF"  XETR  no source  0/260  —  '
        "13 unavailable (no_history)\n"
        "        XETR has no price provider: add one to its list in "
        "providers.prices.routing for history\n"
        '    "Synthetic Index ETF"  XCSE  pending  0/260  —  '
        "13 unavailable (no_history)  (benchmark XCSE)\n"
        "        the history waits for the eodhd rate limit: continues on the next "
        "import\n"
        '    "Synthetic Old Watch"  XCSE  pending  1/260  '
        "2026-12-10 → 2026-12-10  13 unavailable (insufficient_history)  (watchlist)\n"
        "        the history is due: the next import asks for it\n"
        '    "Synthetic Watch Co"  XCSE  pending  260/260  '
        "2025-11-24 → 2026-12-10  13 unavailable (splits_pending)  (watchlist)\n"
        "        the split list is due: the next import asks for it\n"
        '    "Synthetic Shipping"  XCSE  limited  249/260  '
        "2025-12-11 → 2026-12-10  12 ok, 1 unavailable (insufficient_history)\n"
        "        the provider has no older sessions; the window fills as days pass\n"
        '    "Synthetic Tech Inc"  XNAS  complete  260/260  '
        "2025-12-01 → 2026-12-09  1 session with no bar  12 ok, 1 unavailable "
        "(no_benchmark)\n"
        '    "Synthetic Bank A/S"  XCSE  complete  260/260  '
        "2025-11-24 → 2026-12-10  13 ok\n"
    )
    report = [
        line.split(" | ")[0].removeprefix("| Synthetic ")
        for line in _price_history(PriceHistoryStatus(260, rows))
        if line.startswith("| Synthetic ")
    ]
    assert report == [
        "Theme ETF",
        "Index ETF",
        "Old Watch",
        "Watch Co",
        "Shipping",
        "Tech Inc",
        "Bank A/S",
    ]


@pytest.mark.parametrize(
    ("reason", "splits_wait", "hint"),
    [
        (None, False, "the history is due: the next import asks for it"),
        (None, True, "the split list is due: the next import asks for it"),
        (
            Reason.RATE_LIMIT,
            False,
            "the history waits for the eodhd rate limit: continues on the next import",
        ),
        (
            Reason.RATE_LIMIT,
            True,
            "the split list waits for the eodhd rate limit: continues on the next "
            "import",
        ),
        (
            Reason.NO_API_KEY,
            False,
            "waits for an API key, see Missing API keys above",
        ),
    ],
)
def test_a_pending_history_says_what_waits_and_why(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
    reason: Reason | None,
    splits_wait: bool,
    hint: str,
) -> None:
    # A history never asked for is due, not waiting for budget; a wait names the
    # provider whose rate limit it waits for
    row = history_row(
        state=HistoryState.PENDING,
        reason=reason,
        splits_wait=splits_wait,
        ok=0,
        unavailable=13,
        unavailable_reason="splits_pending",
    )

    shown = show_history(
        monkeypatch, capsys, status_step, PriceHistoryStatus(260, (row,))
    )

    assert shown.splitlines()[-1] == f"        {hint}"


def test_a_failed_history_shows_its_reason_and_the_retry_hint(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    row = history_row(
        state=HistoryState.FAILED,
        reason=Reason.TIMEOUT,
        retry_after=date(2026, 12, 20),
        sessions=0,
        oldest=None,
        newest=None,
        ok=0,
        unavailable=13,
        unavailable_reason="no_history",
    )

    shown = show_history(
        monkeypatch, capsys, status_step, PriceHistoryStatus(260, (row,))
    )

    assert "        last attempt failed: timeout\n" in shown
    assert (
        "        run import --retry-failed to try again now (otherwise on 2026-12-20)\n"
        in shown
    )


# The `Positions and reconciliation` section (spec 015, US7)

POSITIONS_HEADING = (
    "Positions and reconciliation (cost basis: average; not a tax calculation)\n"
)
MOTORS = Identity(isin="US0000000036", mic="XNYS", currency="USD")
BANK_ID = Identity(isin="DK0000000019", mic="XCSE", currency="DKK")
REDEEM = Identity(isin="DK0000000035", mic="XCSE", currency="DKK")
OLD = Identity(isin="DK0000000043", mic="XCSE", currency="DKK")
POSITION_NAMES = {
    MOTORS: "Synthetic Motors Inc",
    BANK_ID: "Synthetic Bank A/S",
    REDEEM: "Synthetic Redeem Rights",
    OLD: "Synthetic Old Holding",
}


def position_line(
    instrument: Identity | None, flag: ReconcileFlag, **values: Any
) -> ReconcileLine:
    found: dict[str, Any] = {
        "instrument": instrument,
        "row_numbers": (1,),
        "flag": flag,
        "rebuilt_quantity": None,
        "snapshot_quantity": None,
        "quantity_difference": None,
        "rebuilt_cost": None,
        "snapshot_cost": None,
        "value_difference_pct": None,
    }
    return ReconcileLine(**{**found, **values})


def reconciled(as_of: date, *lines: ReconcileLine) -> Reconciliation:
    return Reconciliation(
        snapshot_id=1,
        as_of=as_of,
        quantity_tolerance=Decimal(0),
        value_pct_tolerance=Decimal("0.5"),
        rebuilt_at=NOW,
        lines=lines,
    )


def positions_account(
    label: str,
    broker: str,
    found: Reconciliation | NoSnapshot,
    *,
    counts: dict[NotAppliedReason, int] | None = None,
    to_fix: tuple[FixItem, ...] = (),
) -> AccountReconciliation:
    return AccountReconciliation(
        id=label.lower(),
        label=label,
        broker=broker,
        reconciliation=found,
        not_applied_counts=counts or {},
        to_fix=to_fix,
    )


def show_positions(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
    found: ReconciliationStatus,
) -> str:
    status_step.report = StatusReport(
        (),
        0,
        no_accounts=True,
        instruments=InstrumentStatus(empty=True, files=FILES),
        reconciliation=found,
    )
    assert run(monkeypatch, "status") == 0
    output, errors = import_output(capsys)
    assert errors == []
    return output.split("Instruments\n  none yet\n", 1)[1]


def status_of_positions(
    accounts: tuple[AccountReconciliation, ...],
    *,
    unused: tuple[int, ...] = (),
    empty: bool = False,
    failed: bool = False,
) -> ReconciliationStatus:
    return ReconciliationStatus(
        method=CostBasisMethod.AVERAGE,
        accounts=accounts,
        unused_allocations=unused,
        empty=empty,
        failed=failed,
        allocations_file="config/local/cost_allocations.yaml",
        names=POSITION_NAMES,
    )


def test_status_positions_without_a_report_prints_no_section(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    assert run(monkeypatch, "status") == 0

    assert "Positions and reconciliation" not in import_output(capsys)[0]


def test_status_positions_shows_the_contract_example(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    depot = positions_account(
        "Demo depot",
        "nordnet",
        reconciled(
            date(2026, 9, 30),
            *(
                position_line(BANK_ID, ReconcileFlag.MATCH, row_numbers=(n,))
                for n in range(4)
            ),
        ),
    )
    pension = positions_account(
        "Demo pension",
        "examplebroker",
        reconciled(
            date(2026, 6, 30),
            position_line(BANK_ID, ReconcileFlag.MATCH),
            position_line(
                MOTORS,
                ReconcileFlag.QUANTITY_DIFFERENCE,
                rebuilt_quantity=Decimal(20),
                snapshot_quantity=Decimal(25),
                quantity_difference=Decimal(-5),
            ),
        ),
        counts={NotAppliedReason.UNCLASSIFIED: 1},
        to_fix=(
            FixItem(
                FixKind.ALLOCATION_MISSING,
                REDEEM,
                "Synthetic Redeem Rights",
                date(2026, 4, 20),
                "- {isin: DK0000000035, original_isin: DK0000000019, "
                "date: 2026-04-20, cost_fraction: }",
            ),
            FixItem(
                FixKind.HELD_WITHOUT_HISTORY, OLD, "Synthetic Old Holding", None, None
            ),
            FixItem(
                FixKind.COST_UNKNOWN,
                BANK_ID,
                "Synthetic Moved In",
                date(2026, 2, 3),
                None,
            ),
            FixItem(
                FixKind.HISTORY_INCOMPLETE,
                BANK_ID,
                "Synthetic Shipping A/S",
                date(2026, 5, 12),
                None,
            ),
        ),
    )

    shown = show_positions(
        monkeypatch,
        capsys,
        status_step,
        status_of_positions((depot, pension), unused=(2,)),
    )

    assert shown == (
        POSITIONS_HEADING
        + "  Demo depot (nordnet)  reconciled with holdings of 2026-09-30\n"
        "    4 of 4 holdings match\n"
        "    not applied: 0\n"
        "  Demo pension (examplebroker)  reconciled with holdings of 2026-06-30\n"
        "    1 of 2 holdings match\n"
        '    "Synthetic Motors Inc"  XNYS  quantity_difference  '
        "rebuilt 20  holdings 25  difference -5\n"
        "    not applied: 1 unclassified\n"
        "  To fix\n"
        '    "Synthetic Redeem Rights"  allocation_missing  2026-04-20\n'
        "      the cost of the original line cannot be split without the fraction; "
        "add to config/local/cost_allocations.yaml, filling in cost_fraction:\n"
        "        - {isin: DK0000000035, original_isin: DK0000000019, "
        "date: 2026-04-20, cost_fraction: }\n"
        '    "Synthetic Old Holding"  held_without_history\n'
        "      the holdings show it but the ledger never bought it: export the "
        "account's transactions from its start and import them\n"
        '    "Synthetic Moved In"  cost_unknown  2026-02-03\n'
        "      shares moved in from another broker: their cost is unknown, so cost "
        "basis and realised results for this instrument stay unavailable\n"
        '    "Synthetic Shipping A/S"  history_incomplete  2026-05-12\n'
        "      a sale of more shares than the ledger holds: export the account's "
        "transactions from its start and import them\n"
        "    cost_allocations entry 2 matches no event\n"
    )


def test_status_positions_shows_each_flag_with_its_figures(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    found = reconciled(
        date(2026, 9, 30),
        position_line(
            BANK_ID,
            ReconcileFlag.VALUE_DIFFERENCE,
            rebuilt_quantity=Decimal(10),
            snapshot_quantity=Decimal(10),
            quantity_difference=Decimal(0),
            rebuilt_cost=Amount(Decimal("1006.005"), "DKK"),
            snapshot_cost=Amount(Decimal(1000), "DKK"),
            value_difference_pct=Decimal("0.6005"),
        ),
        position_line(
            OLD, ReconcileFlag.HELD_WITHOUT_HISTORY, snapshot_quantity=Decimal("7.5")
        ),
        position_line(
            REDEEM, ReconcileFlag.NOT_IN_HOLDINGS, rebuilt_quantity=Decimal("0.333")
        ),
        position_line(
            MOTORS,
            ReconcileFlag.COST_UNAVAILABLE,
            rebuilt_quantity=Decimal(3),
            snapshot_quantity=Decimal(3),
            quantity_difference=Decimal(0),
            rebuilt_cost=Unavailable(NotAppliedReason.COST_UNKNOWN),
            snapshot_cost=Amount(Decimal(300), "USD"),
        ),
        ReconcileLine(
            instrument=None,
            row_numbers=(9,),
            flag=ReconcileFlag.INSTRUMENT_UNRESOLVED,
            rebuilt_quantity=None,
            snapshot_quantity=Decimal(1),
            quantity_difference=None,
            rebuilt_cost=None,
            snapshot_cost=None,
            value_difference_pct=None,
            name="Synthetic Unknown Fund",
        ),
        position_line(BANK_ID, ReconcileFlag.MATCH),
    )
    account = positions_account("Demo depot", "nordnet", found)

    shown = show_positions(
        monkeypatch, capsys, status_step, status_of_positions((account,))
    )

    assert shown.splitlines()[1:-1] == [
        "  Demo depot (nordnet)  reconciled with holdings of 2026-09-30",
        "    1 of 5 holdings match",  # the unresolved row is not compared
        '    "Synthetic Bank A/S"  XCSE  value_difference  '
        "cost 1006.00 DKK  holdings 1000.00 DKK  difference +0.60%",
        '    "Synthetic Old Holding"  XCSE  held_without_history  holdings 7.5',
        '    "Synthetic Redeem Rights"  XCSE  not_in_holdings  rebuilt 0.333',
        '    "Synthetic Motors Inc"  XNYS  cost_unavailable  '
        "quantities agree; cost unavailable (cost_unknown)",
        '    "Synthetic Unknown Fund"  instrument_unresolved  see Instruments',
    ]


def test_status_positions_every_cost_is_under_a_heading_with_the_label(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    # US2-AS5, SC-004: the label is on the heading above every block that shows a cost
    found = reconciled(
        date(2026, 9, 30),
        position_line(
            BANK_ID,
            ReconcileFlag.VALUE_DIFFERENCE,
            rebuilt_cost=Amount(Decimal(10), "DKK"),
            snapshot_cost=Amount(Decimal(20), "DKK"),
            value_difference_pct=Decimal(-50),
        ),
    )

    shown = show_positions(
        monkeypatch,
        capsys,
        status_step,
        status_of_positions((positions_account("Demo", "nordnet", found),)),
    )

    lines = shown.splitlines()
    assert lines[0].startswith("Positions and reconciliation (")
    assert NOT_TAX in lines[0]
    # Every cost is printed below that heading, and nowhere above it
    assert any("cost 10.00 DKK" in line for line in lines[1:])
    assert not any("cost 10.00" in line for line in lines[:1])


def test_status_positions_an_account_without_a_snapshot_says_so(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    account = positions_account("Demo depot", "nordnet", NoSnapshot())

    shown = show_positions(
        monkeypatch, capsys, status_step, status_of_positions((account,))
    )

    assert shown == (
        POSITIONS_HEADING
        + "  Demo depot (nordnet)  no holdings snapshot: nothing to reconcile\n"
        "    not applied: 0\n"
    )


def test_status_positions_an_account_without_a_snapshot_still_counts_not_applied(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    account = positions_account(
        "Demo depot",
        "nordnet",
        NoSnapshot(),
        counts={NotAppliedReason.UNCLASSIFIED: 2, NotAppliedReason.COST_UNKNOWN: 1},
    )

    shown = show_positions(
        monkeypatch, capsys, status_step, status_of_positions((account,))
    )

    assert shown == (
        POSITIONS_HEADING
        + "  Demo depot (nordnet)  no holdings snapshot: nothing to reconcile\n"
        "    not applied: 2 unclassified, 1 cost_unknown\n"
    )


def test_status_positions_not_applied_counts_follow_the_reason_order(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    account = positions_account(
        "Demo",
        "nordnet",
        reconciled(date(2026, 9, 30)),
        counts={NotAppliedReason.CORPORATE_ACTION: 1, NotAppliedReason.UNCLASSIFIED: 2},
    )

    shown = show_positions(
        monkeypatch, capsys, status_step, status_of_positions((account,))
    )

    assert "    not applied: 1 corporate_action, 2 unclassified\n" in shown


def test_status_positions_a_lone_arrival_asks_for_the_original_isin_too(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    item = FixItem(
        FixKind.ALLOCATION_MISSING,
        REDEEM,
        "Synthetic Redeem Rights",
        date(2026, 4, 20),
        "- {isin: DK0000000035, original_isin: , date: 2026-04-20, cost_fraction: }",
    )
    account = positions_account(
        "Demo", "nordnet", reconciled(date(2026, 9, 30)), to_fix=(item,)
    )

    shown = show_positions(
        monkeypatch, capsys, status_step, status_of_positions((account,))
    )

    assert (
        "add to config/local/cost_allocations.yaml, fill in original_isin and cost_fraction:\n"
        in shown
    )


def test_status_positions_nothing_to_reconcile_on_an_empty_database(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    shown = show_positions(
        monkeypatch, capsys, status_step, status_of_positions((), empty=True)
    )

    assert shown == POSITIONS_HEADING + "  nothing to reconcile\n"


def test_status_positions_a_failure_is_one_line_and_keeps_the_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    shown = show_positions(
        monkeypatch, capsys, status_step, status_of_positions((), failed=True)
    )  # `show_positions` asserts that the exit code is 0

    assert shown == POSITIONS_HEADING + "  Reconciliation could not be computed.\n"


def test_status_positions_prints_a_broker_text_with_its_control_characters_escaped(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    line = ReconcileLine(
        instrument=None,
        row_numbers=(1,),
        flag=ReconcileFlag.INSTRUMENT_UNRESOLVED,
        rebuilt_quantity=None,
        snapshot_quantity=Decimal(1),
        quantity_difference=None,
        rebuilt_cost=None,
        snapshot_cost=None,
        value_difference_pct=None,
        name="Fund\x1b[31m",
    )
    account = positions_account("Demo", "nordnet", reconciled(date(2026, 9, 30), line))

    shown = show_positions(
        monkeypatch, capsys, status_step, status_of_positions((account,))
    )

    assert "\x1b" not in shown
    assert "x1b" in shown


def test_status_positions_an_event_with_several_lines_adds_the_carry_on_advice(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    item = FixItem(
        FixKind.ALLOCATION_MISSING,
        REDEEM,
        "Synthetic Redeem Rights",
        date(2026, 4, 20),
        "- {isin: DK0000000035, original_isin: DK0000000019, "
        "date: 2026-04-20, cost_fraction: }",
        several=True,
    )
    account = positions_account(
        "Demo", "nordnet", reconciled(date(2026, 9, 30)), to_fix=(item,)
    )

    shown = show_positions(
        monkeypatch, capsys, status_step, status_of_positions((account,))
    )

    assert (
        "      the cost of the original line cannot be split without the fraction; "
        "add to config/local/cost_allocations.yaml, filling in cost_fraction; "
        "add an entry for each except the line that carries on, which keeps the rest:\n"
        "        - {isin: DK0000000035, original_isin: DK0000000019, "
        "date: 2026-04-20, cost_fraction: }\n"
    ) in shown


def test_status_positions_an_incomplete_event_is_listed_after_the_missing_ones(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    incomplete = FixItem(
        FixKind.ALLOCATION_INCOMPLETE,
        BANK_ID,
        "Synthetic Bank",
        date(2026, 4, 20),
        None,
        total=Decimal("1.2"),
    )
    missing = FixItem(
        FixKind.ALLOCATION_MISSING,
        REDEEM,
        "Synthetic Redeem Rights",
        date(2026, 4, 20),
        "- {isin: DK0000000035, original_isin: DK0000000019, "
        "date: 2026-04-20, cost_fraction: }",
    )
    history = FixItem(
        FixKind.HISTORY_INCOMPLETE, BANK_ID, "Synthetic Bank", date(2026, 5, 1), None
    )
    account = positions_account(
        "Demo",
        "nordnet",
        reconciled(date(2026, 9, 30)),
        counts={NotAppliedReason.ALLOCATION_INCOMPLETE: 2},
        to_fix=(history, incomplete, missing),
    )

    shown = show_positions(
        monkeypatch, capsys, status_step, status_of_positions((account,))
    )

    order = [
        shown.index(f"  {kind}  2026-0")
        for kind in (
            "allocation_missing",
            "allocation_incomplete",
            "history_incomplete",
        )
    ]
    assert order == sorted(order)
    assert (
        '    "Synthetic Bank"  allocation_incomplete  2026-04-20\n'
        "      the fractions from DK0000000019 sum to 1.2: they must sum to exactly 1 "
        "when every incoming line has an entry, and to less than 1 otherwise, so "
        "the line without an entry keeps the rest "
        "(in config/local/cost_allocations.yaml)\n"
    ) in shown
    assert "do not sum to 1" not in shown
    assert "cost_fraction: }\n        - {isin: DK0000000019" not in shown
    assert "    not applied: 2 allocation_incomplete\n" in shown


# Portfolio valuation (spec 016, contracts/cli.md)

from agentic_investment_research.application.performance.valuation import (  # noqa: E402  # noqa: E402
    COST_IS_ZERO,
    COST_IS_ZERO_IN_BASE,
    COST_SETTLEMENT_IS_ZERO,
    COST_TRADING_IS_ZERO,
    ValuationStatus,
)
from agentic_investment_research.application.performance.valuation import (  # noqa: E402
    FixItem as ValuationFixItem,
)
from agentic_investment_research.domain.performance.figures import (  # noqa: E402
    Missing,
    ValuationReason,
)
from agentic_investment_research.domain.performance.income import (  # noqa: E402
    income_rows,
    with_rates,
)
from agentic_investment_research.domain.performance.valuation import (  # noqa: E402
    Valuation,
    value_portfolio,
)
from tests.support.valuation_helpers import (  # noqa: E402
    PortfolioP,
    cash_input,
    edited,
    make_portfolio_p,
    portfolio_p_input,
    price_used,
    rate_used,
)

VALUATION_HEADING = (
    "Portfolio valuation (base DKK, valued 2026-12-11; not a tax calculation)\n"
)


def valued(p: PortfolioP, *, top_n: int = 5, full: bool = True) -> Valuation:
    """Portfolio P as the contract example shows it: E is stale, there are two cash
    balances and the income rows."""
    found = portfolio_p_input(p, top_n=top_n)
    if not full:
        return value_portfolio(found)
    income = with_rates(
        income_rows(p.entries, p.rebuilt, found.on, "depot"),
        p.book,
        lambda quote, on: Freshness.FRESH,
    )
    found = edited(
        found,
        "E",
        p,
        price=price_used(
            "110", "EUR", "holdings_export", "2026-12-10", Freshness.STALE
        ),
    )
    found = replace(
        found,
        income=income,
        cash=(
            cash_input("depot", "DKK", "1234.56", Amount(Decimal("1234.56"), "DKK")),
            cash_input(
                "depot",
                "USD",
                "-10",
                Amount(Decimal("-65"), "DKK"),
                rate_used(p.book.rate("USD", found.on)),  # type: ignore[arg-type]
            ),
        ),
    )
    return value_portfolio(found)


def valuation_of(
    p: PortfolioP,
    found: Valuation | None,
    *,
    to_fix: tuple[ValuationFixItem, ...] = (),
    flagged: int | None = 0,
    empty: bool = False,
    failed: bool = False,
) -> ValuationStatus:
    return ValuationStatus(
        valuation=found,
        names={p.identities[k]: f"Synthetic {k}" for k in p.identities},
        labels={"depot": "Demo depot"},
        to_fix=to_fix,
        reconciliation_flagged=flagged,
        empty=empty,
        failed=failed,
    )


def show_valuation(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
    found: ValuationStatus,
) -> str:
    status_step.report = StatusReport(
        (),
        0,
        no_accounts=True,
        instruments=InstrumentStatus(empty=True, files=FILES),
        valuation=found,
    )
    assert run(monkeypatch, "status") == 0
    output, errors = import_output(capsys)
    assert errors == []
    return output.split("Instruments\n  none yet\n", 1)[1]


def test_status_valuation_without_a_report_prints_no_section(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    status_step.report = StatusReport((), 0, no_accounts=True)

    assert run(monkeypatch, "status") == 0

    assert "Portfolio valuation" not in import_output(capsys)[0]


def test_status_valuation_shows_the_contract_example(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()

    shown = show_valuation(monkeypatch, capsys, status_step, valuation_of(p, valued(p)))

    assert shown == (
        VALUATION_HEADING + "  Portfolio value  12,451.00 DKK  (3 holdings)  stale\n"
        "  Values rest on the rebuilt positions; the reconciliation flags 0 holdings\n"
        "  Cash (outside the portfolio value and the weights)\n"
        "    Demo depot  DKK  1,234.56  =  1,234.56 DKK\n"
        "    Demo depot  USD  -10.00  =  -65.00 DKK  (rate 6.50, 2026-12-11)\n"
        "  Holdings\n"
        '    "Synthetic A"  15  price 140.00 DKK (eodhd, 2026-12-11, fresh)\n'
        "      value 2,100.00 DKK  weight 16.86%\n"
        "      cost 1,693.50 DKK  unrealised 406.50 DKK (24.00%)  "
        "price effect 406.50  currency effect 0.00\n"
        '    "Synthetic B"  6  price 55.00 USD (eodhd, 2026-12-11, fresh)  '
        "rate 6.50 (frankfurter, 2026-12-11, fresh)\n"
        "      value 330.00 USD = 2,145.00 DKK  weight 17.23%\n"
        "      cost 303.00 USD = 2,060.40 DKK  unrealised 84.60 DKK (4.11%)  "
        "price effect 183.60  currency effect -99.00\n"
        '    "Synthetic E"  10  price 110.00 EUR (holdings_export, 2026-12-10, '
        "stale)  rate 7.46 (frankfurter, 2026-12-11, fresh)\n"
        "      value 1,100.00 EUR = 8,206.00 DKK  weight 65.91%  stale\n"
        "      cost 1,000.00 EUR = 7,450.00 DKK  unrealised 756.00 DKK (10.15%)  "
        "price effect 745.00  currency effect 11.00\n"
        "  Unrealised  1,247.10 DKK on cost 11,203.90 DKK (11.13%)  "
        "price effect 1,335.10  currency effect -88.00\n"
        "  Exposure by currency    EUR 65.91%  USD 17.23%  DKK 16.86%\n"
        "  Exposure by sector      Technology 17.23%  Industrials 16.86%  "
        "unknown 65.91%\n"
        "  Exposure by geography   IE 65.91%  US 17.23%  DK 16.86%\n"
        '  Exposure by instrument  "Synthetic E" 8,206.00 DKK 65.91%  '
        '"Synthetic B" 2,145.00 DKK 17.23%  "Synthetic A" 2,100.00 DKK 16.86%\n'
        "  Concentration  top 5 weight 100.00% (covers 3 holdings)  "
        "effective holdings 2.03\n"
        '  Top holdings  "Synthetic E" 65.91%  "Synthetic B" 17.23%  '
        '"Synthetic A" 16.86%\n'
        "  Income since the first transaction\n"
        '    "Synthetic A"  realised 56.50  dividends 0.00  tax withheld 0.00  '
        "net dividends 0.00  trading fees 87.00\n"
        '    "Synthetic B"  realised 271.40  dividends 195.00  tax withheld 29.25  '
        "net dividends 165.75  trading fees 69.00\n"
        "    Total  realised 327.90  dividends 195.00  tax withheld 29.25  "
        "net dividends 165.75  trading fees 156.00  fee rows 0.00\n"
        "  1 value is stale\n"
    )


def test_status_shows_isin_group_once_and_each_listing_as_a_holding(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    source = portfolio_p_input(p)
    a, b = p.identities["A"], p.identities["B"]
    grouped = replace(
        source,
        holdings=tuple(
            replace(item, instrument=replace(item.instrument, isin=a.isin))
            if item.instrument == b
            else item
            for item in source.holdings
        ),
    )
    found = value_portfolio(grouped)

    shown = show_valuation(monkeypatch, capsys, status_step, valuation_of(p, found))

    assert '"Synthetic A" 4,245.00 DKK 34.09%' in shown
    # The listings are not repeated under the group: the holdings have their values
    assert "[DK0000000019 " not in shown
    assert "value 2,100.00 DKK  weight 16.86%" in shown
    assert "= 2,145.00 DKK  weight 17.23%" in shown
    assert "Exposure by currency    EUR 65.91%  USD 17.23%  DKK 16.86%" in shown
    assert 'Top holdings  "Synthetic E" 65.91%  "Synthetic A" 34.09%' in shown


def test_status_marks_partial_isin_group_and_shows_missing_reason(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    source = portfolio_p_input(p)
    a, b = p.identities["A"], p.identities["B"]
    missing = Missing(ValuationReason.PRICE_MISSING)
    grouped = replace(
        source,
        holdings=tuple(
            replace(
                item,
                instrument=replace(item.instrument, isin=a.isin),
                price=missing,
            )
            if item.instrument == b
            else item
            for item in source.holdings
        ),
    )
    found = value_portfolio(grouped)

    shown = show_valuation(monkeypatch, capsys, status_step, valuation_of(p, found))

    assert '"Synthetic A" 2,100.00 DKK 20.38% (incomplete; 1 omitted)' in shown
    assert "[DK0000000019 " not in shown
    assert "price unavailable (price_missing)" in shown  # on the holding's own line


def test_status_valuation_the_heading_says_it_is_not_a_tax_calculation(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()

    shown = show_valuation(
        monkeypatch, capsys, status_step, valuation_of(p, valued(p, full=False))
    )

    assert shown.splitlines()[0].endswith("not a tax calculation)")
    assert "Cash" not in shown and "Income" not in shown
    assert "stale" not in shown


def test_status_valuation_no_reconciled_account_has_no_note(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()

    shown = show_valuation(
        monkeypatch, capsys, status_step, valuation_of(p, valued(p), flagged=None)
    )

    assert "the reconciliation flags" not in shown


def test_status_valuation_the_note_counts_the_flagged_holdings(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()

    shown = show_valuation(
        monkeypatch, capsys, status_step, valuation_of(p, valued(p), flagged=1)
    )

    assert (
        "  Values rest on the rebuilt positions; the reconciliation flags 1 holding\n"
        in shown
    )


def test_status_valuation_a_missing_price_is_unavailable_and_the_value_incomplete(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    gone = Missing(ValuationReason.PRICE_MISSING)
    found = value_portfolio(
        edited(portfolio_p_input(p, top_n=5), "B", p, price=gone, rate=None)
    )
    fix = ValuationFixItem(
        ValuationReason.PRICE_MISSING, p.identities["B"], "Synthetic B", "eodhd"
    )

    shown = show_valuation(
        monkeypatch, capsys, status_step, valuation_of(p, found, to_fix=(fix,))
    )

    assert (
        "  Portfolio value  10,306.00 DKK  (2 holdings)  "
        "incomplete: 1 holding left out\n"
    ) in shown
    assert '"Synthetic B"  6  price unavailable (price_missing)\n' in shown
    assert "      value unavailable (price_missing)  weight unavailable" in shown
    assert (
        "  To fix\n"
        '    "Synthetic B"  price_missing\n'
        "      no price on or before 2026-12-11: its market's price source is "
        "eodhd; `import` fetches prices\n"
    ) in shown
    assert (
        "  Exposure by currency    EUR 79.62%  DKK 20.38%  incomplete: 1 left out\n"
    ) in shown
    assert "currency effect unavailable (price_missing)\n" in shown


def test_status_valuation_to_fix_texts_follow_the_contract(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    b, c, d = p.identities["B"], p.identities["A"], p.identities["E"]
    items = (
        ValuationFixItem(ValuationReason.FX_RATE_MISSING, b, "Synthetic B", "USD/DKK"),
        ValuationFixItem(
            ValuationReason.CURRENCY_NOT_CONFIGURED, c, "Synthetic A", "SEK"
        ),
        ValuationFixItem(
            ValuationReason.COST_UNAVAILABLE, d, "Synthetic E", "cost_unknown"
        ),
    )

    shown = show_valuation(
        monkeypatch, capsys, status_step, valuation_of(p, valued(p), to_fix=items)
    )

    assert shown.endswith(
        "  To fix\n"
        '    "Synthetic B"  fx_rate_missing\n'
        "      no USD/DKK rate on or before 2026-12-11; `import` fetches rates\n"
        '    "Synthetic A"  currency_not_configured\n'
        "      add SEK to portfolio.currencies, then run `import`\n"
        '    "Synthetic E"  cost_unavailable\n'
        "      cost_unknown: see Positions and reconciliation\n"
    )


def test_status_valuation_nothing_to_value(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()

    shown = show_valuation(
        monkeypatch, capsys, status_step, valuation_of(p, None, empty=True)
    )

    assert shown.endswith("not a tax calculation)\n  nothing to value\n")


def test_status_valuation_a_failure_is_one_line_and_keeps_the_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()

    shown = show_valuation(
        monkeypatch, capsys, status_step, valuation_of(p, None, failed=True)
    )  # `show_valuation` asserts that the exit code is 0

    assert shown == (
        "Portfolio valuation (not a tax calculation)\n"
        "  Valuation could not be computed.\n"
    )


def test_status_valuation_with_no_portfolio_value_exposure_says_why(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    gone = Missing(ValuationReason.PRICE_MISSING)
    found = portfolio_p_input(p, top_n=5)
    for name in ("A", "B", "E"):
        found = edited(found, name, p, price=gone)

    shown = show_valuation(
        monkeypatch, capsys, status_step, valuation_of(p, value_portfolio(found))
    )

    assert "  Exposure by currency    unavailable (no_portfolio_value)\n" in shown
    assert "  Concentration  unavailable (no_portfolio_value)\n" in shown


def test_status_valuation_concentration_names_how_many_holdings_it_covers(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()

    shown = show_valuation(
        monkeypatch,
        capsys,
        status_step,
        valuation_of(p, valued(p, top_n=2, full=False)),
    )

    assert "  Concentration  top 2 weight 83.13%  effective holdings 2.03\n" in shown
    shown = show_valuation(
        monkeypatch, capsys, status_step, valuation_of(p, valued(p, full=False))
    )
    assert "(covers 3 holdings)" in shown


def test_status_valuation_a_cash_balance_without_a_rate_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    gone = Missing(ValuationReason.FX_RATE_MISSING)
    found = replace(
        portfolio_p_input(p),
        cash=(cash_input("depot", "SEK", "50", gone, gone),),
    )

    shown = show_valuation(
        monkeypatch, capsys, status_step, valuation_of(p, value_portfolio(found))
    )

    assert "    Demo depot  SEK  50.00  =  unavailable (fx_rate_missing)\n" in shown


def test_status_valuation_prints_a_label_with_its_control_characters_escaped(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    found = valuation_of(p, valued(p))
    found = replace(found, labels={"depot": "Evil\x1b[2Jdepot"})

    shown = show_valuation(monkeypatch, capsys, status_step, found)

    assert "\x1b" not in shown
    assert "Evil" in shown


def stale_dividend(p: PortfolioP, amount: str, on: date, currency: str = "USD") -> Any:
    """A dividend on B, converted with the rate of its currency and judged stale."""
    from agentic_investment_research.domain.performance.income import (
        IncomeItem,
        IncomeKind,
        IncomeRow,
    )

    rate = p.book.rate(currency, on)
    assert not isinstance(rate, Missing)
    return IncomeItem(
        IncomeRow(
            "depot",
            IncomeKind.DIVIDEND,
            p.identities["B"],
            on,
            Amount(Decimal(amount), currency),
        ),
        rate_used(rate, Freshness.STALE),
    )


def test_status_valuation_concentration_marks_what_it_leaves_out(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    gone = Missing(ValuationReason.PRICE_MISSING)
    found = value_portfolio(
        edited(portfolio_p_input(p, top_n=5), "B", p, price=gone, rate=None)
    )

    shown = show_valuation(monkeypatch, capsys, status_step, valuation_of(p, found))

    # A 2,100 and E 8,206 of 10,306: 100% of the valued ones, and 10306^2 / 71748436
    assert (
        "  Concentration  top 5 weight 100.00% (covers 2 holdings)  "
        "effective holdings 1.48  incomplete: 1 left out\n"
    ) in shown


def test_status_valuation_a_cash_line_marks_a_stale_rate(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    quote = p.book.rate("USD", date(2026, 12, 11))
    assert not isinstance(quote, Missing)
    found = replace(
        portfolio_p_input(p),
        cash=(
            cash_input(
                "depot",
                "USD",
                "-10",
                Amount(Decimal("-65"), "DKK"),
                rate_used(quote, Freshness.STALE),
            ),
            cash_input(
                "depot",
                "DKK",
                "5",
                Amount(Decimal("5"), "DKK"),
            ),
        ),
    )

    shown = show_valuation(
        monkeypatch, capsys, status_step, valuation_of(p, value_portfolio(found))
    )

    assert (
        "    Demo depot  USD  -10.00  =  -65.00 DKK  (rate 6.50, 2026-12-11)  stale\n"
    ) in shown
    # The base currency has no rate, so nothing to mark
    assert "    Demo depot  DKK  5.00  =  5.00 DKK\n" in shown
    assert "  1 value is stale\n" in shown


def test_status_valuation_an_income_line_converted_with_a_stale_rate_is_marked(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    found = replace(
        portfolio_p_input(p),
        income=(stale_dividend(p, "10", date(2026, 12, 11)),),
    )

    shown = show_valuation(
        monkeypatch, capsys, status_step, valuation_of(p, value_portfolio(found))
    )

    stale = "  stale (rate USD 2026-12-11)\n"
    assert (
        '    "Synthetic B"  realised 0.00  dividends 65.00  tax withheld 0.00  '
        "net dividends 65.00  trading fees 0.00" + stale
    ) in shown
    assert (
        "    Total  realised 0.00  dividends 65.00  tax withheld 0.00  "
        "net dividends 65.00  trading fees 0.00  fee rows 0.00" + stale
    ) in shown
    assert "  1 value is stale\n" in shown  # counts in the stale count (US7.4)


def test_status_valuation_an_income_line_from_two_currencies_repeats_the_mark(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    found = replace(
        portfolio_p_input(p),
        income=(
            stale_dividend(p, "10", date(2026, 12, 11)),
            stale_dividend(p, "10", date(2026, 12, 11), "EUR"),
        ),
    )

    shown = show_valuation(
        monkeypatch, capsys, status_step, valuation_of(p, value_portfolio(found))
    )

    # Once per currency, in currency order
    marks = "  stale (rate EUR 2026-12-11)  stale (rate USD 2026-12-11)\n"
    (line,) = [
        x for x in shown.splitlines(keepends=True) if '"Synthetic B"  realised' in x
    ]
    assert line.endswith("trading fees 0.00" + marks)
    assert "fee rows 0.00" + marks in shown


def test_status_valuation_an_income_line_with_fresh_rates_has_no_mark(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()

    shown = show_valuation(monkeypatch, capsys, status_step, valuation_of(p, valued(p)))

    assert "stale (rate" not in shown


def test_status_valuation_nothing_to_value_still_shows_the_income(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    found = replace(
        portfolio_p_input(p),
        holdings=(),
        income=(stale_dividend(p, "10", date(2026, 12, 11)),),
    )
    fix = ValuationFixItem(
        ValuationReason.FX_RATE_MISSING, p.identities["B"], "Synthetic B", "SEK/DKK"
    )

    shown = show_valuation(
        monkeypatch,
        capsys,
        status_step,
        valuation_of(p, value_portfolio(found), to_fix=(fix,), empty=True),
    )

    assert shown == (
        VALUATION_HEADING + "  nothing to value\n"
        "  Income since the first transaction\n"
        '    "Synthetic B"  realised 0.00  dividends 65.00  tax withheld 0.00  '
        "net dividends 65.00  trading fees 0.00  stale (rate USD 2026-12-11)\n"
        "    Total  realised 0.00  dividends 65.00  tax withheld 0.00  "
        "net dividends 65.00  trading fees 0.00  fee rows 0.00  "
        "stale (rate USD 2026-12-11)\n"
        "  1 value is stale\n"
        "  To fix\n"
        '    "Synthetic B"  fx_rate_missing\n'
        "      no SEK/DKK rate on or before 2026-12-11; `import` fetches rates\n"
    )
    # No holdings, exposure or concentration of nothing
    assert "Holdings" not in shown and "Exposure" not in shown
    assert "Concentration" not in shown and "Portfolio value" not in shown


def test_status_valuation_nothing_to_value_and_no_income_is_one_line(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    found = replace(portfolio_p_input(p), holdings=())

    shown = show_valuation(
        monkeypatch,
        capsys,
        status_step,
        valuation_of(p, value_portfolio(found), empty=True),
    )

    assert shown == VALUATION_HEADING + "  nothing to value\n"


def test_status_valuation_a_foreign_cost_of_zero_says_what_cannot_be_worked_out(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    fix = ValuationFixItem(
        ValuationReason.COST_UNAVAILABLE,
        p.identities["B"],
        "Synthetic B",
        COST_IS_ZERO,
    )

    shown = show_valuation(
        monkeypatch,
        capsys,
        status_step,
        valuation_of(p, valued(p, full=False), to_fix=(fix,)),
    )

    assert shown.endswith(
        "  To fix\n"
        '    "Synthetic B"  cost_unavailable\n'
        "      the cost is 0, so the purchase rate, the price and currency effects and "
        "the unrealised percentage cannot be worked out\n"
    )


def test_status_valuation_a_trading_cost_of_zero_names_the_purchase_rate_and_effects(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    fix = ValuationFixItem(
        ValuationReason.COST_UNAVAILABLE,
        p.identities["B"],
        "Synthetic B",
        COST_TRADING_IS_ZERO,
    )

    shown = show_valuation(
        monkeypatch,
        capsys,
        status_step,
        valuation_of(p, valued(p, full=False), to_fix=(fix,)),
    )

    assert shown.endswith(
        "  To fix\n"
        '    "Synthetic B"  cost_unavailable\n'
        "      the trading cost is 0, so the purchase rate and the price and "
        "currency effects cannot be worked out\n"
    )


def test_status_valuation_a_settlement_cost_of_zero_names_the_percentage(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    fix = ValuationFixItem(
        ValuationReason.COST_UNAVAILABLE,
        p.identities["B"],
        "Synthetic B",
        COST_SETTLEMENT_IS_ZERO,
    )

    shown = show_valuation(
        monkeypatch,
        capsys,
        status_step,
        valuation_of(p, valued(p, full=False), to_fix=(fix,)),
    )

    assert shown.endswith(
        "  To fix\n"
        '    "Synthetic B"  cost_unavailable\n'
        "      the settlement cost is 0, so the unrealised percentage cannot be "
        "worked out\n"
    )


def test_status_valuation_a_base_currency_cost_of_zero_names_only_the_percentage(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    fix = ValuationFixItem(
        ValuationReason.COST_UNAVAILABLE,
        p.identities["A"],
        "Synthetic A",
        COST_IS_ZERO_IN_BASE,
    )

    shown = show_valuation(
        monkeypatch, capsys, status_step, valuation_of(p, valued(p), to_fix=(fix,))
    )

    assert shown.endswith(
        "  To fix\n"
        '    "Synthetic A"  cost_unavailable\n'
        "      the cost is 0, so the unrealised percentage cannot be worked out\n"
    )


def test_status_valuation_an_income_fx_item_names_the_oldest_date_without_a_rate(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    p = make_portfolio_p()
    e = p.identities["E"]
    items = (
        ValuationFixItem(ValuationReason.FX_RATE_MISSING, e, "Synthetic E", "EUR/DKK"),
        ValuationFixItem(
            ValuationReason.FX_RATE_MISSING,
            e,
            "Synthetic E",
            "EUR/DKK",
            date(2020, 1, 10),
        ),
    )

    shown = show_valuation(
        monkeypatch, capsys, status_step, valuation_of(p, valued(p), to_fix=items)
    )

    assert shown.endswith(
        "  To fix\n"
        '    "Synthetic E"  fx_rate_missing\n'
        "      no EUR/DKK rate on or before 2026-12-11; `import` fetches rates\n"
        '    "Synthetic E"  income fx_rate_missing\n'
        "      no EUR/DKK rate on or before 2020-01-10, the oldest income date "
        "without one; `import` fetches only the latest rate, so these amounts stay "
        "left out of the income figures\n"
    )


# status --report

REPORT = Path("data/reports/status.md")


def test_status_without_report_writes_no_file(
    monkeypatch: pytest.MonkeyPatch, root: Path
) -> None:
    assert run(monkeypatch, "status") == 0

    assert not (root / REPORT).exists()


def test_status_report_writes_the_figures_and_keeps_the_terminal_output(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
    root: Path,
) -> None:
    p = make_portfolio_p()
    status_step.report = StatusReport(
        (),
        0,
        no_accounts=True,
        instruments=InstrumentStatus(empty=True, files=FILES),
        valuation=valuation_of(p, valued(p)),
    )
    assert run(monkeypatch, "status") == 0
    plain = capsys.readouterr().out

    assert run(monkeypatch, "status", "--report") == 0

    output = capsys.readouterr().out
    assert output == plain + "Report written to data/reports/status.md\n"
    written = (root / REPORT).read_text(encoding="utf-8")
    assert written.startswith("# Portfolio status\n")
    assert "| Portfolio value | 12,451.00 DKK, stale |" in written
    assert "| Synthetic A | 15 | 140.00 DKK | eodhd, 2026-12-11, fresh |" in written
    assert "| currency | EUR |" in written
    assert "65.91%" in written
    assert "not financial or tax advice" in written
    assert "## Instruments\n\nNone yet.\n" in written
    assert list((root / REPORT).parent.iterdir()) == [root / REPORT]


def test_status_report_shows_names_from_a_broker_as_text_only(
    monkeypatch: pytest.MonkeyPatch, status_step: StatusStep, root: Path
) -> None:
    p = make_portfolio_p()
    name = "A|B <img src=x> [x](http://e.test) *y*\n## z"
    found = valuation_of(p, valued(p))
    status_step.report = StatusReport(
        (),
        0,
        no_accounts=True,
        valuation=replace(found, names={i: name for i in p.identities.values()}),
    )

    assert run(monkeypatch, "status", "--report") == 0

    written = (root / REPORT).read_text(encoding="utf-8")
    assert (
        "A\\|B &lt;img src=x&gt; \\[x\\](http&#58;//e.test) \\*y\\*\\\\n## z" in written
    )
    assert "<img" not in written
    assert "\n## z" not in written


def test_status_report_lists_the_rows_not_applied_and_their_effect(
    monkeypatch: pytest.MonkeyPatch, status_step: StatusStep, root: Path
) -> None:
    detail = NotAppliedDetail(
        trade_date=date(2026, 3, 2),
        type=TransactionType.BUY,
        reversal=True,
        reason=NotAppliedReason.UNPAIRED_REVERSAL,
        instrument=None,
        name="Synthetic | A",
        quantity=Decimal("3"),
        amount=Amount(Decimal("1234.5"), "DKK"),
    )
    account = AccountReconciliation(
        id="demo",
        label="Demo depot",
        broker="nordnet",
        reconciliation=NoSnapshot(),
        not_applied_counts={NotAppliedReason.UNPAIRED_REVERSAL: 1},
        to_fix=(),
        transactions=1,
        not_applied=(detail,),
    )
    status_step.report = StatusReport(
        (),
        0,
        no_accounts=True,
        reconciliation=ReconciliationStatus(
            method=CostBasisMethod.AVERAGE,
            accounts=(account,),
            unused_allocations=(),
            empty=False,
        ),
    )

    assert run(monkeypatch, "status", "--report") == 0

    written = (root / REPORT).read_text(encoding="utf-8")
    assert (
        "| 2026-03-02 | Synthetic \\| A | buy (cancellation) | 3 | 1,234.50 DKK "
        "| unpaired_reversal |  |"
    ) in written
    assert "- unpaired_reversal: A cancellation whose original row" in written


def test_status_report_names_the_instruments_without_a_benchmark(
    monkeypatch: pytest.MonkeyPatch, status_step: StatusStep, root: Path
) -> None:
    status_step.report = StatusReport(
        (),
        0,
        no_accounts=True,
        market_data=market_status(
            prices=(price_row(),), benchmarks_not_chosen=("XCSE", "XNYS")
        ),
    )

    assert run(monkeypatch, "status", "--report") == 0

    written = (root / REPORT).read_text(encoding="utf-8")
    assert "(Market data)\n  - XCSE: Synthetic Bank A/S\n" in written
    assert "XNYS" not in written


def test_status_report_shows_what_each_benchmark_is_compared_with(
    monkeypatch: pytest.MonkeyPatch, status_step: StatusStep, root: Path
) -> None:
    index = price_row(
        instrument_id=2, name="Synthetic Index ETF", benchmark_markets=("XCSE",)
    )
    status_step.report = StatusReport(
        (), 0, no_accounts=True, market_data=market_status(prices=(price_row(), index))
    )

    assert run(monkeypatch, "status", "--report") == 0

    written = (root / REPORT).read_text(encoding="utf-8")
    assert "| XCSE | Synthetic Index ETF | Synthetic Bank A/S |" in written


def test_status_report_that_cannot_be_written_fails_and_leaves_no_file(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], root: Path
) -> None:
    (root / "data").mkdir(exist_ok=True)
    (root / "data" / "reports").write_text("in the way", encoding="utf-8")

    assert run(monkeypatch, "status", "--report") == 1

    errors = capsys.readouterr().err
    assert "The status report could not be written.\n" in errors
    assert str(root) not in errors
    assert (root / "data" / "reports").read_text(encoding="utf-8") == "in the way"


def test_import_prints_a_structure_line_per_source_after_the_indicators(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    # Spec 021, US6-AS4: counts of 0 are left out
    found = history_summary(
        {},
        {"eodhd": IndicatorSummary(computed=1)},
        structure={
            "eodhd": StructureSummary(computed=9, unavailable=3),
            "twelvedata": StructureSummary(computed=3, already_stored=3, failed=1),
        },
    )
    summary = ImportSummary((), retention=RetentionResult(0, 0), market_data=found)

    code, output = import_with_market_data(monkeypatch, capsys, importer, summary)

    assert code == 0
    assert (
        "Indicators: 1 computed\n"
        "Structure:\n"
        "  eodhd        9 computed, 3 unavailable\n"
        "  twelvedata   3 computed, 3 already stored, 1 failed\n"
    ) in output


def test_a_failed_structure_step_is_said_and_does_not_fail_the_command(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    importer: ImportStep,
) -> None:
    found = history_summary({}, {}, structure_failed=True)
    summary = ImportSummary((), retention=RetentionResult(0, 0), market_data=found)

    code, output = import_with_market_data(monkeypatch, capsys, importer, summary)

    assert code == 0
    assert "Structure could not be computed.\n" in output


def test_status_report_has_a_market_structure_section(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
    root: Path,
) -> None:
    # Spec 021, US6-AS1: in the terminal and in the report
    status_step.report = StatusReport(
        (), 0, no_accounts=True, structure=StructureStatus(())
    )

    assert run(monkeypatch, "status", "--report") == 0

    assert "Market structure\n  none yet\n" in capsys.readouterr().out
    written = (root / REPORT).read_text(encoding="utf-8")
    assert "## Market structure\n\nNone yet.\n" in written


def test_health_shows_the_sign_in_of_the_foundry_step(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_secrets: dict[str, str],
) -> None:
    # Spec 023, US7-AS1: the line names the credential and nothing else
    for name, value in fake_secrets.items():
        monkeypatch.setenv(name, value)

    class SignedIn:
        def acquire(self) -> TokenResult:
            return TokenResult(True, via="azure_cli")

    monkeypatch.setattr(
        f"{main.__module__}.make_token_check", lambda loaded, clock: SignedIn()
    )

    assert run(monkeypatch, "health") == 0

    assert capsys.readouterr().out.splitlines()[-1] == (
        "foundry: ok (signed in through azure_cli)"
    )


def test_a_failed_sign_in_does_not_change_the_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_secrets: dict[str, str],
) -> None:
    for name, value in fake_secrets.items():
        monkeypatch.setenv(name, value)

    class SignedOut:
        def acquire(self) -> TokenResult:
            return TokenResult(False, cause="not_signed_in")

    monkeypatch.setattr(
        f"{main.__module__}.make_token_check", lambda loaded, clock: SignedOut()
    )

    assert run(monkeypatch, "health") == 0

    assert capsys.readouterr().out.splitlines()[-1] == (
        "foundry: failed. not signed in; run az login"
    )


def test_status_shows_each_markets_provider_list_and_the_attempts_provider(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status_step: StatusStep,
) -> None:
    # Spec 028, contracts/cli.md
    row = price_row(
        market="XNYS",
        as_of=None,
        source=None,
        freshness=Freshness.MISSING,
        attempt_state=FetchState.NOT_FETCHED,
        attempt_reason=Reason.RATE_LIMIT,
        attempt_provider="massive",
    )

    shown = show_market_data(
        monkeypatch,
        capsys,
        status_step,
        market_status(
            prices=(row,),
            routing=(("XCSE", ("eodhd",)), ("XNYS", ("massive", "eodhd"))),
        ),
    )

    assert "  Price providers by market, in order:\n" in shown
    assert "    XCSE  eodhd\n" in shown
    assert "    XNYS  massive, eodhd\n" in shown
    assert "not fetched: rate_limit (massive)" in shown
