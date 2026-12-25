"""The first part of `status`: the last import per account and kind (research R14).

It shows counts, dates and ages only: never an account number or hash, an amount, a
quantity or a holding.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol
from zoneinfo import ZoneInfo

from agentic_investment_research.application.clock import Clock, local_date
from agentic_investment_research.application.evidence.evidence_status import (
    EvidenceStatus,
)
from agentic_investment_research.application.market.market_status import (
    MarketDataStatus,
)
from agentic_investment_research.application.market.price_history import (
    PriceHistoryStatus,
)
from agentic_investment_research.application.market.structure import StructureStatus
from agentic_investment_research.application.performance.returns import ReturnsStatus
from agentic_investment_research.application.performance.risk import RiskStatus
from agentic_investment_research.application.performance.valuation import (
    PolicyStatus,
    ValuationStatus,
)
from agentic_investment_research.application.portfolio.instruments import (
    InstrumentStatus,
)
from agentic_investment_research.application.portfolio.positions import (
    ReconciliationStatus,
)
from agentic_investment_research.application.settings.settings import LoadedMapping
from agentic_investment_research.application.settings.settings_models import (
    AccountSettings,
)
from agentic_investment_research.domain.portfolio.broker_export import ExportKind
from agentic_investment_research.domain.portfolio.portfolio import ImportFile


class StatusReader(Protocol):
    def last_imported(self, broker: str, kind: ExportKind) -> ImportFile | None:
        """The last `imported` file of the broker and kind."""
        ...

    def failed_since(
        self, broker: str, kind: ExportKind, since: datetime | None
    ) -> int:
        """The `failed` files of the broker and kind received after `since`, or all."""
        ...

    def current_as_of(self, broker: str) -> date | None:
        """The date of the broker's account's current snapshot."""
        ...

    def last_imported_at(self) -> datetime | None:
        """When the last `imported` file of any broker and kind was received."""
        ...

    def unknown_failed_since(self, since: datetime | None) -> int:
        """Failed files of no broker received after `since`: too large, unrecognised,
        or an internal error before recognition."""
        ...


@dataclass(frozen=True)
class KindStatus:
    kind: ExportKind
    last: datetime | None  # in the markets' timezone; None before the first import
    age_days: int | None
    rows_new: int
    rows_duplicate: int
    as_of: date | None  # the current snapshot's, for holdings
    failed_since: int


@dataclass(frozen=True)
class AccountStatus:
    id: str
    label: str
    type: str
    broker: str
    kinds: tuple[KindStatus, ...]


@dataclass(frozen=True)
class StatusReport:
    accounts: tuple[AccountStatus, ...]
    unknown_failed: int
    no_accounts: bool = False
    # The second part of `status`; None where only the imports were read
    instruments: InstrumentStatus | None = None
    # The third part (spec 012): prices and FX rates
    market_data: MarketDataStatus | None = None
    # The fourth part (spec 013): price histories and their indicators
    price_history: PriceHistoryStatus | None = None
    # The fifth part (spec 015): positions and reconciliation
    reconciliation: ReconciliationStatus | None = None
    # The sixth part (spec 016): the valuation of the rebuilt positions
    valuation: ValuationStatus | None = None
    # Spec 021: market structure, shown after the price histories
    structure: StructureStatus | None = None
    # Spec 034: the returns of the configured periods, shown after the valuation
    returns: ReturnsStatus | None = None
    # Spec 035: the risk of the portfolio and of each holding, shown after the returns
    risk: RiskStatus | None = None
    # Spec 038: filings, announcements and news, shown after the price sections
    evidence: EvidenceStatus | None = None

    @property
    def policy(self) -> PolicyStatus | None:
        """Current policy accompanies the valuation in terminal status only."""
        return None if self.valuation is None else self.valuation.policy


def import_status(
    reader: StatusReader,
    accounts: Sequence[AccountSettings],
    mappings: Sequence[LoadedMapping],
    clock: Clock,
    zone: ZoneInfo,
) -> StatusReport:
    """The status of each configured account whose broker is enabled."""
    if not accounts:
        return StatusReport((), 0, no_accounts=True)
    enabled = {loaded.broker: loaded.mapping for loaded in mappings}
    today = local_date(clock, zone)
    shown: list[AccountStatus] = []
    for account in accounts:
        mapping = enabled.get(account.broker)
        if mapping is None:
            continue
        kinds = tuple(
            _kind_status(reader, account.broker, kind, today, zone)
            for kind in ExportKind
            if mapping.section(kind) is not None
        )
        shown.append(
            AccountStatus(
                account.id, account.label, account.type, account.broker, kinds
            )
        )
    unknown = reader.unknown_failed_since(reader.last_imported_at())
    return StatusReport(tuple(shown), unknown)


def _kind_status(
    reader: StatusReader, broker: str, kind: ExportKind, today: date, zone: ZoneInfo
) -> KindStatus:
    last = reader.last_imported(broker, kind)
    since = None if last is None else last.received_at
    failed = reader.failed_since(broker, kind, since)
    if last is None:
        return KindStatus(kind, None, None, 0, 0, None, failed)
    local = last.received_at.astimezone(zone)
    return KindStatus(
        kind=kind,
        last=local,
        age_days=(today - local.date()).days,
        rows_new=last.rows_new,
        rows_duplicate=last.rows_duplicate,
        as_of=reader.current_as_of(broker) if kind is ExportKind.HOLDINGS else None,
        failed_since=failed,
    )
