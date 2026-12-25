from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

VALID_ACCOUNT = {
    "id": "main",
    "broker": "nordnet",
    "type": "regular",
    "label": "Synthetic",
}
VALID_ACCOUNT_INLINE = "[{id: main, broker: nordnet, type: regular, label: Synthetic}]"

# `technicals.structure.zones.strong` as shipped (spec 032, REQ-002)
STRONG_ZONE: dict[str, Any] = {
    "min_touches": 3,
    "max_age_sessions": 120,
    "min_gap_sessions": 10,
    "break_margin_pct": Decimal("1.0"),
    "rejection_sessions": 10,
    "rejection_min_atr": Decimal("2.0"),
    "atr_sessions": 14,
}


def write_one_account_override(root: Path) -> None:
    """Give a copied configuration one synthetic Nordnet account."""
    file = root / "config/local/portfolio.yaml"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(f"accounts: {VALID_ACCOUNT_INLINE}\n", encoding="utf-8")


@pytest.fixture
def valid_settings_files(root: Path) -> Path:
    """A copied configuration that satisfies the one-account startup boundary."""
    portfolio = root / "config/portfolio.yaml"
    text = portfolio.read_text(encoding="utf-8")
    portfolio.write_text(
        text.replace("accounts: []", f"accounts: {VALID_ACCOUNT_INLINE}"),
        encoding="utf-8",
    )
    write_one_account_override(root)
    return root


@pytest.fixture
def fake_values() -> dict[str, str]:
    """Private values that must never appear in logs, traces or error messages.

    The token looks like a class name, and the others contain enough digits not to occur
    in a random id or a timestamp.
    """
    return {
        "account_number": "9182736455",
        "quantity": "73921846",
        "amount": "48213572.50 DKK",
        "token": "FakeTokenZq7Xw9",
    }


@pytest.fixture
def account_secrets() -> dict[str, str]:
    """Distinct synthetic values that settings diagnostics must never reveal."""
    number = "SyntheticAccountNumber9182736455"
    hashed = "SyntheticAccountHashZq7Xw9Vk3Lm8"
    return {
        "enabled_broker": "EnabledBrokerConfidentialQx7",
        "account_broker": "AccountBrokerConfidentialRk4",
        "account_id": f"AccountId{number}",
        "account_label": f"AccountLabel{hashed}",
        "account_number": number,
        "account_hash": hashed,
    }


@pytest.fixture
def documented() -> dict[str, dict[str, Any]]:
    """The defaults in brd/08, written by hand, with their types."""
    return {
        "portfolio": {
            "currencies": ["DKK", "USD", "EUR"],
            "base_currency": "DKK",
            "accounts": [dict(VALID_ACCOUNT)],
            "sleeve_rules": {"broad_etf": "core", "stock": "core_stock"},
        },
        "policy": {
            "max_single_stock_weight": Decimal("0.07"),
            "max_broad_etf_weight": None,
            "max_narrow_etf_weight": Decimal("0.15"),
            "opportunity_sleeve_cap": Decimal("0.15"),
            "opportunity_sleeve_mode": "paper",
            "review_drop_threshold": Decimal("0.10"),
            "review_drop_basis": {
                "core": "purchase_price",
                "core_stock": "purchase_price",
                "opportunity": "recent_high",
            },
            "max_data_age_trading_days": 1,
            "min_sources_per_material_claim": 1,
            "max_critic_rounds": 1,
            "limit_scope": "new_positions",
        },
        "budget": {
            "currency": "DKK",
            "model_monthly_cap": Decimal(50),
            "model_monthly_warn_at": Decimal(40),
            "data_monthly_cap": Decimal(50),
            "live_eval_monthly_runs": 3,
            "on_cap_reached": "rules_only_report",
            "alert_recipient": None,
        },
        "markets": {
            "research_markets": ["XCSE", "XNAS"],
            "tracked_only_markets": ["XETR"],
            "instrument_types": ["stock", "etf"],
            "exchange_calendars": {
                "XCSE": "XCSE",
                "XNYS": "XNYS",
                "XNAS": "XNAS",
                "ARCX": "XNYS",
                "XASE": "XNYS",
                "XETR": "XETR",
            },
            "timezone": "Europe/Copenhagen",
            "benchmark_per_market": {
                "XCSE": None,
                "XNAS": None,
            },
        },
        "watchlist": {"max_size": 40, "instruments": []},
        "instrument_overrides": {"instruments": []},
        "cost_allocations": {"entries": []},
        "brokers": {
            "enabled": ["nordnet"],
            "mappings_folder": "config/brokers",
            "import_folder": "data/imports",
            "processed_folder": "data/imports/processed",
            "failed_folder": "data/imports/failed",
            "max_file_mb": 20,
            "stale_after_days": 7,
            "lookup_links": [
                {
                    "label": "Nasdaq-listed US symbols (no ISINs)",
                    "url": "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt",
                },
                {
                    "label": "Other US-listed symbols (no ISINs)",
                    "url": "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt",
                },
                {
                    "label": "ESMA register of instruments (ISINs, EU and Denmark)",
                    "url": "https://registers.esma.europa.eu/publication/searchRegister?core=esma_registers_firds",
                },
                {
                    "label": "Nasdaq Nordic shares",
                    "url": "https://www.nasdaqomxnordic.com/shares",
                },
                {
                    "label": "Xetra instrument lists",
                    "url": "https://www.xetra.com/xetra-en/instruments",
                },
            ],
            "account_hash_key": None,
        },
        "providers": {
            "prices": {
                "routing": {
                    "XCSE": ["eodhd"],
                    "XNYS": ["massive"],
                    "XNAS": ["massive"],
                    "XETR": ["eodhd"],
                    "XSTO": ["eodhd"],
                    "ARCX": ["massive"],
                    "XASE": ["massive"],
                    "fallback": ["holdings_export"],
                },
                "max_wait_seconds": 300,
                "split_list_max_age_days": 1,
            },
            "fx": "frankfurter",
            "fx_calendar": "ECB",
            "filings": {"us": "sec_edgar"},
            "announcements": {"dk": "nasdaq_nordic_rss"},
            "news": "finnhub",
            "twelvedata": {
                "rate_limit": {"requests": 8, "per": "minute"},
                "timeout_seconds": 15,
                "max_retries": 3,
            },
            "eodhd": {
                "rate_limit": {"requests": 20, "per": "day"},
                "timeout_seconds": 15,
                "max_retries": 3,
            },
            "massive": {
                "rate_limit": {"requests": 5, "per": "minute"},
                "timeout_seconds": 15,
                "max_retries": 3,
            },
            "frankfurter": {
                "rate_limit": {"requests": 10, "per": "minute"},
                "timeout_seconds": 15,
                "max_retries": 3,
            },
            "sec_edgar": {
                "rate_limit": {"requests": 5, "per": "second"},
                "timeout_seconds": 15,
                "max_retries": 3,
            },
            "nasdaq_nordic_rss": {
                "rate_limit": {"requests": 1, "per": "minute"},
                "timeout_seconds": 15,
                "max_retries": 3,
            },
            "finnhub": {
                "rate_limit": {"requests": 30, "per": "minute"},
                "timeout_seconds": 15,
                "max_retries": 3,
            },
            "cache_ttl": {"prices_hours": 12, "reference_data_days": 7},
            "twelvedata_api_key": None,
            "eodhd_api_key": None,
            "massive_api_key": None,
            "finnhub_api_key": None,
            "sec_edgar_contact": None,
        },
        "models": {
            "deployment_type": "global_standard",
            "resource_region": "swedencentral",
            "prices_per_million_tokens": {
                "gpt-5-nano": {"input": Decimal("0.05"), "output": Decimal("0.40")},
                "gpt-5-mini": {"input": Decimal("0.25"), "output": Decimal("2.00")},
                "gpt-4.1-mini": {"input": Decimal("0.40"), "output": Decimal("1.60")},
            },
            "price_currency": "USD",
            "deployment_capacity": 50,
            "agents": {
                "triage": {
                    "model": "gpt-5-nano",
                    "max_output_tokens": 6000,
                    "reasoning_effort": "low",
                    "timeout_seconds": 60,
                    "max_tool_calls": 8,
                },
                "research": {
                    "model": "gpt-5-mini",
                    "max_output_tokens": 8000,
                    "reasoning_effort": "medium",
                    "timeout_seconds": 60,
                    "max_tool_calls": 8,
                },
                "critic": {
                    "model": "gpt-5-mini",
                    "max_output_tokens": 4000,
                    "reasoning_effort": "medium",
                    "timeout_seconds": 60,
                    "max_tool_calls": 8,
                },
                "portfolio_assessor": {
                    "model": "gpt-5-mini",
                    "max_output_tokens": 4000,
                    "reasoning_effort": "medium",
                    "timeout_seconds": 60,
                    "max_tool_calls": 8,
                },
            },
            "run": {"max_research_items": 8},
            "api": "responses",
            "store_responses": False,
            "structured_output": {"strict": True},
            "auth": {
                "disable_local_auth": True,
                "mode": "entra",
                "credential_chain": ["environment", "azure_cli"],
                "token_scope": "https://ai.azure.com/.default",
                "role": "Cognitive Services User",
            },
            "max_retries": 2,
            "retry_backoff_seconds": Decimal("2"),
            "token_check_timeout_seconds": Decimal("10"),
            "endpoint": None,
            "client_id": None,
            "tenant_id": None,
            "certificate_path": None,
            "subscription_id": None,
            "resource_group": None,
            "resource_name": None,
            "project_name": None,
        },
        "evaluation": {
            "judge": {"model": "gpt-4.1-mini"},
            "evaluators": ["groundedness", "relevance", "coherence", "rubric"],
            "agent_evaluators": {
                "research": [
                    "intent_resolution",
                    "task_adherence",
                    "tool_call_accuracy",
                ],
                "portfolio_assessor": [],
                "triage": [],
                "critic": [],
            },
            "thresholds": {
                "groundedness": Decimal(3),
                "relevance": Decimal(3),
                "coherence": Decimal(3),
                "intent_resolution": Decimal(3),
                "tool_call_accuracy": Decimal(3),
            },
            "rubric_path": "evaluation_datasets/rubric",
            "log_to_foundry": True,
            "golden_set_path": "evaluation_datasets/golden",
            "smoke_subset_size": 8,
            "regression_tolerance_pp": Decimal(10),
            "judge_min_agreement": Decimal("0.8"),
            "github_repository": None,
        },
        "guardrails": {
            "guardrail_name": "research-guardrail",
            "content_filters": {"severity": "medium"},
            "prompt_shields": {
                "user_prompt_attack": "block",
                "document_attack": "block",
                "spotlighting": False,
            },
            "evidence_as_documents": True,
            "on_input_blocked": "skip_item",
            "on_output_filtered": "insufficient_evidence",
            "retry_on_block": False,
        },
        "privacy": {
            "share_with_models": {
                "purchase_price_per_share": True,
                "unrealised_gain_pct": True,
                "days_held": True,
                "weights": True,
            }
        },
        "technicals": {
            "history_days": 260,
            "use_adjusted_prices": True,
            "indicators": {
                "sma": [20, 50, 200],
                "ema": [12, 26],
                "macd": {"fast": 12, "slow": 26, "signal": 9},
                "rsi": {"period": 14},
                "atr": {"period": 14},
                "range_52w": True,
                "volume_ratio": {"period": 20},
                "relative_strength": {"lookback_days": 63},
            },
            "triggers": {
                "close_below_sma": {
                    "enabled": True,
                    "period": 200,
                    "applies_to": "holdings",
                },
                "rsi_extreme": {
                    "enabled": True,
                    "oversold": Decimal(30),
                    "overbought": Decimal(70),
                    "applies_to": "watchlist",
                },
            },
            "paper_trade": {
                "stop_atr_multiple": Decimal("2.0"),
                "target_atr_multiple": Decimal("3.0"),
            },
            "structure": {
                "min_sessions": 60,
                "swing": {
                    "left_bars": 5,
                    "right_bars": 5,
                    "equal_tolerance_pct": Decimal("1.0"),
                },
                "state": {"swing_comparisons": 1},
                "range": {"min_touches": 2, "min_width_pct": Decimal("3.0")},
                "zones": {
                    "width_pct": Decimal("1.5"),
                    "min_touches": 2,
                    "strong": dict(STRONG_ZONE),
                },
            },
        },
        "analytics": {
            "cost_basis_method": "average",
            "reconcile_tolerance": {
                "quantity": Decimal(0),
                "value_pct": Decimal("0.5"),
            },
            "risk_window_days": 252,
            "min_history_days": 60,
            "return_periods": ["1m", "3m", "ytd", "1y", "since_start"],
            "concentration": {"top_n": 5},
        },
        "track_record": {
            "horizons": [5, 20, 60],
            "large_move_pct": Decimal(5),
            "min_cases": 20,
            "confidence_interval": {
                "method": "bootstrap",
                "level": Decimal("0.9"),
                "resamples": 1000,
            },
            "scorecard": {"frequency": "monthly"},
            "report_summary": True,
        },
        "rules": {
            "price_move_day_threshold": Decimal("0.05"),
            "price_move_from_basis_threshold": None,
            "filing_types_us": ["8-K", "10-Q", "10-K"],
            "max_lookback_days": 14,
        },
        "evidence": {
            "text_limit_chars": 200000,
            "lookback_days": 400,
            "enabled_providers": [],
            "feed_max_response_bytes": 1048576,
            "feed_title_limit_chars": 300,
        },
        "research_tools": {
            "max_price_bars": 120,
            "max_documents": 10,
            "max_fundamental_periods": 8,
            "max_document_chars": 4000,
            "max_period_days": 90,
            "default_period_days": 30,
            "max_holdings": 50,
        },
        "reports": {
            "folder": "data/reports",
            "format": ["markdown", "html"],
            "disclaimer": (
                "Research and decision support only. This is not financial or tax "
                "advice, and results are not guaranteed. You make your own investment "
                "decisions."
            ),
        },
        "logging": {
            "level": "INFO",
            "allowed_fields": [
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
            ],
            "tracing": {
                "exporter": "none",
                "otlp_endpoint": "http://localhost:4318/v1/traces",
                "otlp_timeout_seconds": 5,
            },
        },
        "retention": {"reports_days": 365, "imports_days": 365, "backups_days": 14},
        "database": {
            "host": "127.0.0.1",
            "port": 5432,
            "name": "research_dev",  # the profile that is used without AIR_PROFILE
            "connect_timeout_seconds": 5,
            "migration_timeout_seconds": 60,
            "user": None,
            "password": None,
        },
    }


@pytest.fixture
def unconfigured(documented: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The raw shipped values, whose empty account list needs user configuration."""
    documented["portfolio"]["accounts"] = []
    return documented
