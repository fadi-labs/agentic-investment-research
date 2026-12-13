"""Read `.dockerignore`. `tests/integration/test_image.py` builds the image with it."""

from pathlib import Path

ROOT = Path(__file__).parents[2]
ALLOWED = ["pyproject.toml", "uv.lock", "LICENSE", "src/", "config/"]
EXCLUDED_AGAIN = [
    "config/local/",
    "**/.env",
    "**/.env.*",
    "**/*.pem",
    "**/*.pfx",
    "**/*.key",
    "**/__pycache__/",
]


def rules() -> list[str]:
    text = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    lines = (line.strip() for line in text.splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def test_excludes_everything_first() -> None:
    assert rules()[0] == "*"


def test_allows_only_the_files_the_image_needs() -> None:
    allowed = [rule.removeprefix("!") for rule in rules() if rule.startswith("!")]

    assert sorted(allowed) == sorted(ALLOWED)


def test_then_excludes_personal_files_secrets_and_caches() -> None:
    found = rules()
    last_allowed = max(i for i, rule in enumerate(found) if rule.startswith("!"))

    assert sorted(found[last_allowed + 1 :]) == sorted(EXCLUDED_AGAIN)
    assert len(found) == 1 + len(ALLOWED) + len(EXCLUDED_AGAIN)
