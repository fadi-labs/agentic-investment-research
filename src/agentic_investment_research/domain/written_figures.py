"""The matching rule for figures that the model writes (spec 027, REQ-007 to REQ-009).

A figure is a number the model wrote, with the unit it wrote it in. It matches a value
that a tool returned only when the unit is the same and the tool value, rounded half away
from zero to the number of decimals written, equals it. So a figure can be shortened but
never sharpened, and a changed last digit fails. ISO dates are read first and are not
figures. The only numbers that are not figures are the named exemptions of research R6:
a period label (`Q3`, `H1`, `FY2025`), an ISIN, a version (`v1.2.3`), an all-capitals
word with its digits inside (`A1B`), a duration (`5-year`, a whole number of one or two
digits), an SEC form name (`10-K`, `10-Q`, `8-K`, `20-F`), `COVID-19` and a period label
joined to a year (`Q3-2025`, `FY2025-26`, `H1-2026`). A currency touching a number
(`PT200DKK`, `DKK 120-day`) makes it a figure whatever exemption would apply, and
`parse_period_years` returns the year inside a period label for the check to find in a
returned date. Everything else is read and has to match, so
nothing that looks like a figure passes unseen: a number joined by a hyphen to any other
word or label (`a 37-percent drop`, `EPS-1.23 USD`, `Q3-99 DKK`, `Windows-11`), a number
after `:`, `/`, `#`, `@`, after a plain word or after a currency code (`Revenue:999`,
`USD999`) and a suffix after a number (`500M`) are all figures. A case that cannot be
told from a figure is read as one and fails closed. A reference that a tool
returned (`evidence:42`) is not read here: the check removes it first.

Plain Python on `Decimal`, standard library only: no float, no I/O, no clock.
"""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Literal

type Unit = str

PERCENT: Unit = "percent"
COUNT: Unit = "count"
PLAIN: Unit = "plain"
_PRICE = "price:"
# not a setting: `kr` names three currencies, so it matches any of them
KRONA = "KR"
_KRONER = frozenset({"DKK", "SEK", "NOK"})  # not a setting: the currencies of `kr`
# not a setting: the symbols and the ISO codes that a written price may carry
_SYMBOLS = {"$": "USD", "\u20ac": "EUR", "\u00a3": "GBP"}  # not a setting: symbols
_CODES = frozenset(
    "USD EUR GBP DKK SEK NOK CHF JPY CAD AUD ISK PLN CZK HKD CNY".split()  # not a setting: ISO codes
)

# not a setting: the one list of the characters that read as a minus sign when one
# directly precedes a number or a currency, and that join a range between two numbers:
# the hyphen, U+2212, the en dash, the figure dash, the full-width minus, the
# non-breaking hyphen, U+2010, the small hyphen-minus U+FE63, the heavy minus U+2796,
# the modifier minus U+02D7, the superscript and subscript minus U+207B and U+208B and
# the em dash U+2014 (after a letter or a digit it is never a sign)
_MINUS = "-\u2212\u2013\u2012\uff0d\u2011\u2010\ufe63\u2796\u02d7\u207b\u208b\u2014"
# not a setting: the invisible format characters that change what a reader sees as one
# number when they sit inside it: zero-width space, non-joiner and joiner, word joiner,
# byte order mark, the two direction marks, the soft hyphen, the invisible operators
# U+2061 to U+2064, the embedding and override controls U+202A to U+202E and the
# isolates U+2066 to U+2069 (research R6)
_INVISIBLE = dict.fromkeys(
    map(
        ord,
        "\u200b\u200c\u200d\u2060\ufeff\u200e\u200f\u00ad"
        "\u2061\u2062\u2063\u2064\u202a\u202b\u202c\u202d\u202e"
        "\u2066\u2067\u2068\u2069",
    )
)

# not a setting: the shapes of the identifiers that are not figures (research R6)
_UNIT_WORD = "(?:" + "|".join((*sorted(_CODES), "kr", *map(re.escape, _SYMBOLS))) + ")"
# A range of two figures: a dash or `to`, with the unit on either bound (`90 DKK to 120
# DKK`, `DKK 90-120`). The text between the two numbers must be exactly this
RANGE_JOIN = re.compile(
    rf"\s*(?:{_UNIT_WORD})?\s*(?:[{_MINUS}]|to)\s*(?:{_UNIT_WORD})?\s*"
)
_ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")
_PERIOD = re.compile(r"Q[1-4]|H[12]|FY\d{2}(?:\d{2})?")
_VERSION = re.compile(r"[vV]\d+(?:\.\d+)+")
_LETTERS_END = re.compile(r"[A-Za-z_]+$")
# not a setting: the closed list of the hyphen forms that are not figures (research R6)
_DURATION = re.compile(r"-(?:year|month|week|quarter|day)s?(?![A-Za-z])", re.IGNORECASE)
_SEC_FORM = re.compile(r"(?:10-K|10-Q|8-K|20-F)(?![A-Za-z0-9])")
_WHOLE_SHORT = re.compile(
    r"\d{1,2}"
)  # not a setting: a duration is a small whole number
_COVID = ("COVID", "19")  # not a setting: the one named disease label
_YEAR = re.compile(r"(?:19|20)\d{2}")
_FISCAL = re.compile(r"FY(\d{2}|\d{4})")
_YEAR_DIGITS = 2  # not a setting: the digits of a short year
_CENTURY = 100  # not a setting: the years in a century
_CENTURY_START = 2000  # not a setting: the century that a two-digit fiscal year is in
_DATE = re.compile(
    r"\d{4}-\d{2}-\d{2}"
    r"(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?)?"
)
_NUMBER = re.compile(rf"(?P<minus>[{_MINUS}]?)(?P<body>\d+(?:[.,]\d+)*)")
_PERCENT_AFTER = re.compile(r"\s?%")
# not a setting: the words that name a currency next to a number, with the currency code
# they stand for (`kr` is the one krona unit of `KRONA`)
_WORDS = {
    "kr": KRONA,
    "krone": KRONA,
    "kroner": KRONA,
    "kronor": KRONA,
    "krona": KRONA,
    "euro": "EUR",  # not a setting: the code of the word
    "dollar": "USD",  # not a setting: the code of the word
}
_WORD = "|".join(sorted(_WORDS, key=len, reverse=True))
_AFTER = re.compile(rf"(?P<gap>\s?)(?:(?i:(?P<word>{_WORD})s?)|(?P<code>[A-Z]{{3}}))")
_BEFORE = re.compile(
    rf"(?P<symbol>[{re.escape(''.join(_SYMBOLS))}])\s?$"
    rf"|(?:(?i:(?P<word>{_WORD})s?)|(?P<code>[A-Z]{{3}}))(?P<dot>\.?)(?P<gap>\s?)$"
)
_NAMED_CONSTANT = ("PT", "TP")  # not a setting: a price target is written PT or TP
_THOUSANDS_GROUP = 3  # not a setting: the size of a group of digits
_CODE = re.compile(r"[A-Z]{3}")
_PER_SHARE = re.compile(r"([A-Z]{3})/shares")


def without_invisible(text: str) -> str:
    """The text as a reader sees it: the invisible format characters removed, so that
    `1<zero-width space>5.5%` is 15.5%. Offsets of the result are the offsets that every
    parser here reports, and removing nothing leaves them as written."""
    return text.translate(_INVISIBLE)


def price_unit(code: str) -> Unit:
    """The unit of a price in a currency, such as `price:DKK`."""
    return f"{_PRICE}{code}"


def is_price(unit: Unit) -> bool:
    return unit.startswith(_PRICE)


def fundamental_unit(unit: str) -> Unit:
    """The unit tag of a unit that a tool states for a stored fundamental: `USD` and
    `USD/shares` are prices in a currency, `shares` is a count, and a percent unit is a
    percentage. A unit that is not known is plain. The evidence and the key metric check
    both read a unit through this one function."""
    if unit == "shares":
        return COUNT
    if unit in ("%", "percent"):
        return PERCENT
    per_share = _PER_SHARE.fullmatch(unit)
    if per_share:
        return price_unit(per_share.group(1))
    if _CODE.fullmatch(unit):
        return price_unit(unit)
    return PLAIN


@dataclass(frozen=True)
class Figure:
    """A number as written. `valid` is False for a token that cannot be read as one
    number (a badly grouped one); it never matches anything."""

    value: Decimal
    decimals: int
    unit: Unit
    position: int  # offset of the first character, for the path only
    end: int = 0
    valid: bool = True


@dataclass(frozen=True)
class PeriodYear:
    """The year inside a period label (`Q3-2025`, `FY2025`, `FY25-26`). It is not a figure
    only when it is the year of a date that a tool returned: the check reads it."""

    year: int
    position: int


@dataclass(frozen=True)
class DateFigure:
    """An ISO date or datetime as written, at the precision written."""

    value: date | datetime
    precision: Literal["date", "datetime"]
    position: int


def parse_instant(text: str) -> date | datetime | None:
    """A date or datetime when the whole text is one ISO value, else None."""
    if not _DATE.fullmatch(text):
        return None
    try:
        if "T" not in text:
            return date.fromisoformat(text)
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def parse_dates(text: str) -> tuple[DateFigure, ...]:
    """The ISO dates and datetimes in the text, in order."""
    text = without_invisible(text)
    found: list[DateFigure] = []
    for each in _DATE.finditer(text):
        value = parse_instant(each.group())
        if value is None:
            continue
        precision: Literal["date", "datetime"] = (
            "datetime" if isinstance(value, datetime) else "date"
        )
        found.append(DateFigure(value, precision, each.start()))
    return tuple(found)


def _blank_dates(text: str) -> str:
    """The text with each date replaced by spaces of the same length."""
    return _DATE.sub(lambda each: " " * len(each.group()), text)


def _is_word(char: str) -> bool:
    return char.isalpha() or char == "_"


def _is_alnum(char: str) -> bool:
    return char.isalnum() or char == "_"


def _word_before(text: str, index: int) -> str:
    """The letters and digits of the word that ends just before `index`."""
    start = index
    while start > 0 and _is_alnum(text[start - 1]):
        start -= 1
    return text[start:index]


def _fiscal_year(label: str) -> int | None:
    """The year of an `FY` label (`FY2025`, `FY25` is 2025), None for any other word."""
    fiscal = _FISCAL.fullmatch(label)
    if fiscal is None:
        return None
    digits = fiscal.group(1)
    return int(digits) if len(digits) > _YEAR_DIGITS else _CENTURY_START + int(digits)


def _exempt_join(word: str, body: str) -> tuple[bool, int | None]:
    """Whether a number that a hyphen joins to the word before it is on the closed list
    of R6: `COVID-19`, or a period label with a year (`Q3-2025`, `H1-2026`,
    `FY2025-26`), and the year that the label states, which the check must find in a
    returned date. Any other word or label (`EPS-1.23`, `Q3-99`, `A-999`) leaves a figure."""
    if (word, body) == _COVID:
        return True, None
    if _PERIOD.fullmatch(word) and not word.startswith("FY"):
        if _YEAR.fullmatch(body):
            return True, int(body)
        return False, None
    year = _fiscal_year(word)
    if year is None:
        return False, None
    following = year + 1
    if len(body) == _YEAR_DIGITS:
        return int(body) == following % _CENTURY, None
    return body == str(following), None


def _is_exempt_suffix(text: str, body_start: int, end: int, body: str) -> bool:
    """Whether the number is the start of a duration (`5-year`, a whole number of one or
    two digits) or an SEC form name (`10-K`), the two hyphen forms after a number that
    are not figures. `777-year` and `1.5-year` are figures."""
    if _DURATION.match(text, end):
        return _WHOLE_SHORT.fullmatch(body) is not None
    alone = body_start == 0 or not _is_alnum(text[body_start - 1])
    return alone and _SEC_FORM.match(text, body_start) is not None


def _currency_of(match: re.Match[str]) -> Unit | None:
    """The unit that a matched currency word or ISO code stands for, else None."""
    word = match.group("word")
    if word is not None:
        return price_unit(_WORDS[word.lower()])
    code = match.group("code")
    return price_unit(code) if code in _CODES else None


def _currency_after(text: str, end: int) -> Unit | None:
    """The currency right after the number. With a space it must be a whole word
    (`120 DKK`, `12 kr`); touching the digits it may be followed by more letters
    (`200KR`, `200SEKX`): R6."""
    found = _AFTER.match(text, end)
    if found is None:
        return None
    if found.group("gap") and found.end() < len(text) and _is_word(text[found.end()]):
        return None
    return _currency_of(found)


def _currency_before(text: str, start: int) -> Unit | None:
    """The currency right before the number: a symbol, a code or a word, touching it or
    with one space (`$5`, `$ 5`, `DKK200`, `kr. 93,90`)."""
    found = _BEFORE.search(text, 0, start)
    if found is None:
        return None
    if found.group("symbol") is not None:
        return price_unit(_SYMBOLS[found.group("symbol")])
    if (found.group("gap") or found.group("dot")) and found.start() > 0:
        if _is_word(text[found.start() - 1]):
            return None
    return _currency_of(found)


def _currency_unit(text: str, start: int, end: int) -> Unit | None:
    """The price unit of a currency touching the number, before or after, else None. The
    one reading of it: `_touches_currency` and `_unit` both use it."""
    return _currency_after(text, end) or _currency_before(text, start)


def _touches_currency(text: str, start: int, end: int) -> bool:
    """Whether a currency touches the number (`200DKK`, `DKK200`, `120 DKK`, `$ 5`,
    `kr 5`, `200KRX`). Such a number is a figure whatever exemption would apply (R6)."""
    return _currency_unit(text, start, end) is not None


def _word_around(text: str, body_start: int, end: int) -> tuple[str, str]:
    """The word that holds the number, and its letters just before the digits."""
    lo = body_start
    while lo > 0 and _is_alnum(text[lo - 1]):
        lo -= 1
    hi = end
    while hi < len(text) and _is_alnum(text[hi]):
        hi += 1
    letters = _LETTERS_END.search(text[lo:body_start])
    return text[lo:hi], letters.group() if letters else ""


def _is_identifier(text: str, body_start: int, end: int) -> bool:
    """Whether the number sits inside a word that is an exempt identifier (R6): a
    period label, an ISIN (whole), a version, or a word with letters on both sides of its
    digits. A currency touching the number is checked by the caller first."""
    word, _ = _word_around(text, body_start, end)
    return bool(
        _ISIN.fullmatch(word)
        or _PERIOD.fullmatch(word)
        or _VERSION.fullmatch(word)
        or (
            _is_word(word[0])
            and _is_word(word[-1])
            and word.isupper()
            and not word.startswith(_NAMED_CONSTANT)
        )
    )


def _read_number(body: str) -> tuple[Decimal, int, bool]:
    """The value, the decimals written and whether the grouping is well formed."""
    dots, commas = body.count("."), body.count(",")
    if dots and commas:
        decimal = "." if body.rfind(".") > body.rfind(",") else ","
        thousands = "," if decimal == "." else "."
        integer, _, fraction = body.rpartition(decimal)
        groups = integer.split(thousands)
        if decimal in integer:
            return Decimal(0), 0, False
        return _grouped(groups, fraction)
    separator = "." if dots else "," if commas else ""
    if not separator:
        return Decimal(body), 0, True
    count = body.count(separator)
    parts = body.split(separator)
    last = parts[-1]
    if count > 1 or (
        separator == ","
        and len(last) == _THOUSANDS_GROUP
        and len(parts[0]) <= _THOUSANDS_GROUP
    ):
        return _grouped(parts, "")
    return _grouped([parts[0]], last)


def _grouped(groups: list[str], fraction: str) -> tuple[Decimal, int, bool]:
    first, rest = groups[0], groups[1:]
    well_formed = 1 <= len(first) <= _THOUSANDS_GROUP and all(
        len(group) == _THOUSANDS_GROUP for group in rest
    )
    if len(groups) == 1:
        well_formed = True  # no thousands separator: any length of digits
    text = "".join(groups) + (f".{fraction}" if fraction else "")
    try:
        return Decimal(text), len(fraction), well_formed
    except InvalidOperation:
        return Decimal(0), 0, False


def _unit(text: str, start: int, end: int) -> Unit:
    if _PERCENT_AFTER.match(text, end):
        return PERCENT
    return _currency_unit(text, start, end) or PLAIN


_LEFT_BOUND = re.compile(rf"\d+(?:[.,]\d+)*(?=(?:\s?{_UNIT_WORD}(?![A-Za-z]))?\s*$)")


def _is_range_minus(text: str, at: int, body_start: int) -> bool:
    """Whether the minus at `at`, before the currency of the number, joins two bounds
    (`$90 -$95`, `DKK 90 -DKK 95`, `90 -USD 95`): a number stands to its left, with or
    without a currency, and that currency is not another one than the second bound's."""
    left = _LEFT_BOUND.search(text[:at])
    if left is None:
        return False
    unit = _currency_unit(text[:at], left.start(), left.end())
    return unit is None or unit == _currency_before(text, body_start)


def _sign_before_currency(text: str, body_start: int) -> int | None:
    """The offset of a minus that stands directly before the currency that precedes the
    number (`-$5`, `(-\u00a35)`, `-USD 5`, `-kr 5`, `-DKK5`), or None. As anywhere, a
    minus right after a letter or a digit is not a sign, and a minus after a number
    (`$90 -$95`) is the dash of a range."""
    found = _BEFORE.search(text, 0, body_start)
    if found is None or _currency_before(text, body_start) is None:
        return None
    at = found.start() - 1
    if at < 0 or text[at] not in _MINUS:
        return None
    if at > 0 and text[at - 1].isalnum():
        return None
    return None if _is_range_minus(text, at, body_start) else at


def _read_text(text: str) -> tuple[list[Figure], list[PeriodYear]]:
    clean = _blank_dates(without_invisible(text))
    found: list[Figure] = []
    periods: list[PeriodYear] = []
    for each in _NUMBER.finditer(clean):
        start, body_start, end = each.start(), each.start("body"), each.end()
        body = each.group("body")
        sign = each.group("minus")
        negative = bool(sign)
        touching = _touches_currency(clean, start, end)
        if negative and start > 0 and clean[start - 1].isalnum():
            # A hyphen after a word or a digit joins only on the closed list (`Q3-2025`,
            # `COVID-19`); after anything else (`EPS-1.23`, `100-120`) the number is a
            # figure. An en dash joins a range (`90\u201395`), never a label (`Q3\u20132025`)
            exempt, year = (
                (False, None)
                if touching or sign != "-"
                else _exempt_join(_word_before(clean, start), body)
            )
            if exempt:
                if year is not None:
                    periods.append(PeriodYear(year, body_start))
                continue
            negative = False
        # A minus that counts follows a non-word character, so only the others matter
        before = "" if negative or body_start == 0 else clean[body_start - 1]
        if (
            before
            and _is_word(before)
            and not touching
            and _is_identifier(clean, body_start, end)
        ):
            label_year = _fiscal_year(_word_around(clean, body_start, end)[0])
            if label_year is not None:
                periods.append(PeriodYear(label_year, body_start))
            continue
        if not touching and _is_exempt_suffix(clean, body_start, end, body):
            continue  # `10-K`, `5-year`
        value, decimals, well_formed = _read_number(body)
        figure_start = start if negative else body_start
        unit_start = figure_start
        lead = None if negative else _sign_before_currency(clean, body_start)
        if lead is not None:
            negative, figure_start = True, lead
        found.append(
            Figure(
                -value if negative else value,
                decimals,
                _unit(clean, unit_start, end),
                figure_start,
                end,
                well_formed,
            )
        )
    return found, periods


def parse_figures(text: str) -> tuple[Figure, ...]:
    """The numbers in the text, in order. Dates and labels are not numbers."""
    return tuple(_read_text(text)[0])


def parse_period_years(text: str) -> tuple[PeriodYear, ...]:
    """The years inside period labels (`Q3-2025`, `FY2025`, `FY25-26`), in order. They
    are exempt from the figure rule only when a returned date has that year."""
    return tuple(_read_text(text)[1])


KRONA_UNIT = price_unit(KRONA)


def _unit_matches(written: Unit, evidence: Unit) -> bool:
    if written == evidence:
        return True
    if written == KRONA_UNIT:
        return is_price(evidence) and evidence[len(_PRICE) :] in _KRONER
    # A bare number cannot say whether it counts things or is a plain value
    return written == PLAIN and evidence == COUNT


def matches(figure: Figure, value: Decimal, unit: Unit) -> bool:
    """Whether the written figure is the tool value under the rule of REQ-008."""
    if not figure.valid or not _unit_matches(figure.unit, unit):
        return False
    exponent = value.as_tuple().exponent
    shown = -exponent if isinstance(exponent, int) and exponent < 0 else 0
    if figure.decimals > shown:
        return False
    step = Decimal(1).scaleb(-figure.decimals)
    return value.quantize(step, rounding=ROUND_HALF_UP) == figure.value
