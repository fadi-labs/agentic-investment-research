"""Nothing private reaches a log line or a span from `status` positions (spec 015,
US7-AS3, REQ-023, SC-009).

The reader is seeded with distinctive made-up ISINs, names, quantities, prices, amounts
and an account ref, on a ledger that has every flag and every kind of thing to fix. Then
the section is made as `status` makes it, with the real log and trace output, and every
seeded value is looked for in what was written.
"""

import json
from collections.abc import Mapping
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.portfolio.positions import (
    FixKind,
    SnapshotHoldings,
)
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import (
    LoggingSettings,
    Settings,
)
from agentic_investment_research.application.status import status_report
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    Unresolved,
)
from agentic_investment_research.domain.portfolio.ledger import LedgerEntry
from agentic_investment_research.domain.portfolio.reconciliation import HoldingFigure
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.telemetry.logs import (
    silence,
    start_logging,
)
from agentic_investment_research.infrastructure.telemetry.traces import Tracing
from agentic_investment_research.interfaces import composition
from agentic_investment_research.interfaces.cli.main import main
from tests.support.brokers import loaded_mapping
from tests.support.ledger_helpers import entry
from tests.support.market_data_harness import settings_with

pytestmark = pytest.mark.usefixtures("restored_process")

RUN_ID = "0123456789abcdef0123456789abcdef"
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
BANK = Identity(isin="DK0000000019", mic="XCSE", currency="DKK")
REDEEM = Identity(isin="DK0000000068", mic="XCSE", currency="DKK")
MOVED = Identity(isin="DK0000000027", mic="XCSE", currency="DKK")
SHORT = Identity(isin="US0000000010", mic="XNAS", currency="USD")
OLD = Identity(isin="DK0000000043", mic="XCSE", currency="DKK")
EXTRA = Identity(isin="DK0000000050", mic="XCSE", currency="DKK")
UNHELD = Identity(isin="DK0000000076", mic="XCSE", currency="DKK")
SPLIT_FROM = Identity(isin="DK0000000084", mic="XCSE", currency="DKK")
SPLIT_A = Identity(isin="DK0000000092", mic="XCSE", currency="DKK")
SPLIT_B = Identity(isin="DK0000000100", mic="XCSE", currency="DKK")
SEEDED = {
    "name_bank": "Plantedname Holdings A/S",
    "name_old": "Zebrafinch Capital",
    "name_moved": "Quillfeather Trust",
    "quantity": "424242.5",
    "price": "7771.123",
    "amount": "9876543.21",
    "account_ref": "ACC-5551234-ZZ",
    "txn_id": "TXN-98765",
}
COUNT_FIELDS = {"accounts", "transactions", "not_applied", "flagged", "matched"}
STANDARD = {"timestamp", "level", "logger", "event", "run_id", "correlation_id"}
FAILURE_TEXT = "Plantedfailure9988 broker said no"


class Reader:
    """A `PositionsReader` of one account, with seeded values."""

    def __init__(self, fail: bool = False) -> None:
        self._fail = fail

    def ledger_entries(self, broker: str) -> tuple[LedgerEntry, ...]:
        if self._fail:
            raise RuntimeError(FAILURE_TEXT)
        q, p, a = SEEDED["quantity"], SEEDED["price"], SEEDED["amount"]
        rows = [
            entry(
                "buy",
                "2026-04-01",
                "b1",
                instrument=BANK,
                quantity=q,
                price=f"{p} DKK",
                fees="0 DKK",
                amount=f"-{a} DKK",
            ),  # fmt: skip
            entry("transfer_in", "2026-02-03", "m1", instrument=MOVED, quantity=q),
            entry("transfer_in", "2026-04-20", "r1", instrument=REDEEM, quantity=q),
            entry(
                "transfer_out",
                "2026-04-21",
                "r2",
                instrument=REDEEM,
                quantity=f"-{q}",
                amount=f"{a} DKK",
            ),  # fmt: skip
            entry(
                "corporate_action",
                "2026-04-21",
                "r3",
                instrument=REDEEM,
                quantity=q,
                amount=f"{a} DKK",
            ),  # fmt: skip
            entry(
                "sell",
                "2026-05-12",
                "s1",
                instrument=SHORT,
                quantity=f"-{q}",
                price=f"{p} USD",
                fees="0 DKK",
                amount=f"{a} DKK",
                fx="6.5",
            ),  # fmt: skip
            entry("unclassified", "2026-05-13", "u1", amount=f"{a} DKK"),
            # An event whose two entries do not sum to 1: `allocation_incomplete`
            entry(
                "buy",
                "2026-03-01",
                "c1",
                instrument=SPLIT_FROM,
                quantity=q,
                price=f"{p} DKK",
                fees="0 DKK",
                amount=f"-{a} DKK",
            ),  # fmt: skip
            entry(
                "transfer_out",
                "2026-03-02",
                "c2",
                instrument=SPLIT_FROM,
                quantity=f"-{q}",
            ),
            entry("transfer_in", "2026-03-02", "c3", instrument=SPLIT_A, quantity=q),
            entry("transfer_in", "2026-03-02", "c4", instrument=SPLIT_B, quantity=q),
            entry(
                "buy",
                "2026-04-02",
                "b2",
                instrument=EXTRA,
                quantity=q,
                price=f"{p} DKK",
                fees="0 DKK",
                amount=f"-{a} DKK",
            ),  # fmt: skip
            entry(
                "buy",
                "2026-04-03",
                "b3",
                instrument=UNHELD,
                quantity=q,
                price=f"{p} DKK",
                fees="0 DKK",
                amount=f"-{a} DKK",
            ),  # fmt: skip
        ]
        return tuple(
            LedgerEntry(
                row=replace_ids(each.row),
                instrument=each.instrument,
                unresolved=each.unresolved,
            )
            for each in rows
        )

    def current_holdings(self, broker: str) -> SnapshotHoldings | None:
        quantity = Decimal(SEEDED["quantity"])
        price = Amount(Decimal(SEEDED["price"]), "DKK")
        dearer = Amount(Decimal(SEEDED["price"]) * 2, "DKK")
        held = [
            # value_difference, held_without_history, instrument_unresolved,
            # cost_unavailable, quantity_difference and (by omission) not_in_holdings
            HoldingFigure(
                row_number=1,
                instrument=BANK,
                unresolved=None,
                quantity=quantity,
                avg_cost=dearer,
            ),  # fmt: skip
            HoldingFigure(
                row_number=2,
                instrument=OLD,
                unresolved=None,
                quantity=quantity,
                avg_cost=price,
            ),  # fmt: skip
            HoldingFigure(
                row_number=3,
                instrument=None,
                unresolved=Unresolved.MISSING_ISIN,
                quantity=Decimal(5),
                avg_cost=price,
                name=SEEDED["name_old"],
            ),  # fmt: skip
            HoldingFigure(
                row_number=4,
                instrument=MOVED,
                unresolved=None,
                quantity=quantity,
                avg_cost=price,
            ),  # fmt: skip
            HoldingFigure(
                row_number=5,
                instrument=EXTRA,
                unresolved=None,
                quantity=quantity + 1,
                avg_cost=price,
            ),  # fmt: skip
        ]
        return SnapshotHoldings(1, date(2026, 6, 30), tuple(held))

    def instrument_names(self) -> Mapping[Identity, str]:
        return {
            BANK: SEEDED["name_bank"],
            OLD: SEEDED["name_old"],
            MOVED: SEEDED["name_moved"],
        }


def replace_ids(row: Any) -> Any:
    from dataclasses import replace

    return replace(
        row, broker_txn_id=SEEDED["txn_id"], account_ref=SEEDED["account_ref"]
    )


@pytest.fixture
def loaded(documented: dict[str, dict[str, Any]]) -> LoadedSettings[Settings]:
    values = {area: dict(items) for area, items in documented.items()}
    values["portfolio"]["accounts"] = [
        {
            "id": SEEDED["account_ref"],
            "broker": "nordnet",
            "type": "regular",
            "label": "Plantedlabel depot",
        }
    ]
    values["cost_allocations"] = {
        "entries": [
            {
                "isin": each.isin,
                "original_isin": SPLIT_FROM.isin,
                "date": "2026-03-02",
                "cost_fraction": Decimal(fraction),
            }
            for each, fraction in ((SPLIT_A, "0.5"), (SPLIT_B, "0.1"))
        ]
    }
    found = settings_with(values)
    return LoadedSettings(
        settings=found, profile="dev", broker_mappings=(loaded_mapping("nordnet"),)
    )


def start(documented: dict[str, dict[str, Any]]) -> Tracing:
    values = documented["logging"]
    chosen = {**values["tracing"], "exporter": "console"}
    settings = LoggingSettings.model_validate({**values, "tracing": chosen})
    silence()
    start_logging(settings, RUN_ID)
    return Tracing(settings, RUN_ID)


def run_section(
    loaded: LoadedSettings[Settings],
    tracing: Tracing,
    reader: Reader,
) -> Any:
    found = status_report.positions_status(
        loaded, reader, composition.status_files(loaded), FrozenClock(NOW)
    )  # type: ignore[arg-type]
    span = tracing.provider.get_tracer(main.__module__).start_span("status")
    span.set_attributes(found.counts)
    span.end()
    return found


def written(capsys: pytest.CaptureFixture[str]) -> tuple[str, list[dict[str, Any]]]:
    output = capsys.readouterr().err
    return output, [json.loads(line) for line in output.splitlines()]


def test_the_seeded_ledger_has_every_flag_and_every_kind_to_fix(
    loaded: LoadedSettings[Settings], documented: dict[str, dict[str, Any]]
) -> None:
    found = run_section(loaded, start(documented), Reader())

    (account,) = found.accounts
    assert {i.kind for i in account.to_fix} == set(FixKind)
    flags = {line.flag.value for line in account.reconciliation.lines}
    assert {
        "value_difference",
        "held_without_history",
        "instrument_unresolved",
    } <= flags


def test_no_log_line_or_span_holds_a_seeded_value(
    loaded: LoadedSettings[Settings],
    documented: dict[str, dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    tracing = start(documented)

    run_section(loaded, tracing, Reader())

    output, lines = written(capsys)
    assert lines
    for value in SEEDED.values():
        assert value not in output
    for private in (
        BANK,
        REDEEM,
        MOVED,
        SHORT,
        OLD,
        EXTRA,
        UNHELD,
        SPLIT_FROM,
        SPLIT_A,
        SPLIT_B,
    ):
        assert private.isin not in output
    assert "Plantedlabel" not in output


def test_the_event_has_only_its_five_counts(
    loaded: LoadedSettings[Settings],
    documented: dict[str, dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    found = run_section(loaded, start(documented), Reader())

    _, lines = written(capsys)
    (event,) = [line for line in lines if line.get("event") == "positions_reconciled"]
    assert set(event) - STANDARD == COUNT_FIELDS
    assert all(type(event[name]) is int for name in COUNT_FIELDS)
    assert {name: event[name] for name in COUNT_FIELDS} == found.counts
    spans = [line for line in lines if "attributes" in line]
    assert spans
    attributes = spans[-1]["attributes"]
    for name in COUNT_FIELDS:
        assert attributes[name] == found.counts[name]


def test_a_failure_logs_the_error_type_and_not_its_text(
    loaded: LoadedSettings[Settings],
    documented: dict[str, dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    start(documented)

    found = status_report.positions_status(
        loaded, Reader(fail=True), composition.status_files(loaded), FrozenClock(NOW)
    )  # type: ignore[arg-type]

    output, lines = written(capsys)
    assert found.failed is True
    assert FAILURE_TEXT not in output
    assert "Plantedfailure" not in output
    (error,) = [line for line in lines if line.get("event") == "unexpected_error"]
    assert error["error_type"] == "RuntimeError"
    assert not any(line.get("event") == "positions_reconciled" for line in lines)
