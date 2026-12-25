"""Settings adapter tests for effective, research-independent policy snapshots."""

import ast
from decimal import Decimal
from pathlib import Path

from agentic_investment_research.application.policy.policy import investment_policy
from agentic_investment_research.application.settings.settings import (
    SETTINGS_VERSION,
    settings_hash,
)
from agentic_investment_research.application.settings.settings_models import Settings


def test_adapter_copies_each_effective_policy_value_and_provenance(
    documented: dict[str, object],
) -> None:
    settings = Settings.model_validate(documented)

    found = investment_policy(settings)

    assert found.max_single_stock_weight == Decimal("0.07")
    assert found.max_broad_etf_weight is None
    assert found.max_narrow_etf_weight == Decimal("0.15")
    assert found.opportunity_sleeve_cap == Decimal("0.15")
    assert found.opportunity_sleeve_mode == "paper"
    assert found.review_drop_threshold == Decimal("0.10")
    assert dict(found.review_drop_basis) == {
        "core": "purchase_price",
        "core_stock": "purchase_price",
        "opportunity": "recent_high",
    }
    assert found.max_data_age_trading_days == 1
    assert found.limit_scope == "new_positions"
    assert found.settings_hash == settings_hash(settings)
    assert found.settings_version == SETTINGS_VERSION


def test_adapter_hash_and_overrides_follow_effective_settings(
    documented: dict[str, object],
) -> None:
    settings = Settings.model_validate(documented)
    other = Settings.model_validate(
        {
            **documented,
            "policy": {**documented["policy"], "limit_scope": "all_positions"},
        }  # type: ignore[misc]
    )

    first = investment_policy(settings)
    second = investment_policy(other)

    assert first.limit_scope == "new_positions"
    assert second.limit_scope == "all_positions"
    assert first.settings_hash != second.settings_hash


def test_domain_policy_module_has_no_settings_or_environment_access() -> None:
    path = (
        Path(__file__).parents[2]
        / "src/agentic_investment_research/domain/policy/investment_policy.py"
    )
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imports = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    assert not any(
        name.startswith(
            (
                "os",
                "pathlib",
                "agentic_investment_research.application.settings.settings",
            )
        )
        for name in imports
    )
