"""Load the settings from their sources and report every problem together.

Problems name the source and the setting, never a value.
"""

import io
import os
import re
from collections.abc import Iterable, Mapping
from contextlib import suppress
from pathlib import Path
from types import NoneType
from typing import Annotated, NamedTuple, get_args, get_origin

from dotenv.parser import parse_stream
from pydantic import BaseModel, ValidationError
from pydantic_core import ErrorDetails

from agentic_investment_research.application.settings.settings import (
    PROFILES,
    LoadedSettings,
    Profile,
    SettingsError,
)
from agentic_investment_research.application.settings.settings_models import (
    RoutingKey,
    fields_of,
    is_secret,
)
from agentic_investment_research.infrastructure.settings.yaml_values import (
    EMPTY,
    YamlError,
    parse_yaml,
)

_PREFIX = "AIR_"
_PROFILE = f"{_PREFIX}PROFILE"
_LOCAL_FOLDER = "config/local"
# Real accounts and limits must not show up in demos or affect tests
_PROFILES_WITH_LOCAL_FILES: tuple[Profile, ...] = ("dev", "prod")
_AREAS_WITH_INSTRUMENTS = (
    "portfolio",
    "watchlist",
    "markets",
    "instrument_overrides",
    "cost_allocations",
)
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
    line: int | None = None  # in .env


def area_file(area: str, profile: Profile, root: Path) -> str:
    """The file that supplies an area's settings under the profile, relative to the
    repository root, in the order the loader reads them: the local file under `dev` and
    `prod`, which read it last; else the profile file when it sets the area, as the
    shipped `demo` file does; else the shipped file."""
    if profile in _PROFILES_WITH_LOCAL_FILES:
        return f"{_LOCAL_FOLDER}/{area}.yaml"
    profile_file = f"config/profiles/{profile}.yaml"
    try:
        value = parse_yaml((root / profile_file).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, YamlError):
        value = None  # loading reports it
    if isinstance(value, dict) and area in value:
        return profile_file
    return f"config/{area}.yaml"


def load[M: BaseModel](
    model: type[M], root: Path, environ: Mapping[str, str]
) -> LoadedSettings[M]:
    """Read the settings in `root` and `environ` into `model`, with a field per area."""
    return _Loader(model, root).load(environ)


class _Loader[M: BaseModel]:
    def __init__(self, model: type[M], root: Path) -> None:
        self._model = model
        self._root = root
        self._variable_names = {
            _variable(area, key): (area, key)
            for area, area_field in model.model_fields.items()
            for key in _fields(area_field.annotation)
        }
        hidden = {a for a, k in self._variable_names.values() if self._is_secret(a, k)}
        # Only in these areas is an unknown name safe to show: it cannot contain a
        # secret that a typo made part of it, or be a held instrument
        self._open_areas = [
            area
            for area in model.model_fields
            if area not in hidden and area not in _AREAS_WITH_INSTRUMENTS
        ]
        self._values: dict[str, object] = {}
        self._sources: dict[_Path, _Source] = {}
        self._problems: list[str] = []
        self._unknown_variables: list[str] = []  # their problems
        # Empty values and maps: already reported, so not also as missing
        self._left_out: list[_Path] = []
        # A source that cannot be read would cause false "missing" problems
        self._incomplete = False

    def load(self, environ: Mapping[str, str]) -> LoadedSettings[M]:
        # Each source on its own, so that .env applies where the process sets nothing
        env_file = self._only_set(self._read_env_file())
        process = self._only_set((n, _Variable(text, n)) for n, text in environ.items())
        variables = env_file | process
        profile = self._choose_profile(variables.pop(_PROFILE, None))
        self._add_files(list(self._model.model_fields), profile)
        self._check_replaced({n: v for n, v in env_file.items() if n in process})
        self._add_variables(variables)
        if self._incomplete:
            raise self._error()
        try:
            # Some rules depend on the profile
            settings = self._model.model_validate(
                self._values, context={"profile": profile}
            )
        except ValidationError as error:
            self._problems += [
                problem
                for details in error.errors()
                if not self._is_left_out(details)
                for problem in self._describe(details)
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
        if not self._exists("config"):
            self._cannot_read("config", "missing folder")
            return
        files = self._list_folder("config")
        if files is None:
            return
        self._check_file_names("config", files, areas)
        for area in areas:
            self._add_area_file(f"config/{area}.yaml", area)
        # Without the folder, the profile file is reported as missing
        folder = "config/profiles"
        if not self._exists(folder) or self._list_folder(folder) is not None:
            path = f"{folder}/{profile}.yaml"
            self._merge_file(self._read_map(path), _Source(path, ()))
        if profile in _PROFILES_WITH_LOCAL_FILES and self._exists(_LOCAL_FOLDER):
            self._add_local_files(areas)

    def _add_local_files(self, areas: list[str]) -> None:
        files = self._list_folder(_LOCAL_FOLDER)
        if files is None:
            return
        self._check_file_names(_LOCAL_FOLDER, files, areas)
        for area in areas:
            path = f"{_LOCAL_FOLDER}/{area}.yaml"
            if self._exists(path):
                self._add_area_file(path, area)

    def _exists(self, path: str) -> bool:
        """Tell whether there is anything, also a broken link or a denied path."""
        try:
            os.lstat(self._root / path)
        except FileNotFoundError:
            return False
        except OSError:
            return True
        return True

    def _list_folder(self, path: str) -> list[Path] | None:
        """Return what is in the folder, or report that it cannot be read."""
        folder = self._root / path
        try:
            files = sorted(folder.iterdir())
            # On Linux, a folder can be listed without permission to enter it
            os.stat(os.path.join(folder, "."))
        except OSError:
            self._cannot_read(path, "cannot be read")
            return None
        return files

    def _add_area_file(self, path: str, area: str) -> None:
        self._merge_file({area: self._read_map(path)}, _Source(path, (area,)))

    def _check_file_names(
        self, folder: str, files: list[Path], areas: list[str]
    ) -> None:
        for file in files:
            if (
                file.suffix.lower() in (".yaml", ".yml")
                and file.name not in [f"{area}.yaml" for area in areas]
                and not file.is_dir()
            ):
                self._problems.append(f"{folder}/{file.name}: unknown settings file")

    def _only_set(
        self, variables: Iterable[tuple[str, _Variable]]
    ) -> dict[str, _Variable]:
        """Leave out variables that are empty or hold only a comment.

        Unknown ones are set aside, each time they occur and also when blank, because
        a typo can make a secret part of the name.
        """
        known: dict[str, _Variable] = {}
        for name, variable in variables:
            if name.upper() in (_PROFILE, *self._variable_names):
                known[name] = variable
            elif name.upper().startswith(_PREFIX):
                self._unknown_variables.append(self._describe_unknown(name, variable))
        return {n: v for n, v in known.items() if self._is_set(n, v.text)}

    def _is_set(self, name: str, text: str) -> bool:
        path = self._variable_names.get(name.upper())
        if path and self._is_secret(*path):
            return bool(text.strip())  # a secret may start with "#"
        return _has_content(text)

    def _is_secret(self, area: str, key: str) -> bool:
        return is_secret(self._type_at((area, key)))

    def _check_replaced(self, variables: Mapping[str, _Variable]) -> None:
        """Report empty values and maps in .env, although the process replaces them."""
        for name, (text, source, _) in variables.items():
            path = self._variable_names.get(name)
            if path is None or self._is_secret(*path):
                continue
            with suppress(YamlError):  # other replaced values are not validated
                self._check_empty(parse_yaml(text), path, _Source(source, path))

    def _add_variables(self, variables: Mapping[str, _Variable]) -> None:
        self._problems += self._unknown_variables
        for name, (text, source, _) in variables.items():
            if name not in self._variable_names:
                # A limit must not be ignored because of small letters
                self._problems.append(f"{source}: names must be in capitals")
                continue
            area, key = self._variable_names[name]
            try:
                # A secret such as *12 is not safe to parse
                value = text if self._is_secret(area, key) else parse_yaml(text)
            except YamlError as error:
                self._cannot_read(source, error.reason)
            else:
                self._merge({area: {key: value}}, _Source(source, (area, key)))

    def _describe_unknown(self, name: str, variable: _Variable) -> str:
        area = next(
            (a for a in self._open_areas if name.upper().startswith(_variable(a, ""))),
            None,
        )
        if area and _is_plain_name(name):
            return f"{variable.source}: unknown setting"
        if variable.line:
            return f".env: line {variable.line}: unknown {_PREFIX} variable"
        return f"environment: contains an unknown {_PREFIX} variable"

    def _read_env_file(self) -> list[tuple[str, _Variable]]:
        if not self._exists(".env"):
            return []
        variables = []
        for binding in parse_stream(io.StringIO(self._read_text(".env"))):
            text = binding.original.string.lstrip()
            # The binding starts at the blank lines before it
            blank = binding.original.string.removesuffix(text).count("\n")
            line = binding.original.line + blank
            if binding.error or (
                binding.key and not _ENV_LINE.fullmatch(text.rstrip())
            ):
                self._cannot_read(".env", f"line {line}: must be written as NAME=value")
            elif binding.key:
                source = f"{binding.key} (.env)"
                variable = _Variable(binding.value or "", source, line)
                variables.append((binding.key, variable))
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
            # A broken link exists, but has no target
            reason = "cannot be read" if self._exists(path) else "missing file"
            self._cannot_read(path, reason)
        except UnicodeDecodeError:
            self._cannot_read(path, "must be UTF-8 text")
        except OSError:
            self._cannot_read(path, "cannot be read")
        return ""

    def _cannot_read(self, source: str, reason: str) -> None:
        self._problems.append(f"{source}: {reason}")
        self._incomplete = True

    def _merge_file(self, new: dict[str, object], source: _Source) -> None:
        """Merge a file without its secrets, which only a variable may set."""
        allowed: dict[str, object] = {}
        for area, settings in new.items():
            if isinstance(settings, dict):
                secrets = [key for key in settings if self._is_secret(area, key)]
                for key in secrets:
                    reason = f"must be set with {_variable(area, key)}, not in a file"
                    self._problems.append(_problem(source, (area, key), reason))
                if secrets:
                    settings = {k: v for k, v in settings.items() if k not in secrets}
                    if not settings and not source.path:
                        continue  # or the area would also be reported as empty
            allowed[area] = settings
        self._merge(allowed, source)

    def _merge(self, new: dict[str, object], source: _Source) -> None:
        self._check_empty(new, (), source)
        self._merge_map(self._values, new, (), source)

    def _check_empty(self, value: object, path: _Path, source: _Source) -> None:
        """Report every empty value and map, because a later source could hide it."""
        if self._lacks_entries(value, path, source):
            or_null = ", or null" if _allows_null(self._type_at(path)) else ""
            reason = f"must be a map with at least one entry{or_null}"
            self._problems.append(self._problem_at(path, source, reason))
            self._left_out.append(path)
        elif value is EMPTY:
            self._problems.append(self._problem_at(path, source, "must have a value"))
            # Validation skips the ones in lists, where leaving one out moves the rest
            if not _is_in_list(path):
                self._left_out.append(path)
        elif isinstance(value, dict):
            for key, item in value.items():
                if self._type_at((*path, key)) is not None:
                    self._check_empty(item, (*path, key), source)
                elif _contains_empty(item):
                    self._problems.append(self._unknown((*path, key), source))
        elif isinstance(value, list):
            for index, item in enumerate(value):
                self._check_empty(item, (*path, index), source)

    def _problem_at(self, path: _Path, source: _Source, reason: str) -> str:
        free_map = self._free_map(path)
        if free_map is None:
            return _problem(source, path, reason)
        # The entry's own name can be a held instrument
        inside = ".".join(map(str, path[len(free_map) + 1 :]))
        if len(path) == len(free_map) + 1 and self._names_markets(free_map, path[-1]):
            # A market is not an instrument, so it may be named (spec 012, US1-AS4)
            return _problem(source, free_map, f"each {path[-1]} {reason}")
        return _problem(source, free_map, f"each {inside or 'entry'} {reason}")

    def _names_markets(self, free_map: _Path, key: str | int) -> bool:
        """Whether the map's keys are markets, and this key is one: it then holds no
        name of an instrument."""
        keys = get_args(_without_null(self._type_at(free_map)))[0]
        return (
            keys is RoutingKey
            and re.fullmatch(r"[A-Z0-9]{4}|fallback", str(key)) is not None
        )

    def _unknown(self, path: _Path, source: _Source) -> str:
        free_map = self._free_map(path)
        is_open = (
            len(path) > 1
            and path[0] in self._open_areas
            # Names that the investor chose, in a map where a list belongs
            and not _is_list(self._type_at(path[:-1]))
        )
        if free_map is None and is_open and _is_plain_name(str(path[-1])):
            return _problem(source, path, "unknown setting")
        return _problem(source, free_map or path[:-1], "contains an unknown setting")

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
            # Already reported
            if self._lacks_entries(value, here, source) or (
                value is EMPTY and here in self._left_out
            ):
                continue
            current = values.get(key)
            if isinstance(value, dict) and isinstance(current, dict):
                self._merge_map(current, value, here, source)
                continue
            # Also forget the sources of what was in a replaced map
            for known in [p for p in self._sources if p[: len(here)] == here]:
                del self._sources[known]
            self._sources[here] = source
            if isinstance(value, dict):
                created = values[key] = dict[str, object]()
                self._merge_map(created, value, here, source)
            else:
                values[key] = value

    def _lacks_entries(self, value: object, path: _Path, source: _Source) -> bool:
        """Tell whether an area or map has no entry. Null is fine where accepted."""
        if not path or _is_in_list(path) or (isinstance(value, dict) and value):
            return False
        if len(path) == 1 and source.path:
            return False  # an area file may be empty
        annotation = self._type_at(path)
        return _is_map(annotation) and not (value is None and _allows_null(annotation))

    def _type_at(self, path: _Path) -> object:
        """Return the type of the setting or entry at the path, or None if unknown."""
        annotation: object = self._model
        for key in path:
            annotation = _entry_type(annotation, key)
        return annotation

    def _free_map(self, path: _Path) -> _Path | None:
        """Return the map around the path whose keys the investor chooses, if any."""
        parents = (path[:length] for length in range(len(path)))
        return next((p for p in parents if _is_free_map(self._type_at(p))), None)

    def _is_left_out(self, error: ErrorDetails) -> bool:
        """Tell whether the error comes from an empty value or map, already reported."""
        if error["type"] == "missing":
            return any(error["loc"][: len(path)] == path for path in self._left_out)
        return error["type"] != "extra_forbidden" and error["input"] is EMPTY

    def _describe(self, error: ErrorDetails) -> list[str]:
        if error["type"] == "cross_conflict":
            # A rule between areas, from the whole settings: its paths are absolute
            return self._describe_cross_conflict(error["msg"], **error["ctx"])
        path = error["loc"]
        source = self._source_of(path)
        reason = _REASONS.get(error["type"], error["msg"])
        if error["type"] == "extra_forbidden":
            return [self._unknown(path, source)]
        if error["type"] == "conflict":
            return self._describe_conflict(path[0], reason, **error["ctx"])
        free_map = self._free_map(path)
        if free_map is not None:
            if path[len(free_map) + 1 :] == ("[key]",):  # how Pydantic marks a key
                kind = "market" if error["type"] == "market" else "name"
                return [_problem(source, free_map, f"contains an invalid {kind}")]
            if error["type"] == "missing":
                return [_problem(source, free_map, "contains an incomplete entry")]
            reason = reason.replace("Input should", "must").replace("'", "")
        return [self._problem_at(path, source, reason)]

    def _describe_cross_conflict(
        self, reason: str, at: list[_Path], other: str
    ) -> list[str]:
        """Return a problem for each path in `at`, with the source of `other`."""
        other_source = self._source_of(tuple(other.split(".")))
        return [
            _problem(
                self._source_of(tuple(path)),
                tuple(path),
                reason + f" ({other_source.name})",
            )
            for path in at
        ]

    def _describe_conflict(
        self, area: str | int, reason: str, at: list[str], other: str
    ) -> list[str]:
        """Return a problem for each path in `at`, relative to the area like `other`."""
        other_source = self._source_of((area, *other.split(".")))
        paths: list[_Path] = [(area, *path.split(".")) for path in at]
        return [
            _problem(self._source_of(path), path, f"{reason} ({other_source.name})")
            for path in paths
        ]

    def _source_of(self, path: _Path) -> _Source:
        """Return the source of the longest known part of the path."""
        while path not in self._sources:
            path = path[:-1]
        return self._sources[path]


def _variable(area: str, key: str) -> str:
    return f"{_PREFIX}{area}__{key}".upper()


def _without_null(annotation: object) -> object:
    """Return the type itself, without `Annotated` and "or null"."""
    if get_origin(annotation) is Annotated:
        return _without_null(get_args(annotation)[0])
    if _allows_null(annotation):
        return _without_null(next(a for a in get_args(annotation) if a is not NoneType))
    return annotation


def _allows_null(annotation: object) -> bool:
    return NoneType in get_args(annotation)


def _is_free_map(annotation: object) -> bool:
    return get_origin(_without_null(annotation)) is dict


def _is_map(annotation: object) -> bool:
    plain = _without_null(annotation)
    return _is_free_map(plain) or (
        isinstance(plain, type) and issubclass(plain, BaseModel)
    )


def _is_list(annotation: object) -> bool:
    return get_origin(_without_null(annotation)) is list


def _is_in_list(path: _Path) -> bool:
    return any(isinstance(key, int) for key in path)


def _problem(source: _Source, path: _Path, reason: str) -> str:
    setting = ".".join(map(str, path[len(source.path) :]))
    return ": ".join(filter(None, [source.name, setting, reason]))


def _entry_type(annotation: object, key: str | int) -> object:
    """Return the type of an entry in a model, map or list, or None if unknown."""
    plain = _without_null(annotation)
    if get_origin(plain) is dict:
        return get_args(plain)[1]
    if _is_list(plain):
        # A text key means that a map is written where the list belongs
        return get_args(plain)[0] if isinstance(key, int) else None
    if isinstance(plain, type) and issubclass(plain, BaseModel):
        field = fields_of(plain).get(str(key))
        return field and field.annotation
    return None


def _contains_empty(value: object) -> bool:
    if isinstance(value, dict):
        return any(map(_contains_empty, value.values()))
    if isinstance(value, list):
        return any(map(_contains_empty, value))
    return value is EMPTY


def _fields(area: object) -> Iterable[str]:
    assert isinstance(area, type) and issubclass(area, BaseModel)
    return fields_of(area)


def _is_plain_name(name: str) -> bool:
    """Tell whether an unknown name is safe to show.

    A typo can make a value part of other names, such as `core:recent_high`.
    """
    return re.fullmatch(r"\w+", name) is not None


def _has_content(text: str) -> bool:
    """Tell whether YAML text holds more than blank lines and comments."""
    lines = [line.strip() for line in text.splitlines()]
    return any(line and not line.startswith("#") for line in lines)
