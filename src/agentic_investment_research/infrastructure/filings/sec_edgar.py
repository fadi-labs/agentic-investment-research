"""The SEC EDGAR adapter: requests, parsers and the company match (spec 024,
`contracts/sec-edgar.md`).

Like a price adapter it builds requests and parses responses; it never sends. The SEC's
names, form codes and address formats exist only here. Answers are read as data: nothing
in a body is followed or used to build a request.
"""

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from agentic_investment_research.application.evidence.filings import (
    DirectoryEntry,
    DirectoryResult,
    DocumentResult,
    FactsResult,
    FilingListResult,
    FilingsDescriptor,
    FilingsInstrument,
    MatchResult,
    OlderList,
    ParsedFundamental,
)
from agentic_investment_research.application.settings.settings_models import (
    ProviderSettings,
)
from agentic_investment_research.application.transport import ProviderRequest, Response
from agentic_investment_research.domain.evidence.filings import (
    Concept,
    Filing,
    FilingsReason,
    MatchBasis,
    PeriodType,
    cut_text,
    in_period,
)
from agentic_investment_research.domain.market.market_data import Reason
from agentic_investment_research.infrastructure.plain_text import to_plain_text

NAME = "sec_edgar"
NEEDS_CONTACT = True  # not a setting: the SEC wants a contact in every request
# The two hosts of the SEC: the real transport maps an area to a base address
ARCHIVES = "archives"  # not a setting: www.sec.gov, the list of companies and documents
DATA = "data"  # not a setting: data.sec.gov, the submissions and the company facts
_COMPANY_LIST_PATH = (
    "/files/company_tickers.json"  # not a setting: where the SEC serves it
)
_COMPANY_NUMBER_DIGITS = (
    10  # not a setting: the SEC writes a company number in ten digits
)
_SUBMISSIONS_PATH = (
    "/submissions/"  # not a setting: where the SEC serves a company's filings
)
_ARCHIVES_PATH = "/Archives/edgar/data"  # not a setting: where the SEC serves documents
_ARCHIVES_URL = (
    "https://www.sec.gov" + _ARCHIVES_PATH
)  # not a setting: where the SEC serves documents
_AMENDMENT = "/A"  # not a setting: the SEC's mark of an amendment of a form
_ACCESSION = re.compile(r"[0-9]{10}-[0-9]{2}-[0-9]{6}")
_SUBMISSIONS_FILE = re.compile(r"[A-Za-z0-9._-]+\.json")
# A document name: segments of these characters joined by single slashes
_NAME_SEGMENT = re.compile(r"[A-Za-z0-9._-]+")
_FACTS_PATH = (
    "/api/xbrl/companyfacts/"  # not a setting: where the SEC serves a company's facts
)
# The length of a year and of a quarter in days, as a duration fact states them
_YEAR_DAYS = range(350, 381)  # not a setting: the days of a fiscal year
_QUARTER_DAYS = range(80, 101)  # not a setting: the days of a fiscal quarter
_YEAR = "FY"  # not a setting: the SEC's name of a full year
_QUARTERS = (
    "Q1",
    "Q2",
    "Q3",
)  # not a setting: the SEC's names of the quarters of a filing
_US_GAAP = "us-gaap"  # not a setting: the SEC's taxonomies
_DEI = "dei"  # not a setting: the SEC's taxonomies
# A ticker is letters and digits, with at most one separator between two parts of it
_TICKER = re.compile(r"([A-Z0-9]+)[./ -]([A-Z0-9]+)")


class _NotNumbers(ValueError):
    pass


def _refuse_constant(name: str) -> object:
    raise _NotNumbers(name)


def load_json(body: str) -> object | None:
    """The body as JSON with every fraction a `Decimal`, or none if it is not JSON. A
    number is never a float, and NaN and Infinity are refused."""
    try:
        data: object = json.loads(
            body, parse_float=Decimal, parse_constant=_refuse_constant
        )
    except ValueError:
        return None
    return data


def normalise_ticker(ticker: str | None) -> str:
    """Upper case, no surrounding space, and one separator (`.`, `-`, `/` or a space)
    between two parts written as `-`. Nothing else is fuzzy. Empty means no ticker."""
    text = "" if ticker is None else ticker.strip().upper()
    parts = _TICKER.fullmatch(text)
    return f"{parts[1]}-{parts[2]}" if parts else text


def company_number(value: object) -> str | None:
    """A company number as ten digits, from the SEC's whole number."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    text = str(value)
    if len(text) > _COMPANY_NUMBER_DIGITS:
        return None
    return text.zfill(_COMPANY_NUMBER_DIGITS)


class SecEdgar:
    """A `FilingsProvider` for the SEC's EDGAR."""

    def __init__(self, settings: ProviderSettings) -> None:
        self._descriptor = FilingsDescriptor(
            name=NAME,
            regions=frozenset({"us"}),  # not a setting: the region it serves
            isin_prefixes=("US",),  # not a setting: the SEC lists US companies only
            needs_contact=NEEDS_CONTACT,
            rate_limit=settings.rate_limit,
            types_setting="rules.filing_types_us",
        )

    @property
    def descriptor(self) -> FilingsDescriptor:
        return self._descriptor

    # The company list and the match

    def company_directory(self) -> ProviderRequest | None:
        return ProviderRequest(NAME, "GET", _COMPANY_LIST_PATH, area=ARCHIVES)

    def parse_company_directory(self, response: Response) -> DirectoryResult:
        data = load_json(response.body)
        if not isinstance(data, dict):
            return DirectoryResult(reason=Reason.INVALID_RESPONSE)
        entries: list[DirectoryEntry] = []
        for each in data.values():
            if not isinstance(each, dict):
                return DirectoryResult(reason=Reason.INVALID_RESPONSE)
            number = company_number(each.get("cik_str"))
            ticker = each.get("ticker")
            name = each.get("title")
            if (
                number is None
                or not isinstance(ticker, str)
                or not isinstance(name, str)
            ):
                continue  # one entry of the wrong shape never spoils the list
            normal = normalise_ticker(ticker)
            if normal and name:
                entries.append(DirectoryEntry(normal, number, name))
        return DirectoryResult(tuple(entries))

    def match(
        self, instrument: FilingsInstrument, directory: Sequence[DirectoryEntry]
    ) -> MatchResult:
        ticker = normalise_ticker(instrument.ticker)
        if not ticker:
            return MatchResult(reason=FilingsReason.NO_TICKER)
        found = sorted(
            (entry for entry in directory if normalise_ticker(entry.ticker) == ticker),
            key=lambda entry: (entry.company_id, entry.ticker),
        )
        companies = {entry.company_id for entry in found}
        if not companies:
            return MatchResult(reason=FilingsReason.COMPANY_NOT_FOUND)
        if len(companies) > 1:
            return MatchResult(reason=FilingsReason.AMBIGUOUS_COMPANY)
        return MatchResult(
            company_id=found[0].company_id,
            company_name=found[0].company_name,
            basis=MatchBasis.TICKER,
        )

    # The filings of a company

    def filings(self, company_id: str, first: date, last: date) -> ProviderRequest:
        return ProviderRequest(
            NAME, "GET", f"{_SUBMISSIONS_PATH}CIK{company_id}.json", area=DATA
        )

    def parse_filings(
        self,
        response: Response,
        company_id: str,
        first: date,
        last: date,
        types: Sequence[str],
    ) -> FilingListResult:
        data = load_json(response.body)
        if not isinstance(data, dict):
            return FilingListResult(reason=Reason.INVALID_RESPONSE)
        section = data.get("filings")
        if isinstance(section, dict):
            recent = section.get("recent")
            files = section.get("files")
        elif "accessionNumber" in data:
            recent, files = data, None  # an older list holds the arrays at the top
        else:
            return FilingListResult(reason=Reason.INVALID_RESPONSE)
        columns = _columns(recent)
        if columns is None:
            return FilingListResult(reason=Reason.INVALID_RESPONSE)
        name = data.get("name")
        company = name if isinstance(name, str) and name else company_id
        allowed = {*types, *(f"{each}{_AMENDMENT}" for each in types)}
        found: list[Filing] = []
        accepted: dict[str, datetime | None] = {}
        skipped = 0
        for accession, filed, time, form, document in zip(*columns, strict=True):
            if (
                not isinstance(accession, str)
                or not _ACCESSION.fullmatch(accession)
                or not isinstance(form, str)
            ):
                skipped += 1
                continue
            if form not in allowed:
                continue
            published = _acceptance(time)
            filing_date = _date(filed)
            accepted[accession] = published
            if published is not None:
                inside = in_period(published, first, last)
            else:
                # Never given the filing date as its time; it only places the filing
                inside = filing_date is not None and first <= filing_date <= last
            if not inside:
                continue
            name_of_document = document if isinstance(document, str) else None
            found.append(
                Filing(
                    provider_item_id=accession,
                    filing_type=form,
                    url=_filing_url(company_id, accession, name_of_document),
                    title=f"{form} {company}",
                    published_at=published,
                    filing_date=filing_date,
                    document_name=name_of_document or None,
                )
            )
        return FilingListResult(tuple(found), accepted, _older_lists(files), skipped)

    def older_filings(
        self, listing: FilingListResult, first: date, last: date
    ) -> Sequence[ProviderRequest]:
        return tuple(
            ProviderRequest(NAME, "GET", f"{_SUBMISSIONS_PATH}{each.name}", area=DATA)
            for each in listing.older
            if each.first <= last and each.last >= first
        )

    # The company facts

    def facts(self, company_id: str) -> ProviderRequest:
        return ProviderRequest(
            NAME, "GET", f"{_FACTS_PATH}CIK{company_id}.json", area=DATA
        )

    def parse_facts(
        self,
        response: Response,
        company_id: str,
        published: Mapping[str, datetime | None],
        types: Sequence[str],
    ) -> FactsResult:
        data = load_json(response.body)
        taxonomies = data.get("facts") if isinstance(data, dict) else None
        if not isinstance(taxonomies, dict) or not all(
            isinstance(each, dict) for each in taxonomies.values()
        ):
            return FactsResult(reason=Reason.INVALID_RESPONSE)
        if any(
            not isinstance(tag, dict)
            for each in taxonomies.values()
            for tag in each.values()
        ):
            return FactsResult(reason=Reason.INVALID_RESPONSE)
        allowed = {*types, *(f"{each}{_AMENDMENT}" for each in types)}
        found: list[ParsedFundamental] = []
        unavailable: dict[Concept, FilingsReason] = {}
        unlisted: set[date] = set()
        for concept in Concept:
            facts, reason = _read_concept(taxonomies, concept, allowed)
            if not facts:
                unavailable[concept] = reason
                continue
            for each, tag, unit in facts:
                time = published.get(each.accession)
                if each.accession not in published:
                    unlisted.add(each.filed)
                found.append(
                    ParsedFundamental(
                        concept=concept,
                        value=each.value,
                        unit=unit,
                        source_tag=tag,
                        period_start=each.start,
                        period_end=each.end,
                        period_type=each.period_type,
                        fiscal_year=each.fiscal_year,
                        fiscal_period=each.fiscal_period,
                        provider_item_id=each.accession,
                        filed=each.filed,
                        # Never the filed date: it is a date, not the time it became public
                        published_at=time,
                        published_reason=(
                            None
                            if time is not None
                            else FilingsReason.NO_ACCEPTANCE_TIME
                        ),
                    )
                )
        return FactsResult(tuple(found), unavailable, tuple(sorted(unlisted)))

    # The main document

    def document(self, company_id: str, filing: Filing) -> ProviderRequest | None:
        name = safe_document(filing.document_name)
        accession = filing.provider_item_id
        if name is None or not _ACCESSION.fullmatch(accession):
            return None
        folder = f"{int(company_id)}/{accession.replace('-', '')}"
        return ProviderRequest(
            NAME, "GET", f"{_ARCHIVES_PATH}/{folder}/{name}", area=ARCHIVES
        )

    def parse_document(self, response: Response, limit: int) -> DocumentResult:
        # The hash comes first and covers the body as received, whatever the limit. The
        # transport hashes the bytes it received; a response without them (a replay)
        # has only the decoded text, which is hashed as UTF-8
        digest = (
            response.raw_sha256
            or hashlib.sha256(response.body.encode("utf-8")).hexdigest()
        )
        kind = response.headers.get("content-type", "text/plain").lower()
        text = to_plain_text(response.body) if _is_text(kind) else ""
        if not text:
            return DocumentResult(digest, reason=FilingsReason.TEXT_UNAVAILABLE)
        kept, truncated, original = cut_text(text, limit)
        return DocumentResult(digest, kept, truncated, original)


def _is_text(content_type: str) -> bool:
    """Whether a content type is one of text: plain, HTML or XML."""
    return content_type.startswith("text/") or "xml" in content_type


def _columns(recent: object) -> tuple[list[object], ...] | None:
    """The parallel arrays of a list, if all are lists of one length."""
    if not isinstance(recent, dict):
        return None
    keys = (
        "accessionNumber",
        "filingDate",
        "acceptanceDateTime",
        "form",
        "primaryDocument",
    )
    columns = [recent.get(key) for key in keys]
    lists = [each for each in columns if isinstance(each, list)]
    if len(lists) != len(keys) or len({len(each) for each in lists}) != 1:
        return None
    return tuple(lists)


def _acceptance(value: object) -> datetime | None:
    """The acceptance time in UTC, or none for a time that is missing or unreadable.
    A time with no offset is not a time: it is never guessed."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(UTC)


def _date(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def safe_document(name: object) -> str | None:
    """A document name that may enter a path: segments of letters, digits, `-`, `_`
    and `.` joined by single `/`, with no empty segment, no segment of only dots and no
    leading `/`. Otherwise none."""
    if not isinstance(name, str) or not name:
        return None
    segments = name.split("/")
    for each in segments:
        if not _NAME_SEGMENT.fullmatch(each) or not each.strip("."):
            return None
    return name


def _filing_url(company_id: str, accession: str, document: str | None) -> str:
    folder = f"{_ARCHIVES_URL}/{int(company_id)}/{accession.replace('-', '')}"
    return f"{folder}/{safe_document(document) or f'{accession}-index.htm'}"


def _older_lists(files: object) -> tuple[OlderList, ...]:
    if not isinstance(files, list):
        return ()
    found: list[OlderList] = []
    for each in files:
        if not isinstance(each, dict):
            continue
        name = each.get("name")
        first, last = _date(each.get("filingFrom")), _date(each.get("filingTo"))
        if (
            isinstance(name, str)
            and _SUBMISSIONS_FILE.fullmatch(name)
            and ".." not in name
            and first is not None
            and last is not None
        ):
            found.append(OlderList(name, first, last))
    return tuple(found)


# The fixed map from a concept to the taxonomy's own names for it, in the order they are
# tried, with the unit each is reported in. It is the definition of the concept (a name
# before and after the 2018 standard, for example), not a business value. A tag that is
# not here is never used: no similar concept stands in for a figure.
_TAGS: dict[Concept, tuple[tuple[str, str, str], ...]] = {
    Concept.REVENUE: (  # not a setting: the taxonomy's names of revenue
        (_US_GAAP, "RevenueFromContractWithCustomerExcludingAssessedTax", "USD"),
        (_US_GAAP, "Revenues", "USD"),
        (_US_GAAP, "SalesRevenueNet", "USD"),
    ),
    Concept.NET_INCOME: ((_US_GAAP, "NetIncomeLoss", "USD"),),
    Concept.OPERATING_INCOME: ((_US_GAAP, "OperatingIncomeLoss", "USD"),),
    Concept.DILUTED_EPS: ((_US_GAAP, "EarningsPerShareDiluted", "USD/shares"),),
    Concept.TOTAL_ASSETS: ((_US_GAAP, "Assets", "USD"),),
    Concept.TOTAL_LIABILITIES: ((_US_GAAP, "Liabilities", "USD"),),
    Concept.STOCKHOLDERS_EQUITY: ((_US_GAAP, "StockholdersEquity", "USD"),),
    Concept.OPERATING_CASH_FLOW: (
        (_US_GAAP, "NetCashProvidedByUsedInOperatingActivities", "USD"),
    ),
    Concept.SHARES_OUTSTANDING: (
        (_DEI, "EntityCommonStockSharesOutstanding", "shares"),
    ),
}


@dataclass(frozen=True)
class _Fact:
    """One entry of the facts answer that fits a period, before the repeat rule."""

    period_type: PeriodType
    start: date | None
    end: date
    value: Decimal
    accession: str
    fiscal_year: int | None
    fiscal_period: str
    form: str
    filed: date


def _fact(
    entry: object, allowed: set[str], unit_entries: object = None
) -> _Fact | None:
    """Read one entry, or none if it is of the wrong shape, of a form that is not a
    configured type, or of a length that fits neither a year nor a quarter."""
    if not isinstance(entry, dict):
        return None
    end, filed = _date(entry.get("end")), _date(entry.get("filed"))
    start = _date(entry.get("start")) if "start" in entry else None
    value = _number(entry.get("val"))
    accession, form, fp = entry.get("accn"), entry.get("form"), entry.get("fp")
    fiscal_year = entry.get("fy")
    if (
        end is None
        or filed is None
        or value is None
        or not isinstance(accession, str)
        or not _ACCESSION.fullmatch(accession)
        or not isinstance(form, str)
        or form not in allowed
        or not isinstance(fp, str)
        or ("start" in entry and start is None)
    ):
        return None
    if start is None:
        # An instant: its type is the one of the filing that reported it
        period = _period_of_filing(fp)
    else:
        days = (end - start).days
        if days in _YEAR_DAYS and fp == _YEAR:
            period = PeriodType.ANNUAL
        elif days in _QUARTER_DAYS and fp in _QUARTERS:
            period = PeriodType.QUARTERLY
        else:
            period = None
    if period is None:
        return None
    year = (
        fiscal_year
        if isinstance(fiscal_year, int) and not isinstance(fiscal_year, bool)
        else None
    )
    return _Fact(period, start, end, value, accession, year, fp, form, filed)


def _period_of_filing(fp: str) -> PeriodType | None:
    if fp == _YEAR:
        return PeriodType.ANNUAL
    return PeriodType.QUARTERLY if fp in _QUARTERS else None


def _number(value: object) -> Decimal | None:
    """A number of the answer as a `Decimal`: never a float, a boolean or a text."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return Decimal(value)
    return value if isinstance(value, Decimal) and value.is_finite() else None


def _read_concept(
    taxonomies: dict[str, object], concept: Concept, allowed: set[str]
) -> tuple[list[tuple[_Fact, str, str]], FilingsReason]:
    """The figures of one concept, with the tag and unit each came from, and the reason
    that there are none if there are none."""
    taken: dict[tuple[PeriodType, date], str] = {}  # the tag that reports a period
    kept: dict[tuple[PeriodType, date], list[_Fact]] = {}
    units_of: dict[str, str] = {}
    other_unit = False
    year_ends: set[date] = set()  # year ends that an instant of the year reports
    for taxonomy, tag, unit in _TAGS[concept]:
        group = taxonomies.get(taxonomy)
        node = group.get(tag) if isinstance(group, dict) else None
        units = node.get("units") if isinstance(node, dict) else None
        if not isinstance(units, dict):
            continue
        other_unit = other_unit or any(
            name != unit and isinstance(each, list) and each
            for name, each in units.items()
        )
        entries = units.get(unit)
        for entry in entries if isinstance(entries, list) else ():
            fact = _fact(entry, allowed)
            if fact is None:
                continue
            key = (fact.period_type, fact.end)
            if taken.setdefault(key, tag) != tag:
                continue  # an earlier tag reports this period
            units_of[tag] = unit
            kept.setdefault(key, []).append(fact)
            if fact.start is None and fact.fiscal_period == _YEAR:
                year_ends.add(fact.end)
    found: list[tuple[_Fact, str, str]] = []
    for key in sorted(kept, key=lambda k: (k[1], k[0].value)):
        period_type, end = key
        if period_type is PeriodType.QUARTERLY and end in year_ends:
            # The comparative of a year end in a quarterly report, not a quarter
            kept[key] = [each for each in kept[key] if each.start is not None]
        last: Decimal | None = None
        seen: set[str] = set()
        for fact in sorted(kept[key], key=lambda each: (each.filed, each.accession)):
            if fact.accession in seen or fact.value == last:
                continue
            seen.add(fact.accession)
            last = fact.value
            found.append((fact, taken[key], units_of[taken[key]]))
    if found:
        return found, FilingsReason.NOT_REPORTED
    reason = FilingsReason.UNIT_MISMATCH if other_unit else FilingsReason.NOT_REPORTED
    return [], reason
