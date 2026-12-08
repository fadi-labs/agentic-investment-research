import shutil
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
def documented() -> dict[str, dict[str, Any]]:
    """The 21 defaults in specs/002-typed-settings/spec.md, with their types."""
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
    }
