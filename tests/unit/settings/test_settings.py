import hashlib
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

import pytest
import yaml
from pydantic import Field, SecretStr, ValidationError

from agentic_investment_research.application.settings.broker_mapping import (
    BrokerMapping,
)
from agentic_investment_research.application.settings.settings import (
    SETTINGS_VERSION,
    LoadedMapping,
    masked,
    settings_hash,
)
from agentic_investment_research.application.settings.settings_models import (
    LOG_FIELDS,
    Settings,
    SettingsModel,
)
from agentic_investment_research.infrastructure.settings.loader import load
from tests.support.brokers import changed as changed_mapping
from tests.support.brokers import nordnet
from tests.unit.conftest import VALID_ACCOUNT_INLINE, write_one_account_override

type Values = dict[str, dict[str, Any]]

SECRETS = [
    "providers.twelvedata_api_key",
    "providers.eodhd_api_key",
    "providers.massive_api_key",
    "providers.finnhub_api_key",
    "providers.sec_edgar_contact",
    "models.endpoint",
    "models.client_id",
    "models.tenant_id",
    "models.certificate_path",
    "models.subscription_id",
    "models.resource_group",
    "models.resource_name",
    "models.project_name",
    "budget.alert_recipient",
    "evaluation.github_repository",
    "database.user",
    "database.password",
    "brokers.account_hash_key",
]
FREE_MAPS = [
    "portfolio.sleeve_rules",
    "markets.exchange_calendars",
    "markets.benchmark_per_market",
    "providers.prices.routing",
    "models.prices_per_million_tokens",
]
AGENTS = ["triage", "research", "critic", "portfolio_assessor"]
PRICES = "models.prices_per_million_tokens."
PROVIDERS = [
    "twelvedata",
    "eodhd",
    "massive",
    "frankfurter",
    "sec_edgar",
    "nasdaq_nordic_rss",
    "finnhub",
]
WEIGHTS = [
    "policy.max_single_stock_weight",
    "policy.max_broad_etf_weight",
    "policy.max_narrow_etf_weight",
    "policy.opportunity_sleeve_cap",
]
MONEY = [
    "budget.model_monthly_cap",
    "budget.model_monthly_warn_at",
    "budget.data_monthly_cap",
]
WHOLE_NUMBERS = [
    "policy.max_data_age_trading_days",
    "policy.min_sources_per_material_claim",
    "policy.max_critic_rounds",
    "budget.live_eval_monthly_runs",
]
CHOICES = {
    "policy.opportunity_sleeve_mode": ["paper", "live"],
    "policy.limit_scope": ["new_positions", "all_positions"],
    "budget.on_cap_reached": ["rules_only_report"],
}
NOT_NUMBERS = [True, "0.5", 0.5, Decimal("NaN"), Decimal("Infinity"), [1]]
ACCOUNT = {"id": "main", "broker": "nordnet", "type": "regular", "label": "Synthetic"}
BASIS = {
    "core": "purchase_price",
    "core_stock": "purchase_price",
    "opportunity": "recent_high",
}


def changed(values: Values, setting: str, value: object) -> Values:
    """Return a copy with one setting changed, at any depth."""
    first, *rest = setting.split(".", 1)
    return {**values, first: changed(values[first], rest[0], value) if rest else value}


def test_documented_values_are_accepted(documented: Values) -> None:
    assert Settings.model_validate(documented).model_dump(by_alias=True) == documented


def test_one_matching_broker_and_account_are_accepted(documented: Values) -> None:
    settings = Settings.model_validate(documented)

    (broker,) = settings.brokers.enabled
    (account,) = settings.portfolio.accounts
    assert account.broker == broker == "nordnet"


@pytest.mark.parametrize(
    "enabled",
    [[], ["nordnet", "examplebroker"], ["nordnet", "nordnet"]],
    ids=["empty", "multiple", "duplicate"],
)
def test_enabled_brokers_must_have_exactly_one_entry(
    documented: Values, enabled: list[str]
) -> None:
    values = changed(documented, "brokers.enabled", enabled)

    with pytest.raises(ValidationError) as error:
        Settings.model_validate(values)

    (details,) = error.value.errors()
    assert details["loc"] == ("brokers", "enabled")
    assert details["msg"] == "must have exactly one broker"


@pytest.mark.parametrize(
    "accounts",
    [
        [],
        [ACCOUNT, {**ACCOUNT, "id": "second", "broker": "examplebroker"}],
        [ACCOUNT, ACCOUNT],
    ],
    ids=["empty", "multiple", "duplicate"],
)
def test_accounts_must_have_exactly_one_entry(
    documented: Values, accounts: list[dict[str, str]]
) -> None:
    values = changed(documented, "portfolio.accounts", accounts)

    with pytest.raises(ValidationError) as error:
        Settings.model_validate(values)

    (details,) = error.value.errors()
    assert details["loc"] == ("portfolio", "accounts")
    assert details["msg"] == "must have exactly one account"


def test_shipped_empty_account_values_are_rejected(
    unconfigured: Values,
) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(unconfigured)

    (details,) = error.value.errors()
    assert details["loc"] == ("portfolio", "accounts")
    assert details["msg"] == "must have exactly one account"


def test_account_must_use_the_enabled_broker(documented: Values) -> None:
    values = changed(
        documented,
        "portfolio.accounts",
        [{**ACCOUNT, "broker": "examplebroker"}],
    )

    with pytest.raises(ValidationError) as error:
        Settings.model_validate(values)

    (details,) = error.value.errors()
    assert details["type"] == "cross_conflict"
    assert details["msg"] == "must use the enabled broker"
    assert details["ctx"]["at"] == [["portfolio", "accounts"]]
    assert details["ctx"]["other"] == "brokers.enabled"


def test_the_settings_version_counts_the_structure_settings() -> None:
    # Spec 024 added `evidence.*` and `providers.sec_edgar_contact`; spec 025 added
    # `evidence.enabled_providers`, `feed_max_response_bytes` and `feed_title_limit_chars`;
    # spec 026 added the five `research_tools.*` limits
    # Spec 029 added the log fields of the research run, at version 20
    # Spec 032 added five keys to `technicals.structure.zones.strong`
    # Spec 036 added `research_tools.max_holdings`
    # Spec 037 added the optional `ticker` of a watchlist entry
    assert SETTINGS_VERSION == 25


def test_the_shipped_logging_file_allows_the_valuation_counts() -> None:
    shipped = yaml.safe_load(Path("config/logging.yaml").read_text(encoding="utf-8"))

    assert {"holdings", "stale"} <= set(shipped["allowed_fields"])
    assert shipped["allowed_fields"].index("holdings") == (
        shipped["allowed_fields"].index("matched") + 1
    )
    assert set(shipped["allowed_fields"]) <= set(LOG_FIELDS)


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        *[(setting, value) for setting in WEIGHTS for value in (0, 1)],
        ("policy.review_drop_threshold", 1),
        ("budget.model_monthly_cap", 40),
        ("budget.model_monthly_warn_at", 0),
        ("budget.model_monthly_warn_at", 50),
        ("budget.data_monthly_cap", 0),
    ],
)
def test_whole_number_becomes_decimal(
    documented: Values, setting: str, value: int
) -> None:
    settings = Settings.model_validate(changed(documented, setting, value))

    area, key = setting.split(".")
    loaded = getattr(getattr(settings, area), key)
    assert isinstance(loaded, Decimal)
    assert loaded == value


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("portfolio.currencies", ["DKK"]),
        (
            "portfolio.accounts",
            [{**ACCOUNT, "id": "pension", "label": "Synthetic pension"}],
        ),
        ("portfolio.sleeve_rules", {}),
        ("portfolio.sleeve_rules", {"synthetic": "opportunity"}),
        ("policy.review_drop_threshold", Decimal("0.0001")),
        ("policy.review_drop_basis", {**BASIS, "core": "recent_high"}),
        ("policy.max_data_age_trading_days", 0),
        ("policy.min_sources_per_material_claim", 1),
        ("policy.max_critic_rounds", 0),
        ("budget.live_eval_monthly_runs", 0),
        *[(setting, value) for setting, values in CHOICES.items() for value in values],
    ],
)
def test_accepted_value(documented: Values, setting: str, value: object) -> None:
    settings = Settings.model_validate(changed(documented, setting, value))

    assert settings.model_dump(by_alias=True) == changed(documented, setting, value)


BELOW_ZERO = Decimal("-0.01")
ABOVE_ONE = Decimal("1.01")


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("portfolio.currencies", "DKK"),
        ("portfolio.currencies", ["DKK", "dkk"]),
        ("portfolio.currencies", ["DKK", "EURO"]),
        ("portfolio.currencies", ["DKK", "EUR\n"]),
        ("portfolio.currencies", ["DKK", "EUR", "DKK"]),
        ("portfolio.base_currency", "SEK"),
        ("portfolio.base_currency", None),
        ("portfolio.accounts", None),
        ("portfolio.accounts", [ACCOUNT, {**ACCOUNT, "label": "Other"}]),
        ("portfolio.accounts", [{**ACCOUNT, "number": "x"}]),
        ("portfolio.accounts", [{"id": "main"}]),
        *[("portfolio.accounts", [{**ACCOUNT, key: ""}]) for key in ACCOUNT],
        *[("portfolio.accounts", [{**ACCOUNT, key: 1}]) for key in ACCOUNT],
        ("portfolio.sleeve_rules", {"stock": "growth"}),
        ("portfolio.sleeve_rules", ["core"]),
        *[
            (setting, value)
            for setting in WEIGHTS
            for value in (*NOT_NUMBERS, BELOW_ZERO, ABOVE_ONE)
        ],
        *[
            ("policy.review_drop_threshold", value)
            for value in (*NOT_NUMBERS, None, 0, ABOVE_ONE)
        ],
        *[(setting, v) for setting in MONEY for v in (*NOT_NUMBERS, None, BELOW_ZERO)],
        *[
            (setting, value)
            for setting in WHOLE_NUMBERS
            for value in (*NOT_NUMBERS, None, Decimal("1.0"), -1)
        ],
        ("policy.min_sources_per_material_claim", 0),
        *[(setting, value) for setting in CHOICES for value in ("other", None, True)],
        ("policy.review_drop_basis", {"core": "recent_high"}),
        ("policy.review_drop_basis", {**BASIS, "core": "other"}),
        ("policy.review_drop_basis", {**BASIS, "other": "recent_high"}),
        ("budget.currency", "dkk"),
        ("budget.currency", 123),
        ("budget.model_monthly_warn_at", Decimal("50.01")),
        ("research_tools.default_period_days", 91),
        ("policy.max_narrow_etf_weight", None),
    ],
)
def test_value_outside_the_accepted_ones_is_rejected(
    documented: Values, setting: str, value: object
) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(changed(documented, setting, value))

    # Only this setting, apart from settings that are checked against it
    assert ".".join(map(str, error.value.errors()[0]["loc"])).startswith(setting)


# Positive, and tied to each other: 30 by default and not above 90 (spec 026)
POSITIVE_WITH_BOUND = [
    "research_tools.max_period_days",
    "research_tools.default_period_days",
]
POSITIVE = [
    "watchlist.max_size",
    "brokers.max_file_mb",
    "brokers.stale_after_days",
    *[f"providers.{name}.rate_limit.requests" for name in PROVIDERS],
    *[f"providers.{name}.timeout_seconds" for name in PROVIDERS],
    "providers.cache_ttl.prices_hours",
    "providers.cache_ttl.reference_data_days",
    *[f"models.agents.{name}.max_output_tokens" for name in AGENTS],
    *[f"models.agents.{name}.timeout_seconds" for name in AGENTS],
    "models.run.max_research_items",
    "models.deployment_capacity",
    "evaluation.smoke_subset_size",
    "technicals.indicators.macd.signal",
    "technicals.indicators.rsi.period",
    "technicals.indicators.atr.period",
    "technicals.indicators.volume_ratio.period",
    "technicals.indicators.relative_strength.lookback_days",
    "analytics.concentration.top_n",
    "track_record.min_cases",
    "track_record.confidence_interval.resamples",
    "rules.max_lookback_days",
    "evidence.text_limit_chars",
    "evidence.lookback_days",
    "evidence.feed_max_response_bytes",
    "evidence.feed_title_limit_chars",
    "research_tools.max_holdings",
    "research_tools.max_price_bars",
    "research_tools.max_documents",
    "research_tools.max_fundamental_periods",
    "research_tools.max_document_chars",
    "logging.tracing.otlp_timeout_seconds",
    "retention.reports_days",
    "retention.imports_days",
    "retention.backups_days",
    "database.connect_timeout_seconds",
    "database.migration_timeout_seconds",
]
# Whole numbers with a rule of their own, with the lowest accepted value
LOWEST = {
    # MACD needs `slow + signal - 1` sessions, and `slow` is above `fast`, so 2 is the
    # least that covers the smallest indicators (spec 013, REQ-019). A swing needs a
    # session on each side, so structure needs one more (spec 021, REQ-003)
    "technicals.history_days": 3,
    "technicals.indicators.macd.fast": 1,
    "technicals.indicators.macd.slow": 13,
    "technicals.triggers.close_below_sma.period": 20,
    "analytics.risk_window_days": 60,
    "analytics.min_history_days": 2,
    "providers.prices.split_list_max_age_days": 1,
}
PERIODS = [
    "technicals.indicators.sma",
    "technicals.indicators.ema",
    "track_record.horizons",
]
COUNTS = [
    "providers.prices.max_wait_seconds",
    *[f"models.agents.{name}.max_tool_calls" for name in AGENTS],
]
BOOLEANS = [
    "models.structured_output.strict",
    "models.auth.disable_local_auth",
    "evaluation.log_to_foundry",
    "guardrails.prompt_shields.spotlighting",
    "privacy.share_with_models.purchase_price_per_share",
    "privacy.share_with_models.unrealised_gain_pct",
    "privacy.share_with_models.days_held",
    "privacy.share_with_models.weights",
    "technicals.use_adjusted_prices",
    "technicals.indicators.range_52w",
    "technicals.triggers.close_below_sma.enabled",
    "technicals.triggers.rsi_extreme.enabled",
    "track_record.report_summary",
]
TEXTS = [
    "brokers.mappings_folder",
    "brokers.import_folder",
    "brokers.processed_folder",
    "brokers.failed_folder",
    "evaluation.judge.model",
    "evaluation.rubric_path",
    "evaluation.golden_set_path",
    "guardrails.guardrail_name",
    "reports.folder",
    "reports.disclaimer",
]
OPTIONS = {
    "providers.fx": ["frankfurter"],
    "providers.filings.us": ["sec_edgar"],
    "providers.announcements.dk": ["nasdaq_nordic_rss"],
    "providers.news": ["finnhub"],
    **{
        f"providers.{name}.rate_limit.per": ["second", "minute", "day"]
        for name in PROVIDERS
    },
    "models.deployment_type": ["global_standard", "eu_data_zone"],
    "models.resource_region": ["swedencentral", "francecentral"],
    "models.api": ["responses", "chat_completions"],
    "models.auth.mode": ["entra"],  # api_key has a rule of its own
    "models.auth.token_scope": ["https://ai.azure.com/.default"],
    "models.auth.role": ["Cognitive Services User"],
    "guardrails.content_filters.severity": ["medium", "low"],
    "guardrails.prompt_shields.user_prompt_attack": ["block"],
    "guardrails.prompt_shields.document_attack": ["block"],
    "guardrails.on_input_blocked": ["skip_item"],
    "guardrails.on_output_filtered": ["insufficient_evidence"],
    **{
        f"technicals.triggers.{name}.applies_to": ["holdings", "watchlist", "all"]
        for name in ("close_below_sma", "rsi_extreme")
    },
    "analytics.cost_basis_method": ["average", "fifo"],
    "track_record.confidence_interval.method": ["bootstrap"],
    "track_record.scorecard.frequency": ["monthly"],
    "logging.level": ["DEBUG", "INFO", "WARNING", "ERROR"],
    "logging.tracing.exporter": ["none", "console", "otlp"],
}
# Numbers that become a `Decimal`: both ends of the range, then values outside it
RANGES: dict[str, tuple[list[str], list[str]]] = {
    **{
        f"evaluation.thresholds.{name}": (["1", "4.5", "5"], ["0.99", "5.01"])
        for name in (
            "groundedness",
            "relevance",
            "coherence",
            "intent_resolution",
            "tool_call_accuracy",
        )
    },
    "evaluation.regression_tolerance_pp": (["0", "0.5", "100"], ["-0.01", "100.01"]),
    "evaluation.judge_min_agreement": (["0", "1"], ["-0.01", "1.01"]),
    "technicals.triggers.rsi_extreme.oversold": (["0", "69.9"], ["-0.01", "100.01"]),
    "technicals.triggers.rsi_extreme.overbought": (
        ["30.1", "100"],
        ["-0.01", "100.01"],
    ),
    "technicals.paper_trade.stop_atr_multiple": (["0.01", "1000"], ["0", "-1"]),
    "technicals.paper_trade.target_atr_multiple": (["0.01", "1000"], ["0", "-1"]),
    "analytics.reconcile_tolerance.quantity": (["0", "1000"], ["-0.01"]),
    "analytics.reconcile_tolerance.value_pct": (["0", "100"], ["-0.01", "100.01"]),
    "track_record.large_move_pct": (["0.01", "100"], ["0", "100.01"]),
    "track_record.confidence_interval.level": (["0.01", "0.99"], ["0", "1"]),
    "rules.price_move_day_threshold": (["0.01", "1"], ["0", "1.01"]),
}
REQUIRED_LOG_FIELDS = [
    "timestamp",
    "event",
    "run_id",
    "correlation_id",
    "settings_hash",
    "settings_version",
]
OTLP_ENDPOINT = "logging.tracing.otlp_endpoint"
# Lists of text, with an accepted value other than the default
LISTS = {
    "markets.instrument_types": ["etf"],
    "brokers.enabled": ["nordnet"],
    "models.auth.credential_chain": ["azure_cli", "environment"],
    "evaluation.evaluators": ["rubric", "coherence"],
    "analytics.return_periods": ["since_start", "1m"],
    "rules.filing_types_us": ["10-K"],
    "reports.format": ["html"],
    "logging.allowed_fields": ["outcome", *REQUIRED_LOG_FIELDS],
}
LISTS_THAT_MAY_BE_EMPTY = {
    "markets.tracked_only_markets": [],
    "evidence.enabled_providers": ["finnhub", "nasdaq_nordic_rss"],
    **{f"evaluation.agent_evaluators.{n}": ["task_adherence"] for n in AGENTS},
}
INSTRUMENT = {
    "name": "Synthetic A",
    "isin": "XX0000000002",
    "exchange": "XCSE",
    "currency": "DKK",
    "tags": ["synthetic"],
}
ROUTING = {"XCSE": ["eodhd"], "fallback": ["holdings_export"]}


def with_unset_reference_fields(values: Values) -> Values:
    """Add what an entry leaves out, which the settings give as None."""
    unset = {"type": None, "etf_kind": None, "sector": None, "country": None}
    entries = [*values["watchlist"]["instruments"]]
    entries += [
        v
        for v in values["markets"]["benchmark_per_market"].values()
        if isinstance(v, dict)
    ]
    for entry in entries:
        entry.update({k: v for k, v in unset.items() if k not in entry})
    for entry in values["watchlist"]["instruments"]:
        entry.setdefault("ticker", None)  # a benchmark has none
    return values


SMALL_STRUCTURE: dict[str, object] = {
    "min_sessions": 3,
    "swing": {"left_bars": 1, "right_bars": 1, "equal_tolerance_pct": Decimal("1.0")},
    "state": {"swing_comparisons": 1},
    "range": {"min_touches": 2, "min_width_pct": Decimal("3.0")},
    "zones": {
        "width_pct": Decimal("1.5"),
        "min_touches": 2,
        "strong": {
            "min_touches": 3,
            "max_age_sessions": 120,
            "min_gap_sessions": 10,
            "break_margin_pct": Decimal("1.0"),
            "rejection_sessions": 10,
            "rejection_min_atr": Decimal("2.0"),
            "atr_sessions": 14,
        },
    },
}


def room_for(values: Values, setting: str) -> Values:
    """Make `technicals.history_days` and the indicators agree (spec 013, REQ-019), so
    that a value of the catalogue is tested alone: a long period gets a long history,
    and a short history gets small indicators."""
    if not setting.startswith("technicals."):
        return values
    if setting == "technicals.history_days":
        smallest = {
            "sma": [1],
            "ema": [1],
            "macd": {"fast": 1, "slow": 2, "signal": 1},
            "rsi": {"period": 1},
            "atr": {"period": 1},
            "range_52w": True,
            "volume_ratio": {"period": 1},
            "relative_strength": {"lookback_days": 1},
        }
        values = changed(values, "technicals.indicators", smallest)
        values = changed(values, "technicals.structure", SMALL_STRUCTURE)
        return changed(values, "technicals.triggers.close_below_sma.period", 1)
    return changed(values, "technicals.history_days", 10_000)


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        *[(setting, value) for setting in POSITIVE for value in (1, 1000)],
        ("research_tools.max_period_days", 1000),
        ("research_tools.default_period_days", 1),
        ("research_tools.default_period_days", 90),
        *[(setting, 0) for setting in COUNTS],
        *[(setting, value) for setting in BOOLEANS for value in (True, False)],
        *[(setting, "other") for setting in TEXTS],
        *[(setting, value) for setting, values in OPTIONS.items() for value in values],
        *LISTS.items(),
        *LISTS_THAT_MAY_BE_EMPTY.items(),
        *[(setting, []) for setting in LISTS_THAT_MAY_BE_EMPTY],
        *[
            (setting, Decimal(value))
            for setting, (accepted, _) in RANGES.items()
            for value in accepted
        ],
        *[
            (f"models.agents.{name}.reasoning_effort", value)
            for name in AGENTS
            for value in ("minimal", "low", "medium", "high", None)
        ],
        *[(f"models.agents.{name}.model", "gpt-4.1-mini") for name in AGENTS],
        ("models.prices_per_million_tokens.other", {"input": 0, "output": 1}),
        ("models.price_currency", "EUR"),
        *LOWEST.items(),
        *[(setting, [200, 1]) for setting in PERIODS],
        ("rules.price_move_from_basis_threshold", Decimal("0.01")),
        ("rules.price_move_from_basis_threshold", Decimal(1)),
        ("markets.research_markets", ["XNAS"]),
        ("markets.exchange_calendars.XCSE", "other"),
        ("markets.exchange_calendars.X0N1", "other"),
        ("markets.timezone", "America/New_York"),
        ("watchlist.instruments", [INSTRUMENT, {**INSTRUMENT, "currency": "EUR"}]),
        ("watchlist.instruments", [{**INSTRUMENT, "tags": []}]),
        ("providers.prices.routing", ROUTING),
        *[
            (f"providers.prices.routing.{key}", providers)
            for key in ("XETR", "fallback")
            for providers in (
                ["twelvedata"],
                ["eodhd", "massive"],
                ["massive", "eodhd", "holdings_export"],
                ["holdings_export"],
            )
        ],
        *[
            (f"providers.{name}.max_retries", value)
            for name in PROVIDERS
            for value in (0, 10)
        ],
        ("logging.allowed_fields", REQUIRED_LOG_FIELDS),
        *[
            (OTLP_ENDPOINT, value)
            for value in (
                "http://localhost",
                "https://collector.example.com/",
                "http://otel_collector-1:1/v1/traces",
                "http://127.0.0.1:65535/a/b",
                "http://[::1]:4318/v1/traces",
                "http://[::1]",
            )
        ],
        *[
            ("database.host", value)
            for value in ("localhost", "10.0.0.1", "::1", "db-1.example_a.com")
        ],
        *[("database.port", value) for value in (1, 65535)],
        *[("database.name", value) for value in ("a", "research_2", "a" * 63)],
    ],
)
def test_catalogue_accepts(documented: Values, setting: str, value: object) -> None:
    values = changed(documented, setting, value)
    values = room_for(values, setting)

    dumped = Settings.model_validate(values).model_dump(by_alias=True)
    assert dumped == with_unset_reference_fields(values)


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        *[
            (setting, value)
            for setting in [*POSITIVE, *POSITIVE_WITH_BOUND]
            for value in (*NOT_NUMBERS, None, Decimal("1.0"), 0, -1)
        ],
        *[
            (setting, value)
            for setting in COUNTS
            for value in (*NOT_NUMBERS, None, Decimal("1.0"), -1)
        ],
        *[(setting, value) for setting in BOOLEANS for value in (0, 1, "true", None)],
        *[(setting, value) for setting in TEXTS for value in ("", 1, None)],
        *[(setting, value) for setting in OPTIONS for value in ("other", None, True)],
        *[
            (setting, value)
            for setting, values in LISTS.items()
            for value in ([], [*values, values[0]], [""], [1], "stock", None)
        ],
        *[
            (setting, value)
            for setting in LISTS_THAT_MAY_BE_EMPTY
            for value in (["XETR", "XETR"], [""], [1], "XETR", None)
        ],
        *[
            (setting, value)
            for setting, (_, rejected) in RANGES.items()
            for value in (*NOT_NUMBERS, None, *map(Decimal, rejected))
        ],
        *[
            (f"models.agents.{name}.reasoning_effort", value)
            for name in AGENTS
            for value in ("other", 1)
        ],
        *[
            (f"models.agents.{name}.model", value)
            for name in AGENTS
            for value in ("", 1, None)
        ],
        *[
            (f"models.prices_per_million_tokens.{name}", value)
            for name, value in [
                ("", {"input": 1, "output": 1}),
                ("other", {"input": 1}),
                ("other", {"input": BELOW_ZERO, "output": 1}),
                ("other", {"input": 1, "output": True}),
                ("other", {"input": 1, "output": 1, "x": 1}),
                ("other", None),
            ]
        ],
        ("models.price_currency", "usd"),
        *[
            (setting, value)
            for setting in LOWEST
            for value in (*NOT_NUMBERS, None, Decimal("60.0"), 0)
        ],
        ("analytics.risk_window_days", 1),
        ("analytics.min_history_days", 1),
        *[
            (setting, value)
            for setting in PERIODS
            for value in ([], [5, 5], [0], [True], [Decimal("5.0")], ["5"], 5, None)
        ],
        *[
            ("rules.price_move_from_basis_threshold", value)
            for value in (*NOT_NUMBERS, 0, ABOVE_ONE)
        ],
        ("analytics.return_periods", ["1m", "6m"]),
        ("reports.format", ["pdf"]),
        *[
            ("logging.allowed_fields", [*REQUIRED_LOG_FIELDS, value])
            for value in (
                "Level",
                "quantity",
                "level ",
                "level\n",
                "",
                1,
                None,
                ["level"],
            )
        ],
        *[
            (
                "logging.allowed_fields",
                [field for field in REQUIRED_LOG_FIELDS if field != missing],
            )
            for missing in REQUIRED_LOG_FIELDS
        ],
        *[
            (OTLP_ENDPOINT, value)
            for value in (
                "http://user@localhost:4318/",
                "http://user:private@localhost:4318/",
                "http://localhost:4318/?a=b",
                "http://localhost:4318?a=b",
                "http://localhost:4318/#a",
                "http://localhost:4318/a b",
                " http://localhost:4318/",
                "http://localhost:4318/\n",
                "http://localhost\n",
                "http://localhost:0/",
                "http://localhost:65536/",
                "http://localhost:/",
                "http://localhost:x/",
                "ftp://localhost/",
                "localhost:4318",
                "http://",
                "http:///v1/traces",
                "http://a..b/",
                "http://256.0.0.1/",
                "http://1.2.3/",
                "http://::1/",
                "http://[::1/",
                "http://[1.2.3.4]/",
                "http://[:::]/",
                "http://localhost/ø",
                "",
                1,
                None,
            )
        ],
        *[
            ("database.host", value)
            for value in ("a,b", "/tmp", "@x", "", "a\n", "a b", "ø", 1, None)
        ],
        *[
            ("database.port", value)
            for value in (*NOT_NUMBERS, None, Decimal("5432.0"), 0, -1, 65536)
        ],
        *[
            ("database.name", value)
            for value in ("Research", "1a", "_a", "a-b", "a" * 64, "a\n", "", "ø")
        ],
        *[("database.name", value) for value in (1, None)],
        ("models.auth.token_scope", "https://example.com/.default"),
        ("models.auth.role", "Owner"),
        ("models.deployment_type", "us_data_zone"),
        ("models.auth.credential_chain", ["environment", "other"]),
        *[("models.store_responses", value) for value in (True, 0, 1, "false", None)],
        *[("guardrails.retry_on_block", value) for value in (True, 0, 1, None)],
        *[("guardrails.evidence_as_documents", v) for v in (False, 0, 1, None)],
        ("guardrails.prompt_shields.document_attack", "annotate"),
        ("guardrails.content_filters.severity", "high"),
        ("evaluation.evaluators", ["rubric", "task_adherence"]),
        ("evaluation.agent_evaluators.critic", ["rubric"]),
        ("evaluation.thresholds.task_adherence", 3),
        ("privacy.share_with_models.quantity", True),
        ("markets.research_markets", []),
        ("markets.research_markets", ["XCSE", "XCSE"]),
        *[
            (setting, [value])
            for setting in ("markets.research_markets", "markets.tracked_only_markets")
            for value in ("xcse", "XCS", "XCSEE", "XCS\n", "XCSÆ", "XC E")
        ],
        ("markets.instrument_types", ["stock", "bond"]),
        ("markets.exchange_calendars", {"xcse": "XCSE"}),
        ("markets.exchange_calendars.XCSE", ""),
        ("markets.exchange_calendars.XCSE", None),
        *[
            ("markets.timezone", value)
            for value in ("Europe/Copenhagn", "Europe", "", "../x", 1, None)
        ],
        ("markets.benchmark_per_market.XCSE", ""),
        ("markets.benchmark_per_market.XCSE", "Synthetic ETF"),  # the old form
        ("markets.benchmark_per_market.XCSE", 1),
        ("markets.benchmark_per_market.abc", None),
        ("watchlist.instruments", None),
        ("watchlist.instruments", [INSTRUMENT, {**INSTRUMENT, "name": "Other"}]),
        *[
            ("watchlist.instruments", [{**INSTRUMENT, key: value}])
            for key, value in [
                ("name", ""),
                ("isin", "XX000000001"),
                ("isin", "xx0000000001"),
                ("isin", "XX00000000001"),
                ("isin", "XX0000000003"),  # the check digit is wrong
                ("exchange", "CSE"),
                ("currency", "dkk"),
                ("tags", ["a", "a"]),
                ("tags", [""]),
                ("tags", None),
                ("other", 1),
            ]
        ],
        *[
            (
                "watchlist.instruments",
                [{k: INSTRUMENT[k] for k in INSTRUMENT if k != x}],
            )
            for x in INSTRUMENT
        ],
        ("providers.prices.routing", {"XCSE": ["eodhd"]}),
        ("providers.prices.routing.XCSE", ["finnhub"]),
        ("providers.prices.routing.other", ["eodhd"]),
        # A single name, as before spec 028, an empty list, a repeat, holdings_export
        # before the end
        ("providers.prices.routing.XCSE", "eodhd"),
        ("providers.prices.routing.XCSE", []),
        ("providers.prices.routing.XNYS", ["massive", "massive"]),
        ("providers.prices.routing.XNYS", ["holdings_export", "massive"]),
        ("providers.prices.routing.XNYS", None),
        *[
            (f"providers.{name}.max_retries", value)
            for name in PROVIDERS
            for value in (-1, 11, Decimal("1.0"), True, None)
        ],
    ],
)
def test_catalogue_rejects(documented: Values, setting: str, value: object) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(changed(documented, setting, value))

    # Only this setting, apart from settings that are checked against it
    assert ".".join(map(str, error.value.errors()[0]["loc"])).startswith(setting)


@pytest.mark.parametrize(
    ("changes", "at", "message"),
    [
        (
            {"markets.tracked_only_markets": ["XETR", "XNAS"]},
            ["tracked_only_markets"],
            "must not contain a market in research_markets",
        ),
        (
            {
                "markets.research_markets": ["XCSE", "XSTO"],
                "markets.benchmark_per_market.XSTO": None,
            },
            ["exchange_calendars"],
            "must have a calendar for every market in research_markets",
        ),
        (
            {"markets.tracked_only_markets": ["XPAR"]},
            ["exchange_calendars"],
            "must have a calendar for every market in tracked_only_markets",
        ),
        (
            {"markets.benchmark_per_market": {"XCSE": None}},
            ["benchmark_per_market"],
            "must have an entry for every market in research_markets",
        ),
        (
            {
                "watchlist.max_size": 1,
                "watchlist.instruments": [
                    INSTRUMENT,
                    {**INSTRUMENT, "isin": "XX0000000010"},
                ],
            },
            ["instruments"],
            "must not be longer than max_size",
        ),
        (
            {"models.agents.triage.model": "x", "models.agents.critic.model": "y"},
            ["agents.triage.model", "agents.critic.model"],
            "must have a price in prices_per_million_tokens",
        ),
        (
            {"technicals.triggers.close_below_sma.period": 100},
            ["triggers.close_below_sma.period"],
            "must be one of indicators.sma",
        ),
        *[
            (
                {"technicals.indicators.macd.slow": slow},
                ["indicators.macd.slow"],
                "must be above indicators.macd.fast",
            )
            for slow in (11, 12)
        ],
        *[
            (
                {"technicals.triggers.rsi_extreme.overbought": overbought},
                ["triggers.rsi_extreme.overbought"],
                "must be above triggers.rsi_extreme.oversold",
            )
            for overbought in (29, 30)
        ],
        (
            {"analytics.min_history_days": 253},
            ["min_history_days"],
            "must not be above risk_window_days",
        ),
    ],
)
def test_rule_between_settings(
    documented: Values, changes: dict[str, object], at: list[str], message: str
) -> None:
    values = documented
    for setting, value in changes.items():
        values = changed(values, setting, value)

    with pytest.raises(ValidationError) as error:
        Settings.model_validate(values)

    (details,) = error.value.errors()
    assert details["type"] == "conflict"
    assert details["ctx"]["at"] == at
    assert details["msg"] == message


# `technicals.history_days` must cover every count-based indicator (spec 013, REQ-019)

SMALL_INDICATORS: dict[str, object] = {
    "sma": [5],
    "ema": [5],
    "macd": {"fast": 2, "slow": 3, "signal": 2},
    "rsi": {"period": 2},
    "atr": {"period": 2},
    "range_52w": True,
    "volume_ratio": {"period": 2},
    "relative_strength": {"lookback_days": 2},
}


def with_history(
    documented: Values, indicator: str, value: object, history_days: int
) -> Values:
    """Small needs for all indicators but one, whose value is given; the trigger's
    period is one of the averages."""
    indicators = {**SMALL_INDICATORS, indicator: value}
    averages = indicators["sma"]
    assert isinstance(averages, list)
    values = changed(documented, "technicals.indicators", indicators)
    values = changed(values, "technicals.triggers.close_below_sma.period", averages[0])
    # Small windows, so that a short history still holds them (spec 021, REQ-003)
    values = changed(values, "technicals.structure", SMALL_STRUCTURE)
    return changed(values, "technicals.history_days", history_days)


COUNT_BASED = [
    ("sma", [40], 40),
    ("ema", [40], 40),
    ("macd", {"fast": 12, "slow": 26, "signal": 9}, 34),
    ("rsi", {"period": 40}, 41),
    ("atr", {"period": 40}, 41),
    ("volume_ratio", {"period": 40}, 41),
    ("relative_strength", {"lookback_days": 40}, 41),
]


@pytest.mark.parametrize(("indicator", "value", "need"), COUNT_BASED)
def test_history_days_one_below_the_need_of_an_indicator_is_refused(
    documented: Values, indicator: str, value: object, need: int
) -> None:
    values = with_history(documented, indicator, value, need - 1)

    with pytest.raises(ValidationError) as error:
        Settings.model_validate(values)

    (details,) = error.value.errors()
    assert details["type"] == "conflict"
    assert details["ctx"]["at"] == ["history_days"]
    assert details["ctx"]["other"] == f"indicators.{indicator}"
    assert details["msg"] == "too short for indicators." + indicator
    # The message names two settings and no value
    assert str(need) not in details["msg"]
    assert str(need - 1) not in details["msg"]


@pytest.mark.parametrize(("indicator", "value", "need"), COUNT_BASED)
def test_history_days_exactly_the_need_of_an_indicator_is_accepted(
    documented: Values, indicator: str, value: object, need: int
) -> None:
    Settings.model_validate(with_history(documented, indicator, value, need))


def test_the_default_history_days_cover_the_default_indicators(
    documented: Values,
) -> None:
    Settings.model_validate(documented)


def test_the_52_week_range_is_not_checked_against_history_days(
    documented: Values,
) -> None:
    values = with_history(documented, "range_52w", True, 5)

    Settings.model_validate(values)
    Settings.model_validate(
        with_history(documented, "range_52w", False, 5),
    )


def test_the_first_indicator_that_is_too_long_is_named(documented: Values) -> None:
    values = changed(documented, "technicals.history_days", 100)

    with pytest.raises(ValidationError) as error:
        Settings.model_validate(values)

    (details,) = error.value.errors()
    assert details["ctx"]["other"] == "indicators.sma"  # 200 sessions


@pytest.mark.parametrize(
    ("setting", "value", "message"),
    [
        ("models.store_responses", True, "must be false"),
        ("guardrails.retry_on_block", True, "must be false"),
        ("guardrails.evidence_as_documents", False, "must be true"),
        ("providers.eodhd.max_retries", 11, "must be a whole number from 0 to 10"),
        ("evaluation.thresholds.relevance", 6, "must be a number from 1 to 5"),
        ("database.host", "a,b", "must be one host name or IP address"),
        ("database.port", 0, "must be a whole number from 1 to 65535"),
        (
            "database.name",
            "Research",
            "must be 1 to 63 lowercase letters, digits and underscores, starting with "
            "a letter",
        ),
    ],
)
def test_catalogue_error_says_what_is_expected(
    documented: Values, setting: str, value: object, message: str
) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(changed(documented, setting, value))

    assert [e["msg"] for e in error.value.errors()] == [message]


@pytest.mark.parametrize("value", [0, -1, -12345])
def test_deployment_capacity_must_be_positive_and_the_error_has_no_value(
    documented: Values, value: int
) -> None:
    # Spec 022, REQ-013: names the setting, never the rejected value
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(
            changed(documented, "models.deployment_capacity", value)
        )

    (details,) = error.value.errors()
    assert details["loc"] == ("models", "deployment_capacity")
    assert str(value) not in str(error.value).replace("greater than or equal to 1", "")


def test_the_default_deployment_capacity_is_accepted(documented: Values) -> None:
    assert documented["models"]["deployment_capacity"] == 50
    assert Settings.model_validate(documented).models.deployment_capacity == 50


def test_the_model_retry_settings_have_their_defaults(documented: Values) -> None:
    # Spec 023, REQ-021
    models = Settings.model_validate(documented).models

    assert models.max_retries == 2
    assert models.retry_backoff_seconds == Decimal(2)
    assert models.token_check_timeout_seconds == Decimal(10)


@pytest.mark.parametrize("value", [-1, 11, Decimal("1.5"), 1.5, True, None, "2"])
def test_model_max_retries_is_refused_naming_the_setting(
    documented: Values, value: object
) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(changed(documented, "models.max_retries", value))

    (details,) = error.value.errors()
    assert details["loc"][:2] == ("models", "max_retries")


@pytest.mark.parametrize("value", [0, 10])
def test_model_max_retries_accepts_the_ends_of_its_range(
    documented: Values, value: int
) -> None:
    models = Settings.model_validate(
        changed(documented, "models.max_retries", value)
    ).models

    assert models.max_retries == value


@pytest.mark.parametrize(
    "setting", ["models.retry_backoff_seconds", "models.token_check_timeout_seconds"]
)
@pytest.mark.parametrize("value", [0, -1, Decimal("-0.5"), True, None, "1"])
def test_model_seconds_must_be_above_zero(
    documented: Values, setting: str, value: object
) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(changed(documented, setting, value))

    (details,) = error.value.errors()
    assert ".".join(map(str, details["loc"])) == setting
    assert details["msg"] == "must be a number above 0"


@pytest.mark.parametrize(
    "setting", ["models.retry_backoff_seconds", "models.token_check_timeout_seconds"]
)
def test_model_seconds_accept_a_fraction(documented: Values, setting: str) -> None:
    settings = Settings.model_validate(changed(documented, setting, Decimal("0.5")))

    assert getattr(settings.models, setting.split(".")[1]) == Decimal("0.5")


def test_lists_may_reach_the_limit_of_a_rule(documented: Values) -> None:
    values = changed(documented, "watchlist.max_size", 1)

    Settings.model_validate(changed(values, "watchlist.instruments", [INSTRUMENT]))


def test_unknown_key_is_rejected_at_every_level(documented: Values) -> None:
    def maps(values: dict[str, Any], path: str) -> list[str]:
        nested = [
            found
            for key, value in values.items()
            if isinstance(value, dict)
            for found in maps(value, f"{path}{key}.")
        ]
        return [path, *nested]

    for path in maps(documented, ""):
        if path.removesuffix(".") in FREE_MAPS or path.startswith(PRICES):
            continue
        with pytest.raises(ValidationError, match="extra_forbidden"):
            Settings.model_validate(changed(documented, f"{path}unknown", 1))


def test_unknown_area_is_rejected(documented: Values) -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        Settings.model_validate({**documented, "unknown": {}})


def test_every_setting_is_required(documented: Values) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate({area: {} for area in documented})

    missing = [e["loc"] for e in error.value.errors() if e["type"] == "missing"]
    assert missing == [
        (area, key)
        for area in documented
        for key in documented[area]
        if f"{area}.{key}" not in SECRETS
    ]
    assert len(missing) == 133


@pytest.mark.parametrize(
    ("setting", "value", "message"),
    [
        ("policy.max_single_stock_weight", 7, "must be a number from 0 to 1"),
        ("policy.max_broad_etf_weight", 7, "must be a number from 0 to 1, or null"),
        ("policy.review_drop_threshold", 0, "must be a number above 0, up to 1"),
        ("budget.data_monthly_cap", -1, "must be a number, 0 or more"),
        ("portfolio.currencies", ["DKK", "x"], "must be three capital letters"),
        ("portfolio.currencies", ["DKK", "DKK"], "must not repeat a currency"),
        (
            "portfolio.accounts",
            [ACCOUNT, ACCOUNT],
            "must have exactly one account",
        ),
        # One account per installation (spec 018, REQ-002)
        (
            "portfolio.accounts",
            [ACCOUNT, {**ACCOUNT, "id": "second", "label": "Synthetic two"}],
            "must have exactly one account",
        ),
        ("portfolio.base_currency", "SEK", "must be one of currencies"),
        ("budget.model_monthly_cap", 30, "must not be above model_monthly_cap"),
    ],
)
def test_error_says_what_is_expected(
    documented: Values, setting: str, value: object, message: str
) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(changed(documented, setting, value))

    assert [e["msg"] for e in error.value.errors()] == [message]


class MailSettings(SettingsModel):
    host: str
    limit: Decimal
    ports: list[int | None]
    password: SecretStr | None = None


class SecretSettings(SettingsModel):
    """A test-only model, because the real settings have no secret yet."""

    mail: MailSettings


def secret_settings(**values: object) -> SecretSettings:
    mail = {"host": "smør", "limit": Decimal("0.10"), "ports": [25, None], **values}
    return SecretSettings.model_validate({"mail": mail})


def test_hash_is_the_same_on_every_platform() -> None:
    # SHA-256 of {"mail":{"host":"sm\u00f8r","limit":"0.1","ports":[25,null]}}
    expected = "3069f241eaa8b40819321a6c334f576ae50ec9ee2d99828f472182fa1970c813"

    assert settings_hash(secret_settings()) == expected


def test_hash_ignores_key_order(documented: Values) -> None:
    rules = documented["portfolio"]["sleeve_rules"]
    reordered = changed(
        documented, "portfolio.sleeve_rules", dict(reversed(rules.items()))
    )

    assert settings_hash(Settings.model_validate(reordered)) == settings_hash(
        Settings.model_validate(documented)
    )


@pytest.mark.parametrize(
    ("setting", "first", "second"),
    [
        ("policy.review_drop_threshold", "0.10", "0.1"),
        ("budget.model_monthly_cap", "100", "100.00"),
        ("budget.data_monthly_cap", "0", "-0.0"),
    ],
)
def test_hash_ignores_how_a_number_is_written(
    documented: Values, setting: str, first: str, second: str
) -> None:
    hashes = {
        settings_hash(
            Settings.model_validate(changed(documented, setting, Decimal(written)))
        )
        for written in (first, second)
    }

    assert len(hashes) == 1


# One other accepted value for each setting
OTHER_VALUES = {
    "portfolio.currencies": ["DKK", "EUR", "USD"],
    "portfolio.base_currency": "EUR",
    "portfolio.accounts": [{**ACCOUNT, "id": "other", "label": "Other synthetic"}],
    "portfolio.sleeve_rules": {"broad_etf": "core", "stock": "opportunity"},
    "policy.max_single_stock_weight": Decimal("0.06"),
    "policy.max_broad_etf_weight": 0,
    "policy.max_narrow_etf_weight": Decimal("0.16"),
    "policy.opportunity_sleeve_cap": Decimal("0.16"),
    "policy.opportunity_sleeve_mode": "live",
    "policy.review_drop_threshold": Decimal("0.11"),
    "policy.review_drop_basis": {**BASIS, "core": "recent_high"},
    "policy.max_data_age_trading_days": 2,
    "policy.min_sources_per_material_claim": 2,
    "policy.max_critic_rounds": 2,
    "policy.limit_scope": "all_positions",
    "budget.currency": "EUR",
    "budget.model_monthly_cap": 51,
    "budget.model_monthly_warn_at": 41,
    "budget.data_monthly_cap": 500,
    "budget.live_eval_monthly_runs": 4,
}


def test_hash_changes_with_every_setting(documented: Values) -> None:
    variants = {
        setting: Settings.model_validate(changed(documented, setting, value))
        for setting, value in OTHER_VALUES.items()
    }
    # The only setting with a single accepted value
    defaults = Settings.model_validate(documented)
    budget = defaults.budget.model_copy(update={"on_cap_reached": "other"})
    variants["budget.on_cap_reached"] = defaults.model_copy(update={"budget": budget})

    assert set(variants) == {
        f"{area}.{key}"
        for area in ("portfolio", "policy", "budget")
        for key in documented[area]
        if f"{area}.{key}" not in SECRETS
    }
    hashes = {settings_hash(settings) for settings in (defaults, *variants.values())}
    assert len(hashes) == 22


def with_changed_leaf(value: Any, path: list[str]) -> Any:
    """Return a copy with a value that need not be accepted at the path."""
    if not path:
        return [*value, "changed"] if isinstance(value, list) else "changed"
    first, *rest = path
    if isinstance(value, dict):
        return {**value, first: with_changed_leaf(value[first], rest)}
    changed_value = with_changed_leaf(getattr(value, first), rest)
    return value.model_copy(update={first: changed_value})


def test_hash_changes_with_a_change_at_any_depth(documented: Values) -> None:
    def leaves(value: object, path: list[str]) -> list[list[str]]:
        if not isinstance(value, dict):
            return [path]
        return [leaf for k, v in value.items() for leaf in leaves(v, [*path, k])]

    settings = Settings.model_validate(documented)
    paths = [p for p in leaves(documented, []) if ".".join(p) not in SECRETS]
    hashes = {settings_hash(with_changed_leaf(settings, path)) for path in paths}

    assert len(paths) > 150
    assert len(hashes | {settings_hash(settings)}) == len(paths) + 1


def test_hash_sees_the_30th_digit(documented: Values) -> None:
    hashes = {
        settings_hash(
            Settings.model_validate(
                changed(documented, "policy.max_narrow_etf_weight", Decimal(written))
            )
        )
        for written in (
            "0.123456789012345678901234567891",
            "0.123456789012345678901234567892",
        )
    }

    assert len(hashes) == 2


def test_hash_ignores_secrets() -> None:
    hashes = {
        settings_hash(secret_settings(**secret))
        for secret in ({}, {"password": "fake-secret-123"}, {"password": "other"})
    }

    assert len(hashes) == 1
    assert settings_hash(secret_settings(host="other")) not in hashes


@pytest.mark.parametrize(
    ("secret", "shown"),
    [
        ({"password": "fake-secret-123"}, "********"),
        ({"password": "x"}, "********"),
        ({"password": ""}, "********"),
        ({"password": None}, None),
        ({}, None),
    ],
)
def test_masked_hides_secrets(secret: dict[str, object], shown: str | None) -> None:
    values = masked(secret_settings(**secret))

    assert values == {
        "mail": {
            "host": "smør",
            "limit": Decimal("0.10"),
            "ports": [25, None],
            "password": shown,
        }
    }
    assert "fake-secret-123" not in repr(values)


def test_masked_keeps_other_values(documented: Values) -> None:
    assert repr(masked(Settings.model_validate(documented))) == repr(documented)


class AliasSettings(SettingsModel):
    from_: Annotated[str, Field(alias="from")]


def test_alias_is_used_in_masked_values_and_the_hash() -> None:
    settings = AliasSettings.model_validate({"from": "x"})

    assert masked(settings) == {"from": "x"}
    expected = hashlib.sha256(b'{"from":"x"}').hexdigest()
    assert settings_hash(settings) == expected


def test_api_key_is_refused_while_local_auth_is_disabled(documented: Values) -> None:
    values = changed(documented, "models.auth.mode", "api_key")
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(values)

    (details,) = error.value.errors()
    assert details["ctx"]["at"] == ["auth.mode"]
    assert details["msg"] == (
        "must not be api_key while auth.disable_local_auth is true"
    )

    values = changed(values, "models.auth.disable_local_auth", False)
    assert Settings.model_validate(values).models.auth.mode == "api_key"


HASH_KEY = "synthetic-hash-key-for-tests-only-0001"


def with_hash_key(documented: Values, key: object) -> Settings:
    return Settings.model_validate(changed(documented, "brokers.account_hash_key", key))


def test_account_hash_key_is_masked_and_not_hashed(documented: Values) -> None:
    settings = with_hash_key(documented, SecretStr(HASH_KEY))

    assert settings.brokers.account_hash_key is not None
    assert settings.brokers.account_hash_key.get_secret_value() == HASH_KEY
    shown: Any = masked(settings)
    assert shown["brokers"]["account_hash_key"] == "********"
    assert HASH_KEY not in repr(shown)
    assert settings_hash(settings) == settings_hash(Settings.model_validate(documented))


@pytest.mark.parametrize("key", ["x", "short-synthetic-key-31-characters"[:31]])
def test_short_account_hash_key_is_rejected_without_its_value(
    documented: Values, key: str
) -> None:
    with pytest.raises(ValidationError) as error:
        with_hash_key(documented, SecretStr(key))

    assert [e["msg"] for e in error.value.errors()] == [
        "must be at least 32 characters"
    ]
    assert key not in str(error.value)


def test_account_hash_key_of_32_characters_is_accepted(documented: Values) -> None:
    key = "k" * 32

    assert with_hash_key(documented, SecretStr(key)).brokers.account_hash_key


def loaded_mapping(source: str, **changes: object) -> LoadedMapping:
    values = nordnet()
    for path, value in changes.items():
        values = changed_mapping(values, path.replace("__", "."), value)
    return LoadedMapping("nordnet", source, BrokerMapping.model_validate(values))


def test_hash_covers_the_mappings_but_not_their_files(documented: Values) -> None:
    settings = Settings.model_validate(documented)
    shipped = loaded_mapping("config/brokers/nordnet.yaml")
    local = loaded_mapping("config/local/brokers/nordnet.yaml")
    other = loaded_mapping("config/brokers/nordnet.yaml", transactions__header_row=2)

    without = settings_hash(settings)
    assert settings_hash(settings, ()) == without
    assert settings_hash(settings, [shipped]) != without
    assert settings_hash(settings, [shipped]) == settings_hash(settings, [local])
    assert settings_hash(settings, [other]) != settings_hash(settings, [shipped])


# Instrument overrides (spec 010, contracts/settings.md)

OVERRIDE = {
    "match": {"name": "Plantedname Qx"},
    "isin": "US0000000010",
    "exchange": "XNAS",
}
TYPED = {
    "match": {"isin": "IE0000000012"},
    "type": "etf",
    "etf_kind": "broad",
    "sector": "Diversified",
    "country": "IE",
    "tags": ["global"],
}


def with_overrides(documented: Values, entries: object) -> Values:
    return changed(documented, "instrument_overrides.instruments", entries)


@pytest.mark.parametrize(
    "entries",
    [
        [],
        [OVERRIDE],
        [OVERRIDE, TYPED],
        [{"match": {"ticker": "SYNT"}, "isin": "US0000000010"}],
        [{"match": {"isin": "US0000000010"}, "exchange": "XNAS"}],
        [{"match": {"ticker": "SYNSP"}, "currency": "USD"}],  # alone, it is enough
        [{"match": {"name": "A"}, "isin": "US0000000010", "currency": "EUR"}],
        [{"match": {"name": "A"}, "type": "stock"}],
        [{"match": {"name": "A"}, "type": "etf"}],
        [{"match": {"name": "A"}, "etf_kind": "narrow"}],  # without type: an ETF
        [{"match": {"name": "A"}, "type": "etf", "etf_kind": "narrow"}],
        [{"match": {"name": "A"}, "sector": "Energy"}],
        [{"match": {"name": "A"}, "country": "DK"}],
        [{"match": {"name": "A"}, "tags": []}],
        # Different keys, or the same text matched on different keys
        [{"match": {"name": "A"}, "sector": "x"}, {"match": {"ticker": "A"}, "sector": "x"}],
        [{"match": {"name": "A"}, "sector": "x"}, {"match": {"name": "B"}, "sector": "x"}],
    ],
)  # fmt: skip
def test_overrides_are_accepted(documented: Values, entries: list[Any]) -> None:
    settings = Settings.model_validate(with_overrides(documented, entries))

    assert len(settings.instrument_overrides.instruments) == len(entries)


def test_an_override_keeps_what_it_sets(documented: Values) -> None:
    settings = Settings.model_validate(with_overrides(documented, [TYPED, OVERRIDE]))

    typed, other = settings.instrument_overrides.instruments
    assert typed.match.isin == "IE0000000012"
    assert (typed.type, typed.etf_kind, typed.sector, typed.country) == (
        "etf",
        "broad",
        "Diversified",
        "IE",
    )
    assert typed.tags == ["global"]
    assert (other.match.name, other.isin, other.exchange) == (
        "Plantedname Qx",
        "US0000000010",
        "XNAS",
    )
    assert other.type is None
    assert other.tags is None


def test_an_override_keeps_its_currency(documented: Values) -> None:
    entries = [{"match": {"ticker": "SYNSP"}, "currency": "USD"}, OVERRIDE]
    settings = Settings.model_validate(with_overrides(documented, entries))

    with_currency, without = settings.instrument_overrides.instruments
    assert with_currency.currency == "USD"
    assert without.currency is None


def entry(**changes: Any) -> dict[str, Any]:
    return {**OVERRIDE, **changes}


@pytest.mark.parametrize(
    ("entries", "place"),
    [
        ([entry(other=1)], "instruments.0.other"),
        ([entry(isin="US0000000011")], "instruments.0.isin"),  # wrong check digit
        ([entry(isin="us0000000010")], "instruments.0.isin"),
        ([entry(isin="US000000001")], "instruments.0.isin"),
        ([entry(isin=None, exchange=None)], "instruments.0"),  # nothing to set
        ([entry(exchange="xnas")], "instruments.0.exchange"),
        ([entry(exchange="XNA")], "instruments.0.exchange"),
        ([entry(exchange="XNAS1")], "instruments.0.exchange"),
        ([entry(exchange="")], "instruments.0.exchange"),
        ([entry(currency="usd")], "instruments.0.currency"),
        ([entry(currency="US")], "instruments.0.currency"),
        ([entry(currency="USDX")], "instruments.0.currency"),
        ([entry(currency="")], "instruments.0.currency"),
        ([entry(currency=840)], "instruments.0.currency"),
        ([entry(type="bond")], "instruments.0.type"),
        ([entry(type="")], "instruments.0.type"),
        ([entry(type="stock", etf_kind="broad")], "instruments.0.etf_kind"),
        ([entry(type="etf", etf_kind="medium")], "instruments.0.etf_kind"),
        ([entry(sector="")], "instruments.0.sector"),
        ([entry(country="")], "instruments.0.country"),
        ([entry(tags=["a", "a"])], "instruments.0.tags"),
        ([entry(tags=[""])], "instruments.0.tags.0"),
        ([entry(tags="a")], "instruments.0.tags"),
        ([{"isin": "US0000000010"}], "instruments.0.match"),  # no match
        ([entry(match={})], "instruments.0.match"),  # none of the three
        ([entry(match={"name": "A", "ticker": "B"})], "instruments.0.match"),
        ([entry(match={"name": "A", "isin": "US0000000010"})], "instruments.0.match"),
        ([entry(match={"name": "A", "ticker": "B", "isin": "US0000000010"})],
         "instruments.0.match"),
        ([entry(match={"name": ""})], "instruments.0.match.name"),
        ([entry(match={"ticker": ""})], "instruments.0.match.ticker"),
        ([entry(match={"isin": "US0000000011"})], "instruments.0.match.isin"),
        ([entry(match={"other": "A"})], "instruments.0.match.other"),
        ([entry(match="A")], "instruments.0.match"),
        # Two entries with the same match, also as matching text
        ([OVERRIDE, entry(exchange="XNYS")], "instruments"),
        ([OVERRIDE, entry(match={"name": " plantedname   QX "})], "instruments"),
        (
            [
                {"match": {"isin": "US0000000010"}, "sector": "a"},
                {"match": {"isin": "US0000000010"}, "sector": "b"},
            ],
            "instruments",
        ),
        (
            [
                {"match": {"ticker": "SYNT"}, "sector": "a"},
                {"match": {"ticker": "synt"}, "sector": "b"},
            ],
            "instruments",
        ),
        (None, "instruments"),
        ({"a": 1}, "instruments"),
    ],
)  # fmt: skip
def test_overrides_are_rejected(
    documented: Values, entries: object, place: str
) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(with_overrides(documented, entries))

    (details,) = error.value.errors()
    assert ".".join(map(str, details["loc"])) == f"instrument_overrides.{place}"
    # No message holds a name, ticker or ISIN of an entry
    for text in ("Plantedname", "US0000000010", "SYNT", "IE0000000012"):
        assert text not in str(error.value), text


def test_an_override_without_a_field_to_set_says_so(documented: Values) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(with_overrides(documented, [{"match": {"name": "A"}}]))

    (details,) = error.value.errors()
    assert details["msg"] == (
        "must set at least one of isin, exchange, currency, type, etf_kind, sector, "
        "country, tags and symbols"
    )


def test_an_override_with_a_wrong_match_says_so(documented: Values) -> None:
    for match in ({}, {"name": "A", "ticker": "B"}):
        with pytest.raises(ValidationError) as error:
            Settings.model_validate(
                with_overrides(documented, [{**OVERRIDE, "match": match}])
            )

        (details,) = error.value.errors()
        assert details["msg"] == "must have exactly one of name, ticker and isin"


def test_the_overrides_area_is_required(documented: Values) -> None:
    del documented["instrument_overrides"]

    with pytest.raises(ValidationError) as error:
        Settings.model_validate(documented)

    assert [e["loc"] for e in error.value.errors()] == [("instrument_overrides",)]


# Reference fields, benchmarks, tags and sleeve rules (spec 010, research R12)

BENCHMARK = {
    "name": "Plantedbench Qx",
    "isin": "DK0000000035",
    "exchange": "XCSE",
    "currency": "DKK",
}
BENCHMARKS = {"XCSE": None, "XNAS": None}


def with_watchlist(documented: Values, *entries: dict[str, Any]) -> Values:
    return changed(documented, "watchlist.instruments", list(entries))


def with_benchmarks(documented: Values, **entries: object) -> Values:
    return changed(
        documented, "markets.benchmark_per_market", {**BENCHMARKS, **entries}
    )


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"type": "stock"},
        {"type": "etf"},
        {"type": "etf", "etf_kind": "broad"},
        {"type": "etf", "etf_kind": "narrow"},
        {"etf_kind": "narrow"},  # an ETF, as for an override
        {"sector": "Energy", "country": "DK"},
        {"type": "stock", "sector": "Software", "country": "US"},
        {"ticker": "SYNA"},  # spec 037, US1-AS5
    ],
)
def test_watchlist_entries_accept_reference_fields(
    documented: Values, fields: dict[str, Any]
) -> None:
    settings = Settings.model_validate(
        with_watchlist(documented, {**INSTRUMENT, **fields})
    )

    (entry,) = settings.watchlist.instruments
    for key in ("type", "etf_kind", "sector", "country", "ticker"):
        assert getattr(entry, key) == fields.get(key)


@pytest.mark.parametrize(
    ("fields", "place"),
    [
        ({"type": "bond"}, "type"),
        ({"type": ""}, "type"),
        ({"type": "stock", "etf_kind": "broad"}, "etf_kind"),
        ({"type": "etf", "etf_kind": "medium"}, "etf_kind"),
        ({"sector": ""}, "sector"),
        ({"ticker": ""}, "ticker"),
        ({"country": ""}, "country"),
        ({"country": 5}, "country"),
        ({"tags": ["stock"]}, "tags"),  # a type key of the sleeve rules
        ({"tags": ["broad_etf"]}, "tags"),
        ({"tags": ["a", "narrow_etf"]}, "tags"),
    ],
)
def test_watchlist_entries_refuse_a_wrong_reference_field(
    documented: Values, fields: dict[str, Any], place: str
) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(with_watchlist(documented, {**INSTRUMENT, **fields}))

    (details,) = error.value.errors()
    assert ".".join(map(str, details["loc"])) == f"watchlist.instruments.0.{place}"


def test_a_reserved_tag_message_names_no_entry(documented: Values) -> None:
    entry = {**INSTRUMENT, "name": "Plantedname Qx", "tags": ["stock"]}

    with pytest.raises(ValidationError) as error:
        Settings.model_validate(with_watchlist(documented, entry))

    assert [e["msg"] for e in error.value.errors()] == [
        "must not use the names stock, broad_etf or narrow_etf"
    ]
    assert "Plantedname" not in str(error.value)


def test_overrides_refuse_the_tags_of_the_sleeve_type_keys(documented: Values) -> None:
    for tag in ("stock", "broad_etf", "narrow_etf"):
        with pytest.raises(ValidationError) as error:
            Settings.model_validate(
                with_overrides(documented, [entry(tags=["ai", tag])])
            )

        (details,) = error.value.errors()
        assert details["loc"][-1] == "tags"


def test_a_benchmark_is_null_or_an_entry(documented: Values) -> None:
    settings = Settings.model_validate(
        with_benchmarks(documented, XCSE=BENCHMARK, XNAS=None)
    )

    benchmarks = settings.markets.benchmark_per_market
    assert benchmarks["XNAS"] is None
    bench = benchmarks["XCSE"]
    assert bench is not None
    assert (bench.name, bench.isin, bench.exchange, bench.currency) == (
        "Plantedbench Qx",
        "DK0000000035",
        "XCSE",
        "DKK",
    )
    assert (bench.type, bench.etf_kind, bench.sector, bench.country) == (None,) * 4


def test_a_benchmark_takes_reference_fields(documented: Values) -> None:
    entry = {**BENCHMARK, "type": "etf", "etf_kind": "broad", "sector": "x"}

    settings = Settings.model_validate(with_benchmarks(documented, XCSE=entry))

    bench = settings.markets.benchmark_per_market["XCSE"]
    assert bench is not None
    assert (bench.type, bench.etf_kind, bench.sector) == ("etf", "broad", "x")


def test_a_benchmark_may_be_listed_on_another_exchange(documented: Values) -> None:
    other = {**BENCHMARK, "isin": "IE0000000012", "exchange": "XETR", "currency": "EUR"}

    settings = Settings.model_validate(with_benchmarks(documented, XNAS=other))

    bench = settings.markets.benchmark_per_market["XNAS"]
    assert bench is not None
    assert bench.exchange == "XETR"


@pytest.mark.parametrize(
    ("value", "place"),
    [
        ("Synthetic Index ETF", ""),  # the old form, as text
        ("", ""),
        (1, ""),
        ({}, ""),  # empty: every key is missing
        ({**BENCHMARK, "isin": "DK0000000036"}, ".isin"),  # a wrong check digit
        ({**BENCHMARK, "isin": "dk0000000035"}, ".isin"),
        ({**BENCHMARK, "exchange": "xcse"}, ".exchange"),
        ({**BENCHMARK, "currency": "dkk"}, ".currency"),
        ({**BENCHMARK, "name": ""}, ".name"),
        ({**BENCHMARK, "other": 1}, ".other"),
        ({**BENCHMARK, "tags": []}, ".tags"),
        ({**BENCHMARK, "type": "stock", "etf_kind": "broad"}, ".etf_kind"),
        ({**BENCHMARK, "type": "bond"}, ".type"),
        *[
            ({k: v for k, v in BENCHMARK.items() if k != missing}, f".{missing}")
            for missing in BENCHMARK
        ],
    ],
)
def test_a_benchmark_in_another_form_is_refused(
    documented: Values, value: object, place: str
) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(with_benchmarks(documented, XCSE=value))

    locs = [".".join(map(str, e["loc"])) for e in error.value.errors()]
    assert all(
        loc.startswith("markets.benchmark_per_market.XCSE" + place) for loc in locs
    ), locs
    # Neither the name nor the ISIN of the entry is in a message
    assert "Plantedbench" not in str(error.value)
    assert "DK0000000035" not in str(error.value)


def test_the_default_benchmarks_are_still_null(documented: Values) -> None:
    settings = Settings.model_validate(documented)

    assert settings.markets.benchmark_per_market == BENCHMARKS


def test_every_research_market_still_needs_a_benchmark_entry(
    documented: Values,
) -> None:
    values = changed(documented, "markets.benchmark_per_market", {"XCSE": BENCHMARK})

    with pytest.raises(ValidationError) as error:
        Settings.model_validate(values)

    (details,) = error.value.errors()
    assert details["type"] == "conflict"
    assert details["ctx"]["at"] == ["benchmark_per_market"]


@pytest.mark.parametrize(
    "key", ["US0000000010", "DK0000000019", "ai", "energy", "Stock", "broad_etf"]
)
def test_sleeve_rules_accept_isins_with_a_valid_check_digit_and_other_keys(
    documented: Values, key: str
) -> None:
    rules = {"stock": "core_stock", key: "opportunity"}

    settings = Settings.model_validate(
        changed(documented, "portfolio.sleeve_rules", rules)
    )

    assert settings.portfolio.sleeve_rules[key] == "opportunity"


@pytest.mark.parametrize(
    "key", ["US0000000011", "DK0000000018", "XS0000000000", "IE0000000013"]
)
def test_a_sleeve_rule_key_in_the_form_of_an_isin_must_pass_the_check_digit(
    documented: Values, key: str
) -> None:
    rules = {"stock": "core_stock", key: "opportunity"}

    with pytest.raises(ValidationError) as error:
        Settings.model_validate(changed(documented, "portfolio.sleeve_rules", rules))

    (details,) = error.value.errors()
    assert details["loc"] == ("portfolio", "sleeve_rules")
    assert (
        details["msg"]
        == "must not hold a key that looks like an ISIN with a wrong check digit"
    )
    assert key not in str(error.value)


def test_a_key_that_is_nearly_an_isin_is_a_tag(documented: Values) -> None:
    # Eleven characters, or a letter in the check position: not the form of an ISIN
    rules = {"US000000001": "core", "US000000001X": "core", "us0000000011": "core"}

    Settings.model_validate(changed(documented, "portfolio.sleeve_rules", rules))


# A type must be one of markets.instrument_types, for every source of instruments


def only_etf(documented: Values) -> Values:
    return changed(documented, "markets.instrument_types", ["etf"])


def cross(values: Values) -> dict[str, Any]:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(values)
    (details,) = error.value.errors()
    assert details["type"] == "cross_conflict"
    assert details["msg"] == "must be one of markets.instrument_types"
    assert details["ctx"]["other"] == "markets.instrument_types"
    return {"at": details["ctx"]["at"], "text": str(error.value)}


def test_a_type_outside_instrument_types_in_the_watchlist(documented: Values) -> None:
    values = with_watchlist(
        only_etf(documented),
        {**INSTRUMENT, "type": "etf"},
        {**INSTRUMENT, "isin": "XX0000000010", "type": "stock"},
    )

    assert cross(values)["at"] == [["watchlist", "instruments", 1, "type"]]


def test_a_type_outside_instrument_types_in_a_benchmark(documented: Values) -> None:
    values = with_benchmarks(only_etf(documented), XCSE={**BENCHMARK, "type": "stock"})

    assert cross(values)["at"] == [["markets", "benchmark_per_market", "XCSE", "type"]]


def test_a_type_outside_instrument_types_in_an_override(documented: Values) -> None:
    values = with_overrides(
        only_etf(documented),
        [entry(type="stock"), TYPED, entry(match={"ticker": "A"}, type="etf")],
    )

    assert cross(values)["at"] == [["instrument_overrides", "instruments", 0, "type"]]


def test_an_etf_kind_alone_means_an_etf(documented: Values) -> None:
    values = with_overrides(
        changed(documented, "markets.instrument_types", ["stock"]),
        [entry(etf_kind="narrow")],
    )

    assert cross(values)["at"] == [
        ["instrument_overrides", "instruments", 0, "etf_kind"]
    ]


def test_every_type_outside_the_list_is_reported_together(documented: Values) -> None:
    values = with_overrides(
        with_benchmarks(
            with_watchlist(only_etf(documented), {**INSTRUMENT, "type": "stock"}),
            XNAS={**BENCHMARK, "type": "stock"},
        ),
        [entry(type="stock")],
    )

    found = cross(values)

    assert found["at"] == [
        ["watchlist", "instruments", 0, "type"],
        ["markets", "benchmark_per_market", "XNAS", "type"],
        ["instrument_overrides", "instruments", 0, "type"],
    ]
    assert "Plantedname" not in found["text"]
    assert "Plantedbench" not in found["text"]


def test_types_in_the_list_are_accepted_everywhere(documented: Values) -> None:
    values = with_overrides(
        with_benchmarks(
            with_watchlist(documented, {**INSTRUMENT, "type": "stock"}),
            XCSE={**BENCHMARK, "type": "etf"},
        ),
        [entry(type="stock")],
    )

    Settings.model_validate(values)


# Lookup links (spec 011, contracts/settings.md)

LINK = {"label": "Synthetic register", "url": "https://example.com/register"}


def with_links(documented: Values, links: object) -> Values:
    return changed(documented, "brokers.lookup_links", links)


def test_the_documented_lookup_links_are_the_five_of_the_contract(
    documented: Values,
) -> None:
    links = Settings.model_validate(documented).brokers.lookup_links

    assert [(link.label, link.url) for link in links] == [
        (
            "Nasdaq-listed US symbols (no ISINs)",
            "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt",
        ),
        (
            "Other US-listed symbols (no ISINs)",
            "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt",
        ),
        (
            "ESMA register of instruments (ISINs, EU and Denmark)",
            "https://registers.esma.europa.eu/publication/searchRegister"
            "?core=esma_registers_firds",
        ),
        ("Nasdaq Nordic shares", "https://www.nasdaqomxnordic.com/shares"),
        ("Xetra instrument lists", "https://www.xetra.com/xetra-en/instruments"),
    ]


@pytest.mark.parametrize(
    "links",
    [
        [],
        [LINK],
        [{"label": "x", "url": "https://a.example/b?c=d#e"}],
        [{"label": "é" * 80, "url": "https://example.com"}],
        [{**LINK, "label": f"Link {n}"} for n in range(20)],
    ],
)
def test_lookup_links_are_accepted(documented: Values, links: object) -> None:
    settings = Settings.model_validate(with_links(documented, links))

    assert len(settings.brokers.lookup_links) == len(links)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("links", "place"),
    [
        ([{**LINK, "label": ""}], "0.label"),
        ([{**LINK, "label": "x" * 81}], "0.label"),
        ([{**LINK, "label": "two\nlines"}], "0.label"),
        ([{**LINK, "label": "tab\there"}], "0.label"),
        ([{**LINK, "label": "bell\x07"}], "0.label"),
        ([{**LINK, "label": 5}], "0.label"),
        ([{"url": LINK["url"]}], "0.label"),
        ([{"label": "x"}], "0.url"),
        ([LINK, {**LINK, "url": "http://example.com"}], "1.url"),
        ([LINK, LINK, {**LINK, "url": "/register"}], "2.url"),
        ([{**LINK, "url": "example.com/register"}], "0.url"),
        ([{**LINK, "url": "ftp://example.com"}], "0.url"),
        ([{**LINK, "url": "https://"}], "0.url"),
        ([{**LINK, "url": "https:///path"}], "0.url"),
        ([{**LINK, "url": "https://user:pw@example.com"}], "0.url"),
        ([{**LINK, "url": "https://exa mple.com"}], "0.url"),
        ([{**LINK, "url": ""}], "0.url"),
        ([{**LINK, "url": 5}], "0.url"),
        ([{**LINK, "extra": 1}], "0.extra"),
        (["https://example.com"], "0"),
        ([LINK] * 21, ""),
        ("https://example.com", ""),
        (None, ""),
    ],
)
def test_lookup_links_are_rejected(
    documented: Values, links: object, place: str
) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(with_links(documented, links))

    (details,) = error.value.errors()
    expected = ".".join(["brokers", "lookup_links", *([place] if place else [])])
    assert ".".join(map(str, details["loc"])) == expected
    # The message states what is expected, never the rejected value
    assert "pw@" not in str(error.value)
    assert "two" not in str(error.value)


# Spec 012: symbols on overrides and the FX calendar


SYMBOLS = {"match": {"isin": "DK0000000001"}, "symbols": {"eodhd": "SYN.CO"}}


@pytest.mark.parametrize(
    "entry",
    [
        SYMBOLS,  # alone, it is enough (US10-AS6)
        {**SYMBOLS, "symbols": {"twelvedata": "SYNT", "eodhd": "SYN.CO"}},
        {**SYMBOLS, "symbols": {"eodhd": "A"}},
        {**SYMBOLS, "symbols": {"eodhd": "a-B_c.1:2/3"}},
        {**SYMBOLS, "symbols": {"eodhd": "x" * 40}},
        {**OVERRIDE, "symbols": {"twelvedata": "SYNT"}},
    ],
)
def test_symbols_on_an_override_are_accepted(documented: Values, entry: Any) -> None:
    settings = Settings.model_validate(with_overrides(documented, [entry]))

    (stored,) = settings.instrument_overrides.instruments
    assert stored.symbols == entry["symbols"]


@pytest.mark.parametrize(
    ("symbols", "place"),
    [
        ({"finnhub": "SYN"}, "symbols.finnhub.[key]"),  # not a price provider
        ({"frankfurter": "SYN"}, "symbols.frankfurter.[key]"),
        ({}, "symbols"),
        ({"eodhd": ""}, "symbols.eodhd"),
        ({"eodhd": "x" * 41}, "symbols.eodhd"),
        ({"eodhd": "SYN CO"}, "symbols.eodhd"),
        ({"eodhd": "SYN;DROP"}, "symbols.eodhd"),
        ({"eodhd": 5}, "symbols.eodhd"),
        ("SYN.CO", "symbols"),
    ],
)
def test_bad_symbols_are_rejected_without_the_entrys_values(
    documented: Values, symbols: object, place: str
) -> None:
    entry = {
        "match": {"name": "Plantedname Qx"},
        "isin": "US0000000010",
        "symbols": symbols,
    }

    with pytest.raises(ValidationError) as error:
        Settings.model_validate(with_overrides(documented, [entry]))

    (details,) = error.value.errors()
    assert (
        ".".join(map(str, details["loc"]))
        == f"instrument_overrides.instruments.0.{place}"
    )
    for text in ("Plantedname", "US0000000010", "SYN CO", "SYN;DROP"):
        assert text not in str(error.value), text


def test_the_fx_calendar_is_a_documented_setting(documented: Values) -> None:
    assert Settings.model_validate(documented).providers.fx_calendar == "ECB"


@pytest.mark.parametrize("value", ["", None, 5, ["ECB"]])
def test_the_fx_calendar_must_be_text(documented: Values, value: object) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(changed(documented, "providers.fx_calendar", value))

    assert [e["loc"] for e in error.value.errors()] == [("providers", "fx_calendar")]


# Cost allocations (spec 015, research R13)

ALLOCATION = {
    "isin": "DK0000000035",
    "original_isin": "DK0000000019",
    "date": "2026-04-20",
    "cost_fraction": Decimal("0.10"),
}


def with_allocations(documented: Values, entries: object) -> Values:
    return changed(documented, "cost_allocations.entries", entries)


def test_cost_allocations_are_empty_by_default(documented: Values) -> None:
    assert Settings.model_validate(documented).cost_allocations.entries == []


def test_cost_allocations_a_valid_entry_keeps_an_exact_decimal_and_a_date(
    documented: Values,
) -> None:
    settings = Settings.model_validate(with_allocations(documented, [ALLOCATION]))

    (entry,) = settings.cost_allocations.entries
    assert entry.isin == "DK0000000035"
    assert entry.original_isin == "DK0000000019"
    assert entry.date == date(2026, 4, 20)
    assert entry.cost_fraction == Decimal("0.10")
    assert str(entry.cost_fraction) == "0.10"


def test_cost_allocations_two_events_on_one_date_are_accepted(
    documented: Values,
) -> None:
    other = {**ALLOCATION, "isin": "US0000000010"}

    settings = Settings.model_validate(
        with_allocations(documented, [ALLOCATION, other])
    )

    assert len(settings.cost_allocations.entries) == 2


@pytest.mark.parametrize(
    ("entry", "place"),
    [
        ({"cost_fraction": Decimal(0)}, "entries.0.cost_fraction"),
        ({"cost_fraction": Decimal(1)}, "entries.0.cost_fraction"),
        ({"cost_fraction": Decimal("-0.1")}, "entries.0.cost_fraction"),
        ({"cost_fraction": Decimal("1.5")}, "entries.0.cost_fraction"),
        ({"cost_fraction": "0.1"}, "entries.0.cost_fraction"),
        ({"cost_fraction": True}, "entries.0.cost_fraction"),
        ({"isin": "DK0000000036"}, "entries.0.isin"),
        ({"original_isin": "DK0000000018"}, "entries.0.original_isin"),
        ({"original_isin": "DK0000000035"}, "entries.0.original_isin"),
        ({"date": "2026-13-45"}, "entries.0.date"),
        ({"date": "April 20th"}, "entries.0.date"),
        ({"date": 20260420}, "entries.0.date"),
        ({"extra": "Plantedname"}, "entries.0.extra"),
    ],
)
def test_cost_allocations_bad_entries_are_rejected_without_values(
    documented: Values, entry: dict[str, Any], place: str
) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(with_allocations(documented, [{**ALLOCATION, **entry}]))

    (details,) = error.value.errors()
    assert ".".join(map(str, details["loc"])) == f"cost_allocations.{place}"
    for text in ("DK0000000035", "DK0000000019", "2026-04-20", "0.10", "Plantedname"):
        assert text not in str(error.value), text


def test_cost_allocations_the_same_isins_are_one_message(documented: Values) -> None:
    entry = {**ALLOCATION, "original_isin": ALLOCATION["isin"]}

    with pytest.raises(ValidationError) as error:
        Settings.model_validate(with_allocations(documented, [entry]))

    (details,) = error.value.errors()
    assert details["msg"] == "must differ from isin"


def test_cost_allocations_a_repeated_event_is_rejected(documented: Values) -> None:
    again = {**ALLOCATION, "cost_fraction": Decimal("0.5")}

    with pytest.raises(ValidationError) as error:
        Settings.model_validate(with_allocations(documented, [ALLOCATION, again]))

    (details,) = error.value.errors()
    assert ".".join(map(str, details["loc"])) == "cost_allocations.entries"
    assert details["msg"] == "must not repeat an event"


def test_cost_allocations_an_entry_with_a_missing_key_is_rejected(
    documented: Values,
) -> None:
    entry = {k: v for k, v in ALLOCATION.items() if k != "cost_fraction"}

    with pytest.raises(ValidationError) as error:
        Settings.model_validate(with_allocations(documented, [entry]))

    (details,) = error.value.errors()
    assert ".".join(map(str, details["loc"])) == (
        "cost_allocations.entries.0.cost_fraction"
    )


def test_cost_allocations_the_area_is_required(documented: Values) -> None:
    del documented["cost_allocations"]

    with pytest.raises(ValidationError) as error:
        Settings.model_validate(documented)

    assert [e["loc"] for e in error.value.errors()] == [("cost_allocations",)]


def test_cost_allocations_count_in_the_settings_hash(documented: Values) -> None:
    before = settings_hash(Settings.model_validate(documented))
    one = settings_hash(
        Settings.model_validate(with_allocations(documented, [ALLOCATION]))
    )
    other = {**ALLOCATION, "cost_fraction": Decimal("0.2")}
    two = settings_hash(Settings.model_validate(with_allocations(documented, [other])))

    assert len({before, one, two}) == 3


# `technicals.structure` (spec 021, REQ-002 and REQ-003)

STRUCTURE = "technicals.structure"


@pytest.mark.parametrize(
    "setting",
    [
        "min_sessions",
        "swing.left_bars",
        "swing.right_bars",
        "state.swing_comparisons",
        "zones.strong.max_age_sessions",
        "zones.strong.min_gap_sessions",
        "zones.strong.rejection_sessions",
        "zones.strong.atr_sessions",
    ],
)
@pytest.mark.parametrize("value", [0, -1])
def test_a_structure_count_below_one_is_refused_by_its_name(
    documented: Values, setting: str, value: int
) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(changed(documented, f"{STRUCTURE}.{setting}", value))

    (details,) = error.value.errors()
    assert details["loc"] == ("technicals", "structure", *setting.split("."))


@pytest.mark.parametrize(
    "setting",
    ["range.min_touches", "zones.min_touches", "zones.strong.min_touches"],
)
def test_a_structure_touch_count_below_two_is_refused(
    documented: Values, setting: str
) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(changed(documented, f"{STRUCTURE}.{setting}", 1))

    (details,) = error.value.errors()
    assert details["loc"] == ("technicals", "structure", *setting.split("."))


@pytest.mark.parametrize(
    "setting",
    [
        "swing.equal_tolerance_pct",
        "range.min_width_pct",
        "zones.width_pct",
        "zones.strong.break_margin_pct",
    ],
)
def test_a_structure_percentage_may_be_zero_and_not_negative(
    documented: Values, setting: str
) -> None:
    Settings.model_validate(changed(documented, f"{STRUCTURE}.{setting}", Decimal(0)))

    with pytest.raises(ValidationError) as error:
        Settings.model_validate(
            changed(documented, f"{STRUCTURE}.{setting}", Decimal("-0.01"))
        )

    (details,) = error.value.errors()
    assert details["loc"] == ("technicals", "structure", *setting.split("."))


@pytest.mark.parametrize("value", [Decimal(0), Decimal("-0.5")])
def test_the_smallest_typical_rejection_must_be_above_zero(
    documented: Values, value: Decimal
) -> None:
    setting = "zones.strong.rejection_min_atr"
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(changed(documented, f"{STRUCTURE}.{setting}", value))

    (details,) = error.value.errors()
    assert details["loc"] == ("technicals", "structure", *setting.split("."))
    assert details["msg"] == "must be a number above 0"  # no value in it


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("zones.strong.min_gap_sessions", 1),
        ("zones.strong.rejection_sessions", 1),
        ("zones.strong.atr_sessions", 1),
        ("zones.strong.break_margin_pct", Decimal(0)),
        ("zones.strong.rejection_min_atr", Decimal("0.01")),
    ],
)
def test_the_new_strength_keys_are_accepted_at_their_boundaries(
    documented: Values, setting: str, value: object
) -> None:
    found = Settings.model_validate(
        changed(documented, f"{STRUCTURE}.{setting}", value)
    )

    assert found.technicals.structure.zones.strong is not None


def test_the_strength_keys_reach_the_structure_parameters(documented: Values) -> None:
    found = Settings.model_validate(documented).technicals.structure.parameters()

    assert found.strong_min_gap_sessions == 10
    assert found.strong_break_margin_pct == Decimal("1.0")
    assert found.strong_rejection_sessions == 10
    assert found.strong_rejection_min_atr == Decimal("2.0")
    assert found.strong_atr_sessions == 14


def test_the_shipped_file_gives_the_documented_strength_defaults(root: Path) -> None:
    write_one_account_override(root)

    found = load(Settings, root, {}).settings.technicals.structure.zones.strong

    assert found.model_dump() == {
        "min_touches": 3,
        "max_age_sessions": 120,
        "min_gap_sessions": 10,
        "break_margin_pct": Decimal("1.0"),
        "rejection_sessions": 10,
        "rejection_min_atr": Decimal("2.0"),
        "atr_sessions": 14,
    }


def test_a_local_file_with_only_the_two_old_strong_keys_still_loads(
    root: Path,
) -> None:
    # SC-007: the five new keys take the shipped values
    local = root / "config/local/technicals.yaml"
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_text(
        "structure: {zones: {strong: {min_touches: 4, max_age_sessions: 100}}}",
        encoding="utf-8",
    )
    write_one_account_override(root)

    found = load(Settings, root, {}).settings.technicals.structure.zones.strong

    assert (found.min_touches, found.max_age_sessions) == (4, 100)
    assert found.min_gap_sessions == 10
    assert found.break_margin_pct == Decimal("1.0")
    assert found.rejection_sessions == 10
    assert found.rejection_min_atr == Decimal("2.0")
    assert found.atr_sessions == 14


def test_a_local_file_can_change_each_new_strength_key(root: Path) -> None:
    local = root / "config/local/technicals.yaml"
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_text(
        "structure: {zones: {strong: {min_gap_sessions: 5, break_margin_pct: 2.0, "
        "rejection_sessions: 7, rejection_min_atr: 1.5, atr_sessions: 20}}}",
        encoding="utf-8",
    )
    write_one_account_override(root)

    found = load(Settings, root, {}).settings.technicals.structure.parameters()

    assert found.strong_min_gap_sessions == 5
    assert found.strong_break_margin_pct == Decimal("2.0")
    assert found.strong_rejection_sessions == 7
    assert found.strong_rejection_min_atr == Decimal("1.5")
    assert found.strong_atr_sessions == 20


@pytest.mark.parametrize(
    ("changes", "at", "other"),
    [
        # left 5 + right 5 + 1 = 11
        (
            {"min_sessions": 10},
            "structure.min_sessions",
            "structure.swing.left_bars",
        ),
        ({"min_sessions": 261}, "structure.min_sessions", "history_days"),
        (
            {"zones.min_touches": 4},
            "structure.zones.strong.min_touches",
            "structure.zones.min_touches",
        ),
    ],
)
def test_a_broken_rule_between_structure_keys_names_them_and_no_value(
    documented: Values, changes: dict[str, int], at: str, other: str
) -> None:
    values = documented
    for setting, value in changes.items():
        values = changed(values, f"{STRUCTURE}.{setting}", value)

    with pytest.raises(ValidationError) as error:
        Settings.model_validate(values)

    (details,) = error.value.errors()
    assert details["type"] == "conflict"
    assert details["ctx"]["at"] == [at]
    assert details["ctx"]["other"] == other
    assert not any(str(value) in details["msg"] for value in changes.values())


@pytest.mark.parametrize(
    "changes",
    [{"min_sessions": 11}, {"min_sessions": 260}, {"zones.min_touches": 3}],
)
def test_the_structure_rules_are_accepted_at_their_boundaries(
    documented: Values, changes: dict[str, int]
) -> None:
    values = documented
    for setting, value in changes.items():
        values = changed(values, f"{STRUCTURE}.{setting}", value)

    Settings.model_validate(values)


def test_a_local_file_overrides_a_structure_value(root: Path) -> None:
    # SC-001: every number can be changed without a code change
    local = root / "config/local/technicals.yaml"
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_text("structure: {zones: {width_pct: 2.5}}", encoding="utf-8")
    (root / "config/local/portfolio.yaml").write_text(
        f"accounts: {VALID_ACCOUNT_INLINE}", encoding="utf-8"
    )

    found = load(Settings, root, {}).settings.technicals.structure

    assert found.zones.width_pct == Decimal("2.5")
    assert found.zones.min_touches == 2
    assert found.parameters().zone_width_pct == Decimal("2.5")
