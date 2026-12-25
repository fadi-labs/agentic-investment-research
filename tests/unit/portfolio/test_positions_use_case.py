"""Rebuilding and reconciling an account, on an in-memory reader (spec 015, T017).

Every instrument, quantity and price is made up.
"""

from collections.abc import Mapping
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from agentic_investment_research.application.portfolio.instruments import StatusFiles
from agentic_investment_research.application.portfolio.positions import (
    NOT_TAX,
    FixKind,
    PositionsConfig,
    SnapshotHoldings,
    rebuild_account,
    rebuild_accounts,
    reconcile_account,
    reconciliation_status,
    today_in,
)
from agentic_investment_research.application.settings.settings_models import (
    AccountSettings,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.portfolio.ledger import (
    CostBasisMethod,
    LedgerEntry,
    NotAppliedReason,
)
from agentic_investment_research.domain.portfolio.reconciliation import (
    HoldingFigure,
    NoSnapshot,
    ReconcileFlag,
    Reconciliation,
)
from tests.support.brokers import loaded_mapping
from tests.support.ledger_helpers import D2, A, B, C, D, E, R, entry
from tests.support.market_data_harness import settings_with

DKK = "DKK"
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self, now: datetime = NOW) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now


class MemoryReader:
    """A `PositionsReader` over lists. It records what it was asked for."""

    def __init__(
        self,
        entries: list[LedgerEntry],
        snapshot: SnapshotHoldings | None = None,
    ) -> None:
        self._entries = entries
        self._snapshot = snapshot
        self.asked: list[str] = []

    def ledger_entries(self, broker: str) -> tuple[LedgerEntry, ...]:
        self.asked.append(broker)
        return tuple(self._entries)

    def current_holdings(self, broker: str) -> SnapshotHoldings | None:
        self.asked.append(broker)
        return self._snapshot

    def instrument_names(self) -> Mapping[Identity, str]:
        return {}


def ledger() -> list[LedgerEntry]:
    """10 at 100, 10 at 120, then 5 sold at 130: the methods leave different costs."""
    return [
        entry(
            "buy",
            "2026-01-05",
            "b1",
            instrument=A,
            quantity="10",
            price="100 DKK",
            fees="0 DKK",
            amount="-1000 DKK",
        ),  # fmt: skip
        entry(
            "buy",
            "2026-01-12",
            "b2",
            instrument=A,
            quantity="10",
            price="120 DKK",
            fees="0 DKK",
            amount="-1200 DKK",
        ),  # fmt: skip
        entry(
            "sell",
            "2026-02-02",
            "s1",
            instrument=A,
            quantity="-5",
            price="130 DKK",
            fees="0 DKK",
            amount="650 DKK",
        ),  # fmt: skip
    ]


def snapshot() -> SnapshotHoldings:
    held = HoldingFigure(
        row_number=1,
        instrument=A,
        unresolved=None,
        quantity=Decimal(15),
        avg_cost=Amount(Decimal(110), DKK),
    )
    return SnapshotHoldings(7, date(2026, 3, 1), (held,))


def config(documented: dict[str, dict[str, Any]], **edits: Any) -> PositionsConfig:
    return PositionsConfig.from_settings(settings_with(documented, **edits))


def test_the_config_reads_the_method_tolerance_zone_and_numbered_allocations(
    documented: dict[str, dict[str, Any]],
) -> None:
    values = {area: dict(entries) for area, entries in documented.items()}
    values["cost_allocations"] = {
        "entries": [
            {
                "isin": "DK0000000068",
                "original_isin": "DK0000000050",
                "date": "2026-04-20",
                "cost_fraction": Decimal("0.25"),
            },
            {
                "isin": "DK0000000043",
                "original_isin": "DK0000000019",
                "date": "2026-05-01",
                "cost_fraction": Decimal("0.5"),
            },
        ]
    }

    found = config(values, analytics__cost_basis_method="fifo")

    assert found.method is CostBasisMethod.FIFO
    assert (found.tolerance.quantity, found.tolerance.value_pct) == (0, Decimal("0.5"))
    assert str(found.zone) == "Europe/Copenhagen"
    assert [(a.position, a.isin, a.fraction) for a in found.allocations] == [
        (1, "DK0000000068", Decimal("0.25")),
        (2, "DK0000000043", Decimal("0.5")),
    ]
    assert found.allocations[0].on == date(2026, 4, 20)


def test_sc002_the_method_changes_the_cost_figures_and_not_the_reconciliation(
    documented: dict[str, dict[str, Any]],
) -> None:
    reader = MemoryReader(ledger(), snapshot())
    found = {}
    for method in ("average", "fifo"):
        settings = config(documented, analytics__cost_basis_method=method)
        rebuilt = rebuild_account(reader, "nordnet", settings, date(2026, 12, 11))
        reconciled = reconcile_account(reader, "nordnet", settings, rebuilt, Clock())
        assert isinstance(reconciled, Reconciliation)
        found[method] = (rebuilt, reconciled)

    average, fifo = found["average"], found["fifo"]
    assert average[0].method is CostBasisMethod.AVERAGE
    assert fifo[0].method is CostBasisMethod.FIFO
    # the sale of 5 leaves 5 at 100 under average cost 110 and fifo 100: the figures differ
    assert average[0].realised[0].cost_trading == Amount(Decimal(550), DKK)
    assert fifo[0].realised[0].cost_trading == Amount(Decimal(500), DKK)
    assert average[1].lines == fifo[1].lines
    assert [ln.flag for ln in fifo[1].lines] == [ReconcileFlag.MATCH]


def test_the_reconciliation_names_the_snapshot_its_date_the_tolerance_and_the_time(
    documented: dict[str, dict[str, Any]],
) -> None:
    reader = MemoryReader(ledger(), snapshot())
    settings = config(documented)
    rebuilt = rebuild_account(reader, "nordnet", settings, date(2026, 12, 11))

    reconciled = reconcile_account(reader, "nordnet", settings, rebuilt, Clock())

    assert isinstance(reconciled, Reconciliation)
    assert reconciled.snapshot_id == 7
    assert reconciled.as_of == date(2026, 3, 1)
    assert reconciled.quantity_tolerance == 0
    assert reconciled.value_pct_tolerance == Decimal("0.5")
    assert reconciled.rebuilt_at == NOW
    assert reader.asked == ["nordnet", "nordnet"]


def test_us6_as7_an_account_without_a_snapshot_is_no_snapshot_not_an_error(
    documented: dict[str, dict[str, Any]],
) -> None:
    reader = MemoryReader(ledger(), None)
    settings = config(documented)
    rebuilt = rebuild_account(reader, "nordnet", settings, date(2026, 12, 11))

    assert (
        reconcile_account(reader, "nordnet", settings, rebuilt, Clock()) == NoSnapshot()
    )


def test_today_is_the_date_in_the_markets_timezone(
    documented: dict[str, dict[str, Any]],
) -> None:
    settings = config(documented)
    late = Clock(datetime(2026, 12, 31, 23, 30, tzinfo=UTC))  # already 1 January there

    assert today_in(late, settings) == date(2027, 1, 1)
    assert today_in(Clock(NOW), settings) == date(2026, 12, 11)


def test_the_rebuild_stops_at_today(documented: dict[str, dict[str, Any]]) -> None:
    reader = MemoryReader(ledger(), None)

    rebuilt = rebuild_account(reader, "nordnet", config(documented), date(2026, 1, 20))

    state = rebuilt.position_on(A, date(2026, 1, 20))
    assert state is not None
    assert state.quantity == 20
    assert rebuilt.realised == ()  # the sale of 2 February is after today


# `reconciliation_status` (US7)

ACCOUNTS = [
    AccountSettings(id="depot", broker="nordnet", type="regular", label="Demo depot"),
]
# The lower-level rebuild API remains general even though application settings do not.
GENERAL_ACCOUNTS = [
    *ACCOUNTS,
    AccountSettings(id="other", broker="examplebroker", type="pension", label="Other"),
]
FILES = StatusFiles(
    overrides="o.yaml",
    mappings_folder="maps",
    cost_allocations="config/local/cost_allocations.yaml",
)
NAMES = {A: "Synthetic Bank", R: "Synthetic Redeem Rights", C: "Synthetic Moved In"}


class Accounts(MemoryReader):
    """One reader for two brokers: the ledger and snapshot of each."""

    def __init__(
        self,
        ledgers: Mapping[str, list[LedgerEntry]],
        snapshots: Mapping[str, SnapshotHoldings | None],
    ) -> None:
        super().__init__([])
        self._ledgers = ledgers
        self._snapshots = snapshots

    def ledger_entries(self, broker: str) -> tuple[LedgerEntry, ...]:
        return tuple(self._ledgers.get(broker, []))

    def current_holdings(self, broker: str) -> SnapshotHoldings | None:
        return self._snapshots.get(broker)

    def instrument_names(self) -> Mapping[Identity, str]:
        return NAMES


def held_row(number: int, instrument: Identity, quantity: str) -> HoldingFigure:
    return HoldingFigure(
        row_number=number,
        instrument=instrument,
        unresolved=None,
        quantity=Decimal(quantity),
        avg_cost=Amount(Decimal(100), instrument.currency),
    )


def problem_ledger() -> list[LedgerEntry]:
    """Redemption shares without an entry, shares moved in, and a sale of too many."""
    return [
        entry(
            "buy",
            "2026-04-01",
            "p1",
            instrument=E,
            quantity="100",
            price="10 DKK",
            fees="0 DKK",
            amount="-1000 DKK",
        ),  # fmt: skip
        entry("transfer_out", "2026-04-20", "g1", instrument=E, quantity="-100"),
        entry("transfer_in", "2026-04-20", "g2", instrument=E, quantity="100"),
        entry("transfer_in", "2026-04-20", "g3", instrument=R, quantity="50"),
        entry(
            "transfer_out",
            "2026-04-21",
            "h1",
            instrument=R,
            quantity="-50",
            amount="600 DKK",
        ),  # fmt: skip
        entry(
            "corporate_action",
            "2026-04-21",
            "h2",
            instrument=R,
            quantity="50",
            amount="600 DKK",
        ),  # fmt: skip
        entry("transfer_in", "2026-02-03", "m1", instrument=C, quantity="10"),
        entry(
            "sell",
            "2026-05-12",
            "s1",
            instrument=B,
            quantity="-4",
            price="10 USD",
            fees="0 DKK",
            amount="260 DKK",
            fx="6.5",
        ),  # fmt: skip
    ]


def status_of(
    documented: dict[str, dict[str, Any]],
    ledgers: Mapping[str, list[LedgerEntry]],
    snapshots: Mapping[str, SnapshotHoldings | None],
    **edits: Any,
) -> Any:
    reader = Accounts(ledgers, snapshots)
    settings = config(documented, **edits)
    rebuilds = rebuild_accounts(
        reader,
        ACCOUNTS,
        [loaded_mapping("nordnet")],
        settings,
        today_in(Clock(), settings),
    )
    return reconciliation_status(reader, rebuilds, settings, Clock(), FILES)


def test_us7_as1_each_enabled_account_has_its_reconciliation_and_counts(
    documented: dict[str, dict[str, Any]],
) -> None:
    snapshots = {
        "nordnet": SnapshotHoldings(3, date(2026, 6, 30), (held_row(1, A, "7"),))
    }

    found = status_of(documented, {"nordnet": problem_ledger() + ledger()}, snapshots)

    assert NOT_TAX == "not a tax calculation"
    assert found.method is CostBasisMethod.AVERAGE
    assert found.empty is False
    assert found.failed is False
    (account,) = found.accounts  # examplebroker has no enabled mapping
    assert (account.id, account.label, account.broker) == (
        "depot",
        "Demo depot",
        "nordnet",
    )
    assert isinstance(account.reconciliation, Reconciliation)
    assert account.reconciliation.as_of == date(2026, 6, 30)
    assert account.transactions == 11
    # in `NotAppliedReason` order, zero counts left out
    assert list(account.not_applied_counts.items()) == [
        (NotAppliedReason.ALLOCATION_MISSING, 1),
        (NotAppliedReason.COST_UNKNOWN, 1),
        (NotAppliedReason.HISTORY_INCOMPLETE, 1),
    ]


def test_us7_as4_and_as5_the_to_fix_items_come_in_the_contract_order(
    documented: dict[str, dict[str, Any]],
) -> None:
    snapshot = SnapshotHoldings(3, date(2026, 6, 30), (held_row(1, B, "4"),))
    ledger_rows = [*problem_ledger()]

    found = status_of(documented, {"nordnet": ledger_rows}, {"nordnet": snapshot})

    (account,) = found.accounts
    kinds = [(i.kind, i.instrument, i.name, i.on) for i in account.to_fix]
    assert kinds == [
        (FixKind.ALLOCATION_MISSING, R, "Synthetic Redeem Rights", date(2026, 4, 20)),
        (FixKind.HELD_WITHOUT_HISTORY, B, None, None),
        (FixKind.COST_UNKNOWN, C, "Synthetic Moved In", date(2026, 2, 3)),
        (FixKind.HISTORY_INCOMPLETE, B, None, date(2026, 5, 12)),
    ]
    missing = account.to_fix[0]
    assert missing.entry == (
        "- {isin: DK0000000068, original_isin: DK0000000050, date: 2026-04-20, cost_fraction: }"
    )
    assert found.allocations_file == "config/local/cost_allocations.yaml"


def test_an_event_with_a_known_original_line_gives_both_isins_in_the_entry(
    documented: dict[str, dict[str, Any]],
) -> None:
    rows = [
        entry(
            "buy",
            "2026-04-01",
            "p1",
            instrument=A,
            quantity="100",
            price="10 DKK",
            fees="0 DKK",
            amount="-1000 DKK",
        ),  # fmt: skip
        entry("transfer_out", "2026-04-20", "g1", instrument=A, quantity="-100"),
        entry("transfer_in", "2026-04-20", "g2", instrument=E, quantity="100"),
        entry("transfer_in", "2026-04-20", "g3", instrument=R, quantity="10"),
    ]

    found = status_of(documented, {"nordnet": rows}, {})

    (account,) = found.accounts
    entries = [i.entry for i in account.to_fix if i.kind is FixKind.ALLOCATION_MISSING]
    assert entries == [
        "- {isin: DK0000000050, original_isin: DK0000000019, date: 2026-04-20, cost_fraction: }",
        "- {isin: DK0000000068, original_isin: DK0000000019, date: 2026-04-20, cost_fraction: }",
    ]


def test_a_lone_arrival_leaves_original_isin_empty_in_the_entry(
    documented: dict[str, dict[str, Any]],
) -> None:
    rows = [
        entry("transfer_in", "2026-04-20", "g3", instrument=R, quantity="50"),
        entry(
            "transfer_out",
            "2026-04-21",
            "h1",
            instrument=R,
            quantity="-50",
            amount="600 DKK",
        ),  # fmt: skip
        entry(
            "corporate_action",
            "2026-04-21",
            "h2",
            instrument=R,
            quantity="50",
            amount="600 DKK",
        ),  # fmt: skip
    ]

    found = status_of(documented, {"nordnet": rows}, {})

    (account,) = found.accounts
    (item,) = [i for i in account.to_fix if i.kind is FixKind.ALLOCATION_MISSING]
    assert item.entry == (
        "- {isin: DK0000000068, original_isin: , date: 2026-04-20, cost_fraction: }"
    )


def test_an_entry_that_matches_no_event_is_unused_by_position(
    documented: dict[str, dict[str, Any]],
) -> None:
    values = {area: dict(items) for area, items in documented.items()}
    values["cost_allocations"] = {
        "entries": [
            {
                "isin": "DK0000000068",
                "original_isin": "DK0000000050",
                "date": "2026-04-20",
                "cost_fraction": Decimal("0.25"),
            },  # fmt: skip
            {
                "isin": "DK0000000043",
                "original_isin": "DK0000000019",
                "date": "2026-05-01",
                "cost_fraction": Decimal("0.5"),
            },  # fmt: skip
        ]
    }
    rows = [
        entry(
            "buy",
            "2026-04-01",
            "p1",
            instrument=E,
            quantity="100",
            price="10 DKK",
            fees="0 DKK",
            amount="-1000 DKK",
        ),  # fmt: skip
        entry("transfer_out", "2026-04-20", "g1", instrument=E, quantity="-100"),
        entry("transfer_in", "2026-04-20", "g2", instrument=E, quantity="100"),
        entry("transfer_in", "2026-04-20", "g3", instrument=R, quantity="50"),
        entry(
            "transfer_out",
            "2026-04-21",
            "h1",
            instrument=R,
            quantity="-50",
            amount="600 DKK",
        ),  # fmt: skip
        entry(
            "corporate_action",
            "2026-04-21",
            "h2",
            instrument=R,
            quantity="50",
            amount="600 DKK",
        ),  # fmt: skip
    ]

    found = status_of(values, {"nordnet": rows}, {})

    assert found.unused_allocations == (2,)
    (account,) = found.accounts
    assert [i for i in account.to_fix if i.kind is FixKind.ALLOCATION_MISSING] == []


def test_us7_as2_no_transaction_and_no_snapshot_is_empty(
    documented: dict[str, dict[str, Any]],
) -> None:
    found = status_of(documented, {}, {})

    assert found.empty is True
    assert [a.reconciliation for a in found.accounts] == [NoSnapshot()]
    assert reconciliation_status(
        Accounts({}, {}), [], config(documented), Clock(), FILES
    ).empty


def test_a_snapshot_alone_is_not_empty(documented: dict[str, dict[str, Any]]) -> None:
    snapshot = SnapshotHoldings(3, date(2026, 6, 30), ())

    found = status_of(documented, {}, {"nordnet": snapshot})

    assert found.empty is False


def test_the_names_are_given_for_the_terminal(
    documented: dict[str, dict[str, Any]],
) -> None:
    found = status_of(documented, {}, {})

    assert found.names == NAMES


# T024: events with several incoming lines (REQ-011, US7-AS4)


def several_incoming_ledger() -> list[LedgerEntry]:
    return [
        entry(
            "buy",
            "2026-04-01",
            "p1",
            instrument=A,
            quantity="100",
            price="10 DKK",
            fees="0 DKK",
            amount="-1000 DKK",
        ),  # fmt: skip
        entry("transfer_out", "2026-04-20", "g1", instrument=A, quantity="-100"),
        entry("transfer_in", "2026-04-20", "g2", instrument=E, quantity="60"),
        entry("transfer_in", "2026-04-20", "g3", instrument=R, quantity="40"),
    ]


def entries_for(*fractions: tuple[str, str]) -> dict[str, dict[str, Any]]:
    return {
        "entries": [
            {
                "isin": isin,
                "original_isin": A.isin,
                "date": "2026-04-20",
                "cost_fraction": Decimal(fraction),
            }
            for isin, fraction in fractions
        ]
    }


def test_an_event_with_two_lines_without_an_entry_says_to_add_all_but_one(
    documented: dict[str, dict[str, Any]],
) -> None:
    found = status_of(documented, {"nordnet": several_incoming_ledger()}, {})

    (account,) = found.accounts
    items = [i for i in account.to_fix if i.kind is FixKind.ALLOCATION_MISSING]
    assert len(items) == 2
    assert all(item.several for item in items)


def buy_of(key: str, instrument: Identity, quantity: str) -> LedgerEntry:
    return entry(
        "buy",
        "2026-04-01",
        key,
        instrument=instrument,
        quantity=quantity,
        price="10 DKK",
        fees="0 DKK",
        amount=f"-{Decimal(quantity) * 10} DKK",
    )


def test_an_event_with_two_original_lines_still_says_to_add_all_but_one(
    documented: dict[str, dict[str, Any]],
) -> None:
    """REQ-011: `several` follows the incoming lines without an entry, whatever the
    number of original lines; with two original lines the entry leaves
    `original_isin` blank."""
    rows = [
        buy_of("p1", D, "10"),
        buy_of("p2", A, "10"),
        entry("transfer_out", "2026-04-20", "g1", instrument=D, quantity="-10"),
        entry("transfer_out", "2026-04-20", "g2", instrument=A, quantity="-10"),
        entry("transfer_in", "2026-04-20", "g3", instrument=D2, quantity="10"),
        entry("transfer_in", "2026-04-20", "g4", instrument=R, quantity="10"),
    ]

    found = status_of(documented, {"nordnet": rows}, {})

    (account,) = found.accounts
    items = [i for i in account.to_fix if i.kind is FixKind.ALLOCATION_MISSING]
    assert [i.instrument for i in items] == [D2, R]
    assert all(item.several for item in items)
    assert all("original_isin: ," in (item.entry or "") for item in items)


def test_two_entries_for_one_incoming_line_from_two_original_lines_are_both_used(
    documented: dict[str, dict[str, Any]],
) -> None:
    rows = [
        buy_of("p1", D, "10"),
        buy_of("p2", A, "10"),
        entry("transfer_out", "2026-04-20", "g1", instrument=D, quantity="-10"),
        entry("transfer_out", "2026-04-20", "g2", instrument=A, quantity="-10"),
        entry("transfer_in", "2026-04-20", "g3", instrument=D2, quantity="10"),
        entry("transfer_in", "2026-04-20", "g4", instrument=R, quantity="10"),
    ]
    values = {area: dict(items) for area, items in documented.items()}
    values["cost_allocations"] = {
        "entries": [
            {
                "isin": R.isin,
                "original_isin": original.isin,
                "date": "2026-04-20",
                "cost_fraction": Decimal("0.5"),
            }  # fmt: skip
            for original in (D, A)
        ]
    }

    found = status_of(values, {"nordnet": rows}, {})

    (account,) = found.accounts
    assert account.to_fix == ()
    assert found.unused_allocations == ()


def test_a_lone_arrival_does_not_ask_for_all_but_one(
    documented: dict[str, dict[str, Any]],
) -> None:
    rows = [
        entry("transfer_in", "2026-04-20", "g3", instrument=R, quantity="50"),
        entry("transfer_out", "2026-04-21", "h1", instrument=R, quantity="-50", amount="600 DKK"),
        entry("corporate_action", "2026-04-21", "h2", instrument=R, quantity="50", amount="600 DKK"),
    ]  # fmt: skip

    found = status_of(documented, {"nordnet": rows}, {})

    (account,) = found.accounts
    (item,) = [i for i in account.to_fix if i.kind is FixKind.ALLOCATION_MISSING]
    assert item.several is False


def test_a_spin_off_without_an_entry_gives_the_entry_to_copy_with_the_original_blank(
    documented: dict[str, dict[str, Any]],
) -> None:
    rows = [
        buy_of("p1", A, "10"),
        entry("corporate_action", "2026-04-20", "g1", instrument=R, quantity="5"),
        entry("sell", "2026-04-21", "g2", instrument=R, quantity="-5",
              price="60 DKK", fees="0 DKK", amount="300 DKK"),
    ]  # fmt: skip

    found = status_of(documented, {"nordnet": rows}, {})

    (account,) = found.accounts
    assert [
        (i.kind, i.instrument, i.on, i.entry, i.several) for i in account.to_fix
    ] == [
        (
            FixKind.ALLOCATION_MISSING,
            R,
            date(2026, 4, 20),
            f"- {{isin: {R.isin}, original_isin: , date: 2026-04-20, cost_fraction: }}",
            False,
        )
    ]
    assert list(account.not_applied_counts.items()) == [
        (NotAppliedReason.ALLOCATION_MISSING, 1)
    ]


def test_an_incomplete_event_is_listed_after_the_missing_ones_with_the_original_line(
    documented: dict[str, dict[str, Any]],
) -> None:
    values = {area: dict(items) for area, items in documented.items()}
    values["cost_allocations"] = entries_for((E.isin, "0.5"), (R.isin, "0.1"))

    found = status_of(values, {"nordnet": several_incoming_ledger()}, {})

    (account,) = found.accounts
    assert [(i.kind, i.instrument, i.on, i.entry, i.total) for i in account.to_fix] == [
        (FixKind.ALLOCATION_INCOMPLETE, A, date(2026, 4, 20), None, Decimal("0.6"))
    ]
    assert list(account.not_applied_counts.items()) == [
        (NotAppliedReason.ALLOCATION_INCOMPLETE, 2)
    ]
    assert found.unused_allocations == ()


def test_fractions_over_one_with_two_lines_without_an_entry_are_incomplete(
    documented: dict[str, dict[str, Any]],
) -> None:
    """A goes out; E, R, C and D2 come in. E and R take 0.6 each, and nothing is left
    for C and D2."""
    values = {area: dict(items) for area, items in documented.items()}
    values["cost_allocations"] = entries_for((E.isin, "0.6"), (R.isin, "0.6"))
    rows = [
        *several_incoming_ledger(),
        entry("transfer_in", "2026-04-20", "g4", instrument=C, quantity="10"),
        entry("transfer_in", "2026-04-20", "g5", instrument=D2, quantity="10"),
    ]

    found = status_of(values, {"nordnet": rows}, {})

    (account,) = found.accounts
    assert [(i.kind, i.entry, i.total) for i in account.to_fix] == [
        (FixKind.ALLOCATION_INCOMPLETE, None, Decimal("1.2"))
    ]


def test_entries_that_sum_to_one_leave_nothing_to_fix(
    documented: dict[str, dict[str, Any]],
) -> None:
    values = {area: dict(items) for area, items in documented.items()}
    values["cost_allocations"] = entries_for((E.isin, "0.6"), (R.isin, "0.4"))

    found = status_of(values, {"nordnet": several_incoming_ledger()}, {})

    (account,) = found.accounts
    assert account.to_fix == ()


# T027: an instrument held in two accounts is never mixed (edge case)


def test_an_instrument_held_in_two_accounts_is_rebuilt_per_account(
    documented: dict[str, dict[str, Any]],
) -> None:
    def buy_of(key: str, quantity: str, amount: str) -> LedgerEntry:
        return entry(
            "buy",
            "2026-01-05",
            key,
            instrument=A,
            quantity=quantity,
            price="100 DKK",
            fees="0 DKK",
            amount=f"{amount} DKK",
        )

    reader = Accounts(
        {
            "nordnet": [buy_of("n1", "10", "-1000")],
            "examplebroker": [
                buy_of("e1", "3", "-300"),
                entry(
                    "sell",
                    "2026-02-02",
                    "e2",
                    instrument=A,
                    quantity="-1",
                    price="120 DKK",
                    fees="0 DKK",
                    amount="120 DKK",
                ),  # fmt: skip
            ],
        },
        {},
    )
    settings = config(documented)
    today = date(2026, 12, 11)

    first = rebuild_account(reader, "nordnet", settings, today)
    second = rebuild_account(reader, "examplebroker", settings, today)

    one = first.position_on(A, today)
    two = second.position_on(A, today)
    assert one is not None and two is not None
    assert (one.quantity, one.cost_trading) == (
        Decimal(10),
        Amount(Decimal(1000), DKK),
    )
    assert (two.quantity, two.cost_trading) == (Decimal(2), Amount(Decimal(200), DKK))
    assert first.realised == ()
    assert len(second.realised) == 1
    assert {lot.source for lot in first.lots} == {"n1"}
    assert {lot.source for lot in second.lots} == {"e1"}


def test_rebuild_accounts_rebuilds_each_enabled_account_once_in_imports_order(
    documented: dict[str, dict[str, Any]],
) -> None:
    class Counting(Accounts):
        def __init__(self) -> None:
            super().__init__({"nordnet": [entry("buy", "2026-01-05", "b1", instrument=A, quantity="10", price="100 DKK", fees="0 DKK", amount="-1000 DKK")], "examplebroker": []}, {})  # fmt: skip
            self.asked: list[str] = []

        def ledger_entries(self, broker: str) -> tuple[LedgerEntry, ...]:
            self.asked.append(broker)
            return super().ledger_entries(broker)

    reader = Counting()
    settings = config(documented)
    both = [loaded_mapping("nordnet"), loaded_mapping("examplebroker")]

    found = rebuild_accounts(
        reader, GENERAL_ACCOUNTS, both, settings, today_in(Clock(), settings)
    )

    assert [each.account.id for each in found] == ["depot", "other"]
    assert reader.asked == ["nordnet", "examplebroker"]
    assert len(found[0].entries) == 1
    assert [p.quantity for p in found[0].rebuilt.positions_on(date(2026, 12, 11))] == [
        Decimal(10)
    ]
    # An account whose broker is not enabled is left out, and not read
    reader.asked.clear()
    only = rebuild_accounts(
        reader,
        GENERAL_ACCOUNTS,
        [loaded_mapping("nordnet")],
        settings,
        date(2026, 12, 11),
    )
    assert [each.account.id for each in only] == ["depot"]
    assert reader.asked == ["nordnet"]
