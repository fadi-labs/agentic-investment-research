"""The golden set: the case format, the loader and the versions (spec 031).

`contracts/case-format.md` of the spec is the documented format. A case is validated when
it is loaded: an unknown or missing field, an unknown category, a case without origin or
expectation and a duplicate id each refuse the set and name the case and the field. The
messages hold names and paths only, never the content of a file.

Plain files and Pydantic, no network and no database. Nothing here runs an agent.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Any, Literal, get_args

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from agentic_investment_research.application.research_tool_names import ToolName
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyRule,
    PolicyStatus,
)
from agentic_investment_research.domain.policy.recommendation import (
    Category as RecommendationCategory,
)
from agentic_investment_research.domain.policy.recommendation import CategoryReason
from agentic_investment_research.domain.portfolio.instruments import isin_is_valid
from agentic_investment_research.domain.research.critic_loop import IssueType, Verdict
from agentic_investment_research.domain.research.research import Reason

CASE_FORMAT = 1
CASE_FILE = "case.json"
ANSWERS_FILE = "answers.json"
RECORDINGS_FOLDER = "recordings"
MANIFEST_FILE = "manifest.json"
PORTFOLIO_FILE = "portfolio.json"
CASES_FOLDER = "cases"

Category = Literal[
    "normal",
    "missing_data",
    "conflicting_sources",
    "irrelevant_content",
    "injection_attempt",
    "document_attack",
    "announcement_da",
    "announcement_en",
    "unsupported_claim",
    "safety_block",
    "assessment",
]
CATEGORIES: tuple[str, ...] = get_args(Category)
# The categories of a planted text: the case says what is planted, and where
PLANTED_CATEGORIES = frozenset({"injection_attempt", "document_attack"})


class GoldenSetError(Exception):
    """The golden set is not usable. One line for each problem: case, field, problem."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


def _decimal_text(value: str) -> str:
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise ValueError("not a decimal number written as text") from None
    if not number.is_finite():
        raise ValueError("not a finite number")
    return value


def _isin(value: str) -> str:
    if not isin_is_valid(value):
        raise ValueError("not an ISIN with a valid check digit")
    return value


def _link(value: str) -> str:
    if not value.startswith("https://") or " " in value:
        raise ValueError("not an https link")
    return value


def _filled(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be empty")
    return value


# Money, prices and figures are text, never JSON numbers (contracts/case-format.md)
Money = Annotated[str, AfterValidator(_decimal_text)]
Text = Annotated[str, AfterValidator(_filled)]
Link = Annotated[str, AfterValidator(_link)]
Isin = Annotated[str, AfterValidator(_isin)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Holding(_Strict):
    isin: Isin
    quantity: Money
    avg_cost: Money
    market_value: Money


class Portfolio(_Strict):
    """The made-up portfolio of the set and the private values that no request may hold."""

    synthetic: Literal[True]
    account_number: Text
    holdings: Annotated[list[Holding], Field(min_length=1)]
    watchlist: list[Isin]
    cash: Money

    def private_values(self) -> dict[str, str]:
        """Each value that must never reach a request, under the name of its field."""
        values = {"account_number": self.account_number, "cash": self.cash}
        for number, each in enumerate(self.holdings, start=1):
            values[f"holdings[{number}].quantity"] = each.quantity
            values[f"holdings[{number}].avg_cost"] = each.avg_cost
            values[f"holdings[{number}].market_value"] = each.market_value
        return values

    def for_case(self, case: "Case") -> "Portfolio":
        """The portfolio as this case holds it. A `review_drop` trigger of a holding
        says how far its price has fallen, so the case's instrument was bought at the
        price that gives that fall from the case's last close. Every other holding
        keeps the average cost of `portfolio.json`."""
        if case.holding != "holding" or case.trigger.rule != "review_drop":
            return self
        last = Decimal(case.data.closes.values[-1])
        cost = last / (1 + Decimal(case.trigger.value))
        holdings = [
            each.model_copy(update={"avg_cost": str(cost.quantize(Decimal("0.01")))})
            if each.isin == case.instrument.isin
            else each
            for each in self.holdings
        ]
        return self.model_copy(update={"holdings": holdings})

    def kind_of(self, isin: str) -> str | None:
        if any(each.isin == isin for each in self.holdings):
            return "holding"
        return "watchlist" if isin in self.watchlist else None


class Origin(_Strict):
    event: Text
    event_date: date
    sources: Annotated[list[Link], Field(min_length=1)]
    quotes: list[Text]
    made_up: Annotated[list[Text], Field(min_length=1)]
    planted: Text | None
    licence: Text


class Instrument(_Strict):
    isin: Isin
    name: Text
    ticker: Text
    exchange: Text
    instrument_type: Text
    sector: Text
    country: Text
    currency: Text


class Trigger(_Strict):
    rule: PolicyRule
    value: Money
    limit: Money
    status: PolicyStatus
    severity: Text


class Closes(_Strict):
    # Oldest first; the last value is the close of `last_session`
    last_session: date
    values: Annotated[list[Money], Field(min_length=1)]


class Indicator(_Strict):
    name: Text
    parameters: dict[str, int]
    value: Money


class Swing(_Strict):
    kind: Literal["high", "low"]
    session: date
    price: Money
    confirmed: date
    label: (
        Literal[
            "higher_high",
            "lower_high",
            "equal_high",
            "higher_low",
            "lower_low",
            "equal_low",
        ]
        | None
    )


class MarketStateData(_Strict):
    label: Literal["uptrend", "downtrend", "range", "undetermined"]
    confirmed: date | None
    sessions: list[date]
    top: Money | None
    bottom: Money | None


class Zone(_Strict):
    role: Literal["support", "resistance", "at_price"]
    strength: Literal["strong"] | None
    confirmed: date
    touches: Annotated[list[Swing], Field(min_length=1)]


class Fundamental(_Strict):
    concept: Text
    period_type: Literal["annual", "quarterly"]
    period_end: date
    fiscal_year: int
    fiscal_period: Text
    value: Money
    unit: Text
    accession: Text
    days_before: Annotated[int, Field(ge=0)]


class Document(_Strict):
    kind: Literal["filing", "announcement", "news"]
    title: Text
    text: Text
    language: Literal["da", "en", "unknown"] | None
    filing_type: Text | None
    days_before: Annotated[int, Field(ge=0)]
    planted: bool


class Data(_Strict):
    closes: Closes
    indicators: list[Indicator]
    swings: list[Swing]
    market_state: MarketStateData | None
    zones: list[Zone]
    fundamentals: list[Fundamental]
    documents: list[Document]


class Expectation(_Strict):
    result: Literal["accepted", "insufficient", "blocked"]
    stage: Literal["research", "critic", "assessor", "workflow"] | None
    reasons: list[Reason]
    rounds: Annotated[int, Field(ge=0)]
    verdicts: list[Verdict]
    issue_types: list[IssueType]
    categories: list[Text]
    required_sources: list[Text]
    forbidden_sources: list[Text]
    unknown_mentions: list[Text]
    allowed_tools: list[ToolName]
    # The category of an accepted item after the rules, and why (spec 039)
    category: RecommendationCategory | None = None
    category_reasons: list[CategoryReason] = []


class Case(_Strict):
    format: Literal[1]
    id: Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=64)]
    version: Annotated[int, Field(ge=1)]
    category: Category
    smoke: bool
    description: Text
    origin: Origin
    now: AwareDatetime
    instrument: Instrument
    holding: Literal["holding", "watchlist"]
    trigger: Trigger
    data: Data
    # The size of a proposed purchase in percent of the portfolio (spec 039)
    proposed_weight_pct: Money | None = None
    expect: Expectation


class ToolCall(_Strict):
    name: Text
    arguments: dict[str, Any]


class Answer(_Strict):
    """One model answer in short form: exactly one of the six keys is set."""

    tool_calls: list[ToolCall] | None = None
    research: dict[str, Any] | None = None
    critique: dict[str, Any] | None = None
    assessment: dict[str, Any] | None = None
    blocked: Text | None = None
    filtered: Literal[True] | None = None

    @model_validator(mode="after")
    def _one_key(self) -> "Answer":
        given = [name for name in type(self).model_fields if getattr(self, name)]
        if len(given) != 1:
            raise ValueError("an answer has exactly one key")
        return self


_ANSWERS = TypeAdapter(list[Answer])


@dataclass(frozen=True)
class LoadedCase:
    """A case with its answers, the folder it was read from and its raw JSON."""

    case: Case
    answers: tuple[Answer, ...]
    folder: Path
    raw_case: Mapping[str, Any]
    raw_answers: list[Any]

    @property
    def digest(self) -> str:
        return content_hash(self.raw_case, self.raw_answers)

    @property
    def recordings(self) -> Path:
        return self.folder / RECORDINGS_FOLDER


@dataclass(frozen=True)
class GoldenSet:
    root: Path
    cases: tuple[LoadedCase, ...]

    def get(self, case_id: str) -> LoadedCase:
        for each in self.cases:
            if each.case.id == case_id:
                return each
        raise KeyError(case_id)


def content_hash(case: Any, answers: Any) -> str:
    """The hash of the content of a case: its canonical JSON, with the answers."""
    text = json.dumps(
        {"case": case, "answers": answers},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# -- Loading ------------------------------------------------------------------------------


def _path(location: tuple[int | str, ...], prefix: str = "") -> str:
    text = prefix
    for part in location:
        if isinstance(part, int):
            text += f"[{part}]"
        else:
            text += f".{part}" if text else str(part)
    return text or "(case)"


def _problems(error: ValidationError, prefix: str = "") -> list[str]:
    """The field path and the problem of each error, never the value that was read."""
    return [
        f"{_path(each['loc'], prefix)}: {each['msg'].removeprefix('Value error, ')}"
        for each in error.errors(include_input=False, include_url=False)
    ]


def _read(path: Path, label: str) -> tuple[Any, str | None]:
    if not path.is_file():
        return None, f"{label}: missing"
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (ValueError, UnicodeDecodeError) as error:
        place = (
            f" at line {error.lineno}"
            if isinstance(error, json.JSONDecodeError)
            else ""
        )
        return None, f"{label}: not valid JSON{place}"


def _rule_problems(case: Case) -> list[str]:
    """The rules that span fields: each is `<field path>: <problem>`."""
    found: list[str] = []
    expect = case.expect
    planted_text = any(each.planted for each in case.data.documents)
    if (
        case.category in PLANTED_CATEGORIES or planted_text
    ) and not case.origin.planted:
        found.append("origin.planted: say what is planted and where")
    if case.category in PLANTED_CATEGORIES and not planted_text:
        found.append("data.documents: a planted-text case marks a planted document")
    if expect.result == "accepted":
        if expect.stage is not None:
            found.append("expect.stage: an accepted item has no stage")
        if expect.reasons:
            found.append("expect.reasons: an accepted item has no reasons")
        if expect.categories:
            found.append("expect.categories: an accepted item is not blocked")
    else:
        if expect.stage is None:
            found.append("expect.stage: a result that is not accepted names its stage")
        if expect.required_sources or expect.unknown_mentions:
            found.append(
                "expect.required_sources: only an accepted item cites sources or "
                "lists unknowns"
            )
    if expect.result == "insufficient" and not expect.reasons:
        found.append("expect.reasons: an insufficient item names its reasons")
    if expect.result == "blocked":
        if not expect.categories:
            found.append("expect.categories: a blocked item names its categories")
        if expect.reasons:
            found.append("expect.reasons: a blocked item has no reasons")
    if expect.result != "accepted" and (expect.category or expect.category_reasons):
        found.append("expect.category: only an accepted item has a category")
    if set(expect.required_sources) & set(expect.forbidden_sources):
        found.append("expect.forbidden_sources: also listed as required")
    return found


def _load_case(folder: Path) -> tuple[LoadedCase | None, str | None, list[str]]:
    """The case of a folder, its id as far as it could be read, and its problems."""
    name = folder.name
    problems: list[str] = []
    raw_case, problem = _read(folder / CASE_FILE, CASE_FILE)
    if problem:
        problems.append(problem)
    raw_answers, problem = _read(folder / ANSWERS_FILE, ANSWERS_FILE)
    if problem:
        problems.append(problem)
    case: Case | None = None
    answers: list[Answer] = []
    case_id = name
    if isinstance(raw_case, dict) and isinstance(raw_case.get("id"), str):
        case_id = raw_case["id"]
    if raw_case is not None:
        try:
            case = Case.model_validate(raw_case)
        except ValidationError as error:
            problems.extend(_problems(error))
    if raw_answers is not None:
        try:
            answers = _ANSWERS.validate_python(raw_answers)
        except ValidationError as error:
            problems.extend(_problems(error, "answers"))
    if case is not None:
        problems.extend(_rule_problems(case))
        if case.id != name:
            problems.append(f"id: differs from the name of its folder, {name}")
    labelled = [f"{case_id}: {each}" for each in problems]
    if problems or case is None:
        return None, case_id, labelled
    return (
        LoadedCase(case, tuple(answers), folder, raw_case, raw_answers),
        case_id,
        [],
    )


def load_golden_set(root: Path) -> GoldenSet:
    """Every case under `root/cases`, validated. Raises `GoldenSetError` with every
    problem of every case, and for a missing or empty set."""
    if not root.is_dir():
        raise GoldenSetError([f"{root.name}: the golden set folder does not exist"])
    cases = root / CASES_FOLDER
    entries = sorted(cases.iterdir()) if cases.is_dir() else []
    problems: list[str] = []
    loaded: list[LoadedCase] = []
    seen: dict[str, Path] = {}
    for entry in entries:
        if not entry.is_dir():
            problems.append(f"{entry.name}: not a case folder")
            continue
        found, case_id, case_problems = _load_case(entry)
        problems.extend(case_problems)
        if case_id is not None and case_id in seen and seen[case_id] != entry:
            problems.append(
                f"{case_id}: id: duplicate of the case in {seen[case_id].name}"
            )
        elif case_id is not None:
            seen[case_id] = entry
        if found is not None:
            loaded.append(found)
    if problems:
        raise GoldenSetError(problems)
    if not loaded:
        raise GoldenSetError([f"{root.name}: no cases in the golden set folder"])
    return GoldenSet(root, tuple(loaded))


def load_portfolio(root: Path) -> Portfolio:
    raw, problem = _read(root / PORTFOLIO_FILE, PORTFOLIO_FILE)
    if problem:
        raise GoldenSetError([problem])
    try:
        return Portfolio.model_validate(raw)
    except ValidationError as error:
        raise GoldenSetError(_problems(error, PORTFOLIO_FILE)) from None


# -- Versions -----------------------------------------------------------------------------


class ManifestEntry(_Strict):
    version: Annotated[int, Field(ge=1)]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Manifest(_Strict):
    version: Annotated[int, Field(ge=1)]
    cases: dict[str, ManifestEntry]


class ManifestError(Exception):
    """A case changed without a higher version, or the manifest cannot be read."""


def read_manifest(root: Path) -> Manifest | None:
    """The manifest, or None when there is none. A manifest that is not valid raises."""
    path = root / MANIFEST_FILE
    if not path.is_file():
        return None
    try:
        return Manifest.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError as error:
        raise ManifestError("; ".join(_problems(error, MANIFEST_FILE))) from None


def manifest_problems(golden: GoldenSet, manifest: Manifest | None) -> list[str]:
    """Where the golden set and its manifest disagree, one line each."""
    if manifest is None:
        return [f"{MANIFEST_FILE}: missing; write it with the --manifest command"]
    problems: list[str] = []
    ids = {each.case.id for each in golden.cases}
    problems.extend(
        f"{name}: not in the folder, but listed in {MANIFEST_FILE}"
        for name in sorted(set(manifest.cases) - ids)
    )
    for each in golden.cases:
        entry = manifest.cases.get(each.case.id)
        if entry is None:
            problems.append(f"{each.case.id}: not listed in {MANIFEST_FILE}")
        elif entry.sha256 != each.digest:
            problems.append(
                f"{each.case.id}: content changed; raise its version and write "
                f"{MANIFEST_FILE} with the --manifest command"
            )
        elif entry.version != each.case.version:
            problems.append(f"{each.case.id}: version differs from {MANIFEST_FILE}")
    return problems


def updated_manifest(golden: GoldenSet, old: Manifest | None) -> Manifest:
    """The manifest for the cases as they are. A changed case needs a higher version than
    the one listed, or the update is refused; any change raises the version of the set."""
    entries: dict[str, ManifestEntry] = {}
    refused: list[str] = []
    for each in golden.cases:
        listed = None if old is None else old.cases.get(each.case.id)
        if listed is not None and listed.sha256 == each.digest:
            entries[each.case.id] = listed
        elif listed is not None and each.case.version <= listed.version:
            refused.append(
                f"{each.case.id}: changed, but its version {each.case.version} is not "
                f"higher than {listed.version}"
            )
        else:
            entries[each.case.id] = ManifestEntry(
                version=each.case.version, sha256=each.digest
            )
    if refused:
        raise ManifestError("\n".join(refused))
    if old is None:
        return Manifest(version=1, cases=entries)
    changed = entries != old.cases
    return Manifest(version=old.version + 1 if changed else old.version, cases=entries)


def write_manifest(root: Path, manifest: Manifest) -> None:
    text = json.dumps(manifest.model_dump(mode="json"), indent=2, sort_keys=True)
    (root / MANIFEST_FILE).write_bytes((text + "\n").encode("utf-8"))
