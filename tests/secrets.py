"""Fake secrets, and a search for any part of them in the output of a command.

The values use only letters outside 0-9a-f, so that a settings hash or a run id, which
are hexadecimal, cannot contain a part of one by chance (research R9 of spec 006).
"""

import re
from collections.abc import Iterable

PART = 8  # the shortest part of a secret that must not appear
_ENDPOINT = re.compile(r"https://([A-Za-z0-9-]+)[.]openai[.]azure[.]com/openai/v1/")

ENDPOINT = "https://kirwglwklpkwysnnyktlqnxygysm.openai.azure.com/openai/v1/"
FAKE_SECRETS = {
    "AIR_DATABASE__USER": "WlRwigpXQJGhxRsMUUmsWVwZlNHl",
    "AIR_DATABASE__PASSWORD": "JMwOmsymiXsJRsSWShJvYNzIXnlS",
    "AIR_BROKERS__ACCOUNT_HASH_KEY": "RqMvXzpTkWnLsYjQhUuGoPrNwKxZtViMlSyQ",
    "AIR_PROVIDERS__TWELVEDATA_API_KEY": "TsnYxzsKQuoYtTgsqhHVZZzJKTKy",
    "AIR_PROVIDERS__EODHD_API_KEY": "oRjrNYLmOvlYOOKkTNQzMlsxORrh",
    "AIR_PROVIDERS__MASSIVE_API_KEY": "kLqPzWxNvRtYhGjUsMoQiNnTwZoX",
    "AIR_PROVIDERS__FINNHUB_API_KEY": "hUnwXJswSOHTwMMZRxYQQRpKRzPG",
    "AIR_PROVIDERS__SEC_EDGAR_CONTACT": "ZkWqSnLpRtYxMvOjHgUiQwLoKjNy",
    "AIR_MODELS__ENDPOINT": ENDPOINT,
    "AIR_MODELS__CLIENT_ID": "JqZKYxGLRqyVgZOjrhZWnJJRXjsp",
    "AIR_MODELS__TENANT_ID": "xZgNTRkQumJJpvYGpimmiQPkhVoZ",
    "AIR_MODELS__CERTIFICATE_PATH": "lqZwORhosOQOOVxQXkyJyJilSxxx",
    "AIR_MODELS__SUBSCRIPTION_ID": "XzNhoYWLsIkQuRTjmpGVOnxkPyZq",
    "AIR_MODELS__RESOURCE_GROUP": "kNpWQjSrXTuLZvOMyHmIIqgGsjwk",
    "AIR_MODELS__RESOURCE_NAME": "mYQLVStwpOUKxzRnIijWNHPGyomZ",
    "AIR_MODELS__PROJECT_NAME": "ZqJhVSLnTkWxoMPyRIujgXsOvNKw",
    "AIR_BUDGET__ALERT_RECIPIENT": "yPxIWoTLkSqMjVRZNuHsGKQnOtwi",
    "AIR_EVALUATION__GITHUB_REPOSITORY": "TLwnSqKXjMyPZoVIuRHkOGsNxtQm",
}


def _searched(value: str) -> str:
    """The part that is secret. The fixed parts of an endpoint are not."""
    endpoint = _ENDPOINT.fullmatch(value)
    return endpoint[1] if endpoint else value


def assert_no_secret(text: str, secrets: Iterable[str]) -> None:
    """Fail if the text contains any part of 8 or more characters of a secret."""
    for number, secret in enumerate(secrets):
        value = _searched(secret)
        for start in range(max(len(value) - PART + 1, 1)):
            # Not the part itself in the message, which pytest would print
            assert value[start : start + PART] not in text, (
                f"secret {number} appears from character {start}"
            )
