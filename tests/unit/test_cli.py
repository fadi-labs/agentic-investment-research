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
from datetime import datetime, timedelta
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
from agentic_investment_research.application.settings import LoadedSettings, masked
from agentic_investment_research.application.settings_models import (
    LoggingSettings,
    Settings,
    SettingsModel,
)
from agentic_investment_research.infrastructure.settings.yaml_values import parse_yaml
from agentic_investment_research.infrastructure.telemetry import logs
from agentic_investment_research.interfaces.cli.main import main
from tests.secrets import ENDPOINT, assert_no_secret

DEFAULTS = """\
portfolio:
  currencies:
  - DKK
  - USD
  - EUR
  base_currency: DKK
  accounts: []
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


# The output of `health` with the defaults, a ready database and nothing else set
HEALTH = re.compile(
    r"configuration: ok \(profile dev, settings version 6, settings hash "
    r"[0-9a-f]{64}\)\n"
    r"database: ok \(research_dev is at the latest migration\)\n"
    r"twelvedata key: missing, set AIR_PROVIDERS__TWELVEDATA_API_KEY\n"
    r"eodhd key: missing, set AIR_PROVIDERS__EODHD_API_KEY\n"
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
        "# settings version: 6",
        f"# settings hash: {first.split()[-1].rstrip(')')}",
    ]
    assert first.startswith("configuration: ok (profile prod, settings version 6, ")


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
        "twelvedata key: missing, set AIR_PROVIDERS__TWELVEDATA_API_KEY",
        "eodhd key: missing, set AIR_PROVIDERS__EODHD_API_KEY",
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
        (root / "config/local").mkdir()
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
    assert len(result.stdout.splitlines()) == 6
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


def test_config_show_prints_the_defaults(
    documented: dict[str, dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run(monkeypatch, "config", "show") == 0

    output = capsys.readouterr().out
    header = (
        "# profile: dev\n# settings version: 6\n# settings hash: [0-9a-f]{64}\n"
        "# broker mapping: nordnet, version 1, config/brokers/nordnet[.]yaml\n"
    )
    assert re.match(header + re.escape(DEFAULTS), output)
    assert parse_yaml(output) == documented
    assert len(documented) == 19
    for name in (
        "twelvedata_api_key",
        "eodhd_api_key",
        "finnhub_api_key",
        "endpoint",
        "client_id",
        "tenant_id",
        "certificate_path",
        "user",
        "password",
    ):
        assert f"\n  {name}: null\n" in output


def test_config_show_masks_secrets(
    documented: dict[str, dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    class SecretSettings(SettingsModel):
        logging: LoggingSettings
        limit: Decimal
        same_limit: Decimal
        password: SecretStr | None
        other_password: SecretStr | None

    limit = Decimal("0.10")
    settings = SecretSettings(
        logging=LoggingSettings.model_validate(documented["logging"]),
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
    file = root / "config" / "portfolio.yaml"
    account = "[{id: main, broker: synthetic, type: regular, label: Løn Ł}]"
    text = file.read_text(encoding="utf-8")
    file.write_text(
        text.replace("accounts: []", f"accounts: {account}"), encoding="utf-8"
    )
    output = io.BytesIO()
    stdout = io.TextIOWrapper(output, encoding="cp1252")
    monkeypatch.setattr("sys.stdout", stdout)

    assert run(monkeypatch, "config", "show") == 0

    stdout.flush()
    assert "label: Løn \\u0141" in output.getvalue().decode("cp1252")


STUBS = ["import", "run", "report", "allocate", "sell-check", "status", "scorecard"]
COMMANDS = [("config", "show"), ("health",), *((stub,) for stub in STUBS)]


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
    (root / "config/local").mkdir()
    policy = root / "config/local/policy.yaml"
    policy.write_text("max_single_stock_weight: 7", encoding="utf-8")
    budget = root / "config/local/budget.yaml"
    budget.write_text("curency: DKK", encoding="utf-8")

    assert run(monkeypatch, *command) == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == (
        "Invalid settings:\n"
        "- config/local/policy.yaml: max_single_stock_weight: "
        "must be a number from 0 to 1\n"
        "- config/local/budget.yaml: curency: unknown setting\n"
    )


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
    (root / "config/local").mkdir()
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
    ("command", "accounts"),
    [(("health",), 0), (("config", "show"), 0), (("config", "show"), 100)],
    ids=["health", "config show", "large config show"],
)
def test_output_to_a_closed_pipe_is_an_unexpected_error(
    closed_pipe: int,
    monkeypatch: pytest.MonkeyPatch,
    command: tuple[str, ...],
    accounts: int,
) -> None:
    monkeypatch.setenv("AIR_LOGGING__TRACING", "{exporter: console}")
    account = {"broker": "synthetic", "type": "regular", "label": "synthetic"}
    values = [{"id": f"account{number}", **account} for number in range(accounts)]
    monkeypatch.setenv("AIR_PORTFOLIO__ACCOUNTS", json.dumps(values))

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
    assert sorted(names) == sorted([*STUBS, "health", "config"])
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
    ["allocate 20000", "import -5 --x=1 y", "run -- z", "status --hel", "report --"]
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
    assert lines[3] == "# broker mapping: nordnet, version 1, " + MAPPING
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
    path.write_text(text.replace("version: 1", "version: 2"), encoding="utf-8")

    run(monkeypatch, "health")

    after = capsys.readouterr().out.splitlines()[0]
    assert before.startswith("configuration: ok")
    assert after.startswith("configuration: ok")
    assert after != before


def enable_example(root: Path) -> None:
    """A copy of the made-up broker's mapping, enabled in config/local/."""
    folder = root / "config/local/brokers"
    folder.mkdir(parents=True)
    example = Path(__file__).parents[1] / "fixtures/synthetic/brokers/examplebroker"
    (folder / "examplebroker.yaml").write_text(
        (example / "examplebroker.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (root / "config/local/brokers.yaml").write_text(
        "enabled: [nordnet, examplebroker]\n", encoding="utf-8"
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
        "# broker mapping: nordnet, version 1, config/brokers/nordnet.yaml",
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
        "# broker mapping: nordnet, version 1, config/brokers/nordnet.yaml"
    ]
