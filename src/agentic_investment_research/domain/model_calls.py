"""The outcome of a model call and its cost (spec 023, data-model.md).

Plain values and pure functions on `Decimal`: no I/O, no clock, no float, no logging.
A missing price or rate never becomes a zero cost: `call_cost` raises instead.
"""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Context, Decimal
from enum import StrEnum

# Sums and products stay exact up to this many digits; a quotient rounds once
_EXACT_DIGITS = 60  # not a setting: far more than any price and token count need
_QUOTIENT_DIGITS = 34  # not a setting: the precision of IEEE decimal128
_CONTEXT = Context(prec=_EXACT_DIGITS, rounding=ROUND_HALF_EVEN)
_INVERSE = Context(prec=_QUOTIENT_DIGITS, rounding=ROUND_HALF_EVEN)
_PER_MILLION = 6  # not a setting: prices are per million tokens, by definition


class ModelOutcome(StrEnum):
    COMPLETED = "completed"
    BLOCKED_INPUT = "blocked_input"
    FILTERED_OUTPUT = "filtered_output"
    REFUSED = "refused"
    INCOMPLETE = "incomplete"
    FAILED = "failed"
    BUDGET_REACHED = "budget_reached"


class SafetyOutcome(StrEnum):
    PASSED = "passed"
    ANNOTATED = "annotated"
    BLOCKED_INPUT = "blocked_input"
    FILTERED_OUTPUT = "filtered_output"


class FailureReason(StrEnum):
    """Why a call ended `failed`. Set only with that outcome."""

    TIMEOUT = "timeout"
    RATE_LIMIT = "rate_limit"
    SERVICE_ERROR = "service_error"
    SIGN_IN = "sign_in"
    PERMISSION = "permission"
    BAD_REQUEST = "bad_request"
    UNREADABLE_ANSWER = "unreadable_answer"
    NO_RATE = "no_rate"
    NO_PRICE = "no_price"
    UNREACHABLE = "unreachable"
    REDIRECTED = "redirected"


@dataclass(frozen=True)
class TokenUsage:
    """Whole numbers of tokens. `output_tokens` already holds the reasoning tokens, so
    they are never added again; `reasoning_tokens` is a detail."""

    input_tokens: int
    output_tokens: int
    reasoning_tokens: int | None = None  # None when the service did not say

    def __post_init__(self) -> None:
        counts = [self.input_tokens, self.output_tokens]
        if self.reasoning_tokens is not None:
            counts.append(self.reasoning_tokens)
        for value in counts:
            if type(value) is not int or value < 0:
                raise ValueError("token counts must be whole numbers, 0 or more")


@dataclass(frozen=True)
class TokenPrice:
    """Price per million tokens, in the price currency."""

    input: Decimal
    output: Decimal


@dataclass(frozen=True)
class FxQuote:
    """A rate from the price currency to the budget currency, and where it came from."""

    rate: Decimal
    as_of: date
    source: str
    inverted: bool = False


@dataclass(frozen=True)
class CallCost:
    amount: Decimal  # in the budget currency
    price_currency: str
    budget_currency: str
    fx: FxQuote | None  # None when the currencies are equal


def inverse_quote(stored: FxQuote) -> FxQuote:
    """The rate of the opposite pair: one over the stored rate, rounded once."""
    if stored.rate <= 0:
        raise ValueError("a rate must be above 0")
    return FxQuote(
        rate=_INVERSE.divide(Decimal(1), stored.rate),
        as_of=stored.as_of,
        source=stored.source,
        inverted=not stored.inverted,
    )


def call_cost(
    usage: TokenUsage,
    price: TokenPrice,
    price_currency: str,
    budget_currency: str,
    fx: FxQuote | None,
) -> CallCost:
    """`(input x input price + output x output price) / 1,000,000 x rate`.

    The rate is exactly 1 for equal currencies. It is required for different ones, so
    that a missing rate can never become a cost of zero.
    """
    if price_currency == budget_currency:
        factor = Decimal(1)
        used = None
    elif fx is None:
        raise ValueError("a rate is needed when the currencies differ")
    elif fx.rate <= 0:
        raise ValueError("a rate must be above 0")
    else:
        factor = fx.rate
        used = fx
    priced = _CONTEXT.add(
        _CONTEXT.multiply(Decimal(usage.input_tokens), price.input),
        _CONTEXT.multiply(Decimal(usage.output_tokens), price.output),
    )
    amount = _CONTEXT.multiply(priced.scaleb(-_PER_MILLION, _CONTEXT), factor)
    return CallCost(amount, price_currency, budget_currency, used)
