"""Any split of one history into overlapping exports, imported in any order, gives the
same ledger as importing the whole history once (US2-AS5, research R15).

Exports cover consecutive days, as a broker exports a period: a fingerprint counts
identical rows within one file, so a split never falls inside a day. Every value is
made up.
"""

import hashlib
from collections import Counter
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from hypothesis import given, settings
from hypothesis import strategies as st

from agentic_investment_research.application.settings.settings_models import (
    AccountSettings,
)
from agentic_investment_research.application.update.importing import (
    AsOfAnswer,
    import_exports,
)
from agentic_investment_research.domain.portfolio.broker_export import (
    Amount,
    ExportKind,
    ParseResult,
    TransactionRow,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from tests.support.importing import FakeFolder, FakeReader, FakeStore, transaction

NOW = datetime(2026, 12, 9, 20, 15, tzinfo=UTC)
FIRST_DAY = date(2026, 1, 5)
ACCOUNTS = [
    AccountSettings(id="depot", broker="nordnet", type="regular", label="A"),
    AccountSettings(id="other", broker="examplebroker", type="regular", label="B"),
]


@dataclass(frozen=True)
class Entry:
    """A transaction of the history: on a day, with a value from a small pool, so
    that identical rows on one day are common."""

    day: int
    amount: int
    number: int  # unique in the history, the broker's id where it has one


@st.composite
def histories(draw: st.DrawFn) -> tuple[int, list[Entry]]:
    days = draw(st.integers(1, 6))
    amounts = draw(st.lists(st.integers(1, 3), min_size=1, max_size=12))
    entries = [
        Entry(draw(st.integers(0, days - 1)), amount, number)
        for number, amount in enumerate(amounts)
    ]
    return days, sorted(entries, key=lambda e: (e.day, e.number))


MAX_FREE_EXPORTS = 4  # bounds what one example draws, so it stays small


@st.composite
def splits(draw: st.DrawFn, days: int) -> list[tuple[int, int]]:
    """Ranges of days that cover the history, each overlapping or touching the last.

    At most `MAX_FREE_EXPORTS` ranges are drawn freely; if the history is still not
    covered, one last range that touches the previous one closes it.
    """
    ranges = [(0, draw(st.integers(0, days - 1)))]
    while ranges[-1][1] < days - 1:
        start, end = ranges[-1]
        if len(ranges) == MAX_FREE_EXPORTS:
            ranges.append((end + 1, days - 1))
            break
        new_start = draw(st.integers(start, end + 1))
        ranges.append((new_start, draw(st.integers(max(new_start, end), days - 1))))
    return ranges


def export(broker: str, entries: list[Entry]) -> ParseResult:
    """One export file of the entries, with keys as the parser makes them."""
    rows: list[TransactionRow] = []
    seen: Counter[str] = Counter()
    for row_number, entry in enumerate(entries, start=2):
        trade_date = FIRST_DAY + timedelta(days=entry.day)
        if broker == "nordnet":
            key = f"nordnet:id:{entry.number}"
        else:
            digest = hashlib.sha256(f"{trade_date}|{entry.amount}".encode()).hexdigest()
            seen[digest] += 1
            key = f"examplebroker:fp:{digest}:{seen[digest]}"
        rows.append(
            transaction(
                row_number,
                key,
                trade_date=trade_date,
                amount=Amount(Decimal(entry.amount), "DKK"),
            )
        )
    return ParseResult(
        broker=broker,
        kind=ExportKind.TRANSACTIONS,
        mapping_version=1,
        rows=tuple(rows),
        warnings=(),
        errors=(),
    )


def ledger(exports: list[ParseResult]) -> Counter[tuple[str, str, TransactionRow]]:
    """Import the exports in the given order, one run each, and return the ledger.

    The row number is where a row stood in its file, so it is not compared.
    """
    folder, reader, store = FakeFolder(NOW), FakeReader(), FakeStore()
    for number, result in enumerate(exports):
        folder.put(f"{number:03}.csv", reader.plant(result, f"file-{number}"))
        import_exports(
            folder=folder,
            reader=reader,
            store=store,
            clock=FrozenClock(NOW),
            zone=ZoneInfo("Europe/Copenhagen"),
            confirm_as_of=lambda name, day: AsOfAnswer(day, "file_time"),  # type: ignore[arg-type]
            accounts=ACCOUNTS,
            max_file_mb=1,
            imports_days=365,
            overrides=(),
            markets={},
        )
    return Counter(
        (t.account_broker, t.row.dedup_key, replace(t.row, row_number=0))
        for t in store.transactions
    )


@settings(max_examples=150, deadline=None)
@given(data=st.data(), broker=st.sampled_from(["nordnet", "examplebroker"]))
def test_any_split_and_order_gives_the_same_ledger(
    data: st.DataObject, broker: str
) -> None:
    days, entries = data.draw(histories())
    ranges = data.draw(splits(days))
    exports = [
        export(broker, [e for e in entries if start <= e.day <= end])
        for start, end in ranges
    ]
    order = data.draw(st.permutations(range(len(exports))))

    whole = ledger([export(broker, entries)])
    in_pieces = ledger([exports[index] for index in order])

    assert in_pieces == whole
    assert sum(whole.values()) == len(entries)


@settings(max_examples=50, deadline=None)
@given(data=st.data())
def test_both_brokers_in_one_run_keep_their_ledgers_apart(data: st.DataObject) -> None:
    days, entries = data.draw(histories())
    ranges = data.draw(splits(days))
    exports = [
        export(broker, [e for e in entries if start <= e.day <= end])
        for broker in ("nordnet", "examplebroker")
        for start, end in ranges
    ]
    order = data.draw(st.permutations(range(len(exports))))

    whole = ledger([export("nordnet", entries), export("examplebroker", entries)])

    assert ledger([exports[index] for index in order]) == whole
