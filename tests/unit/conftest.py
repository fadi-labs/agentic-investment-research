import logging
import os
import shutil
import sys
import threading
import warnings
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

CONFIG = Path(__file__).parents[2] / "config"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A folder with the real `config/`, but never the maintainer's own settings."""
    shutil.copytree(CONFIG, tmp_path / "config", ignore=shutil.ignore_patterns("local"))
    return tmp_path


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
def restored_process() -> Iterator[None]:
    """Undo what telemetry changes in the process, which the app itself never does."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    hooks = sys.excepthook, threading.excepthook, sys.unraisablehook
    # Pytest's own hooks would hide what Python prints
    sys.excepthook = sys.__excepthook__
    threading.excepthook = threading.__excepthook__
    sys.unraisablehook = sys.__unraisablehook__
    environment = dict(os.environ)
    with warnings.catch_warnings():
        yield
        logging.captureWarnings(False)
    root.handlers[:] = handlers
    root.setLevel(level)
    sys.excepthook, threading.excepthook, sys.unraisablehook = hooks
    os.environ.clear()
    os.environ.update(environment)


@pytest.fixture
def documented() -> dict[str, dict[str, Any]]:
    """The defaults in the specs of slices 2 and 3, written by hand, with their types."""
    return {
        "portfolio": {
            "currencies": ["DKK", "USD", "EUR"],
            "base_currency": "DKK",
            "accounts": [],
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
            "on_cap_reached": "rules_only_digest",
        },
        "markets": {
            "research_markets": ["XCSE", "XNYS", "XNAS"],
            "tracked_only_markets": ["XETR"],
            "instrument_types": ["stock", "etf"],
            "exchange_calendars": {
                "XCSE": "XCSE",
                "XNYS": "XNYS",
                "XNAS": "XNAS",
                "XETR": "XETR",
            },
            "timezone": "Europe/Copenhagen",
            "benchmark_per_market": {"XCSE": None, "XNYS": None, "XNAS": None},
        },
        "watchlist": {"max_size": 40, "instruments": []},
        "brokers": {
            "enabled": ["nordnet"],
            "mappings_folder": "config/brokers",
            "import_folder": "data/imports",
            "processed_folder": "data/imports/processed",
            "failed_folder": "data/imports/failed",
            "check_on_run": True,
            "watch_folder": False,
            "watch_settle_seconds": 5,
            "max_file_mb": 20,
            "stale_after_days": 7,
        },
        "providers": {
            "prices": {
                "routing": {
                    "XNYS": "twelvedata",
                    "XNAS": "twelvedata",
                    "XCSE": "eodhd",
                    "fallback": "holdings_export",
                }
            },
            "fx": "frankfurter",
            "filings": {"us": "sec_edgar"},
            "announcements": {"dk": "nasdaq_nordic_rss"},
            "news": "finnhub",
            "twelvedata": {
                "rate_limit": {"requests": 800, "per": "day"},
                "timeout_seconds": 15,
                "max_retries": 3,
            },
            "eodhd": {
                "rate_limit": {"requests": 20, "per": "day"},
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
            "finnhub_api_key": None,
        },
        "schedule": {
            "daily_run_time": "22:30",
            "run_on": "any_research_market_open",
            "catch_up_missed_runs": True,
            "max_catch_up_days": 5,
            "backup_time": "03:00",
            "backup_retention_days": 14,
        },
        "notifications": {
            "channel": "email",
            "email": {"smtp_host": None, "smtp_port": None, "from": None, "to": None},
            "digest": {"enabled": True, "send_when_nothing_found": True},
            "alerts": {
                "enabled": True,
                "max_per_week": 5,
                "big_event_rules": {
                    "holding_price_move": Decimal("0.05"),
                    "holding_filing_types_us": ["8-K"],
                    "holding_announcement": True,
                    "policy_breach": True,
                },
            },
            "quiet_hours": None,
            "smtp_username": None,
            "smtp_password": None,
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
            "endpoint": None,
            "client_id": None,
            "tenant_id": None,
            "certificate_path": None,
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
            "digest_summary": True,
        },
        "rules": {
            "price_move_day_threshold": Decimal("0.05"),
            "price_move_from_basis_threshold": None,
            "filing_types_us": ["8-K", "10-Q", "10-K"],
            "news_lookback_hours": 36,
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
                "error_type",
                "error_location",
            ],
            "tracing": {
                "exporter": "none",
                "otlp_endpoint": "http://localhost:4318/v1/traces",
                "otlp_timeout_seconds": 5,
            },
        },
        "retention": {"reports_days": 365, "imports_days": 365},
    }
