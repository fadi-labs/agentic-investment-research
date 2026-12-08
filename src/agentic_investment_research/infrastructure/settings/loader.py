"""Load the settings from their sources and report every problem together.

Problems name the source and the setting, never a value.
"""

import io
import re
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from typing import NamedTuple, get_args, get_origin

from dotenv.parser import parse_stream
from pydantic import BaseModel, ValidationError
from pydantic.fields import FieldInfo
from pydantic_core import ErrorDetails

from agentic_investment_research.application.settings import (
    PROFILES,
    LoadedSettings,
    Profile,
    SettingsError,
    is_secret,
)
from agentic_investment_research.infrastructure.settings.yaml_values import (
    EMPTY,
    YamlError,
    parse_yaml,
)

_PREFIX = "AIR_"
_PROFILE = f"{_PREFIX}PROFILE"
# python-dotenv also accepts lines without "=", other names and values over many lines
_ENV_LINE = re.compile(r"(export[ \t]+)?\w+[ \t]*=.*")

# Other errors keep Pydantic's text, which never contains the value
_REASONS = {
    "missing": "missing",
    "model_type": "must be a map",
}

type _Path = tuple[str | int, ...]


class _Source(NamedTuple):
    name: str
    path: _Path  # what the source sets: everything, an area or one setting


class _Variable(NamedTuple):
    text: str
    source: str


def load[M: BaseModel](
    model: type[M], root: Path, environ: Mapping[str, str]
) -> LoadedSettings[M]:
    """Read the settings in `root` and `environ` into `model`, with a field per area."""
    return _Loader(model, root).load(environ)


class _Loader[M: BaseModel]:
    def __init__(self, model: type[M], root: Path) -> None:
        self._model = model
        self._root = root
        # The type of each setting, by area and key
        self._types: dict[tuple[str, str], object] = {
            (area, key): field.annotation
            for area, area_field in model.model_fields.items()
            for key, field in _fields(area_field.annotation).items()
        }
        self._variable_names = {
            f"{_PREFIX}{area}__{key}".upper(): (area, key) for area, key in self._types
        }
        self._values: dict[str, object] = {}
        self._sources: dict[_Path, _Source] = {}
        self._problems: list[str] = []
        # Empty values and maps: already reported, so not also as missing
        self._left_out: list[_Path] = []
        # A source that cannot be read would cause false "missing" problems
        self._incomplete = False

    def load(self, environ: Mapping[str, str]) -> LoadedSettings[M]:
        # Each source on its own, so that .env applies where the process sets nothing
        env_file = self._only_set(self._read_env_file())
        process = self._only_set({n: _Variable(text, n) for n, text in environ.items()})
        variables = env_file | process
        profile = self._choose_profile(variables.pop(_PROFILE, None))
        self._add_files(list(self._model.model_fields), profile)
        self._check_replaced({n: v for n, v in env_file.items() if n in process})
        self._add_variables(variables)
        if self._incomplete:
            raise self._error()
        try:
            settings = self._model.model_validate(self._values)
        except ValidationError as error:
            self._problems += [
                self._describe(details)
                for details in error.errors()
                if not self._is_left_out(details)
            ]
            # `from None`: the original error holds the values
            raise self._error() from None
        if self._problems:
            raise self._error()
        return LoadedSettings(settings=settings, profile=profile)

    def _error(self) -> SettingsError:
        # Hidden names can make problems look the same
        return SettingsError(list(dict.fromkeys(self._problems)))

    def _choose_profile(self, variable: _Variable | None) -> Profile:
        if variable is None:
            return "dev"
        for profile in PROFILES:
            if profile == variable.text:
                return profile
        expected = f"{', '.join(PROFILES[:-1])} or {PROFILES[-1]}"
        self._problems.append(f"{variable.source}: must be {expected}")
        raise self._error()

    def _add_files(self, areas: list[str], profile: Profile) -> None:
        if not (self._root / "config").is_dir():
            self._cannot_read("config", "missing folder")
            return
        self._check_file_names("config", areas)
        for area in areas:
            self._add_area_file(f"config/{area}.yaml", area)
        path = f"config/profiles/{profile}.yaml"
        self._merge(self._read_map(path), _Source(path, ()))
        # Real accounts and limits must not show up in demos or affect tests
        if profile in ("dev", "prod") and (self._root / "config/local").is_dir():
            self._check_file_names("config/local", areas)
            for area in areas:
                path = f"config/local/{area}.yaml"
                if (self._root / path).exists():
                    self._add_area_file(path, area)

    def _add_area_file(self, path: str, area: str) -> None:
        self._merge({area: self._read_map(path)}, _Source(path, (area,)))

    def _check_file_names(self, folder: str, areas: list[str]) -> None:
        for file in sorted((self._root / folder).iterdir()):
            if (
                file.suffix.lower() in (".yaml", ".yml")
                and file.name not in [f"{area}.yaml" for area in areas]
                and file.is_file()
            ):
                self._problems.append(f"{folder}/{file.name}: unknown settings file")

    def _only_set(self, variables: Mapping[str, _Variable]) -> dict[str, _Variable]:
        """Leave out variables that are empty or hold only a comment."""
        return {
            name: variable
            for name, variable in variables.items()
            if (
                variable.text.strip()
                if self._is_secret(name)
                else _has_content(variable.text)
            )
        }

    def _is_secret(self, name: str) -> bool:
        path = self._variable_names.get(name.upper())
        return path is not None and is_secret(self._types[path])

    def _check_replaced(self, variables: Mapping[str, _Variable]) -> None:
        """Report empty values and maps in .env, although the process replaces them."""
        for name, (text, source) in variables.items():
            path = self._variable_names.get(name)
            if path is None or self._is_secret(name):
                continue
            with suppress(YamlError):  # other replaced values are not validated
                value = parse_yaml(text)
                new_source = _Source(source, path)
                area, key = path
                if _is_map(self._types[path]) and not _has_entries(value):
                    self._merge({area: {key: value}}, new_source)
                else:
                    self._check_empty(value, self._types[path], path, new_source)

    def _add_variables(self, variables: Mapping[str, _Variable]) -> None:
        for name, (text, source) in variables.items():
            # In any case: a limit must not be ignored because of small letters
            if not name.upper().startswith(_PREFIX):
                continue
            if name not in self._variable_names:
                self._problems.append(self._describe_name(name, source))
                continue
            area, key = self._variable_names[name]
            try:
                # A secret such as *12 is not safe to parse
                value = text if self._is_secret(name) else parse_yaml(text)
            except YamlError as error:
                self._cannot_read(source, error.reason)
            else:
                self._merge({area: {key: value}}, _Source(source, (area, key)))

    def _describe_name(self, name: str, source: str) -> str:
        if name.upper() in (_PROFILE, *self._variable_names):
            return f"{source}: names must be in capitals"
        if _is_plain_name(name):
            return f"{source}: unknown setting"
        return f"environment: contains an unknown {_PREFIX} variable"

    def _read_env_file(self) -> dict[str, _Variable]:
        if not (self._root / ".env").exists():
            return {}
        variables = {}
        for binding in parse_stream(io.StringIO(self._read_text(".env"))):
            text = binding.original.string.lstrip()
            if binding.error or (
                binding.key and not _ENV_LINE.fullmatch(text.rstrip())
            ):
                # The binding starts at the blank lines before it
                blank = binding.original.string.removesuffix(text).count("\n")
                line = binding.original.line + blank
                self._cannot_read(".env", f"line {line}: must be written as NAME=value")
            elif binding.key:
                source = f"{binding.key} (.env)"
                variables[binding.key] = _Variable(binding.value or "", source)
        return variables

    def _read_map(self, path: str) -> dict[str, object]:
        try:
            value = parse_yaml(self._read_text(path))
        except YamlError as error:
            self._cannot_read(path, str(error))
            return {}
        if isinstance(value, dict):
            return value
        if value is not None and value is not EMPTY:
            self._cannot_read(path, "must be a map of settings")
        return {}

    def _read_text(self, path: str) -> str:
        try:
            # With or without a byte order mark
            return (self._root / path).read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            self._cannot_read(path, "missing file")
        except UnicodeDecodeError:
            self._cannot_read(path, "must be UTF-8 text")
        except OSError:
            self._cannot_read(path, "cannot be read")
        return ""

    def _cannot_read(self, source: str, reason: str) -> None:
        self._problems.append(f"{source}: {reason}")
        self._incomplete = True

    def _merge(self, new: dict[str, object], source: _Source) -> None:
        self._check_empty(new, self._model, (), source)
        self._merge_map(self._values, new, (), source)

    def _check_empty(
        self, value: object, annotation: object, path: _Path, source: _Source
    ) -> None:
        """Report every empty value, because a later source could hide it."""
        if self._needs_entries(path, source) and not _has_entries(value):
            return  # the merge reports it
        if value is EMPTY:
            self._problems.append(self._problem_at(path, source, "must have a value"))
            # Validation skips the ones in lists, where leaving one out moves the rest
            if not any(isinstance(key, int) for key in path):
                self._left_out.append(path)
        elif isinstance(value, dict):
            for key, item in value.items():
                known, item_type = _entry_type(annotation, key)
                if known or self._is_own_key((*path, key)):
                    self._check_empty(item, item_type, (*path, key), source)
                elif _contains_empty(item):
                    self._problems.append(_unknown((*path, key), source))
        elif isinstance(value, list):
            item_type = next(iter(get_args(annotation)), None)
            for index, item in enumerate(value):
                self._check_empty(item, item_type, (*path, index), source)

    def _problem_at(self, path: _Path, source: _Source, reason: str) -> str:
        if self._is_own_key(path):
            # The keys can be held instruments
            return _problem(source, path[:2], f"each entry {reason}")
        return _problem(source, path, reason)

    def _merge_map(
        self,
        values: dict[str, object],
        new: dict[str, object],
        path: _Path,
        source: _Source,
    ) -> None:
        """Merge maps key by key, and replace lists and single values.

        A map belongs to the source that created it, other values to the last one.
        """
        for key, value in new.items():
            here = (*path, key)
            if self._needs_entries(here, source) and not _has_entries(value):
                reason = "must be a map with at least one entry"
                self._problems.append(_problem(source, here, reason))
                self._left_out.append(here)
                continue
            if value is EMPTY and here in self._left_out:
                continue
            current = values.get(key)
            if isinstance(value, dict) and isinstance(current, dict):
                self._merge_map(current, value, here, source)
                continue
            self._sources[here] = source
            if isinstance(value, dict):
                created = values[key] = dict[str, object]()
                self._merge_map(created, value, here, source)
            else:
                values[key] = value

    def _needs_entries(self, path: _Path, source: _Source) -> bool:
        """Tell whether the path is an area or a setting that is a map."""
        match path:
            case (str(area),):
                # Not in an area file, which may be empty
                return area in self._model.model_fields and not source.path
            case (str(area), str(key)):
                return _is_map(self._types.get((area, key)))
        return False

    def _is_left_out(self, error: ErrorDetails) -> bool:
        """Tell whether the error comes from an empty value or map, already reported."""
        if error["type"] == "missing":
            return any(error["loc"][: len(path)] == path for path in self._left_out)
        return error["type"] != "extra_forbidden" and error["input"] is EMPTY

    def _describe(self, error: ErrorDetails) -> str:
        path = error["loc"]
        source = self._source_of(path)
        reason = _REASONS.get(error["type"], error["msg"])
        if error["type"] == "extra_forbidden":
            return _unknown(path, source)
        if self._is_own_key(path):
            reason = reason.replace("Input should", "must").replace("'", "")
        elif error["type"] == "conflict":
            other = (*path[:-1], error["ctx"]["other"])
            reason += f" ({self._source_of(other).name})"
        return self._problem_at(path, source, reason)

    def _is_own_key(self, path: _Path) -> bool:
        """Tell whether the path is in a map whose keys the investor chooses."""
        if len(path) < 3:
            return False
        return get_origin(self._types.get((str(path[0]), str(path[1])))) is dict

    def _source_of(self, path: _Path) -> _Source:
        """Return the source of the longest known part of the path."""
        while path not in self._sources:
            path = path[:-1]
        return self._sources[path]


def _is_map(annotation: object) -> bool:
    return get_origin(annotation) is dict or (
        isinstance(annotation, type) and issubclass(annotation, BaseModel)
    )


def _has_entries(value: object) -> bool:
    return isinstance(value, dict) and bool(value)


def _problem(source: _Source, path: _Path, reason: str) -> str:
    setting = ".".join(map(str, path[len(source.path) :]))
    return ": ".join(filter(None, [source.name, setting, reason]))


def _unknown(path: _Path, source: _Source) -> str:
    if _is_plain_name(str(path[-1])):
        return _problem(source, path, "unknown setting")
    return _problem(source, path[:-1], "contains an unknown setting")


def _entry_type(annotation: object, key: str) -> tuple[bool, object]:
    """Tell whether a model has the key, and the type of its value."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        field = annotation.model_fields.get(key)
        return field is not None, field and field.annotation
    return False, None


def _contains_empty(value: object) -> bool:
    if isinstance(value, dict):
        return any(map(_contains_empty, value.values()))
    if isinstance(value, list):
        return any(map(_contains_empty, value))
    return value is EMPTY


def _fields(area: object) -> dict[str, FieldInfo]:
    assert isinstance(area, type) and issubclass(area, BaseModel)
    return area.model_fields


def _is_plain_name(name: str) -> bool:
    """Tell whether an unknown name is safe to show.

    A typo can make a value part of other names, such as `core:recent_high`.
    """
    return re.fullmatch(r"\w+", name) is not None


def _has_content(text: str) -> bool:
    """Tell whether YAML text holds more than blank lines and comments."""
    lines = [line.strip() for line in text.splitlines()]
    return any(line and not line.startswith("#") for line in lines)
