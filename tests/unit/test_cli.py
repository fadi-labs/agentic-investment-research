import io
import os
import re
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import SecretStr

from agentic_investment_research.application.settings import (
    LoadedSettings,
    SettingsModel,
)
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
def isolated(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run in a folder with only the defaults, without the machine's own settings."""
    monkeypatch.chdir(root)
    for name in list(os.environ):
        if name.upper().startswith("AIR_"):
            monkeypatch.delenv(name)


def run(monkeypatch: pytest.MonkeyPatch, *arguments: str) -> int:
    monkeypatch.setattr("sys.argv", ["agentic-investment-research", *arguments])
    return main()


def test_health_prints_ok_and_returns_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(monkeypatch, "health") == 0
    assert capsys.readouterr().out == "ok\n"


def test_config_show_prints_the_defaults(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(monkeypatch, "config", "show") == 0

    output = capsys.readouterr().out
    header = "# profile: dev\n# settings version: 1\n# settings hash: [0-9a-f]{64}\n"
    assert re.fullmatch(header + re.escape(DEFAULTS), output)


def test_config_show_masks_secrets(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class SecretSettings(SettingsModel):
        limit: Decimal
        same_limit: Decimal
        password: SecretStr | None
        other_password: SecretStr | None

    limit = Decimal("0.10")
    settings = SecretSettings(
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


COMMANDS = [("config", "show"), ("health",)]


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


@pytest.mark.parametrize(
    "command", [(), ("config",), ("config", "show"), ("health",)], ids=" ".join
)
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
