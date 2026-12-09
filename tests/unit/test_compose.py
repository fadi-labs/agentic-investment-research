"""Read `docker-compose.yml`. `tests/integration/test_compose.py` runs it."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parents[2]
IMAGE = (
    "postgres:16.16-trixie"
    "@sha256:ce81150802644ddfac1db4da9e63be6f2a3818aa6ee98a7a28838aeea65dc37a"
)


@pytest.fixture
def compose() -> dict[str, Any]:
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    values: dict[str, Any] = yaml.safe_load(text)
    return values


def test_postgres_is_the_only_service_and_its_image_is_pinned(
    compose: dict[str, Any],
) -> None:
    assert list(compose["services"]) == ["postgres"]
    assert compose["services"]["postgres"]["image"] == IMAGE


def test_health_check_uses_tcp(compose: dict[str, Any]) -> None:
    kind, command = compose["services"]["postgres"]["healthcheck"]["test"]

    assert kind == "CMD-SHELL"
    assert command.startswith("pg_isready --host=127.0.0.1 ")


def test_data_is_in_a_named_volume(compose: dict[str, Any]) -> None:
    (volume,) = compose["services"]["postgres"]["volumes"]

    name, path = volume.split(":")
    assert name in compose["volumes"]
    assert path == "/var/lib/postgresql/data"


def test_port_is_open_only_to_the_local_host(compose: dict[str, Any]) -> None:
    assert compose["services"]["postgres"]["ports"] == [
        "127.0.0.1:${AIR_DATABASE__PORT:-5432}:5432"
    ]
    assert "network_mode" not in compose["services"]["postgres"]


def test_credentials_come_only_from_the_variables(compose: dict[str, Any]) -> None:
    environment = compose["services"]["postgres"]["environment"]

    # `:?` stops Compose when the variable is missing or empty, and has no default
    for name, variable in [
        ("POSTGRES_USER", "AIR_DATABASE__USER"),
        ("POSTGRES_PASSWORD", "AIR_DATABASE__PASSWORD"),
    ]:
        assert re.fullmatch(rf"\$\{{{variable}:\?[^}}]*\}}", environment[name])
    assert environment.keys() == {"POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB"}


def test_ci_uses_the_same_image_for_its_test_server(compose: dict[str, Any]) -> None:
    text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    checks = yaml.safe_load(text)["jobs"]["checks"]

    service = checks["services"]["postgres"]
    assert service["image"] == compose["services"]["postgres"]["image"]
    assert "--health-cmd" in service["options"]
    assert service["ports"] == ["5432:5432"]
    assert checks["env"]["TEST_POSTGRES_PORT"] == "5432"
