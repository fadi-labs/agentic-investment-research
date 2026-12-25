"""Find, read and validate the mapping of every enabled broker at start-up.

Problems name the file and the key path, never a value from the mapping. A mapping
that is not enabled is never opened.
"""

from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from agentic_investment_research.application.settings.broker_mapping import (
    BrokerMapping,
    describe,
    problem_at,
)
from agentic_investment_research.application.settings.settings import (
    LoadedMapping,
    Profile,
    SettingsError,
)
from agentic_investment_research.application.settings.settings_models import (
    BrokersSettings,
)
from agentic_investment_research.domain.portfolio.broker_export import ExportKind
from agentic_investment_research.infrastructure.settings.yaml_values import (
    EMPTY,
    YamlError,
    parse_yaml,
)

_SUFFIX = ".yaml"
_LOCAL = "config/local/brokers"

type _Path = tuple[str | int, ...]


@dataclass(frozen=True)
class _Signature:
    source: str
    kind: ExportKind
    headers: frozenset[str]


def load_mappings(
    root: Path, brokers: BrokersSettings, profile: Profile
) -> tuple[LoadedMapping, ...]:
    """Return the valid mapping of each enabled broker, or raise `SettingsError`."""
    return _Loader(root).load(brokers, profile)


class _Loader:
    def __init__(self, root: Path) -> None:
        self._root = root
        self._problems: list[str] = []

    def load(
        self, brokers: BrokersSettings, profile: Profile
    ) -> tuple[LoadedMapping, ...]:
        folders = [brokers.mappings_folder.rstrip("/")]
        # Real mappings must not change a demo or a test, as for every local file
        if profile in ("dev", "prod"):
            folders.insert(0, _LOCAL)  # a local file replaces the shipped one whole
        files = [self._list(folder) for folder in folders]
        loaded: list[LoadedMapping] = []
        for broker in brokers.enabled:
            source = next(
                (
                    f"{folder}/{broker}{_SUFFIX}"
                    for folder, names in zip(folders, files, strict=True)
                    if f"{broker}{_SUFFIX}" in names
                ),
                None,
            )
            if source is None:
                self._problems.append(
                    f"brokers.enabled: no mapping file for {broker} in "
                    f"{' or '.join(reversed(folders))}"
                )
                continue
            mapping = self._read(source, broker)
            if mapping is not None:
                loaded.append(LoadedMapping(broker, source, mapping))
        self._check_signatures(loaded)
        if self._problems:
            raise SettingsError(list(dict.fromkeys(self._problems)))
        return tuple(loaded)

    def _list(self, folder: str) -> set[str]:
        """Return the names of the mapping files, and report misnamed ones."""
        path = self._root / folder
        if not path.is_dir():
            return set()
        try:
            entries = sorted(path.iterdir())
        except OSError:
            self._problems.append(f"{folder}: cannot be read")
            return set()
        for entry in entries:
            if entry.suffix.lower() == ".yml" and not entry.is_dir():
                self._problems.append(
                    f"{folder}/{entry.name}: mapping files must end in .yaml"
                )
        return {e.name for e in entries if e.suffix == _SUFFIX and not e.is_dir()}

    def _read(self, source: str, broker: str) -> BrokerMapping | None:
        try:
            # With or without a byte order mark
            text = (self._root / source).read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            return self._problem(source, "must be UTF-8 text")
        except OSError:
            return self._problem(source, "cannot be read")
        try:
            values = parse_yaml(text)
        except YamlError as error:
            return self._problem(source, str(error))
        if not isinstance(values, dict):
            return self._problem(source, "must be a map of mapping keys")
        empty = list(_empty_paths(values, ()))
        for path in empty:
            self._problem(source, problem_at(path, "must have a value"))
        try:
            mapping = BrokerMapping.model_validate(values)
        except ValidationError as error:
            lines = describe(error, skip=lambda details: details["input"] is EMPTY)
            for line in lines:
                self._problem(source, line)
            return None
        if empty:
            return None
        if mapping.broker != broker:
            return self._problem(source, "broker: must equal the file name")
        return mapping

    def _problem(self, source: str, reason: str) -> BrokerMapping | None:
        """Report a problem in a file. Returns None, for `return self._problem(...)`."""
        self._problems.append(f"{source}: {reason}")
        return None

    def _check_signatures(self, loaded: list[LoadedMapping]) -> None:
        """Each export must be recognisable by its header alone (slice 2)."""
        signatures = [
            _Signature(item.source, kind, frozenset(section.detect.headers))
            for item in loaded
            for kind in ExportKind
            if (section := item.mapping.section(kind)) is not None
        ]
        for signature in signatures:
            other = next(
                (
                    o
                    for o in signatures
                    if o is not signature and signature.headers <= o.headers
                ),
                None,
            )
            if other is not None:
                self._problem(
                    signature.source,
                    f"{signature.kind}.detect.headers: must not be part of another "
                    f"signature ({other.source}: {other.kind})",
                )


def _empty_paths(value: object, path: _Path) -> list[_Path]:
    """The paths of empty values, which YAML gives for a key with nothing after it."""
    if value is EMPTY:
        return [path]
    if isinstance(value, dict):
        return [p for k, v in value.items() for p in _empty_paths(v, (*path, k))]
    if isinstance(value, list):
        return [p for i, v in enumerate(value) for p in _empty_paths(v, (*path, i))]
    return []
