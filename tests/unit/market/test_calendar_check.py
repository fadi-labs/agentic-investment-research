"""The calendar names are checked at start-up (spec 012, US3-AS6, US3-AS8, R13)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from agentic_investment_research.application.settings.settings import SettingsError
from agentic_investment_research.interfaces import composition


@pytest.fixture(autouse=True)
def configured_root(valid_settings_files: Path) -> Path:
    return valid_settings_files


@pytest.fixture(autouse=True)
def isolated(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(root)
    for name in list(os.environ):
        if name.upper().startswith("AIR_"):
            monkeypatch.delenv(name)


def write(root: Path, path: str, text: str) -> None:
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")


def test_the_shipped_calendars_are_all_known() -> None:
    loaded = composition.load_settings()

    assert loaded.settings.providers.fx_calendar == "ECB"


def test_an_unknown_calendar_for_a_market_names_the_setting_and_the_market(
    root: Path,
) -> None:
    write(
        root,
        "config/local/markets.yaml",
        "exchange_calendars: {XCSE: NOWHERE, XNYS: XNYS, XNAS: XNAS, XETR: XETR}",
    )

    with pytest.raises(SettingsError) as error:
        composition.load_settings()

    assert str(error.value) == (
        "Invalid settings:\n- markets.exchange_calendars.XCSE: not a known calendar"
    )
    assert "NOWHERE" not in str(error.value)


def test_an_unknown_fx_calendar_names_the_setting_without_the_value(
    root: Path,
) -> None:
    write(root, "config/local/providers.yaml", "fx_calendar: NOWHERE")

    with pytest.raises(SettingsError) as error:
        composition.load_settings()

    assert str(error.value) == (
        "Invalid settings:\n- providers.fx_calendar: not a known calendar"
    )


def test_every_unknown_name_is_reported_together(root: Path) -> None:
    write(
        root,
        "config/local/markets.yaml",
        "exchange_calendars: {XCSE: A, XNYS: B, XNAS: XNAS, XETR: XETR}",
    )
    write(root, "config/local/providers.yaml", "fx_calendar: C")

    with pytest.raises(SettingsError) as error:
        composition.load_settings()

    assert str(error.value).splitlines() == [
        "Invalid settings:",
        "- markets.exchange_calendars.XCSE: not a known calendar",
        "- markets.exchange_calendars.XNYS: not a known calendar",
        "- providers.fx_calendar: not a known calendar",
    ]


def test_loading_the_settings_does_not_import_the_calendar_library_or_pandas(
    root: Path,
) -> None:
    # Every command loads the settings, and the import costs about a second (R3)
    code = (
        "import sys\n"
        "from agentic_investment_research.interfaces import composition\n"
        "composition.load_settings()\n"
        "print(sorted(m for m in ('pandas', 'numpy', 'exchange_calendars')"
        " if m in sys.modules))\n"
    )
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("AIR_")}

    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    assert done.stdout.strip() == "[]"
