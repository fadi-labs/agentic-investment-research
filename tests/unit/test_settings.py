from decimal import Decimal
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError

from agentic_investment_research.application.settings import (
    Settings,
    SettingsModel,
    masked,
    settings_hash,
)

type Values = dict[str, dict[str, Any]]

WEIGHTS = [
    "policy.max_single_stock_weight",
    "policy.max_broad_etf_weight",
    "policy.max_narrow_etf_weight",
    "policy.opportunity_sleeve_cap",
]
MONEY = [
    "budget.model_monthly_cap",
    "budget.model_monthly_warn_at",
    "budget.data_monthly_cap",
]
WHOLE_NUMBERS = [
    "policy.max_data_age_trading_days",
    "policy.min_sources_per_material_claim",
    "policy.max_critic_rounds",
    "budget.live_eval_monthly_runs",
]
CHOICES = {
    "policy.opportunity_sleeve_mode": ["paper", "live"],
    "policy.limit_scope": ["new_positions", "all_positions"],
    "budget.on_cap_reached": ["rules_only_digest"],
}
NOT_NUMBERS = [True, "0.5", 0.5, Decimal("NaN"), Decimal("Infinity"), [1]]
ACCOUNT = {"id": "main", "broker": "nordnet", "type": "regular", "label": "Synthetic"}
BASIS = {
    "core": "purchase_price",
    "core_stock": "purchase_price",
    "opportunity": "recent_high",
}


def changed(values: Values, setting: str, value: object) -> Values:
    area, key = setting.split(".")
    return {**values, area: {**values[area], key: value}}


def test_documented_values_are_accepted(documented: Values) -> None:
    assert Settings.model_validate(documented).model_dump() == documented


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        *[(setting, value) for setting in WEIGHTS for value in (0, 1)],
        ("policy.review_drop_threshold", 1),
        ("budget.model_monthly_cap", 40),
        ("budget.model_monthly_warn_at", 0),
        ("budget.model_monthly_warn_at", 50),
        ("budget.data_monthly_cap", 0),
    ],
)
def test_whole_number_becomes_decimal(
    documented: Values, setting: str, value: int
) -> None:
    settings = Settings.model_validate(changed(documented, setting, value))

    area, key = setting.split(".")
    loaded = getattr(getattr(settings, area), key)
    assert isinstance(loaded, Decimal)
    assert loaded == value


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("portfolio.currencies", ["DKK"]),
        ("portfolio.accounts", [ACCOUNT, {**ACCOUNT, "id": "pension"}]),
        ("portfolio.sleeve_rules", {}),
        ("portfolio.sleeve_rules", {"synthetic": "opportunity"}),
        ("policy.review_drop_threshold", Decimal("0.0001")),
        ("policy.review_drop_basis", {**BASIS, "core": "recent_high"}),
        ("policy.max_data_age_trading_days", 0),
        ("policy.min_sources_per_material_claim", 1),
        ("policy.max_critic_rounds", 0),
        ("budget.live_eval_monthly_runs", 0),
        *[(setting, value) for setting, values in CHOICES.items() for value in values],
    ],
)
def test_accepted_value(documented: Values, setting: str, value: object) -> None:
    settings = Settings.model_validate(changed(documented, setting, value))

    assert settings.model_dump() == changed(documented, setting, value)


BELOW_ZERO = Decimal("-0.01")
ABOVE_ONE = Decimal("1.01")


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("portfolio.currencies", "DKK"),
        ("portfolio.currencies", ["DKK", "dkk"]),
        ("portfolio.currencies", ["DKK", "EURO"]),
        ("portfolio.currencies", ["DKK", "EUR\n"]),
        ("portfolio.currencies", ["DKK", "EUR", "DKK"]),
        ("portfolio.base_currency", "SEK"),
        ("portfolio.base_currency", None),
        ("portfolio.accounts", None),
        ("portfolio.accounts", [ACCOUNT, {**ACCOUNT, "label": "Other"}]),
        ("portfolio.accounts", [{**ACCOUNT, "number": "x"}]),
        ("portfolio.accounts", [{"id": "main"}]),
        *[("portfolio.accounts", [{**ACCOUNT, key: ""}]) for key in ACCOUNT],
        *[("portfolio.accounts", [{**ACCOUNT, key: 1}]) for key in ACCOUNT],
        ("portfolio.sleeve_rules", {"stock": "growth"}),
        ("portfolio.sleeve_rules", ["core"]),
        *[
            (setting, value)
            for setting in WEIGHTS
            for value in (*NOT_NUMBERS, BELOW_ZERO, ABOVE_ONE)
        ],
        *[
            ("policy.review_drop_threshold", value)
            for value in (*NOT_NUMBERS, None, 0, ABOVE_ONE)
        ],
        *[(setting, v) for setting in MONEY for v in (*NOT_NUMBERS, None, BELOW_ZERO)],
        *[
            (setting, value)
            for setting in WHOLE_NUMBERS
            for value in (*NOT_NUMBERS, None, Decimal("1.0"), -1)
        ],
        ("policy.min_sources_per_material_claim", 0),
        *[(setting, value) for setting in CHOICES for value in ("other", None, True)],
        ("policy.review_drop_basis", {"core": "recent_high"}),
        ("policy.review_drop_basis", {**BASIS, "core": "other"}),
        ("policy.review_drop_basis", {**BASIS, "other": "recent_high"}),
        ("budget.currency", "dkk"),
        ("budget.currency", 123),
        ("budget.model_monthly_warn_at", Decimal("50.01")),
        ("policy.max_narrow_etf_weight", None),
    ],
)
def test_value_outside_the_accepted_ones_is_rejected(
    documented: Values, setting: str, value: object
) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(changed(documented, setting, value))

    # Only this setting, apart from settings that are checked against it
    assert ".".join(map(str, error.value.errors()[0]["loc"])).startswith(setting)


@pytest.mark.parametrize("area", ["portfolio", "policy", "budget"])
def test_unknown_key_is_rejected(documented: Values, area: str) -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        Settings.model_validate(changed(documented, f"{area}.unknown", 1))


def test_unknown_area_is_rejected(documented: Values) -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        Settings.model_validate({**documented, "unknown": {}})


def test_every_setting_is_required(documented: Values) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate({area: {} for area in documented})

    missing = [e["loc"] for e in error.value.errors() if e["type"] == "missing"]
    assert missing == [(area, key) for area in documented for key in documented[area]]
    assert len(missing) == 21


@pytest.mark.parametrize(
    ("setting", "value", "message"),
    [
        ("policy.max_single_stock_weight", 7, "must be a number from 0 to 1"),
        ("policy.max_broad_etf_weight", 7, "must be a number from 0 to 1, or null"),
        ("policy.review_drop_threshold", 0, "must be a number above 0, up to 1"),
        ("budget.data_monthly_cap", -1, "must be a number, 0 or more"),
        ("portfolio.currencies", ["DKK", "x"], "must be three capital letters"),
        ("portfolio.currencies", ["DKK", "DKK"], "must not repeat a currency"),
        ("portfolio.accounts", [ACCOUNT, ACCOUNT], "must not repeat an id"),
        ("portfolio.base_currency", "SEK", "must be one of currencies"),
        ("budget.model_monthly_cap", 30, "must not be above model_monthly_cap"),
    ],
)
def test_error_says_what_is_expected(
    documented: Values, setting: str, value: object, message: str
) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(changed(documented, setting, value))

    assert [e["msg"] for e in error.value.errors()] == [message]


class MailSettings(SettingsModel):
    host: str
    limit: Decimal
    ports: list[int | None]
    password: SecretStr | None = None


class SecretSettings(SettingsModel):
    """A test-only model, because the real settings have no secret yet."""

    mail: MailSettings


def secret_settings(**values: object) -> SecretSettings:
    mail = {"host": "smør", "limit": Decimal("0.10"), "ports": [25, None], **values}
    return SecretSettings.model_validate({"mail": mail})


def test_hash_is_the_same_on_every_platform() -> None:
    # SHA-256 of {"mail":{"host":"sm\u00f8r","limit":"0.1","ports":[25,null]}}
    expected = "3069f241eaa8b40819321a6c334f576ae50ec9ee2d99828f472182fa1970c813"

    assert settings_hash(secret_settings()) == expected


def test_hash_ignores_key_order(documented: Values) -> None:
    rules = documented["portfolio"]["sleeve_rules"]
    reordered = changed(
        documented, "portfolio.sleeve_rules", dict(reversed(rules.items()))
    )

    assert settings_hash(Settings.model_validate(reordered)) == settings_hash(
        Settings.model_validate(documented)
    )


@pytest.mark.parametrize(
    ("setting", "first", "second"),
    [
        ("policy.review_drop_threshold", "0.10", "0.1"),
        ("budget.model_monthly_cap", "100", "100.00"),
        ("budget.data_monthly_cap", "0", "-0.0"),
    ],
)
def test_hash_ignores_how_a_number_is_written(
    documented: Values, setting: str, first: str, second: str
) -> None:
    hashes = {
        settings_hash(
            Settings.model_validate(changed(documented, setting, Decimal(written)))
        )
        for written in (first, second)
    }

    assert len(hashes) == 1


# One other accepted value for each setting
OTHER_VALUES = {
    "portfolio.currencies": ["DKK", "EUR", "USD"],
    "portfolio.base_currency": "EUR",
    "portfolio.accounts": [ACCOUNT],
    "portfolio.sleeve_rules": {"broad_etf": "core", "stock": "opportunity"},
    "policy.max_single_stock_weight": Decimal("0.06"),
    "policy.max_broad_etf_weight": 0,
    "policy.max_narrow_etf_weight": Decimal("0.16"),
    "policy.opportunity_sleeve_cap": Decimal("0.16"),
    "policy.opportunity_sleeve_mode": "live",
    "policy.review_drop_threshold": Decimal("0.11"),
    "policy.review_drop_basis": {**BASIS, "core": "recent_high"},
    "policy.max_data_age_trading_days": 2,
    "policy.min_sources_per_material_claim": 2,
    "policy.max_critic_rounds": 2,
    "policy.limit_scope": "all_positions",
    "budget.currency": "EUR",
    "budget.model_monthly_cap": 51,
    "budget.model_monthly_warn_at": 41,
    "budget.data_monthly_cap": 500,
    "budget.live_eval_monthly_runs": 4,
}


def test_hash_changes_with_every_setting(documented: Values) -> None:
    variants = {
        setting: Settings.model_validate(changed(documented, setting, value))
        for setting, value in OTHER_VALUES.items()
    }
    # The only setting with a single accepted value
    defaults = Settings.model_validate(documented)
    budget = defaults.budget.model_copy(update={"on_cap_reached": "other"})
    variants["budget.on_cap_reached"] = defaults.model_copy(update={"budget": budget})

    assert set(variants) == {
        f"{area}.{key}" for area in documented for key in documented[area]
    }
    hashes = {settings_hash(settings) for settings in (defaults, *variants.values())}
    assert len(hashes) == 22


def test_hash_sees_the_30th_digit(documented: Values) -> None:
    hashes = {
        settings_hash(
            Settings.model_validate(
                changed(documented, "policy.max_narrow_etf_weight", Decimal(written))
            )
        )
        for written in (
            "0.123456789012345678901234567891",
            "0.123456789012345678901234567892",
        )
    }

    assert len(hashes) == 2


def test_hash_ignores_secrets() -> None:
    hashes = {
        settings_hash(secret_settings(**secret))
        for secret in ({}, {"password": "fake-secret-123"}, {"password": "other"})
    }

    assert len(hashes) == 1
    assert settings_hash(secret_settings(host="other")) not in hashes


@pytest.mark.parametrize(
    ("secret", "shown"),
    [
        ({"password": "fake-secret-123"}, "********"),
        ({"password": "x"}, "********"),
        ({"password": ""}, "********"),
        ({"password": None}, None),
        ({}, None),
    ],
)
def test_masked_hides_secrets(secret: dict[str, object], shown: str | None) -> None:
    values = masked(secret_settings(**secret))

    assert values == {
        "mail": {
            "host": "smør",
            "limit": Decimal("0.10"),
            "ports": [25, None],
            "password": shown,
        }
    }
    assert "fake-secret-123" not in repr(values)


def test_masked_keeps_other_values(documented: Values) -> None:
    assert repr(masked(Settings.model_validate(documented))) == repr(documented)
