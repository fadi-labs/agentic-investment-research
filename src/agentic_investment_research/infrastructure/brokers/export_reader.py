"""An `ExportReader` over the enabled mappings: header detection, then the parser."""

from collections.abc import Sequence

from pydantic import SecretStr

from agentic_investment_research.application.settings.settings import LoadedMapping
from agentic_investment_research.domain.portfolio.broker_export import (
    ExportKind,
    ParseResult,
)
from agentic_investment_research.infrastructure.brokers.mapping_importer.detect import (
    PREFIX_SIZE,
    detect,
)
from agentic_investment_research.infrastructure.brokers.mapping_importer.parser import (
    parse_export,
)


class MappingExportReader:
    prefix_size = PREFIX_SIZE

    def __init__(
        self, mappings: Sequence[LoadedMapping], account_hash_key: SecretStr | None
    ) -> None:
        self._mappings = tuple(mappings)
        self._key = account_hash_key

    def detect(self, prefix: bytes) -> tuple[str, ExportKind] | None:
        return detect(prefix, self._mappings)

    def checked(self) -> list[tuple[str, ExportKind]]:
        return [
            (loaded.broker, kind)
            for loaded in self._mappings
            for kind in ExportKind
            if loaded.mapping.section(kind) is not None
        ]

    def mapping_version(self, broker: str) -> int:
        return self._mapping(broker).mapping.version

    def column_label(self, broker: str, kind: ExportKind, field: str) -> str | None:
        section = self._mapping(broker).mapping.section(kind)
        column = None if section is None else section.columns.get(field)
        if column is None:
            return None
        # As the parser names a column: a repeated header by its position
        return column if isinstance(column, str) else f"position {column.position}"

    def parse(self, broker: str, kind: ExportKind, data: bytes) -> ParseResult:
        return parse_export(self._mapping(broker).mapping, kind, data, self._key)

    def _mapping(self, broker: str) -> LoadedMapping:
        return next(m for m in self._mappings if m.broker == broker)
