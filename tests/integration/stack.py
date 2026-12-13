"""Helpers for the tests that build the image and run Docker Compose."""

import shutil
import socket
import subprocess
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).parents[2]
# The name `docker compose` gives the app image when APP_IMAGE is not set. The tests
# never build or change it: it may be the developer's own
DEFAULT_APP_IMAGE = "agentic-investment-research:local"
# What the image and the stack are built from, besides `.env` and `config/local/`
PROJECT_FILES = (
    "Dockerfile",
    ".dockerignore",
    "docker-compose.yml",
    "pyproject.toml",
    "uv.lock",
    "LICENSE",
)

type Compose = Callable[..., subprocess.CompletedProcess[str]]


def copy_project(destination: Path) -> Path:
    """Copy what the image and Compose need, without the maintainer's own files."""
    destination.mkdir(parents=True, exist_ok=True)
    for name in PROJECT_FILES:
        shutil.copy(ROOT / name, destination / name)
    shutil.copytree(
        ROOT / "src", destination / "src", ignore=shutil.ignore_patterns("__pycache__")
    )
    shutil.copytree(
        ROOT / "config", destination / "config", ignore=shutil.ignore_patterns("local")
    )
    return destination


def docker(*arguments: str, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    """Run the Docker command line, and return its result without checking it."""
    return subprocess.run(
        ["docker", *arguments],
        capture_output=True,
        encoding="utf-8",
        timeout=timeout,
        check=False,
    )


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port: int = listener.getsockname()[1]
    return port


def image_id(name: str) -> str | None:
    """The id of the image with this name, or None if there is none."""
    inspected = docker("image", "inspect", "--format", "{{.Id}}", name)
    return inspected.stdout.strip() if inspected.returncode == 0 else None
