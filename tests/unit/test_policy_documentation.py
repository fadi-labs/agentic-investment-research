"""Documentation acceptance for active policy checks and the shared synthetic demo."""

from pathlib import Path

ROOT = Path(__file__).parents[2]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_demo_readme_maps_policy_and_simulation_cases_to_synthetic_fixtures() -> None:
    readme = _read("tests/fixtures/synthetic/demo/README.md")

    for text in (
        "18 transactions",
        "Opportunity One",
        "Opportunity Two",
        "DK0000000175",
        "DK0000000183",
        "103,088.4921 DKK",
        "7.201466",
        "16.332256",
        "11.389961",
        "2026-10-08",
        "Phase 3 and 5",
        "14 transactions and 2 holdings",
        "planted Motors reconciliation difference",
    ):
        assert text in readme


def test_domain_model_documents_unavailable_provenance_and_simulation_values() -> None:
    model = _read("docs/architecture/domain-model.md")

    for text in (
        "`InvestmentPolicy`",
        "`PolicyResult`",
        "`ReviewBasis`",
        "`PolicyEvaluation`",
        "`PurchaseSimulation`",
        "stale flag",
        "unavailable reason",
        "settings hash/version",
        "before/after",
        "never stored",
    ):
        assert text in model


def test_guides_describe_slice_nine_as_active_without_changing_defaults() -> None:
    settings = _read("docs/guide/investment-settings.md")
    reference = _read("docs/guide/reference.md")
    how_it_works = _read("docs/guide/how-it-works.md")

    assert "Phase 2, slice 9" in settings
    assert "Current policy checks" in settings
    assert "7% single-stock cap" in settings
    assert "no broad ETF cap" in settings
    assert "`over_limit_existing — info (above cap)`" in settings
    assert (
        "Policy checks and purchase simulation (Phase 2, slice 9) | Works" in reference
    )
    assert "current policy results" in reference
    assert "Freshness only" not in reference
    assert "Policy checks are computed" in how_it_works
