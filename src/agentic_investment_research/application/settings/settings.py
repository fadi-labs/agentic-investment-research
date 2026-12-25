"""Loaded settings: profiles, masking, and the settings hash and version."""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal, get_args

from pydantic import BaseModel

from agentic_investment_research.application.settings.broker_mapping import (
    BrokerMapping,
)
from agentic_investment_research.application.settings.settings_models import (
    fields_of,
    is_secret,
)

# The structure of the settings. Raise it when a setting is added, removed, renamed
# or changes meaning, not when a value changes.
SETTINGS_VERSION = 26  # not a setting: identifies the structure

_MASK = "********"

Profile = Literal["dev", "test", "demo", "prod"]
PROFILES: tuple[Profile, ...] = get_args(Profile)
# Profiles whose model calls are answered from recordings: no sign-in, no network
RECORDED_PROFILES: tuple[Profile, ...] = ("demo", "test")


class SettingsError(Exception):
    """The settings are invalid. The problems name settings but contain no values."""

    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("\n- ".join(["Invalid settings:", *problems]))


@dataclass(frozen=True)
class LoadedMapping:
    """A valid mapping of an enabled broker, and the file it came from."""

    broker: str
    source: str  # relative to the repository root, such as config/brokers/nordnet.yaml
    mapping: BrokerMapping


@dataclass(frozen=True)
class LoadedSettings[M: BaseModel]:
    settings: M
    profile: Profile
    broker_mappings: tuple[LoadedMapping, ...] = ()


def _plain(value: object, *, with_masks: bool) -> object:
    """Return plain maps, lists and values, with secrets masked or left out."""
    if isinstance(value, BaseModel):
        result: dict[str, object] = {}
        items = dict(value).values()  # in the order of the fields
        for (name, field), item in zip(
            fields_of(type(value)).items(), items, strict=True
        ):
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


def _json_default(value: object) -> str:
    if isinstance(value, date):
        return value.isoformat()
    assert isinstance(value, Decimal)
    return decimal_text(value)


def decimal_text(value: Decimal) -> str:
    """Write 0.10 and 0.1 the same way. `normalize()` would round long values."""
    if not value:
        return "0"  # also for -0
    text = f"{value:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def settings_hash(settings: BaseModel, mappings: Sequence[LoadedMapping] = ()) -> str:
    """Identify the effective settings, whatever their source, order or secrets.

    The broker mappings count too, by broker and not by file, because a change in one
    can change every imported row.
    """
    values = _plain(settings, with_masks=False)
    if mappings:
        assert isinstance(values, dict)
        values["broker_mappings"] = {
            loaded.broker: _plain(loaded.mapping, with_masks=False)
            for loaded in mappings
        }
    text = json.dumps(
        values,
        default=_json_default,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(text.encode()).hexdigest()
