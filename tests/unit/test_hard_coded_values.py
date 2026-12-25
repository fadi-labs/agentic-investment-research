"""Search `domain/` and `application/` for values that belong in `config/`."""

import ast
import io
import re
import tokenize
from collections.abc import Iterator
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import pytest

from agentic_investment_research.infrastructure.settings.yaml_values import parse_yaml

ROOT = Path(__file__).parents[2]
PACKAGE = ROOT / "src/agentic_investment_research"
# Defines which values the settings accept, so it has to name them
SKIPPED = "application/settings/settings_models.py"


MARKER = re.compile(r"# not a setting:\s*\S")
CLOCK_TIME = re.compile(r"\d{1,2}:\d{2}(:\d{2})?")


def names_in_config() -> set[str]:
    """Return each currency, market, timezone, provider, model and region."""

    def read(area: str) -> dict[str, Any]:
        values = parse_yaml((ROOT / f"config/{area}.yaml").read_text(encoding="utf-8"))
        assert isinstance(values, dict)
        return values

    portfolio, markets, providers = map(read, ("portfolio", "markets", "providers"))
    models = read("models")
    routing = providers["prices"]["routing"]
    return {
        portfolio["base_currency"],
        *portfolio["currencies"],
        read("budget")["currency"],
        models["price_currency"],
        *markets["research_markets"],
        *markets["tracked_only_markets"],
        *markets["exchange_calendars"],
        *markets["benchmark_per_market"],
        *(routing.keys() - {"fallback"}),
        markets["timezone"],
        *(name for names in routing.values() for name in names),
        providers["fx"],
        *providers["filings"].values(),
        *providers["announcements"].values(),
        providers["news"],
        *models["prices_per_million_tokens"],
        *(agent["model"] for agent in models["agents"].values()),
        read("evaluation")["judge"]["model"],
        models["resource_region"],
    }


def find_values(package: Path) -> list[str]:
    """Return the place of each hard-coded value in the package."""
    words = "|".join(map(re.escape, sorted(names_in_config())))
    names = re.compile(rf"(?<!\w)({words})(?!\w)", re.IGNORECASE)
    return [
        f"{path}: line {node.lineno}: {node.value!r}"
        for layer in ("domain", "application")
        for file in sorted((package / layer).rglob("*.py"))
        if (path := file.relative_to(package).as_posix()) != SKIPPED
        for node in unmarked_constants(file.read_bytes())
        if is_hard_coded(node.value, names)
    ]


def unmarked_constants(code: bytes) -> Iterator[ast.Constant]:
    """Yield the numbers and texts, except docstrings and those on a marked line."""
    # Bytes, so that a byte order mark is accepted
    tree = ast.parse(code)
    statements = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    marked = {
        token.start[0]
        for token in tokenize.tokenize(io.BytesIO(code).readline)
        if token.type == tokenize.COMMENT and MARKER.search(token.string)
    }
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or marked & {
            node.lineno,
            node.end_lineno,
        }:
            continue
        if id(node) not in statements or not isinstance(node.value, str):
            yield node


def is_hard_coded(value: object, names: re.Pattern[str]) -> bool:
    if isinstance(value, bytes):
        value = value.decode("latin-1")
    if isinstance(value, str):
        if CLOCK_TIME.fullmatch(value.strip()) or names.search(value):
            return True
        try:
            number = Decimal(value)
        except InvalidOperation:
            return False
        return number.is_finite() and abs(number) not in (0, 1)
    if isinstance(value, int | float | complex):  # includes booleans, which are 0 and 1
        return abs(value) not in (0, 1)
    return False


@pytest.fixture
def package(tmp_path: Path) -> Path:
    for layer in ("domain", "application"):
        (tmp_path / layer).mkdir()
    return tmp_path


def found_in(package: Path, code: str, path: str = "domain/planted.py") -> list[str]:
    """Plant the code and return the places that are found, without the values."""
    file = package / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(code, encoding="utf-8")
    return [": ".join(place.split(": ")[:2]) for place in find_values(package)]


@pytest.mark.parametrize(
    "path", ["domain/planted.py", "application/planted.py", "domain/rules/planted.py"]
)
@pytest.mark.parametrize(
    "value",
    ['Decimal("0.07")', "0.08", "50", '"22:30"', '"DKK"', '"XCSE"', '"eodhd"']
    + ['"gpt-5-mini"'],
)
def test_value_is_found(package: Path, path: str, value: str) -> None:
    assert found_in(package, f"first = 0\nx = {value}\n", path) == [f"{path}: line 2"]


@pytest.mark.parametrize(
    "value",
    [
        "-0.08",
        "2.0",
        '"-5"',
        '"must be dkk"',
        'f"{first} on XNYS"',
        'b"USD"',
        '"Europe/Copenhagen"',
        '"swedencentral"',
        '"holdings_export"',
        '"""\nEUR"""',
        "50  # not a setting:",
        "50  # not a setting:  ",
        "50  # a setting: no reason",
        '(50, "# not a setting: inside text")',
    ],
)
def test_other_value_is_found(package: Path, value: str) -> None:
    assert found_in(package, f"first = 0\nx = {value}\n") == [
        "domain/planted.py: line 2"
    ]


def test_value_is_found_after_a_byte_order_mark(package: Path) -> None:
    assert found_in(package, "﻿CAP = 0.08\n") == ["domain/planted.py: line 1"]


@pytest.mark.parametrize(
    "code",
    [
        "x = [0, 1, -1, 0.0, True, False, None]",
        'x = Decimal("0") + Decimal("1")',
        "x = 0  # 50 DKK",
        '"""At most 50 DKK."""',
        'def f() -> None:\n    """DKK"""',
        'x = "50"  # not a setting: synthetic',
        'x = "codkk"',
        'x = "fallback"',
        "months = 12  # not a setting: months in a year",
        'x = """\nDKK"""  # not a setting: synthetic',
    ],
)
def test_code_without_hard_coded_values(package: Path, code: str) -> None:
    assert found_in(package, f"{code}\n") == []


def test_only_the_settings_models_and_other_layers_are_skipped(package: Path) -> None:
    assert found_in(package, "x = 50", SKIPPED) == []
    assert found_in(package, "x = 50", "infrastructure/planted.py") == []

    path = "domain/settings_models.py"
    assert found_in(package, "x = 50", path) == [f"{path}: line 1"]


def test_delivered_code_has_no_hard_coded_values() -> None:
    # Otherwise the search could pass because it looked in the wrong place
    assert (PACKAGE / SKIPPED).is_file()
    assert (PACKAGE / "domain").is_dir()

    assert find_values(PACKAGE) == []
