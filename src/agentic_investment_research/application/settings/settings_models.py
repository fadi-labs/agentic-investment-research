"""Types and models of the settings. The only module that may name their values.

No setting has a default here: defaults live only in `config/`. Error messages say
what is expected and never contain the rejected value.
"""

import re
from collections.abc import Callable, Iterable, Sequence
from datetime import date
from decimal import Decimal
from ipaddress import AddressValueError, IPv4Address, IPv6Address
from typing import Annotated, Literal, LiteralString, TypeVar, get_args
from urllib.parse import urlsplit
from zoneinfo import available_timezones

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SecretStr,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic.fields import FieldInfo
from pydantic_core import PydanticCustomError

from agentic_investment_research.domain.market.price_routing import HOLDINGS_EXPORT
from agentic_investment_research.domain.market.structure import StructureParameters
from agentic_investment_research.domain.market.technicals import IndicatorSpec, needs
from agentic_investment_research.domain.portfolio.instruments import (
    BROAD_ETF,
    ETF,
    NARROW_ETF,
    STOCK,
    has_isin_form,
    isin_is_valid,
    match_text,
)


def _number(
    accepts: Callable[[Decimal], bool],
    expected: str,
    *,
    nullable: bool = False,
    whole: bool = False,
) -> BeforeValidator:
    """Check an exact number, or state the full accepted range.

    It becomes a `Decimal`, or stays an `int` if only whole numbers are accepted.
    """

    def validate(value: object) -> Decimal | int | None:
        if value is None and nullable:
            return None
        accepted = int if whole else int | Decimal
        if isinstance(value, accepted) and not isinstance(value, bool):
            number = Decimal(value)
            if number.is_finite() and accepts(number):
                return value if whole else number
        raise PydanticCustomError("number", "{expected}", {"expected": expected})

    return BeforeValidator(validate)


def _text(
    pattern: str, error: LiteralString, expected: LiteralString
) -> AfterValidator:
    """Check that the whole text matches the pattern."""

    def validate(value: str) -> str:
        if not re.fullmatch(pattern, value):
            raise PydanticCustomError(error, expected)
        return value

    return AfterValidator(validate)


def _timezone(value: str) -> str:
    if value not in available_timezones():
        raise PydanticCustomError(
            "timezone", "must be a timezone name such as Europe/Copenhagen"
        )
    return value


def _without_repeats[T](value: list[T]) -> list[T]:
    if len(set(value)) < len(value):
        raise PydanticCustomError("duplicate", "must not repeat an entry")
    return value


def _only(accepted: bool) -> AfterValidator:
    """Accept one boolean. `Literal` would also accept 0 or 1."""

    def validate(value: bool) -> bool:
        if value is not accepted:
            raise PydanticCustomError(
                "only", "must be {accepted}", {"accepted": str(accepted).lower()}
            )
        return value

    return AfterValidator(validate)


def _isin(value: str) -> str:
    if not isin_is_valid(value):
        raise PydanticCustomError("isin", "must be an ISIN with a valid check digit")
    return value


def _etf_kind_is_for_an_etf(value: str | None, info: ValidationInfo) -> str | None:
    """An ETF has a kind and a stock has none."""
    if value is not None and info.data.get("type") == STOCK:
        raise PydanticCustomError("etf_kind", "must not be set with type stock")
    return value


def _not_a_type_key(value: list[str]) -> list[str]:
    """A tag may not be named like a sleeve rule's type key, so the steps never mix."""
    if {STOCK, BROAD_ETF, NARROW_ETF} & set(value):
        raise PydanticCustomError(
            "reserved_tag", "must not use the names stock, broad_etf or narrow_etf"
        )
    return value


def _currency_code(value: str) -> str:
    if not (
        len(value) == 3 and value.isascii() and value.isalpha() and value.isupper()
    ):
        raise PydanticCustomError("currency_code", "must be three capital letters")
    return value


Weight = Annotated[
    Decimal, _number(lambda n: 0 <= n <= 1, "must be a number from 0 to 1")
]
WeightOrNull = Annotated[
    Decimal | None,
    _number(
        lambda n: 0 <= n <= 1, "must be a number from 0 to 1, or null", nullable=True
    ),
]
Threshold = Annotated[
    Decimal, _number(lambda n: 0 < n <= 1, "must be a number above 0, up to 1")
]
ThresholdOrNull = Annotated[
    Decimal | None,
    _number(
        lambda n: 0 < n <= 1,
        "must be a number above 0, up to 1, or null",
        nullable=True,
    ),
]
Percent = Annotated[
    Decimal, _number(lambda n: 0 <= n <= 100, "must be a number from 0 to 100")
]
Money = Annotated[Decimal, _number(lambda n: n >= 0, "must be a number, 0 or more")]
CurrencyCode = Annotated[str, AfterValidator(_currency_code)]
Text = Annotated[str, Field(min_length=1)]
Count = Annotated[int, Field(ge=0)]
Seconds = Annotated[Decimal, _number(lambda n: n > 0, "must be a number above 0")]
RetryCount = Annotated[
    int,
    _number(lambda n: 0 <= n <= 10, "must be a whole number from 0 to 10", whole=True),
]
Positive = Annotated[int, Field(ge=1)]
TwoOrMore = Annotated[int, Field(ge=2)]
Market = Annotated[
    str, _text("[A-Z0-9]{4}", "market", "must be four capital letters or digits")
]
RoutingKey = Annotated[
    str,
    _text("[A-Z0-9]{4}|fallback", "market", "must be a market or fallback"),
]
Isin = Annotated[str, AfterValidator(_isin)]


def _iso_date(value: object) -> date:
    """A date written `YYYY-MM-DD`. The YAML loader keeps dates as text."""
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise PydanticCustomError("iso_date", "must be a date as YYYY-MM-DD")


Day = date  # a field named `date` hides the type inside its class
IsoDate = Annotated[Day, BeforeValidator(_iso_date)]
Fraction = Annotated[
    Decimal,
    _number(lambda n: 0 < n < 1, "must be a number above 0 and below 1"),
]
# A provider's own symbol for an instrument, such as SYN.CO
ProviderSymbol = Annotated[
    str,
    _text(
        r"[A-Za-z0-9.\-_:/]{1,40}",
        "provider_symbol",
        "must be 1 to 40 letters, digits or . - _ : /",
    ),
]
# Every price provider by name. A new one is added here, as two fields of
# `ProvidersSettings`, and in `infrastructure/market_data/registry.py`
PriceProviderName = Literal["twelvedata", "eodhd", "massive"]
PRICE_PROVIDERS: tuple[PriceProviderName, ...] = get_args(PriceProviderName)
Timezone = Annotated[str, AfterValidator(_timezone)]
OnlyTrue = Annotated[bool, _only(True)]
OnlyFalse = Annotated[bool, _only(False)]
T = TypeVar("T")
UniqueOrEmpty = Annotated[list[T], AfterValidator(_without_repeats)]
Tags = Annotated[UniqueOrEmpty[Text], AfterValidator(_not_a_type_key)]
InstrumentType = Literal["stock", "etf"]
# After `type`, which its check needs
EtfKind = Annotated[
    Literal["broad", "narrow"] | None, AfterValidator(_etf_kind_is_for_an_etf)
]
Unique = Annotated[list[T], Field(min_length=1), AfterValidator(_without_repeats)]
# A secret, or a value that identifies the investor's Azure or database setup. Fields of this type
# are None when not set, and only a variable can set them.
EnvironmentOnly = SecretStr | None
Sleeve = Literal["core", "core_stock", "opportunity"]
DropBasis = Literal["purchase_price", "recent_high"]


class SettingsModel(BaseModel):
    model_config = ConfigDict(
        frozen=True, strict=True, extra="forbid", hide_input_in_errors=True
    )


def _conflict(
    at: Iterable[str], message: LiteralString, other: str
) -> PydanticCustomError:
    """A rule between settings is broken. The paths are relative to the area."""
    return PydanticCustomError("conflict", message, {"at": list(at), "other": other})


class AccountSettings(SettingsModel):
    id: Text
    broker: Text
    type: Text
    label: Text


class PortfolioSettings(SettingsModel):
    currencies: list[CurrencyCode]
    base_currency: CurrencyCode  # after `currencies`, which its check needs
    accounts: list[AccountSettings]
    sleeve_rules: dict[str, Sleeve]

    @field_validator("sleeve_rules")
    @classmethod
    def _isin_keys_pass_the_check_digit(cls, value: dict[str, str]) -> dict[str, str]:
        # A key in the form of an ISIN names an instrument, so a typo must not pass
        # for a tag. The message cannot show the key
        if any(has_isin_form(key) and not isin_is_valid(key) for key in value):
            raise PydanticCustomError(
                "sleeve_rule_isin",
                "must not hold a key that looks like an ISIN with a wrong check digit",
            )
        return value

    @field_validator("currencies")
    @classmethod
    def _unique_currencies(cls, value: list[str]) -> list[str]:
        if len(set(value)) < len(value):
            raise PydanticCustomError("duplicate", "must not repeat a currency")
        return value

    @field_validator("base_currency")
    @classmethod
    def _base_currency_is_listed(cls, value: str, info: ValidationInfo) -> str:
        # `currencies` is absent if it is invalid itself
        if value not in info.data.get("currencies", [value]):
            raise _conflict(["base_currency"], "must be one of {other}", "currencies")
        return value

    @field_validator("accounts")
    @classmethod
    def _unique_account_ids(cls, value: list[AccountSettings]) -> list[AccountSettings]:
        if len(value) != 1:
            raise PydanticCustomError("one_account", "must have exactly one account")
        if len({account.id for account in value}) < len(value):
            raise PydanticCustomError("duplicate", "must not repeat an id")
        # Several accounts per broker are not supported yet (decision-log row 8)
        if len({account.broker for account in value}) < len(value):
            raise PydanticCustomError("duplicate", "must not repeat a broker")
        return value


class ReviewDropBasis(SettingsModel):
    core: DropBasis
    core_stock: DropBasis
    opportunity: DropBasis


class PolicySettings(SettingsModel):
    max_single_stock_weight: Weight
    max_broad_etf_weight: WeightOrNull
    max_narrow_etf_weight: Weight
    opportunity_sleeve_cap: Weight
    opportunity_sleeve_mode: Literal["paper", "live"]
    review_drop_threshold: Threshold
    review_drop_basis: ReviewDropBasis
    max_data_age_trading_days: Count
    min_sources_per_material_claim: Annotated[int, Field(ge=1)]
    max_critic_rounds: Count
    limit_scope: Literal["new_positions", "all_positions"]


class BudgetSettings(SettingsModel):
    currency: CurrencyCode
    model_monthly_cap: Money
    model_monthly_warn_at: Money  # after `model_monthly_cap`, which its check needs
    data_monthly_cap: Money
    live_eval_monthly_runs: Count
    on_cap_reached: Literal["rules_only_report"]
    alert_recipient: EnvironmentOnly = None  # e-mail address of the budget alert

    @field_validator("model_monthly_warn_at")
    @classmethod
    def _warning_is_not_above_cap(cls, value: Decimal, info: ValidationInfo) -> Decimal:
        # `model_monthly_cap` is absent if it is invalid itself
        if value > info.data.get("model_monthly_cap", value):
            raise _conflict(
                ["model_monthly_warn_at"],
                "must not be above {other}",
                "model_monthly_cap",
            )
        return value


class BenchmarkSettings(SettingsModel):
    """A market's benchmark: an instrument, which may be listed on another exchange."""

    name: Text
    isin: Isin
    exchange: Market
    currency: CurrencyCode
    type: InstrumentType | None = None
    etf_kind: EtfKind = None
    sector: Text | None = None
    country: Text | None = None


class MarketsSettings(SettingsModel):
    research_markets: Unique[Market]
    tracked_only_markets: UniqueOrEmpty[Market]
    instrument_types: Unique[Literal["stock", "etf"]]
    # After the market lists, which their checks need
    exchange_calendars: dict[Market, Text]
    timezone: Timezone
    benchmark_per_market: dict[Market, BenchmarkSettings | None]

    @field_validator("tracked_only_markets")
    @classmethod
    def _market_is_in_one_list(
        cls, value: list[str], info: ValidationInfo
    ) -> list[str]:
        if not set(value).isdisjoint(info.data.get("research_markets", [])):
            raise _conflict(
                ["tracked_only_markets"],
                "must not contain a market in {other}",
                "research_markets",
            )
        return value

    @field_validator("exchange_calendars")
    @classmethod
    def _every_market_has_a_calendar(
        cls, value: dict[str, str], info: ValidationInfo
    ) -> dict[str, str]:
        for markets in ("research_markets", "tracked_only_markets"):
            if not value.keys() >= set(info.data.get(markets, [])):
                raise _conflict(
                    ["exchange_calendars"],
                    "must have a calendar for every market in {other}",
                    markets,
                )
        return value

    @field_validator("benchmark_per_market")
    @classmethod
    def _every_research_market_has_an_entry(
        cls, value: dict[str, BenchmarkSettings | None], info: ValidationInfo
    ) -> dict[str, BenchmarkSettings | None]:
        if not value.keys() >= set(info.data.get("research_markets", [])):
            raise _conflict(
                ["benchmark_per_market"],
                "must have an entry for every market in {other}",
                "research_markets",
            )
        return value


class InstrumentSettings(SettingsModel):
    name: Text
    isin: Isin
    exchange: Market
    currency: CurrencyCode
    tags: Tags
    # What the investor says it is. Unset stays unknown, never guessed
    type: InstrumentType | None = None
    etf_kind: EtfKind = None
    sector: Text | None = None
    country: Text | None = None
    # For filings and news; a ticker from a broker file wins
    ticker: Text | None = None


class WatchlistSettings(SettingsModel):
    max_size: Positive
    instruments: list[InstrumentSettings]  # after `max_size`, which its check needs

    @field_validator("instruments")
    @classmethod
    def _unique_and_not_too_long(
        cls, value: list[InstrumentSettings], info: ValidationInfo
    ) -> list[InstrumentSettings]:
        if len({(i.isin, i.exchange, i.currency) for i in value}) < len(value):
            raise PydanticCustomError(
                "duplicate",
                "must not repeat a combination of isin, exchange and currency",
            )
        if len(value) > info.data.get("max_size", len(value)):
            raise _conflict(
                ["instruments"], "must not be longer than {other}", "max_size"
            )
        return value


class OverrideMatch(SettingsModel):
    """What an override matches: exactly one of a name, a ticker or an ISIN."""

    name: Text | None = None
    ticker: Text | None = None
    isin: Isin | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> "OverrideMatch":
        given = [v for v in (self.name, self.ticker, self.isin) if v is not None]
        if len(given) != 1:
            raise PydanticCustomError(
                "match", "must have exactly one of name, ticker and isin"
            )
        return self


class InstrumentOverride(SettingsModel):
    match: OverrideMatch
    isin: Isin | None = None
    exchange: Market | None = None
    currency: CurrencyCode | None = None  # for a transaction without a price currency
    type: InstrumentType | None = None
    etf_kind: EtfKind = None
    sector: Text | None = None
    country: Text | None = None
    tags: Tags | None = None
    # The symbol that each price provider knows the instrument by
    symbols: dict[PriceProviderName, ProviderSymbol] | None = None

    @field_validator("symbols")
    @classmethod
    def _symbols_are_not_empty(
        cls, value: dict[str, str] | None
    ) -> dict[str, str] | None:
        if value is not None and not value:
            raise PydanticCustomError("symbols", "must have at least one entry")
        return value

    @model_validator(mode="after")
    def _sets_something(self) -> "InstrumentOverride":
        settings = (
            self.isin,
            self.exchange,
            self.currency,
            self.type,
            self.etf_kind,
            self.sector,
            self.country,
            self.tags,
            self.symbols,
        )
        if all(value is None for value in settings):
            raise PydanticCustomError(
                "nothing_to_set",
                "must set at least one of isin, exchange, currency, type, etf_kind, "
                "sector, country, tags and symbols",
            )
        return self

    def match_key(self) -> tuple[str, str]:
        """The field matched and its value, as matching text for names and tickers."""
        match = self.match
        if match.name is not None:
            return "name", match_text(match.name)
        if match.ticker is not None:
            return "ticker", match_text(match.ticker)
        assert match.isin is not None
        return "isin", match.isin


class InstrumentOverridesSettings(SettingsModel):
    instruments: list[InstrumentOverride]

    @field_validator("instruments")
    @classmethod
    def _one_entry_per_match(
        cls, value: list[InstrumentOverride]
    ) -> list[InstrumentOverride]:
        if len({entry.match_key() for entry in value}) < len(value):
            raise PydanticCustomError("duplicate", "must not repeat a match")
        return value


class CostAllocationEntry(SettingsModel):
    """The fraction of the original line's cost that goes to the shares of one split
    with redemption (spec 015, REQ-010)."""

    isin: Isin  # the redemption shares
    original_isin: Isin  # the line whose cost is split
    date: IsoDate  # the trade date the redemption shares came in
    cost_fraction: Fraction

    @field_validator("original_isin")
    @classmethod
    def _isins_differ(cls, value: str, info: ValidationInfo) -> str:
        if value == info.data.get("isin"):
            raise PydanticCustomError("same_isin", "must differ from isin")
        return value

    def event(self) -> tuple[str, str, Day]:
        return self.isin, self.original_isin, self.date


class CostAllocationsSettings(SettingsModel):
    entries: list[CostAllocationEntry]

    @field_validator("entries")
    @classmethod
    def _one_entry_per_event(
        cls, value: list[CostAllocationEntry]
    ) -> list[CostAllocationEntry]:
        if len({entry.event() for entry in value}) < len(value):
            raise PydanticCustomError("duplicate", "must not repeat an event")
        return value


def _hash_key(value: SecretStr) -> SecretStr:
    """Refuse a key short enough to guess, which would let account numbers be found."""
    if len(value.get_secret_value()) < 32:  # not a setting: the least for a key
        raise PydanticCustomError("hash_key", "must be at least 32 characters")
    return value


_LABEL_MAX = 80  # not a setting: the longest label of a lookup link
_LINKS_MAX = 20  # not a setting: the most lookup links


def _link_label(value: str) -> str:
    if not 1 <= len(value) <= _LABEL_MAX or not value.isprintable():
        raise PydanticCustomError(
            "link_label", "must be 1 to 80 characters of plain text"
        )
    return value


def _https_address(value: str) -> str:
    """An absolute `https` address with a host, without a user name or password."""
    expected = PydanticCustomError("link_url", "must be an absolute https address")
    if not value.isascii() or not value.isprintable() or " " in value:
        raise expected
    try:
        parts = urlsplit(value)
        host = parts.hostname
    except ValueError:
        raise expected from None
    if parts.scheme != "https" or not host or "@" in parts.netloc:
        raise expected
    return value


def _few_links(value: list["LookupLink"]) -> list["LookupLink"]:
    if len(value) > _LINKS_MAX:
        raise PydanticCustomError("links", "must have at most 20 entries")
    return value


class LookupLink(SettingsModel):
    """Where to look up an ISIN or an exchange. Public: it may be shown."""

    label: Annotated[str, AfterValidator(_link_label)]
    url: Annotated[str, AfterValidator(_https_address)]


class BrokersSettings(SettingsModel):
    enabled: list[Text]
    mappings_folder: Text
    import_folder: Text
    processed_folder: Text
    failed_folder: Text
    max_file_mb: Positive
    stale_after_days: Positive
    lookup_links: Annotated[list[LookupLink], AfterValidator(_few_links)]
    # The key of the hash that replaces account numbers on import
    account_hash_key: Annotated[SecretStr, AfterValidator(_hash_key)] | None = None

    @field_validator("enabled")
    @classmethod
    def _exactly_one_enabled(cls, value: list[str]) -> list[str]:
        if len(value) != 1:
            raise PydanticCustomError("one_broker", "must have exactly one broker")
        return value


def _routing_is_a_list(value: object) -> object:
    """The old form was one name per market."""
    if isinstance(value, str):
        raise PydanticCustomError(
            "routing_form", "must be a list such as [eodhd], not a single name"
        )
    return value


def _routing_list(value: list[str]) -> list[str]:
    known = (*PRICE_PROVIDERS, HOLDINGS_EXPORT)
    if any(name not in known for name in value):
        # No value in the message, and the market stays in the path
        raise PydanticCustomError(
            "routing_unknown",
            "must list only {known}",
            {"known": ", ".join(known)},
        )
    if not value:
        raise PydanticCustomError("routing_empty", "must have at least one entry")
    if len(set(value)) < len(value):
        raise PydanticCustomError("routing_repeat", "must not repeat a provider")
    if HOLDINGS_EXPORT in value[:-1]:
        raise PydanticCustomError(
            "routing_last", "must have holdings_export only as its last entry"
        )
    return value


RoutingList = Annotated[
    list[str],
    BeforeValidator(_routing_is_a_list),
    AfterValidator(_routing_list),
]


class PricesSettings(SettingsModel):
    # Market or `fallback` to the providers asked in turn for it
    routing: dict[RoutingKey, RoutingList]
    # The most a run waits in total for per-second and per-minute limits
    max_wait_seconds: Count
    # A split list of a source that cannot signal a split is used only when retrieved
    # less than this many days before the last date the instrument is valued (spec 034)
    split_list_max_age_days: Positive

    @field_validator("routing")
    @classmethod
    def _has_fallback(cls, value: dict[str, list[str]]) -> dict[str, list[str]]:
        if "fallback" not in value:
            raise PydanticCustomError("no_fallback", "must have an entry for fallback")
        return value


FilingsProviderName = Literal["sec_edgar"]


class FilingsSettings(SettingsModel):
    us: FilingsProviderName


# Every announcements and news adapter by name, once (spec 025). The names that
# `evidence.enabled_providers` may hold are derived from these two lists
AnnouncementsProviderName = Literal["nasdaq_nordic_rss"]
NewsProviderName = Literal["finnhub"]
FeedProviderName = Literal[AnnouncementsProviderName, NewsProviderName]
FEED_PROVIDERS: tuple[FeedProviderName, ...] = get_args(FeedProviderName)


class AnnouncementsSettings(SettingsModel):
    dk: AnnouncementsProviderName


class RateLimit(SettingsModel):
    requests: Positive
    per: Literal["second", "minute", "day"]


class ProviderSettings(SettingsModel):
    rate_limit: RateLimit
    timeout_seconds: Positive
    max_retries: RetryCount


class CacheTtl(SettingsModel):
    prices_hours: Positive
    reference_data_days: Positive


class ProvidersSettings(SettingsModel):
    prices: PricesSettings
    fx: Literal["frankfurter"]
    # The calendar that decides when a new rate is due: ECB, or a market calendar name
    fx_calendar: Text
    filings: FilingsSettings
    announcements: AnnouncementsSettings
    news: NewsProviderName
    twelvedata: ProviderSettings
    eodhd: ProviderSettings
    massive: ProviderSettings
    frankfurter: ProviderSettings
    sec_edgar: ProviderSettings
    nasdaq_nordic_rss: ProviderSettings
    finnhub: ProviderSettings
    cache_ttl: CacheTtl
    twelvedata_api_key: EnvironmentOnly = None
    eodhd_api_key: EnvironmentOnly = None
    massive_api_key: EnvironmentOnly = None
    finnhub_api_key: EnvironmentOnly = None
    # Spec 024: the contact that the SEC requires in the User-Agent of every request
    sec_edgar_contact: EnvironmentOnly = None

    def contact_of(self, provider: str) -> str | None:
        """The contact of a provider that needs one, from its `<name>_contact` setting:
        the text without surrounding space, or none if it is unset or blank."""
        secret = getattr(self, f"{provider}_contact", None)
        text = None if secret is None else secret.get_secret_value().strip()
        return text or None


class TokenPrices(SettingsModel):
    input: Money
    output: Money


class AgentSettings(SettingsModel):
    model: Text
    max_output_tokens: Positive
    reasoning_effort: Literal["minimal", "low", "medium", "high"] | None
    timeout_seconds: Positive
    max_tool_calls: Count


class AgentsSettings(SettingsModel):
    triage: AgentSettings
    research: AgentSettings
    critic: AgentSettings
    portfolio_assessor: AgentSettings


class ModelRunSettings(SettingsModel):
    max_research_items: Positive


class StructuredOutput(SettingsModel):
    strict: bool


class AuthSettings(SettingsModel):
    disable_local_auth: bool
    mode: Literal["entra", "api_key"]  # after `disable_local_auth`, for its check
    credential_chain: Unique[Literal["environment", "azure_cli"]]
    token_scope: Literal["https://ai.azure.com/.default"]
    role: Literal["Cognitive Services User"]

    @field_validator("mode")
    @classmethod
    def _api_key_needs_local_auth(cls, value: str, info: ValidationInfo) -> str:
        if value == "api_key" and info.data.get("disable_local_auth"):
            raise _conflict(
                ["auth.mode"],
                "must not be api_key while {other} is true",
                "auth.disable_local_auth",
            )
        return value


FOUNDRY_ENDPOINT = re.compile(
    r"https://[A-Za-z0-9-]+[.]openai[.]azure[.]com/openai/v1/"
)


def _azure_endpoint(value: SecretStr) -> SecretStr:
    """Refuse other endpoints, which prompts must never reach."""
    if not FOUNDRY_ENDPOINT.fullmatch(value.get_secret_value()):
        raise PydanticCustomError(
            "endpoint", "must be https://<resource>.openai.azure.com/openai/v1/"
        )
    return value


class ModelsSettings(SettingsModel):
    deployment_type: Literal["global_standard", "eu_data_zone"]
    resource_region: Literal["swedencentral", "francecentral"]
    prices_per_million_tokens: dict[Text, TokenPrices]
    price_currency: CurrencyCode
    deployment_capacity: Positive  # thousands of tokens per minute, for each deployment
    agents: AgentsSettings  # after the prices, which its check needs
    run: ModelRunSettings
    api: Literal["responses", "chat_completions"]
    store_responses: OnlyFalse
    structured_output: StructuredOutput
    auth: AuthSettings
    max_retries: RetryCount  # of a transient failure; a call sends one request more
    retry_backoff_seconds: Seconds  # the first wait, doubled for each retry
    token_check_timeout_seconds: Seconds  # the limit of the token step of `health`
    endpoint: Annotated[SecretStr, AfterValidator(_azure_endpoint)] | None = None
    client_id: EnvironmentOnly = None
    tenant_id: EnvironmentOnly = None
    certificate_path: EnvironmentOnly = None
    # The Azure side that infra/foundry/setup.py changes. Only the setup needs them
    subscription_id: EnvironmentOnly = None
    resource_group: EnvironmentOnly = None
    resource_name: EnvironmentOnly = None
    project_name: EnvironmentOnly = None

    @field_validator("agents")
    @classmethod
    def _every_model_has_a_price(
        cls, value: AgentsSettings, info: ValidationInfo
    ) -> AgentsSettings:
        prices = info.data.get("prices_per_million_tokens")
        # Without a price, the cost would not count towards the cap
        missing = [
            f"agents.{name}.model"
            for name, agent in value
            if prices is not None and agent.model not in prices
        ]
        if missing:
            raise _conflict(
                missing, "must have a price in {other}", "prices_per_million_tokens"
            )
        return value


class JudgeSettings(SettingsModel):
    model: Text


AgentEvaluators = UniqueOrEmpty[
    Literal["intent_resolution", "task_adherence", "tool_call_accuracy"]
]


class AgentEvaluatorsSettings(SettingsModel):
    research: AgentEvaluators
    portfolio_assessor: AgentEvaluators
    triage: AgentEvaluators
    critic: AgentEvaluators


Score = Annotated[
    Decimal, _number(lambda n: 1 <= n <= 5, "must be a number from 1 to 5")
]


class EvaluationThresholds(SettingsModel):
    groundedness: Score
    relevance: Score
    coherence: Score
    intent_resolution: Score
    tool_call_accuracy: Score


class EvaluationSettings(SettingsModel):
    judge: JudgeSettings
    evaluators: Unique[Literal["groundedness", "relevance", "coherence", "rubric"]]
    agent_evaluators: AgentEvaluatorsSettings
    thresholds: EvaluationThresholds
    rubric_path: Text
    log_to_foundry: bool
    golden_set_path: Text
    smoke_subset_size: Positive
    regression_tolerance_pp: Percent
    judge_min_agreement: Weight
    github_repository: EnvironmentOnly = None  # owner/name, runs live-evals


class ContentFilters(SettingsModel):
    severity: Literal["medium", "low"]


class PromptShields(SettingsModel):
    user_prompt_attack: Literal["block"]
    document_attack: Literal["block"]
    spotlighting: bool


class GuardrailsSettings(SettingsModel):
    guardrail_name: Text
    content_filters: ContentFilters
    prompt_shields: PromptShields
    evidence_as_documents: OnlyTrue
    on_input_blocked: Literal["skip_item"]
    on_output_filtered: Literal["insufficient_evidence"]
    retry_on_block: OnlyFalse


class ShareWithModels(SettingsModel):
    """Can only narrow the allowlist in docs/brd/09-data-sent-to-models.md."""

    purchase_price_per_share: bool
    unrealised_gain_pct: bool
    days_held: bool
    weights: bool


class PrivacySettings(SettingsModel):
    share_with_models: ShareWithModels


class Macd(SettingsModel):
    fast: Positive
    slow: Positive  # after `fast`, which its check needs
    signal: Positive

    @field_validator("slow")
    @classmethod
    def _slow_is_above_fast(cls, value: int, info: ValidationInfo) -> int:
        if value <= info.data.get("fast", 0):
            raise _conflict(
                ["indicators.macd.slow"],
                "must be above {other}",
                "indicators.macd.fast",
            )
        return value


class Period(SettingsModel):
    period: Positive


class RelativeStrength(SettingsModel):
    lookback_days: Positive


class Indicators(SettingsModel):
    sma: Unique[Positive]
    ema: Unique[Positive]
    macd: Macd
    rsi: Period
    atr: Period
    range_52w: bool
    volume_ratio: Period
    relative_strength: RelativeStrength


AppliesTo = Literal["holdings", "watchlist", "all"]


class CloseBelowSma(SettingsModel):
    enabled: bool
    period: Positive
    applies_to: AppliesTo


class RsiExtreme(SettingsModel):
    enabled: bool
    oversold: Percent
    overbought: Percent  # after `oversold`, which its check needs
    applies_to: AppliesTo

    @field_validator("overbought")
    @classmethod
    def _overbought_is_above_oversold(
        cls, value: Decimal, info: ValidationInfo
    ) -> Decimal:
        if "oversold" in info.data and value <= info.data["oversold"]:
            raise _conflict(
                ["triggers.rsi_extreme.overbought"],
                "must be above {other}",
                "triggers.rsi_extreme.oversold",
            )
        return value


class Triggers(SettingsModel):
    close_below_sma: CloseBelowSma
    rsi_extreme: RsiExtreme


AboveZero = Annotated[Decimal, _number(lambda n: n > 0, "must be a number above 0")]


class PaperTrade(SettingsModel):
    stop_atr_multiple: AboveZero
    target_atr_multiple: AboveZero


AtLeastZero = Annotated[
    Decimal, _number(lambda n: n >= 0, "must be a number, 0 or more")
]


class SwingSettings(SettingsModel):
    left_bars: Positive
    right_bars: Positive
    equal_tolerance_pct: AtLeastZero


class StateSettings(SettingsModel):
    swing_comparisons: Positive


class RangeSettings(SettingsModel):
    min_touches: TwoOrMore
    min_width_pct: AtLeastZero


class StrongZoneSettings(SettingsModel):
    """What makes a zone strong (spec 021 REQ-008, replaced by spec 032 REQ-002)."""

    min_touches: TwoOrMore
    max_age_sessions: Positive
    min_gap_sessions: Positive
    break_margin_pct: AtLeastZero
    rejection_sessions: Positive
    rejection_min_atr: AboveZero
    atr_sessions: Positive


class ZoneSettings(SettingsModel):
    width_pct: AtLeastZero
    min_touches: TwoOrMore
    strong: StrongZoneSettings


class StructureSettings(SettingsModel):
    """The definitions of market structure (spec 021, REQ-002). The rules between
    these keys are checked by `TechnicalsSettings`, which also has `history_days`."""

    min_sessions: Positive
    swing: SwingSettings
    state: StateSettings
    range: RangeSettings
    zones: ZoneSettings

    def parameters(self) -> StructureParameters:
        return StructureParameters(
            min_sessions=self.min_sessions,
            left_bars=self.swing.left_bars,
            right_bars=self.swing.right_bars,
            equal_tolerance_pct=self.swing.equal_tolerance_pct,
            swing_comparisons=self.state.swing_comparisons,
            range_min_touches=self.range.min_touches,
            range_min_width_pct=self.range.min_width_pct,
            zone_width_pct=self.zones.width_pct,
            zone_min_touches=self.zones.min_touches,
            strong_min_touches=self.zones.strong.min_touches,
            strong_max_age_sessions=self.zones.strong.max_age_sessions,
            strong_min_gap_sessions=self.zones.strong.min_gap_sessions,
            strong_break_margin_pct=self.zones.strong.break_margin_pct,
            strong_rejection_sessions=self.zones.strong.rejection_sessions,
            strong_rejection_min_atr=self.zones.strong.rejection_min_atr,
            strong_atr_sessions=self.zones.strong.atr_sessions,
        )


class TechnicalsSettings(SettingsModel):
    history_days: Positive
    use_adjusted_prices: bool
    indicators: Indicators
    triggers: Triggers  # after `indicators`, which its check needs
    paper_trade: PaperTrade
    structure: StructureSettings  # after `history_days`, which its check needs

    @field_validator("structure")
    @classmethod
    def _structure_keys_agree(
        cls, value: StructureSettings, info: ValidationInfo
    ) -> StructureSettings:
        """The rules between the structure keys (spec 021, REQ-003). The messages
        name keys and hold no value."""
        swing = value.swing
        if value.min_sessions < swing.left_bars + swing.right_bars + 1:
            raise _conflict(
                ["structure.min_sessions"],
                "too small for {other} and structure.swing.right_bars",
                "structure.swing.left_bars",
            )
        history_days = info.data.get("history_days")
        if history_days is not None and value.min_sessions > history_days:
            raise _conflict(
                ["structure.min_sessions"], "must not be above {other}", "history_days"
            )
        if value.zones.strong.min_touches < value.zones.min_touches:
            raise _conflict(
                ["structure.zones.strong.min_touches"],
                "must not be below {other}",
                "structure.zones.min_touches",
            )
        return value

    def indicator_specs(self) -> tuple[IndicatorSpec, ...]:
        """One spec for each configured indicator and period, in the order of
        `indicators`; the 52-week range only when it is switched on."""
        found = self.indicators
        return (
            *(IndicatorSpec("sma", (("period", n),)) for n in found.sma),
            *(IndicatorSpec("ema", (("period", n),)) for n in found.ema),
            IndicatorSpec(
                "macd",
                (
                    ("fast", found.macd.fast),
                    ("slow", found.macd.slow),
                    ("signal", found.macd.signal),
                ),
            ),
            IndicatorSpec("rsi", (("period", found.rsi.period),)),
            IndicatorSpec("atr", (("period", found.atr.period),)),
            *((IndicatorSpec("range_52w"),) if found.range_52w else ()),
            IndicatorSpec("volume_ratio", (("period", found.volume_ratio.period),)),
            IndicatorSpec(
                "relative_strength",
                (("lookback_days", found.relative_strength.lookback_days),),
            ),
        )

    @model_validator(mode="after")
    def _history_covers_the_indicators(self) -> "TechnicalsSettings":
        """`history_days` is at least what every count-based indicator needs, or the
        indicator could never have a value (spec 013, REQ-019). The first one that is
        too long is named, in the order of `indicators`. The 52-week range is a span of
        dates and is not checked. The message holds no value."""
        specs = self.indicator_specs()
        for spec in specs:
            need = needs(spec)
            if need is not None and self.history_days < need:
                raise _conflict(
                    ["history_days"], "too short for {other}", f"indicators.{spec.name}"
                )
        return self

    @field_validator("triggers")
    @classmethod
    def _trigger_has_an_average(cls, value: Triggers, info: ValidationInfo) -> Triggers:
        # Otherwise the trigger would never fire
        indicators = info.data.get("indicators")
        if indicators and value.close_below_sma.period not in indicators.sma:
            raise _conflict(
                ["triggers.close_below_sma.period"],
                "must be one of {other}",
                "indicators.sma",
            )
        return value


class ReconcileTolerance(SettingsModel):
    quantity: Money
    value_pct: Percent


class Concentration(SettingsModel):
    top_n: Positive


class AnalyticsSettings(SettingsModel):
    cost_basis_method: Literal["average", "fifo"]
    reconcile_tolerance: ReconcileTolerance
    risk_window_days: TwoOrMore
    min_history_days: TwoOrMore  # after `risk_window_days`, which its check needs
    return_periods: Unique[Literal["1m", "3m", "ytd", "1y", "since_start"]]
    concentration: Concentration

    @field_validator("min_history_days")
    @classmethod
    def _minimum_is_not_above_window(cls, value: int, info: ValidationInfo) -> int:
        if value > info.data.get("risk_window_days", value):
            raise _conflict(
                ["min_history_days"], "must not be above {other}", "risk_window_days"
            )
        return value


class ConfidenceInterval(SettingsModel):
    method: Literal["bootstrap"]
    level: Annotated[
        Decimal, _number(lambda n: 0 < n < 1, "must be a number above 0 and below 1")
    ]
    resamples: Positive


class Scorecard(SettingsModel):
    frequency: Literal["monthly"]


class TrackRecordSettings(SettingsModel):
    horizons: Unique[Positive]
    large_move_pct: Annotated[
        Decimal, _number(lambda n: 0 < n <= 100, "must be a number above 0, up to 100")
    ]
    min_cases: Positive
    confidence_interval: ConfidenceInterval
    scorecard: Scorecard
    report_summary: bool


class RulesSettings(SettingsModel):
    price_move_day_threshold: Threshold
    price_move_from_basis_threshold: ThresholdOrNull
    filing_types_us: Unique[Text]
    max_lookback_days: Positive


class EvidenceSettings(SettingsModel):
    """Stored evidence: filings, announcements and news (specs 024 and 025)."""

    text_limit_chars: Positive  # plain text kept per item
    lookback_days: Positive  # the period fetched when the caller gives none
    # The announcements and news adapters that may send requests. Empty: none (spec 025)
    enabled_providers: UniqueOrEmpty[FeedProviderName]
    feed_max_response_bytes: (
        Positive  # the largest answer read from a feed or news call
    )
    feed_title_limit_chars: Positive  # the longest title or headline kept


class ResearchToolsSettings(SettingsModel):
    """Size limits of the research tools (spec 026) and of the assessor tools
    (spec 036)."""

    max_price_bars: Positive  # most bars one get_price_history returns
    max_documents: Positive  # most documents one evidence tool returns
    max_fundamental_periods: Positive  # most periods per concept and period type
    max_document_chars: Positive  # most characters of text per document
    max_period_days: Positive  # the largest `days` accepted
    default_period_days: Positive  # after `max_period_days`, which its check needs

    @field_validator("default_period_days")
    @classmethod
    def _default_period_is_within_the_maximum(
        cls, value: int, info: ValidationInfo
    ) -> int:
        # `max_period_days` is absent if it is invalid itself
        if value > info.data.get("max_period_days", value):
            raise _conflict(
                ["default_period_days"],
                "must not be above {other}",
                "max_period_days",
            )
        return value

    # Most holding rows of an assessor result, and most listings in its matrix
    max_holdings: Positive


class ReportsSettings(SettingsModel):
    folder: Text
    format: Unique[Literal["markdown", "html"]]
    disclaimer: Text


# The only fields that logs and traces may contain, so that the setting can narrow the
# list but never add a field with private data
LogFieldName = Literal[
    "timestamp",
    "level",
    "logger",
    "event",
    "run_id",
    "correlation_id",
    "command",
    "profile",
    "settings_hash",
    "settings_version",
    "duration_ms",
    "outcome",
    "instruments",
    "instruments_new",
    "instruments_completed",
    "instruments_unresolved",
    "links_changed",
    "skipped",
    "isin_gaps",
    "provider",
    "reason",
    "attempt",
    "requests",
    "waited_ms",
    "fetched",
    "unchanged",
    "not_fetched",
    "failed",
    "backfilled",
    "extended",
    "pending",
    "split_lists",
    "splits_signalled",
    "computed",
    "unavailable",
    "already_stored",
    "accounts",
    "transactions",
    "not_applied",
    "flagged",
    "matched",
    "holdings",
    "stale",
    "companies_matched",
    "filings_stored",
    "filings_unchanged",
    "stored",
    "unmatched",
    "ambiguous",
    "other_market",
    "malformed",
    "changed_upstream",
    "gaps",
    "tool",
    "shortened",
    "periods",
    "refused_path",
    "error_type",
    # Spec 029: the research run
    "agent",
    "model",
    "input_tokens",
    "output_tokens",
    "cost_micro",
    "round",
    "verdict",
    "item_result",
    "category",
    "items",
    "model_calls",
    "tool_calls",
    "error_location",
]
LOG_FIELDS: tuple[LogFieldName, ...] = get_args(LogFieldName)
_REQUIRED_LOG_FIELDS: tuple[LogFieldName, ...] = (
    "timestamp",
    "event",
    "run_id",
    "correlation_id",
    "settings_hash",
    "settings_version",
)


def _listed(names: Sequence[str], last: str) -> str:
    return f" {last} ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


def _log_field(value: object) -> object:
    if value not in LOG_FIELDS:
        raise PydanticCustomError(
            "log_field",
            "must contain only {fields}",
            {"fields": _listed(LOG_FIELDS, "or")},
        )
    return value


LogField = Annotated[LogFieldName, BeforeValidator(_log_field)]


def _otlp_endpoint(value: str) -> str:
    """Refuse parts that could hold a secret, and addresses that cannot work."""
    parts = re.fullmatch(
        r"https?://(?:\[([0-9A-Fa-f:.]+)\]|([\w-]+(?:\.[\w-]+)*))(?::([0-9]{1,5}))?"
        r"(?:/[!-~]*)?",
        value,
        re.ASCII,
    )
    if parts and not set("?#") & set(value):
        ipv6, name, port = parts.groups()
        try:
            if ipv6:
                IPv6Address(ipv6)
            elif name.rpartition(".")[2].isdecimal():
                IPv4Address(name)
        except AddressValueError:
            pass
        else:
            if port is None or 1 <= int(port) <= 65535:
                return value
    raise PydanticCustomError(
        "otlp_endpoint",
        "must be an http or https address without user name, password, query or "
        "fragment",
    )


OtlpEndpoint = Annotated[str, AfterValidator(_otlp_endpoint)]


class TracingSettings(SettingsModel):
    exporter: Literal["none", "console", "otlp"]
    otlp_endpoint: OtlpEndpoint
    otlp_timeout_seconds: Positive


class LoggingSettings(SettingsModel):
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"]
    allowed_fields: Unique[LogField]
    tracing: TracingSettings

    @field_validator("allowed_fields")
    @classmethod
    def _has_the_required_fields(cls, value: list[LogFieldName]) -> list[LogFieldName]:
        missing = [field for field in _REQUIRED_LOG_FIELDS if field not in value]
        if missing:
            raise PydanticCustomError(
                "log_fields",
                "must contain {fields}",
                {"fields": _listed(missing, "and")},
            )
        return value


class RetentionSettings(SettingsModel):
    reports_days: Positive
    imports_days: Positive
    backups_days: Positive


class DatabaseSettings(SettingsModel):
    # Without commas, slashes and "@", which would make it a list of hosts or a socket
    host: Annotated[
        str,
        _text(
            "[A-Za-z0-9._:-]+", "database_host", "must be one host name or IP address"
        ),
    ]
    port: Annotated[
        int,
        _number(
            lambda n: 1 <= n <= 65535,
            "must be a whole number from 1 to 65535",
            whole=True,
        ),
    ]
    name: Annotated[
        str,
        _text(
            "[a-z][a-z0-9_]{0,62}",
            "database_name",
            "must be 1 to 63 lowercase letters, digits and underscores, starting with "
            "a letter",
        ),
    ]
    connect_timeout_seconds: Positive
    migration_timeout_seconds: Positive
    user: EnvironmentOnly = None
    password: EnvironmentOnly = None

    @field_validator("name")
    @classmethod
    def _demo_has_its_own_database(cls, value: str, info: ValidationInfo) -> str:
        """Keep a demo away from real data, whichever source set the name (T10).

        The loader gives the profile. Without it, only the form of the name is checked.
        """
        profile = (info.context or {}).get("profile")
        if profile is None:
            return value
        is_demo = profile == "demo"
        if is_demo and not value.endswith("_demo"):
            raise PydanticCustomError(
                "demo_database", "must end in _demo in the demo profile"
            )
        if not is_demo and value.endswith("_demo"):
            raise PydanticCustomError(
                "demo_database", "must not end in _demo outside the demo profile"
            )
        return value


class Settings(SettingsModel):
    portfolio: PortfolioSettings
    policy: PolicySettings
    budget: BudgetSettings
    markets: MarketsSettings
    watchlist: WatchlistSettings
    instrument_overrides: InstrumentOverridesSettings
    cost_allocations: CostAllocationsSettings
    brokers: BrokersSettings
    providers: ProvidersSettings
    models: ModelsSettings
    evaluation: EvaluationSettings
    guardrails: GuardrailsSettings
    privacy: PrivacySettings
    technicals: TechnicalsSettings
    analytics: AnalyticsSettings
    track_record: TrackRecordSettings
    rules: RulesSettings
    evidence: EvidenceSettings
    research_tools: ResearchToolsSettings
    reports: ReportsSettings
    logging: LoggingSettings
    retention: RetentionSettings
    database: DatabaseSettings

    @model_validator(mode="after")
    def _account_uses_the_enabled_broker(self) -> "Settings":
        if self.portfolio.accounts[0].broker != self.brokers.enabled[0]:
            raise PydanticCustomError(
                "cross_conflict",
                "must use the enabled broker",
                {"at": [["portfolio", "accounts"]], "other": "brokers.enabled"},
            )
        return self

    @model_validator(mode="after")
    def _types_are_instrument_types(self) -> "Settings":
        """Every instrument type set anywhere is one of `markets.instrument_types`.

        The first rule across areas. The paths are absolute, and name no entry.
        """
        allowed = set(self.markets.instrument_types)
        found: list[list[str | int]] = []

        def check(path: list[str | int], type: str | None, kind: str | None) -> None:
            # A kind alone means an ETF
            if type is not None and type not in allowed:
                found.append([*path, "type"])
            elif type is None and kind is not None and ETF not in allowed:
                found.append([*path, "etf_kind"])

        for number, listed in enumerate(self.watchlist.instruments):
            check(["watchlist", "instruments", number], listed.type, listed.etf_kind)
        for market, benchmark in self.markets.benchmark_per_market.items():
            if benchmark is not None:
                check(
                    ["markets", "benchmark_per_market", market],
                    benchmark.type,
                    benchmark.etf_kind,
                )
        for number, override in enumerate(self.instrument_overrides.instruments):
            path: list[str | int] = ["instrument_overrides", "instruments", number]
            check(path, override.type, override.etf_kind)
        if found:
            raise PydanticCustomError(
                "cross_conflict",
                "must be one of {other}",
                {"at": found, "other": "markets.instrument_types"},
            )
        return self


def is_secret(annotation: object) -> bool:
    """Tell whether a field with this type holds a secret."""
    return annotation is SecretStr or any(map(is_secret, get_args(annotation)))


def fields_of(model: type[BaseModel]) -> dict[str, FieldInfo]:
    """Return the fields by the name used in settings files, such as `from`."""
    return {field.alias or name: field for name, field in model.model_fields.items()}
