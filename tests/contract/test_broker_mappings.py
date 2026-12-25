"""Every mapping parses its synthetic samples to the expected rows, field by field.

The mapping files are the real ones, read as at start-up. All samples go through the
same `parse_export()` call, whatever the broker (ADR-0011, NFR-083).
"""

import codecs
import csv
import dataclasses
import io
import json
from datetime import date
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from agentic_investment_research.application.settings.broker_mapping import (
    BrokerMapping,
    TransactionsMapping,
    type_key,
)
from agentic_investment_research.domain.portfolio.broker_export import (
    ExportKind,
    ParseResult,
)
from agentic_investment_research.infrastructure.brokers.mapping_importer.parser import (
    parse_export,
)
from agentic_investment_research.infrastructure.settings.yaml_values import parse_yaml
from tests.support.brokers import HASH_KEY

ROOT = Path(__file__).parents[2]
SAMPLES = ROOT / "tests/fixtures/synthetic/brokers"
MAPPINGS = {
    "nordnet": ROOT / "config/brokers/nordnet.yaml",
    # Made up and enabled only on its own in synthetic tests, never with Nordnet
    "examplebroker": SAMPLES / "examplebroker/examplebroker.yaml",
}
CASES = [(broker, kind) for broker in MAPPINGS for kind in ("holdings", "transactions")]
WARNINGS = {
    # The sample's markets are made up, so the shipped mapping does not list them
    ("nordnet", "holdings"): [
        f"holdings, row {row}: market Synthetic {market} is not in the mapping; the "
        "holding has no instrument until it is added"
        for row, market in (
            (2, "Copenhagen"),
            (3, "Nasdaq"),
            (4, "Xetra"),
            (5, "Copenhagen"),
        )
    ],
    ("nordnet", "transactions"): [
        "transactions, row 14: type KONVERTERING is not in the mapping; imported as "
        "unclassified"
    ],
    ("examplebroker", "holdings"): [],
    ("examplebroker", "transactions"): [
        "transactions, row 12: type Merger is not in the mapping; imported as "
        "unclassified"
    ],
}


def mapping(broker: str) -> BrokerMapping:
    values = parse_yaml(MAPPINGS[broker].read_text(encoding="utf-8"))
    return BrokerMapping.model_validate(values)


def parsed(broker: str, kind: str, name: str | None = None) -> ParseResult:
    data = (SAMPLES / broker / (name or f"{kind}.csv")).read_bytes()
    return parse_export(mapping(broker), ExportKind(kind), data, SecretStr(HASH_KEY))


def plain(value: object) -> Any:
    """Write a row as the expected files do: decimals and dates as text."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, tuple | list):
        return [plain(item) for item in value]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            f.name: plain(getattr(value, f.name)) for f in dataclasses.fields(value)
        }
    return value


@pytest.mark.parametrize(("broker", "kind"), CASES)
def test_sample_gives_the_expected_rows(broker: str, kind: str) -> None:
    result = parsed(broker, kind)
    expected = json.loads(
        (SAMPLES / broker / f"{kind}.expected.json").read_text(encoding="utf-8")
    )

    assert [str(error) for error in result.errors] == []
    assert (result.broker, result.kind, result.mapping_version) == (
        broker,
        ExportKind(kind),
        mapping(broker).version,
    )
    assert [str(w) for w in result.warnings] == WARNINGS[broker, kind]
    rows = [plain(row) for row in result.rows]
    assert len(rows) == len(expected)
    for number, (row, wanted) in enumerate(zip(rows, expected, strict=True)):
        assert row.keys() == wanted.keys()
        for field in wanted:
            assert row[field] == wanted[field], f"row {number}, {field}"


def test_nordnet_samples_have_the_encodings_of_real_exports() -> None:
    holdings = (SAMPLES / "nordnet/holdings.csv").read_bytes()
    transactions = (SAMPLES / "nordnet/transactions.csv").read_bytes()

    assert holdings.startswith(codecs.BOM_UTF16_LE)
    text = holdings[2:].decode("utf-16-le")
    assert text.count("\r\n") == text.count("\n") == text.count("\r") > 1
    assert "\t" in text
    assert not transactions.startswith(codecs.BOM_UTF8)
    text = transactions.decode("utf-8")
    assert "\r" not in text
    assert text.split("\n")[0].count("\t") == 29  # 30 columns


@pytest.mark.parametrize("broker", MAPPINGS)
def test_transactions_sample_holds_every_mapped_type(broker: str) -> None:
    section = mapping(broker).transactions
    assert isinstance(section, TransactionsMapping)
    result = parsed(broker, "transactions")
    data = (SAMPLES / broker / "transactions.csv").read_bytes()
    text = codecs.decode(data[2:], "utf-16-be") if data[:2] == b"\xfe\xff" else data
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    lines = text.splitlines()[section.header_row - 1 :]
    records = list(
        csv.reader(io.StringIO("\n".join(lines)), delimiter=section.separator)
    )
    column = records[0].index(str(section.columns["type"]))
    written = {type_key(record[column]) for record in records[1:] if record}

    # Nordnet's later types have a sample of their own
    extra = SAMPLES / broker / "transactions-corporate.csv"
    if extra.exists():
        later = extra.read_text(encoding="utf-8").splitlines()[1:]
        written |= {
            type_key(line.split("\t")[records[0].index("Transaktionstype")])
            for line in later
        }

    assert {type_key(name) for name in section.types} <= written
    # And one the mapping does not list, which becomes unclassified with a warning
    assert written - {type_key(name) for name in section.types}
    assert len(result.rows) == len(records) - 1


def test_examplebroker_samples_differ_from_nordnet_in_encoding() -> None:
    holdings = (SAMPLES / "examplebroker/holdings.csv").read_bytes()
    transactions = (SAMPLES / "examplebroker/transactions.csv").read_bytes()

    assert not holdings.startswith((codecs.BOM_UTF8, codecs.BOM_UTF16_LE))
    assert "\r" not in holdings.decode("utf-8")
    assert transactions.startswith(codecs.BOM_UTF16_BE)
    assert "\r" not in transactions[2:].decode("utf-16-be")
    for data in (holdings.decode("utf-8"), transactions[2:].decode("utf-16-be")):
        # Two lines of preamble, then the header, with quoted fields
        assert data.splitlines()[2].startswith(("Account no.;", "Trade date;"))
        assert '"' in data


def test_identical_examplebroker_rows_are_both_kept() -> None:
    rows = parsed("examplebroker", "transactions").rows

    first, second = rows[1], rows[2]
    assert first.dedup_key.rsplit(":", 1) == [second.dedup_key.rsplit(":", 1)[0], "1"]
    assert second.dedup_key.endswith(":2")
    # Unsigned in the file; the sign comes from the type
    assert str(first.amount.value) == "-2889.12"


def test_no_code_is_specific_to_a_broker() -> None:
    """Adding examplebroker needed only its mapping and samples (US3-AS5, SC-006)."""
    package = ROOT / "src/agentic_investment_research"
    for path in package.rglob("*.py"):
        text = path.read_text(encoding="utf-8").casefold()
        assert "examplebroker" not in text, path


def test_corporate_sample_keeps_the_direction_of_each_type() -> None:
    result = parsed("nordnet", "transactions", "transactions-corporate.csv")

    assert result.errors == ()
    assert result.warnings == ()
    assert [(r.type.value, r.reversal, str(r.quantity)) for r in result.rows] == [
        ("transfer_in", False, "5"),
        ("transfer_out", False, "-5"),
        ("transfer_in", False, "5"),
        ("transfer_out", False, "-5"),
        ("transfer_out", False, "-5"),
        ("corporate_action", False, "5"),
        ("dividend", True, "5"),
        ("tax_withheld", True, "5"),
    ]


def test_nordnet_split_redemption_sample() -> None:
    """The whole split with redemption, as Nordnet exports it (spec 015, REQ-009)."""
    result = parsed("nordnet", "transactions", "transactions-split-redemption.csv")
    expected = json.loads(
        (SAMPLES / "nordnet/transactions-split-redemption.expected.json").read_text(
            encoding="utf-8"
        )
    )

    assert result.errors == ()
    assert result.warnings == ()
    rows = [plain(row) for row in result.rows]
    assert len(rows) == len(expected)
    for number, (row, wanted) in enumerate(zip(rows, expected, strict=True)):
        assert row.keys() == wanted.keys()
        for field in wanted:
            assert row[field] == wanted[field], f"row {number}, {field}"
    # The sequence, worked out from the export: E bought, split in and out on day 1 with
    # R coming in, R redeemed on day 2 with the cash twice, tax on day 5. Outgoing
    # quantities are negative
    assert [
        (
            r.trade_date.isoformat(),
            r.type.value,
            r.isin,
            str(r.quantity),
            str(r.amount.value),
        )
        for r in result.rows
    ] == [
        ("2026-04-01", "buy", "DK0000000050", "100", "-10000.00"),
        ("2026-04-20", "transfer_out", "DK0000000050", "-100", "0.00"),
        ("2026-04-20", "transfer_in", "DK0000000050", "100", "0.00"),
        ("2026-04-20", "transfer_in", "DK0000000068", "100", "0.00"),
        ("2026-04-21", "transfer_out", "DK0000000068", "-100", "1200.00"),
        ("2026-04-21", "corporate_action", "DK0000000068", "100", "1200.00"),
        ("2026-04-24", "tax_withheld", "DK0000000068", "100", "-324.00"),
    ]
