"""Typed settings. No setting has a default here: defaults live only in `config/`.

Error messages say what is expected and never contain the rejected value.
"""

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Literal, get_args

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SecretStr,
    ValidationInfo,
    field_validator,
)
from pydantic_core import PydanticCustomError

# The structure of the settings. Raise it when a setting is added, removed, renamed
# or changes meaning, not when a value changes.
SETTINGS_VERSION = 1

_MASK = "********"


def _number(
    accepts: Callable[[Decimal], bool], expected: str, *, nullable: bool = False
) -> BeforeValidator:
    """Turn an exact number into a `Decimal`, or state the full accepted range."""

    def validate(value: object) -> Decimal | None:
        if value is None and nullable:
            return None
        if isinstance(value, int | Decimal) and not isinstance(value, bool):
            number = Decimal(value)
            if number.is_finite() and accepts(number):
                return number
        raise PydanticCustomError("number", "{expected}", {"expected": expected})

    return BeforeValidator(validate)


def _currency_code(value: str) -> str:
    if not (
        len(value) == 3 and value.isascii() and value.isalpha() and value.isupper()
    ):
        raise PydanticCustomError("currency_code", "must be three capital letters")
    return value


Weight = Annotated[
    Decimal, _number(lambda n: 0 <= n <= 1, "must be a number from 0 to 1")
]
WeightOrNull = Annotated[
    Decimal | None,
    _number(
        lambda n: 0 <= n <= 1, "must be a number from 0 to 1, or null", nullable=True
    ),
]
Threshold = Annotated[
    Decimal, _number(lambda n: 0 < n <= 1, "must be a number above 0, up to 1")
]
Money = Annotated[Decimal, _number(lambda n: n >= 0, "must be a number, 0 or more")]
CurrencyCode = Annotated[str, AfterValidator(_currency_code)]
Text = Annotated[str, Field(min_length=1)]
Count = Annotated[int, Field(ge=0)]
Sleeve = Literal["core", "core_stock", "opportunity"]
DropBasis = Literal["purchase_price", "recent_high"]


class SettingsModel(BaseModel):
    model_config = ConfigDict(
        frozen=True, strict=True, extra="forbid", hide_input_in_errors=True
    )


class AccountSettings(SettingsModel):
    id: Text
    broker: Text
    type: Text
    label: Text


class PortfolioSettings(SettingsModel):
    currencies: list[CurrencyCode]
    base_currency: CurrencyCode  # after `currencies`, which its check needs
    accounts: list[AccountSettings]
    sleeve_rules: dict[str, Sleeve]

    @field_validator("currencies")
    @classmethod
    def _unique_currencies(cls, value: list[str]) -> list[str]:
        if len(set(value)) < len(value):
            raise PydanticCustomError("duplicate", "must not repeat a currency")
        return value

    @field_validator("base_currency")
    @classmethod
    def _base_currency_is_listed(cls, value: str, info: ValidationInfo) -> str:
        # `currencies` is absent if it is invalid itself
        if value not in info.data.get("currencies", [value]):
            raise PydanticCustomError(
                "conflict", "must be one of {other}", {"other": "currencies"}
            )
        return value

    @field_validator("accounts")
    @classmethod
    def _unique_account_ids(cls, value: list[AccountSettings]) -> list[AccountSettings]:
        if len({account.id for account in value}) < len(value):
            raise PydanticCustomError("duplicate", "must not repeat an id")
        return value


class ReviewDropBasis(SettingsModel):
    core: DropBasis
    core_stock: DropBasis
    opportunity: DropBasis


class PolicySettings(SettingsModel):
    max_single_stock_weight: Weight
    max_broad_etf_weight: WeightOrNull
    max_narrow_etf_weight: Weight
    opportunity_sleeve_cap: Weight
    opportunity_sleeve_mode: Literal["paper", "live"]
    review_drop_threshold: Threshold
    review_drop_basis: ReviewDropBasis
    max_data_age_trading_days: Count
    min_sources_per_material_claim: Annotated[int, Field(ge=1)]
    max_critic_rounds: Count
    limit_scope: Literal["new_positions", "all_positions"]


class BudgetSettings(SettingsModel):
    currency: CurrencyCode
    model_monthly_cap: Money
    model_monthly_warn_at: Money  # after `model_monthly_cap`, which its check needs
    data_monthly_cap: Money
    live_eval_monthly_runs: Count
    on_cap_reached: Literal["rules_only_digest"]

    @field_validator("model_monthly_warn_at")
    @classmethod
    def _warning_is_not_above_cap(cls, value: Decimal, info: ValidationInfo) -> Decimal:
        # `model_monthly_cap` is absent if it is invalid itself
        if value > info.data.get("model_monthly_cap", value):
            raise PydanticCustomError(
                "conflict", "must not be above {other}", {"other": "model_monthly_cap"}
            )
        return value


class Settings(SettingsModel):
    portfolio: PortfolioSettings
    policy: PolicySettings
    budget: BudgetSettings


Profile = Literal["dev", "test", "demo", "prod"]
PROFILES: tuple[Profile, ...] = get_args(Profile)


class SettingsError(Exception):
    """The settings are invalid. The problems name settings but contain no values."""

    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("\n- ".join(["Invalid settings:", *problems]))


@dataclass(frozen=True)
class LoadedSettings[M: BaseModel]:
    settings: M
    profile: Profile


def is_secret(annotation: object) -> bool:
    """Tell whether a field with this type holds a secret."""
    return annotation is SecretStr or any(map(is_secret, get_args(annotation)))


def _plain(value: object, *, with_masks: bool) -> object:
    """Return plain maps, lists and values, with secrets masked or left out."""
    if isinstance(value, BaseModel):
        result: dict[str, object] = {}
        for name, field in type(value).model_fields.items():
            item = getattr(value, name)
            # By type, because a secret that is not set is None
            if not is_secret(field.annotation):
                result[name] = _plain(item, with_masks=with_masks)
            elif with_masks:
                result[name] = None if item is None else _MASK
        return result
    if isinstance(value, dict):
        return {key: _plain(item, with_masks=with_masks) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item, with_masks=with_masks) for item in value]
    return value


def masked(settings: BaseModel) -> object:
    """Return the values to print."""
    return _plain(settings, with_masks=True)


def _decimal_text(value: Decimal) -> str:
    """Write 0.10 and 0.1 the same way. `normalize()` would round long values."""
    if not value:
        return "0"  # also for -0
    text = f"{value:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def settings_hash(settings: BaseModel) -> str:
    """Identify the effective settings, whatever their source, order or secrets."""
    text = json.dumps(
        _plain(settings, with_masks=False),
        default=_decimal_text,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(text.encode()).hexdigest()
