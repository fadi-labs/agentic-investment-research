"""The generic parser: any delimited export through its mapping (ADR-0011).

It reads only the bytes it is given, and never raises for a problem in them: every
problem is a `RowError` in the result, which then has no rows. Errors and warnings
name the kind, the row and the column, never a cell's content. Header names in file
errors come from the mapping, never from the file. Nothing is logged or traced.
"""

import csv
import hashlib
import hmac
import io
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from pydantic import SecretStr

from agentic_investment_research.application.settings.broker_mapping import (
    BrokerMapping,
    Column,
    HoldingsMapping,
    ReversalTarget,
    TransactionsMapping,
    type_key,
)
from agentic_investment_research.application.settings.settings import decimal_text
from agentic_investment_research.domain.portfolio.broker_export import (
    AMOUNT_FIELDS,
    CURRENCY_FIELDS,
    DATE_FIELDS,
    INSTRUMENT_FIELDS,
    NEEDS_INSTRUMENT,
    NEEDS_QUANTITY_AND_PRICE,
    REQUIRED_FIELDS,
    Amount,
    ExportKind,
    HoldingRow,
    ParseResult,
    RowError,
    RowWarning,
    TransactionRow,
    TransactionType,
)
from agentic_investment_research.domain.portfolio.instruments import match_text
from agentic_investment_research.infrastructure.brokers.mapping_importer.decoding import (
    FileProblem,
    decode_rows,
)
from agentic_investment_research.infrastructure.brokers.mapping_importer.values import (
    apply_sign,
    parse_currency,
    parse_date,
    parse_number,
)

_NUL = "\x00"  # not a setting: the character PostgreSQL text refuses
_NUL_REASON = "contains a NUL character"
_LINE_END = re.compile(r"\r\n|\r|\n")
# An unlisted type is named in a warning only if it is short, plain text (research R11):
# letters, spaces, "-" and ".", with no digits, so that it cannot carry a number.
# A per-character check, because regex "\d" misses superscripts, fractions and numerals
_SHOWN_TYPE_LENGTH = 40  # not a setting: what a warning can show
_SHOWN_TYPE_MARKS = frozenset(" .-")
# A market text is named in a warning only if it is plain (research R13a): 1 to 60
# characters of letters (any alphabet, as for types), ASCII digits, spaces and ". - / &",
# with at least one letter, so that a shifted account number is never shown
_SHOWN_MARKET_LENGTH = 60  # not a setting: what a warning can show
_SHOWN_MARKET_MARKS = frozenset(" .-/&")
_ASCII_DIGITS = frozenset("0123456789")
_NUMBER_FIELDS = AMOUNT_FIELDS | {"quantity", "fx_rate"}

type Section = HoldingsMapping | TransactionsMapping
type Value = str | Decimal | date | None


def parse_export(
    mapping: BrokerMapping,
    kind: ExportKind,
    data: bytes,
    account_hash_key: SecretStr | None,
) -> ParseResult:
    """Turn the bytes of one export of `kind` into canonical rows."""
    section = mapping.section(kind)
    if section is None:
        raise ValueError("the mapping has no section for this kind")
    parser = _Parser(mapping.broker, kind, section, account_hash_key)
    parser.markets = {match_text(text) for text in mapping.markets}
    try:
        rows = parser.parse(data)
    except FileProblem as problem:
        parser.errors = [problem.error]
        rows = []
    errors = tuple(parser.errors)
    return ParseResult(
        broker=mapping.broker,
        kind=kind,
        mapping_version=mapping.version,
        rows=() if errors else tuple(rows),  # type: ignore[arg-type]
        warnings=tuple(parser.warnings),
        errors=errors,
        readable_rows=tuple(rows),  # type: ignore[arg-type]
    )


@dataclass(frozen=True)
class _Record:
    row: int  # the line of the file where it starts, from 1
    cells: list[str]
    last: int  # the line where it ends: a quoted field can span lines


class _Parser:
    def __init__(
        self,
        broker: str,
        kind: ExportKind,
        section: Section,
        account_hash_key: SecretStr | None,
    ) -> None:
        self._broker = broker
        self._kind = kind
        self._section = section
        self._key = account_hash_key
        self._hashed: list[int] = []  # indexes of the columns to hash
        self._pair_on: list[int] = []
        self._fingerprints: dict[str, int] = {}  # how often each one occurred
        self._types: dict[str, TransactionType | ReversalTarget] = (
            {type_key(name): t for name, t in section.types.items()}
            if isinstance(section, TransactionsMapping)
            else {}
        )
        self.errors: list[RowError] = []
        self.warnings: list[RowWarning] = []
        self.markets: set[str] = set()  # the mapping's market texts, as matching text
        self._columns: dict[str, int] = {}  # canonical field to index
        self._labels: list[str] = []  # how errors name each column

    def parse(self, data: bytes) -> list[HoldingRow] | list[TransactionRow]:
        hashes = self._section.sensitive.hash if self._section.sensitive else []
        if hashes and self._key is None:
            raise self._file_problem(
                "AIR_BROKERS__ACCOUNT_HASH_KEY must be set to hash account numbers"
            )
        decoded = decode_rows(
            data, self._section.encoding, self._kind, self._section.header_row
        )
        records = self._records(decoded.text)
        header = next(records, None)
        if header is None or not any(cell.strip() for cell in header.cells):
            raise self._file_problem("has no header row")
        self._resolve(header)
        if self.errors:
            return []
        rows: list[HoldingRow] | list[TransactionRow] = []
        for record in records:
            # A line with bytes that are not text: its record is not read, and the
            # rows after it are
            spoilt = [
                line
                for line in sorted(decoded.bad_lines)
                if record.row <= line <= record.last
            ]
            for line in spoilt:
                self._error(line, None, f"not valid {decoded.shown}")
            if spoilt:
                continue
            cells = self._hash([cell.strip() for cell in record.cells])
            if not any(cells):
                continue  # empty, or only separators and spaces
            if len(cells) != len(self._labels):
                self._error(
                    record.row,
                    None,
                    f"has {len(cells)} fields; the header has {len(self._labels)}",
                )
                continue
            row = self._row(record.row, cells)
            if row is not None:
                rows.append(row)  # type: ignore[arg-type]
        return rows

    def _records(self, text: str) -> Iterator[_Record]:
        """Yield the header and each later record, with the line it starts on."""
        skipped = self._section.header_row - 1
        offset = 0
        for _ in range(skipped):
            end = _LINE_END.search(text, offset)
            if end is None:
                raise self._file_problem("has no header row")
            offset = end.end()
        reader = csv.reader(
            io.StringIO(text[offset:], newline=""),
            delimiter=self._section.separator,
            quotechar='"',
            doublequote=True,
            strict=True,
        )
        while True:
            row = skipped + reader.line_num + 1
            try:
                cells = next(reader)
            except StopIteration:
                return
            except csv.Error:
                # The text of the error can quote the file
                raise self._file_problem(
                    "cannot be split into fields: a quote is out of place", row
                ) from None
            yield _Record(row, cells, skipped + reader.line_num)

    def _resolve(self, header: _Record) -> None:
        """Find every column the kind reads, before any data row is read.

        Each problem fails the file. Errors name headers from the mapping only, so a
        crafted header cannot reach the screen.
        """
        names = [cell.strip() for cell in header.cells]
        counts = {name: names.count(name) for name in names}
        self._labels = [
            f"position {i + 1}" if counts[name] > 1 else name
            for i, name in enumerate(names)
        ]
        for name in self._section.detect.headers:
            if name not in counts:
                self._header_error(f"header lacks a column the mapping needs: {name}")
        readers: dict[int, str] = {}  # which field reads each column
        for field, column in self._section.columns.items():
            index = self._index(column, names, counts)
            if index is None:
                continue
            if index in readers:
                self._header_error(
                    f"two fields read the same column: {readers[index]} and {field}"
                )
            readers[index] = field
            self._columns[field] = index
        sensitive = self._section.sensitive
        for column in sensitive.hash if sensitive else []:
            index = self._index(column, names, counts)
            if index is not None:
                self._hashed.append(index)
        for column in sensitive.drop if sensitive else []:
            # Never read, and a repeated name is no problem, but a misspelt one must
            # not pass unnoticed (research R5)
            self._present(column, names, counts)
        if (
            isinstance(self._section, TransactionsMapping)
            and self._section.cancellation
        ):
            for column in self._section.cancellation.pair_on:
                index = self._index(column, names, counts)
                if index is not None:
                    self._pair_on.append(index)

    def _index(
        self, column: Column, names: list[str], counts: dict[str, int]
    ) -> int | None:
        if not self._present(column, names, counts):
            return None
        if isinstance(column, str):
            if counts[column] > 1:
                # Which one is meant cannot be known
                self._header_error(
                    f"header repeats a column the mapping reads by name: {column}"
                )
                return None
            return names.index(column)
        return column.position - 1

    def _present(
        self, column: Column, names: list[str], counts: dict[str, int]
    ) -> bool:
        """Whether the header has the column; if not, fail the file naming it."""
        if isinstance(column, str):
            if column in counts:
                return True
            self._header_error(f"header lacks a column the mapping needs: {column}")
            return False
        index = column.position - 1
        if index < len(names) and names[index] == column.header:
            return True
        self._header_error(
            f"header lacks a column the mapping needs: {column.header} at "
            f"position {column.position}"
        )
        return False

    def _header_error(self, reason: str) -> None:
        error = RowError(self._kind, None, None, reason)
        if error not in self.errors:
            self.errors.append(error)

    def _hash(self, cells: list[str]) -> list[str]:
        """Replace each sensitive cell by its keyed hash, before anything else."""
        for index in self._hashed:
            if index < len(cells) and cells[index]:
                assert self._key is not None
                cells[index] = hmac.new(
                    self._key.get_secret_value().encode(),
                    cells[index].encode(),
                    hashlib.sha256,
                ).hexdigest()
        return cells

    def _row(self, row: int, cells: list[str]) -> HoldingRow | TransactionRow | None:
        """Build the row, or record every fault in it as an error."""
        values: dict[str, Value] = {}
        wrong: set[str] = set()  # fields with an error already
        for field, index in self._columns.items():
            cell = cells[index]
            if _NUL in cell:
                # PostgreSQL text cannot hold it, and no export needs it
                self._field_error(row, field, _NUL_REASON)
                wrong.add(field)
                values[field] = None
                continue
            value, reason = self._value(field, cell) if cell else (None, None)
            if reason is not None:
                self._field_error(row, field, reason)
                wrong.add(field)
            values[field] = value
        for field in sorted(REQUIRED_FIELDS[self._kind] - wrong):
            if values[field] is None:
                self._field_error(row, field, "required field is empty")
                wrong.add(field)
        dropped: list[str] = []  # amounts that no column gives a currency
        for field in self._section.currency_of:
            currencies = self._section.currency_fields(field)
            if values.get(field) is None or wrong.intersection(currencies):
                continue
            if any(values.get(name) is not None for name in currencies):
                continue
            if field in self._section.drop_without_currency:
                values[field] = None
                dropped.append(field)
            else:
                self._currency_error(row, field)
                wrong.add(currencies[0])
        if self._kind is ExportKind.HOLDINGS:
            if wrong:
                return None
            self._warn_dropped(row, dropped)
            return self._holding(row, values)
        section = self._section
        assert isinstance(section, TransactionsMapping)
        if section.dedup == "broker_txn_id" and values.get("broker_txn_id") is None:
            # Without it, the row has no de-duplication key
            self._field_error(row, "broker_txn_id", "required field is empty")
            wrong.add("broker_txn_id")
        if "type" in wrong:
            return None
        kind, reversal = self._type(row, values["type"])
        if self._pair_has_nul(row, cells):
            wrong.add("pair_ref")
        # A buy, sell or split cannot lose its price. A reversal can: the row it
        # cancels holds it
        needed: frozenset[str] = frozenset()
        if kind in NEEDS_QUANTITY_AND_PRICE and not reversal:
            needed = frozenset({"quantity", "price"})
        for field in [f for f in dropped if f in needed]:
            self._currency_error(row, field)
            wrong.add(field)
        if wrong or self._breaks_type_rules(row, kind, values, dropped):
            return None
        self._warn_dropped(row, dropped)
        return self._transaction(row, cells, values, kind, reversal)

    def _currency_error(self, row: int, field: str) -> None:
        first = self._section.currency_fields(field)[0]
        self._field_error(row, first, f"the currency of {field} is empty")

    def _warn_dropped(self, row: int, fields: list[str]) -> None:
        for field in fields:
            reason = f"{field} has no currency; imported without it"
            self.warnings.append(RowWarning(self._kind, row, reason))

    def _pair_has_nul(self, row: int, cells: list[str]) -> bool:
        """Whether a cancellation pair column holds a NUL, recorded as an error."""
        found = False
        for index in self._pair_on:
            if index not in self._columns.values() and _NUL in cells[index]:
                self._error(row, self._labels[index], _NUL_REASON)
                found = True
        return found

    def _breaks_type_rules(
        self,
        row: int,
        kind: TransactionType,
        values: dict[str, Value],
        dropped: list[str],
    ) -> bool:
        """Check what a type needs. The row's other fields are valid."""
        broken = False
        if kind in NEEDS_QUANTITY_AND_PRICE:
            # A price left out above does not count: only a reversal still has one
            missing = [
                f
                for f in ("quantity", "price")
                if values.get(f) is None and f not in dropped
            ]
            if missing:
                self._error(row, None, f"{kind} needs {' and '.join(missing)}")
                broken = True
        if kind in NEEDS_INSTRUMENT and all(
            values.get(field) is None for field in INSTRUMENT_FIELDS
        ):
            self._error(row, None, f"{kind} needs isin, ticker or name")
            broken = True
        return broken

    def _field_error(self, row: int, field: str, reason: str) -> None:
        self._error(row, self._labels[self._columns[field]], reason)

    def _value(self, field: str, cell: str) -> tuple[Value, str | None]:
        section = self._section
        if field in _NUMBER_FIELDS:
            number = parse_number(cell, section.decimal, section.thousands)
            return (
                number,
                None if number is not None else "not a number in the mapping's style",
            )
        if field in DATE_FIELDS:
            day = parse_date(cell, section.date_format)
            return (
                day,
                None if day is not None else "not a date in the mapping's format",
            )
        if field in CURRENCY_FIELDS:
            code = parse_currency(cell)
            return code, None if code is not None else "not a currency code"
        return cell, None

    def _amount(self, field: str, values: dict[str, Value]) -> Amount | None:
        value = values.get(field)
        if value is None:
            return None
        assert isinstance(value, Decimal)
        currencies = self._section.currency_fields(field)
        currency = next((values[c] for c in currencies if values.get(c)), None)
        assert isinstance(currency, str)
        return Amount(value, currency)

    def _holding(self, row: int, values: dict[str, Value]) -> HoldingRow:
        self._check_market(row, _text(values.get("exchange")))
        return HoldingRow(
            row_number=row,
            account_ref=_text(values.get("account_ref")),
            name=_text(values["name"]) or "",
            isin=_text(values.get("isin")),
            ticker=_text(values.get("ticker")),
            exchange=_text(values.get("exchange")),
            currency=_text(values["currency"]) or "",
            quantity=_number(values["quantity"]) or Decimal(0),
            avg_cost=self._amount("avg_cost", values),  # type: ignore[arg-type]
            last_price=self._amount("last_price", values),
            as_of=_date(values.get("as_of")),
        )

    def _transaction(
        self,
        row: int,
        cells: list[str],
        values: dict[str, Value],
        kind: TransactionType,
        reversal: bool,
    ) -> TransactionRow:
        section = self._section
        assert isinstance(section, TransactionsMapping)
        signs = (section.signs or {}).get(kind, {})
        for field, rule in signs.items():
            value = values.get(field)
            if isinstance(value, Decimal):
                values[field] = apply_sign(value, rule)
        fx_rate = _number(values.get("fx_rate"))
        return TransactionRow(
            row_number=row,
            dedup_key=self._dedup_key(kind, values),
            broker_txn_id=_text(values.get("broker_txn_id")),
            account_ref=_text(values.get("account_ref")),
            trade_date=_date(values["trade_date"]),  # type: ignore[arg-type]
            settle_date=_date(values.get("settle_date")),
            booking_date=_date(values.get("booking_date")),
            type=kind,
            reversal=reversal,
            isin=_text(values.get("isin")),
            ticker=_text(values.get("ticker")),
            name=_text(values.get("name")),
            quantity=_number(values.get("quantity")),
            price=self._amount("price", values),
            fees=self._amount("fees", values),
            brokerage=self._amount("brokerage", values),
            cost_basis=self._amount("cost_basis", values),
            realised_result=self._amount("realised_result", values),
            amount=self._amount("amount", values),  # type: ignore[arg-type]
            fx_rate=fx_rate,
            fx_direction=section.fx_direction if fx_rate is not None else None,
            cancelled_on=_date(values.get("cancelled_on")),
            pair_ref=self._pair_ref(cells),
            text=_text(values.get("text")),
        )

    def _check_market(self, row: int, market: str | None) -> None:
        """Warn about a market text that the mapping does not list. An empty one gets
        no warning: it is a gap in one row, which `status` lists."""
        if market is None or not market.strip() or match_text(market) in self.markets:
            return
        shown = market.strip()
        name = f"market {shown}" if _is_shown_market(shown) else "unreadable market"
        self.warnings.append(
            RowWarning(
                self._kind,
                row,
                f"{name} is not in the mapping; the holding has no instrument until "
                "it is added",
            )
        )

    def _type(self, row: int, value: Value) -> tuple[TransactionType, bool]:
        """Return the canonical type, and whether the row cancels an earlier one."""
        written = _text(value) or ""
        target = self._types.get(type_key(written))
        if isinstance(target, ReversalTarget):
            return target.type, True
        if target is not None:
            return target, False
        shown = written.strip()
        name = f"type {shown}" if _is_shown_type(shown) else "unreadable type"
        self.warnings.append(
            RowWarning(
                self._kind,
                row,
                f"{name} is not in the mapping; imported as unclassified",
            )
        )
        return TransactionType.UNCLASSIFIED, False

    def _dedup_key(self, kind: TransactionType, values: dict[str, Value]) -> str:
        """The broker's id, or a fingerprint and its occurrence in the file (R10).

        The fingerprint is taken after signs and hashing, and writes numbers one way,
        so that 10,0 and 10,00 give the same key.
        """
        section = self._section
        assert isinstance(section, TransactionsMapping)
        if section.dedup == "broker_txn_id":
            return f"{self._broker}:id:{values['broker_txn_id']}"
        listed: list[object] = []
        for field in section.dedup.fingerprint:
            if field == "type":
                listed.append(kind.value)
            elif field in AMOUNT_FIELDS:
                amount = self._amount(field, values)
                listed.append(amount and [decimal_text(amount.value), amount.currency])
            else:
                listed.append(_plain(values.get(field)))
        text = json.dumps(listed, separators=(",", ":"))
        digest = hashlib.sha256(text.encode()).hexdigest()
        count = self._fingerprints[digest] = self._fingerprints.get(digest, 0) + 1
        return f"{self._broker}:fp:{digest}:{count}"

    def _pair_ref(self, cells: list[str]) -> tuple[str, ...] | None:
        pair = tuple(cells[index] for index in self._pair_on)
        return pair if any(pair) else None

    def _error(self, row: int | None, column: str | None, reason: str) -> None:
        self.errors.append(RowError(self._kind, row, column, reason))

    def _file_problem(self, reason: str, row: int | None = None) -> FileProblem:
        return FileProblem(RowError(self._kind, row, None, reason))


def _text(value: Value) -> str | None:
    assert value is None or isinstance(value, str)
    return value


def _number(value: Value) -> Decimal | None:
    assert value is None or isinstance(value, Decimal)
    return value


def _is_shown_type(shown: str) -> bool:
    """Return whether an unlisted type is plain enough to name in a warning."""
    return 1 <= len(shown) <= _SHOWN_TYPE_LENGTH and all(
        c.isalpha() or c in _SHOWN_TYPE_MARKS for c in shown
    )


def _is_shown_market(shown: str) -> bool:
    """Return whether an unlisted market is plain enough to name in a warning."""
    return (
        1 <= len(shown) <= _SHOWN_MARKET_LENGTH
        and any(c.isalpha() for c in shown)
        and all(
            c.isalpha() or c in _ASCII_DIGITS or c in _SHOWN_MARKET_MARKS for c in shown
        )
    )


def _date(value: Value) -> date | None:
    assert value is None or isinstance(value, date)
    return value


def _plain(value: Value) -> str | None:
    if isinstance(value, Decimal):
        return decimal_text(value)
    if isinstance(value, date):
        return value.isoformat()
    return value
