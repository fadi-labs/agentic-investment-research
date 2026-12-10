"""The instrument use cases and their port (spec 010, research R1, R2 and R11).

Resolution loads every source through one port, asks the pure `resolve` function what
should be stored, and writes only the difference in one database transaction. Logs
and traces hold counts only: never a name, ticker, ISIN or market text.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.domain.instruments import (
    HoldingSource,
    Identity,
    Instrument,
    Link,
    Resolution,
    ResolutionInputs,
    TransactionSource,
    resolve,
)

_logger = logging.getLogger(__name__)
_RESOLVED: Event = "instruments_resolved"


@dataclass(frozen=True)
class RunMarker:
    """What the last run saw. `inputs_hash` is None until a run records one."""

    inputs_hash: str | None
    last_import_file_id: int | None
    resolved_at: datetime


@dataclass(frozen=True)
class WriteResult:
    """What a write changed. All zero means that nothing was written."""

    new_ids: tuple[int, ...] = ()  # the ids of the instruments that were added
    completed_ids: tuple[int, ...] = ()  # past instruments that got an exchange
    instruments_changed: int = 0  # other changes of a stored instrument
    links_changed: int = 0  # added, changed and removed
    benchmarks_changed: int = 0  # added, changed and removed
    marker_written: bool = False

    @property
    def is_empty(self) -> bool:
        return not (
            self.new_ids
            or self.completed_ids
            or self.instruments_changed
            or self.links_changed
            or self.benchmarks_changed
            or self.marker_written
        )


class InstrumentStore(Protocol):
    """Reads what resolution needs and writes what it wants, one transaction a write."""

    def holding_sources(self) -> tuple[HoldingSource, ...]:
        """Every stored holding row, with its account's broker and whether its
        snapshot is the account's current one."""
        ...

    def transaction_sources(self) -> tuple[TransactionSource, ...]:
        """Every stored transaction that needs an instrument: its type is buy, sell,
        dividend, split or corporate_action, or it carries an ISIN, ticker or name."""
        ...

    def instruments(self) -> tuple[Instrument, ...]:
        """Every stored instrument, with its id."""
        ...

    def links(self) -> tuple[Link, ...]:
        """Every stored link."""
        ...

    def benchmarks(self) -> dict[str, Identity]:
        """The identity of each market's stored benchmark."""
        ...

    def run_marker(self) -> RunMarker | None:
        """What the last run recorded, or None before the first run."""
        ...

    def write(self, resolution: Resolution, marker: RunMarker) -> WriteResult:
        """Make the stored instruments, links and benchmarks equal to the resolution,
        writing only what differs, and record the marker when it differs. All or
        nothing. Nothing is deleted except links and benchmarks that no longer hold.
        """
        ...


@dataclass(frozen=True)
class ResolutionSummary:
    """What one resolution run found and changed, as counts only."""

    in_use: int  # instruments with at least one link
    new: int
    completed: int
    unresolved: int  # current holding rows and transactions that have no instrument
    links_changed: int
    changed: bool  # anything was written, not counting the marker

    @property
    def counts(self) -> dict[str, int]:
        """The fields of the log line and the span (research R13)."""
        return {
            "instruments": self.in_use,
            "instruments_new": self.new,
            "instruments_completed": self.completed,
            "instruments_unresolved": self.unresolved,
            "links_changed": self.links_changed,
        }


def resolve_instruments(
    store: InstrumentStore,
    clock: Clock,
    *,
    markets: Mapping[str, Mapping[str, str]],
) -> ResolutionSummary:
    """Link every source to its instrument and write what changed (research R2).

    `markets` is each enabled broker's market text to MIC map. Writes in one
    transaction, so a failure changes nothing. Logs counts only.
    """
    holdings = store.holding_sources()
    resolution = resolve(
        ResolutionInputs(
            holdings=holdings,
            transactions=store.transaction_sources(),
            markets=markets,
            stored=store.instruments(),
        )
    )
    previous = store.run_marker()
    marker = RunMarker(
        inputs_hash=None if previous is None else previous.inputs_hash,
        last_import_file_id=None if previous is None else previous.last_import_file_id,
        resolved_at=clock.now(),
    )
    written = store.write(resolution, marker)
    # Only the current snapshot's rows and the transactions are actionable; a gap in an
    # older snapshot would be counted once a month and never shown by `status`.
    old_rows = {h.ref for h in holdings if not h.is_current}
    summary = ResolutionSummary(
        in_use=len({link.identity for link in resolution.links if link.identity}),
        new=len(written.new_ids),
        completed=len(written.completed_ids),
        unresolved=sum(
            1
            for link in resolution.links
            if link.reason is not None and link.source not in old_rows
        ),
        links_changed=written.links_changed,
        changed=bool(
            written.new_ids
            or written.completed_ids
            or written.instruments_changed
            or written.links_changed
            or written.benchmarks_changed
        ),
    )
    _logger.info(_RESOLVED, extra=summary.counts)
    return summary
