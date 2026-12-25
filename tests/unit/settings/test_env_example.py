import shutil
from pathlib import Path

from dotenv import dotenv_values

from agentic_investment_research.application.settings.settings_models import (
    Settings,
    fields_of,
    is_secret,
)
from agentic_investment_research.infrastructure.settings.loader import load
from tests.paths import ROOT

EXAMPLE = ROOT / ".env.example"


def test_unchanged_copy_changes_nothing(root: Path, valid_settings_files: Path) -> None:
    before = load(Settings, root, {})
    shutil.copy(EXAMPLE, root / ".env")

    assert load(Settings, root, {}) == before


def test_lists_every_environment_only_variable_without_a_value() -> None:
    secrets = [
        f"AIR_{area}__{key}".upper()
        for area, area_field in fields_of(Settings).items()
        if isinstance(area_field.annotation, type)
        for key, field in fields_of(area_field.annotation).items()
        if is_secret(field.annotation)
    ]
    assert len(secrets) == 18

    lines = EXAMPLE.read_text(encoding="utf-8").splitlines()
    assignments = [line for line in lines if line and not line.startswith("#")]

    assert sorted(assignments) == sorted(f"{n}=" for n in ["AIR_PROFILE", *secrets])
    assert set(dotenv_values(EXAMPLE).values()) == {""}


def test_first_comment_explains_how_to_use_it() -> None:
    first_comment = EXAMPLE.read_text(encoding="utf-8").split("\n\n")[0]

    assert ".env" in first_comment
    assert "single quotes" in first_comment
