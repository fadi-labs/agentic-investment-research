import io
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import FrameType
from typing import Any

import pytest
from pydantic import SecretStr

from agentic_investment_research.application import log_fields
from agentic_investment_research.application.settings import LoadedSettings, masked
from agentic_investment_research.application.settings_models import (
    LoggingSettings,
    SettingsModel,
)
from agentic_investment_research.infrastructure.settings.yaml_values import parse_yaml
from agentic_investment_research.infrastructure.telemetry import logs
from agentic_investment_research.interfaces.cli.main import main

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
  on_cap_reached: rules_only_digest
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


def test_health_prints_ok_and_returns_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(monkeypatch, "health") == 0
    assert capsys.readouterr().out == "ok\n"


def test_config_show_prints_the_defaults(
    documented: dict[str, dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run(monkeypatch, "config", "show") == 0

    output = capsys.readouterr().out
    header = "# profile: dev\n# settings version: 3\n# settings hash: [0-9a-f]{64}\n"
    assert re.match(header + re.escape(DEFAULTS), output)
    assert parse_yaml(output) == documented
    assert len(documented) == 20
    for name in (
        "twelvedata_api_key",
        "eodhd_api_key",
        "finnhub_api_key",
        "smtp_username",
        "smtp_password",
        "endpoint",
        "client_id",
        "tenant_id",
        "certificate_path",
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


STUBS = ["import", "run", "report", "allocate", "status", "scorecard"]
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
        line = f"AIR_NOTIFICATIONS__SMTP_PASSWORD{secret}=="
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


def test_process_writes_only_log_lines_to_standard_error() -> None:
    result = subprocess.run(
        [sys.executable, "-c", f"import {main.__module__} as cli; exit(cli.main())"]
        + ["health"],
        check=False,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )

    assert result.returncode == 0
    assert result.stdout == "ok\n"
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
