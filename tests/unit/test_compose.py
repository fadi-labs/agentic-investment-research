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
DASHBOARD_IMAGE = (
    "mcr.microsoft.com/dotnet/aspire-dashboard:13.6.5"
    "@sha256:e2b7cf9a4ead932de46c6fa2a289c7d6159cfcf06a51aa65f38253a8fae75407"
)


@pytest.fixture
def compose() -> dict[str, Any]:
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    values: dict[str, Any] = yaml.safe_load(text)
    return values


def test_services_and_the_pinned_database_image(compose: dict[str, Any]) -> None:
    assert list(compose["services"]) == ["postgres", "app", "aspire-dashboard"]
    assert compose["services"]["postgres"]["image"] == IMAGE


def test_plain_up_does_not_show_the_database_logs(compose: dict[str, Any]) -> None:
    # So that `docker compose up` returns when the app container exits
    assert compose["services"]["postgres"]["attach"] is False


def test_app_is_built_here_and_runs_health(compose: dict[str, Any]) -> None:
    app = compose["services"]["app"]

    assert app["build"] == {"context": ".", "dockerfile": "Dockerfile"}
    assert app["command"] == ["health"]
    assert app["restart"] == "no"


def test_app_image_name_is_the_contract_one_unless_overridden(
    compose: dict[str, Any],
) -> None:
    # The stack tests set APP_IMAGE, so they never replace the developer's own image.
    # No AIR_ prefix: the app refuses unknown AIR_ names in .env
    image = compose["services"]["app"]["image"]
    variable = re.fullmatch(r"\$\{(\w+):-([^}]+)\}", image)

    assert variable is not None
    assert variable.groups() == ("APP_IMAGE", "agentic-investment-research:local")


def test_app_waits_for_a_healthy_database(compose: dict[str, Any]) -> None:
    app = compose["services"]["app"]

    assert app["depends_on"] == {"postgres": {"condition": "service_healthy"}}


def test_app_profile_and_database_address_come_from_compose(
    compose: dict[str, Any],
) -> None:
    # `:-` also replaces an empty AIR_PROFILE. The port is inside the Compose network
    assert compose["services"]["app"]["environment"] == {
        "AIR_PROFILE": "${AIR_PROFILE:-prod}",
        "AIR_DATABASE__HOST": "postgres",
        "AIR_DATABASE__PORT": "5432",
    }


def test_app_mounts_secrets_and_settings_read_only(compose: dict[str, Any]) -> None:
    assert compose["services"]["app"]["volumes"] == [
        {
            "type": "bind",
            "source": "./.env",
            "target": "/app/.env",
            "read_only": True,
            "bind": {"create_host_path": False},
        },
        {
            "type": "bind",
            "source": "./config",
            "target": "/app/config",
            "read_only": True,
            "bind": {"create_host_path": False},
        },
    ]


def test_app_is_hardened_and_publishes_no_port(compose: dict[str, Any]) -> None:
    app = compose["services"]["app"]

    assert app["read_only"] is True
    assert app["cap_drop"] == ["ALL"]
    assert app["security_opt"] == ["no-new-privileges:true"]
    assert "ports" not in app
    assert "network_mode" not in app
    assert "privileged" not in app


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
    # The integration job runs the integration tests against this server
    integration = yaml.safe_load(text)["jobs"]["integration"]

    service = integration["services"]["postgres"]
    assert service["image"] == compose["services"]["postgres"]["image"]
    assert "--health-cmd" in service["options"]
    assert service["ports"] == ["5432:5432"]
    assert integration["env"]["TEST_POSTGRES_PORT"] == "5432"


def test_every_base_image_of_the_app_is_pinned_by_version_and_digest() -> None:
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    stages = re.findall(r"^FROM\s+(\S+)", text, re.MULTILINE)
    copied = re.findall(r"^COPY\s+--from=(\S+:\S+)", text, re.MULTILINE)

    assert len(stages) == 2
    assert len(copied) == 1
    for image in [*stages, *copied]:
        assert re.fullmatch(r"[\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}", image), image


def test_dashboard_is_optional_and_its_image_is_pinned(
    compose: dict[str, Any],
) -> None:
    dashboard = compose["services"]["aspire-dashboard"]

    assert dashboard["image"] == DASHBOARD_IMAGE
    # A plain `docker compose up` leaves it out
    assert dashboard["profiles"] == ["dashboard"]
    for service in ("postgres", "app"):
        assert "profiles" not in compose["services"][service]


def test_dashboard_is_open_only_to_the_local_host(compose: dict[str, Any]) -> None:
    dashboard = compose["services"]["aspire-dashboard"]

    # The web page, and the OTLP over HTTP receiver. Not gRPC or MCP
    assert dashboard["ports"] == [
        "127.0.0.1:${DASHBOARD_PORT:-18888}:18888",
        "127.0.0.1:${DASHBOARD_OTLP_PORT:-4318}:18890",
    ]
    assert "network_mode" not in dashboard
    assert dashboard["environment"] == {
        "ASPIRE_DASHBOARD_UNSECURED_ALLOW_ANONYMOUS": "true"
    }
