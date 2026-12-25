"""The one allowlist of what a prompt or tool result may contain (spec 026, T002, T007).

Every name and value below is made up. The tables of docs/brd/09-data-sent-to-models.md
are read from the file, so a change to the page or the code alone fails here.
"""

import itertools
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

from agentic_investment_research.domain.allowlist import (
    ALLOWED,
    ALLOWED_CATEGORIES,
    NEVER_SENT,
    Allowed,
    DisallowedField,
    Narrowing,
    allowed_for,
    enforce,
)

BRD = Path(__file__).parents[2] / "docs/brd/09-data-sent-to-models.md"
FLAGS = ("purchase_price_per_share", "unrealised_gain_pct", "days_held", "weights")
COMBINATIONS = [
    Narrowing(**dict(zip(FLAGS, values, strict=True)))
    for values in itertools.product((True, False), repeat=4)
]


def paths(tree: Allowed, prefix: str = "") -> Iterator[str]:
    """Every path of the tree, groups and leaves."""
    for name, child in tree.items():
        here = f"{prefix}.{name}" if prefix else name
        yield here
        if child is not None:
            yield from paths(child, here)


def table_first_column(heading: str) -> list[str]:
    """The first column of the table under `## <heading>` on the page."""
    lines = BRD.read_text(encoding="utf-8").splitlines()
    start = lines.index(f"## {heading}")
    names: list[str] = []
    for line in lines[start + 1 :]:
        if line.startswith("## "):
            break
        if line.startswith("|"):
            cell = line.split("|")[1].strip()
            if cell and cell != "Category" and not set(cell) <= {"-", " "}:
                names.append(cell)
    return names


# US1-AS2: a field outside the tree is refused, never dropped


def test_a_payload_inside_the_tree_is_accepted() -> None:
    enforce(
        {
            "tool": "get_news",
            "instrument": {"name": "Synthetic A", "isin": "XX0000000002"},
            "data": {"documents": {"items": [{"title": "t", "text": "x"}]}},
            "notes": ["a", "b"],
            "shortened": None,
        },
        ALLOWED,
    )


@pytest.mark.parametrize(
    ("payload", "path"),
    [
        ({"quantity": 5}, "quantity"),
        (
            {"instrument": {"name": "A", "account_number": "SE-1"}},
            "instrument.account_number",
        ),
        (
            {
                "data": {
                    "price_history": {"bars": [{"close": "1", "market_value": "9"}]}
                }
            },
            "data.price_history.bars[].market_value",
        ),
        ({"notes": [{"quantity": 1}]}, "notes[]"),
        ({"instrument": "free text"}, "instrument"),
        ({"instrument": {"name": {"nested": "x"}}}, "instrument.name"),
    ],
)
def test_a_field_outside_the_tree_is_refused_at_any_depth(
    payload: dict[str, object], path: str
) -> None:
    with pytest.raises(DisallowedField) as error:
        enforce(payload, ALLOWED)

    assert error.value.path == path
    # The message names the path and nothing else
    assert str(error.value) == path


def test_a_value_of_a_type_that_is_not_json_is_refused() -> None:
    from decimal import Decimal

    for value in (Decimal("1.5"), 1.5, b"x", object()):
        with pytest.raises(DisallowedField):
            enforce({"instrument": {"name": value}}, ALLOWED)


def test_strings_are_not_scanned_for_values() -> None:
    # Leaves that are strings are not searched; the tools build them from stored data
    enforce({"notes": ["quantity 5 account_number SE-1"]}, ALLOWED)


# US1-AS4: the tree and the brd/09 tables agree


def test_the_never_sent_categories_are_those_of_the_table() -> None:
    assert list(NEVER_SENT) == table_first_column("Never sent")


@pytest.mark.parametrize(("category", "names"), list(NEVER_SENT.items()))
def test_every_never_sent_category_is_refused(
    category: str, names: tuple[str, ...]
) -> None:
    assert names, category
    for name in names:
        for payload in (
            {name: "x"},
            {"instrument": {name: "x"}},
            {"position": {name: "x"}},
            {"data": {"price_history": {"bars": [{name: "x"}]}}},
            {"portfolio": [{name: "x"}]},
        ):
            with pytest.raises(DisallowedField):
                enforce(payload, ALLOWED)
        # And no key of the tree is called so, at any depth
        assert name not in {
            path.rsplit(".", 1)[-1].removesuffix("[]") for path in paths(ALLOWED)
        }


def test_the_allowed_categories_are_those_of_the_table() -> None:
    assert list(ALLOWED_CATEGORIES) == table_first_column("Allowed")


def test_every_allowed_category_names_paths_of_the_tree_and_every_group_is_in_one() -> (
    None
):
    every = set(paths(ALLOWED))
    covered: set[str] = set()
    for category, where in ALLOWED_CATEGORIES.items():
        assert where, category
        assert set(where) <= every, category
        covered |= set(where)
    # The groups are the top-level keys that are not part of a result's envelope
    envelope = {"tool", "generated_at", "as_of", "notes", "shortened", "data"}
    groups = {name for name in ALLOWED if name not in envelope}
    assert groups <= {path.split(".")[0] for path in covered}


def test_no_tool_field_carries_an_amount_or_a_quantity_name() -> None:
    names = {path.rsplit(".", 1)[-1] for path in paths(ALLOWED)}

    for forbidden in ("quantity", "amount", "value_amount", "cash", "cost_basis"):
        assert forbidden not in names


# US1-AS3, REQ-005: the setting only narrows


_RESULT_LISTS = (
    "portfolio.policy.results",
    "portfolio.simulation.before.results",
    "portfolio.simulation.after.results",
)
# Every field each value turns off (spec 036, research R6). Listed by hand, so that a
# path the code forgets fails here
REMOVED_BY = {
    "purchase_price_per_share": {"position.average_purchase_price"},
    "unrealised_gain_pct": {
        "position.unrealised_gain_pct",
        "portfolio.holdings.listings.unrealised_gain_pct",
        *(f"{where}.drop_pct" for where in _RESULT_LISTS),
    },
    "days_held": {"position.days_held"},
    "weights": {
        "position.weight_pct",
        "portfolio.exposure",
        "portfolio.holdings.weight_pct",
        "portfolio.holdings.listings.weight_pct",
        *(f"{where}.weight_pct" for where in _RESULT_LISTS),
        "portfolio.simulation.before.pct",
        "portfolio.simulation.before.before_weight_pct",
        "portfolio.simulation.after.pct",
        "portfolio.simulation.after.after_weight_pct",
        "portfolio.analytics.top5_weight_pct",
        "portfolio.analytics.top_n_weight_pct",
        "portfolio.analytics.weight_left_out_pct",
        "portfolio.analytics.before.top5_weight_pct",
        "portfolio.analytics.before.top_n_weight_pct",
        "portfolio.analytics.before.weight_left_out_pct",
        "portfolio.analytics.after.top5_weight_pct",
        "portfolio.analytics.after.top_n_weight_pct",
        "portfolio.analytics.after.weight_left_out_pct",
        "journeys.journey_c.part_of_holding_pct",
    },
}


def below(paths_: set[str]) -> set[str]:
    """The paths and everything under them in the full tree."""
    return {
        p
        for p in paths(ALLOWED)
        if any(p == w or p.startswith(f"{w}.") for w in paths_)
    }


@pytest.mark.parametrize("narrowing", COMBINATIONS)
def test_every_combination_gives_a_subset_that_loses_only_its_fields(
    narrowing: Narrowing,
) -> None:
    result = set(paths(allowed_for(narrowing)))
    full = set(paths(ALLOWED))

    assert result <= full  # no value of the setting adds a field
    off = [flag for flag in FLAGS if not getattr(narrowing, flag)]
    removed = set().union(*(below(REMOVED_BY[flag]) for flag in off))
    assert full - result == removed


@pytest.mark.parametrize("flag", FLAGS)
def test_every_turned_off_path_is_in_the_tree_and_refused(flag: str) -> None:
    narrowed = allowed_for(Narrowing(**{flag: False}))

    for path in REMOVED_BY[flag]:
        assert path in set(paths(ALLOWED)), path
        payload: object = "1.00"
        for name in reversed(path.split(".")):
            payload = {name: payload}
        with pytest.raises(DisallowedField):
            enforce(payload, narrowed)


def test_the_full_setting_gives_the_whole_tree() -> None:
    assert allowed_for(Narrowing(True, True, True, True)) == ALLOWED


def test_a_field_that_is_off_is_absent_and_refused() -> None:
    allowed = allowed_for(Narrowing(True, True, False, True))

    assert "days_held" not in allowed["position"]  # type: ignore[operator]
    enforce({"position": {"held": True, "unrealised_gain_pct": "4"}}, allowed)
    with pytest.raises(DisallowedField) as error:
        enforce({"position": {"days_held": 12}}, allowed)
    assert error.value.path == "position.days_held"


def test_the_narrowing_is_made_of_the_four_settings() -> None:
    assert tuple(Narrowing.__dataclass_fields__) == FLAGS


def test_the_narrowing_is_a_copy_and_leaves_the_tree_alone() -> None:
    before = set(paths(ALLOWED))

    narrowed = allowed_for(Narrowing(False, False, False, False))
    assert isinstance(narrowed, Mapping)

    assert set(paths(ALLOWED)) == before
    assert "days_held" in ALLOWED["position"]  # type: ignore[operator]


# REQ-013, T007: the tools and the prompt helper call the one function


def test_the_tools_and_the_prompt_helper_call_one_allowlist_function(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentic_investment_research.application.research import research_tools
    from tests.research_fakes import ISIN, build_rig, shipped_settings

    narrowing = Narrowing(days_held=False)
    seen: list[Narrowing] = []

    def spy(value: Narrowing) -> Allowed:
        seen.append(value)
        return allowed_for(value)

    monkeypatch.setattr(research_tools, "allowed_for", spy)
    rig = build_rig(shipped_settings(), narrowing=narrowing)

    assert not isinstance(rig.tools.call("get_technicals", {"isin": ISIN}), Exception)
    research_tools.enforce_prompt_payload({"position": {"held": True}}, narrowing)

    assert seen == [narrowing, narrowing]


def test_the_prompt_helper_refuses_what_the_tools_refuse() -> None:
    from agentic_investment_research.application.research.research_tools import (
        enforce_prompt_payload,
    )

    enforce_prompt_payload(
        {"position": {"held": True, "days_held": 12, "weight_pct": "4.5"}},
        Narrowing(),
    )
    with pytest.raises(DisallowedField) as error:
        enforce_prompt_payload(
            {"position": {"held": True, "days_held": 12}}, Narrowing(days_held=False)
        )
    assert error.value.path == "position.days_held"
    with pytest.raises(DisallowedField):
        enforce_prompt_payload({"position": {"quantity": "5"}}, Narrowing())


@pytest.mark.parametrize("flag", FLAGS)
def test_a_settings_object_with_a_value_off_changes_the_allowed_tree(flag: str) -> None:
    from agentic_investment_research.application.settings.settings_models import (
        ShareWithModels,
    )

    settings = ShareWithModels(**{name: name != flag for name in FLAGS})

    narrowing = Narrowing(**dict(settings))

    assert getattr(narrowing, flag) is False
    assert set(paths(allowed_for(narrowing))) < set(paths(ALLOWED))
    assert set(paths(ALLOWED)) - set(paths(allowed_for(narrowing))) >= REMOVED_BY[flag]


# Spec 036, data-model.md: the fields of the assessor tools. Written out here, so that
# a field the tree lacks fails
_WINDOW = ("returns_used", "window_asked", "first", "last")
_RESULT_FIELDS = (
    "rule",
    "isin",
    "exchange",
    "status",
    "weight_pct",
    "drop_pct",
    "limit_pct",
    "reason",
    "stale",
    "as_of",
)
_SIDE = (
    "volatility_pct",
    "to_portfolio",
    "top_n_weight_pct",
    "effective_holdings",
    "weight_left_out_pct",
    "stale",
)
_HOLDING_RISK = ("volatility_pct", "max_drawdown_pct", "beta", "to_rest")
ASSESSOR_PATHS = (
    "as_of",
    "portfolio.incomplete",
    "portfolio.omitted_count",
    "portfolio.unavailable.reason",
    *(
        f"portfolio.exposure.{group}.{name}"
        for group in ("by_currency", "by_sector", "by_region")
        for name in ("name", "weight_pct")
    ),
    *(f"portfolio.holdings.{name}" for name in ("isin", "name", "sector")),
    "portfolio.holdings.weight_pct",
    *(
        f"portfolio.holdings.listings.{name}"
        for name in (
            "exchange",
            "currency",
            "held",
            "sleeve",
            "weight_pct",
            "unrealised_gain_pct",
            "as_of",
            "stale",
            "reason",
        )
    ),
    *(f"{where}.{name}" for where in _RESULT_LISTS for name in _RESULT_FIELDS),
    "portfolio.simulation.kind",
    "portfolio.simulation.before.before_weight_pct",
    "portfolio.simulation.before.unavailable.before_weight_pct",
    "portfolio.simulation.after.after_weight_pct",
    "portfolio.simulation.after.unavailable.after_weight_pct",
    *(
        f"portfolio.analytics.{name}"
        for name in (
            "top_n",
            "top_n_weight_pct",
            "effective_holdings",
            "volatility_pct",
            "max_drawdown_pct",
            "weight_left_out_pct",
            "stale",
            "failed",
        )
    ),
    *(f"portfolio.analytics.window.{name}" for name in _WINDOW),
    *(
        f"portfolio.analytics.unavailable.{name}"
        for name in (
            "top_n_weight_pct",
            "effective_holdings",
            "volatility_pct",
            "max_drawdown_pct",
        )
    ),
    "portfolio.analytics.betas.exchange",
    "portfolio.analytics.betas.beta",
    "portfolio.analytics.betas.unavailable.beta",
    *(f"portfolio.analytics.betas.window.{name}" for name in _WINDOW),
    *(
        f"portfolio.analytics.left_out.{name}"
        for name in ("isin", "exchange", "reason")
    ),
    *(
        f"portfolio.analytics.holdings.{name}"
        for name in ("isin", "exchange", "stale", *_HOLDING_RISK)
    ),
    *(f"portfolio.analytics.holdings.unavailable.{name}" for name in _HOLDING_RISK),
    *(f"portfolio.analytics.holdings.window.{name}" for name in _WINDOW),
    *(
        f"portfolio.analytics.correlations.{side}.{name}"
        for side in ("first", "second")
        for name in ("isin", "exchange")
    ),
    "portfolio.analytics.correlations.value",
    "portfolio.analytics.correlations.returns_used",
    "portfolio.analytics.correlations.unavailable.value",
    *(
        f"portfolio.analytics.{side}.{name}"
        for side in ("before", "after")
        for name in _SIDE
    ),
    *(
        f"portfolio.analytics.{side}.unavailable.{name}"
        for side in ("before", "after")
        for name in ("volatility_pct", "to_portfolio", "effective_holdings")
    ),
    "journeys.journey_c.part_of_holding_pct",
    "journeys.journey_c.part_of_portfolio_pct",
)


def test_the_tree_holds_every_field_of_the_assessor_tools() -> None:
    missing = set(ASSESSOR_PATHS) - set(paths(ALLOWED))

    assert not missing


def test_the_never_sent_names_are_refused_in_the_assessor_groups() -> None:
    groups = {path.rsplit(".", 1)[0] for path in ASSESSOR_PATHS if "." in path}
    for group in groups:
        for names in NEVER_SENT.values():
            for name in names:
                payload: object = "x"
                for part in reversed(f"{group}.{name}".split(".")):
                    payload = {part: payload}
                with pytest.raises(DisallowedField):
                    enforce(payload, ALLOWED)


def test_the_data_page_names_the_result_metadata() -> None:
    page = BRD.read_text(encoding="utf-8")

    for name in (
        "as_of",
        "stale",
        "reason",
        "incomplete",
        "omitted_count",
        "left_out",
        "returns_used",
        "window_asked",
        "failed",
    ):
        assert f"`{name}`" in page, name


@pytest.mark.parametrize("name", ["pct", "name"])
@pytest.mark.parametrize("side", ["before", "after"])
def test_a_simulated_policy_result_has_no_shared_field(side: str, name: str) -> None:
    payload = {"portfolio": {"simulation": {side: {"results": [{name: "1"}]}}}}

    with pytest.raises(DisallowedField):
        enforce(payload, allowed_for(Narrowing()))
