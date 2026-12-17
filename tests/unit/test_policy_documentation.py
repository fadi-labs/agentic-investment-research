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


def test_isin_concentration_and_caps_are_documented_consistently() -> None:
    model = _read("docs/architecture/domain-model.md")
    settings = _read("docs/guide/investment-settings.md")
    reference = _read("docs/guide/reference.md")
    policy_brd = _read("docs/brd/02-investment-policy.md")
    functional_brd = _read("docs/brd/03-functional-requirements.md")
    phase = _read("docs/phases/phase-02-data-foundation.md")

    for text in (
        "same non-null ISIN",
        "no-ISIN identities remain singletons",
        "Currency, sector and geography remain listing-based",
        "strictest non-null limit governs",
    ):
        assert text in model
    assert "combined weight" in settings
    assert "strictest" in settings
    assert "trading-currency exposure" in reference
    assert "same non-null ISIN count as one holding" in policy_brd
    assert "count a non-null ISIN once across its listings" in functional_brd
    assert "equivalent to the strictest limit" in phase
