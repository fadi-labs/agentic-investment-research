"""The helper that searches output for any part of a fake secret."""

import hashlib
import re
from pathlib import Path

import pytest

from tests.secrets import ENDPOINT, assert_no_secret

ROOT = Path(__file__).parents[2]
SECRET = "WlRwigpXQJGhxRsMUUmsWVwZlNHl"


def test_finds_a_whole_value() -> None:
    with pytest.raises(AssertionError):
        assert_no_secret(f"text {SECRET} text", [SECRET])


@pytest.mark.parametrize("start", [0, 7, len(SECRET) - 8])
def test_finds_a_part_of_8_characters(start: int) -> None:
    with pytest.raises(AssertionError):
        assert_no_secret(f"x{SECRET[start : start + 8]}x", [SECRET])


def test_ignores_a_part_of_7_characters() -> None:
    assert_no_secret(f"x{SECRET[3:10]}x", [SECRET])


def test_finds_nothing_in_a_hash() -> None:
    digest = hashlib.sha256(SECRET.encode()).hexdigest()
    assert len(digest) == 64

    assert_no_secret(digest, [SECRET])


def test_searches_only_the_resource_name_of_an_endpoint() -> None:
    resource = ENDPOINT.removeprefix("https://").split(".")[0]

    assert_no_secret("https://x.openai.azure.com/openai/v1/", [ENDPOINT])
    with pytest.raises(AssertionError):
        assert_no_secret(resource[4:12], [ENDPOINT])


def test_fake_secrets_are_long_distinct_and_not_hexadecimal(
    fake_secrets: dict[str, str],
) -> None:
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    variables = re.findall(r"^(AIR_\w+)=$", example, re.MULTILINE)
    assert sorted(fake_secrets) == sorted(set(variables) - {"AIR_PROFILE"})
    assert len(set(fake_secrets.values())) == 10
    for name, value in fake_secrets.items():
        assert name.startswith("AIR_")
        searched = value
        if name == "AIR_MODELS__ENDPOINT":
            searched = value.removeprefix("https://").split(".")[0]
        assert len(searched) >= 24
        assert not set(searched.lower()) & set("0123456789abcdef")
