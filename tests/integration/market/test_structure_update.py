"""Market structure in the market data update, on a real PostgreSQL with scripted
answers (spec 021, US4 and US6).

Every instrument, ISIN, price and split is made up. The clock is frozen, and nothing
sleeps.
"""

import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from psycopg.types.json import Jsonb

from agentic_investment_research.application.market import structure
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
    Settings,
)
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
)
from agentic_investment_research.domain.market.structure import structure_parameters_key
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.interfaces import composition
from tests.integration.market.test_market_data_import import (
    DEMO_FILES,
    import_demo,
    keys,  # noqa: F401  (made-up API keys)
)
from tests.integration.market.test_market_data_import import NOW as IMPORT_NOW
from tests.integration.market.test_market_data_update import (
    at,
    base,  # noqa: F401  (a fixture of the update tests)
    seed,
    symbols_for,
    world,
)
from tests.integration.market.test_structure_store import (
    OLD_KEY,
    OLD_PARAMETERS,
    OLD_ZONE,
)
from tests.integration.portfolio.test_instrument_store import add
from tests.integration.portfolio.test_ledger import connected
from tests.support.demo_support import (
    give,
    loaded,  # noqa: F401  (a fixture of the demo tests)
)
from tests.support.market_data_fakes import ok
from tests.support.market_data_harness import NOW, World, good_answers

THURSDAY = date(2026, 12, 10)
UP = "100 105 110 105 100 110 120 113 106 112 118".split()
SMALL: dict[str, Any] = {
    "technicals__structure__min_sessions": 5,
    "technicals__structure__swing__left_bars": 2,
    "technicals__structure__swing__right_bars": 2,
    "technicals__use_adjusted_prices": True,
}


def weekdays(count: int) -> list[date]:
    found: list[date] = []
    current = THURSDAY
    while len(found) < count:
        if current.weekday() < 5:
            found.append(current)
        current -= timedelta(days=1)
    return found[::-1]


class Answers:
    """EODHD gives the path as the newest sessions. `volume` and `splits` can change
    between runs, as a provider's do at a split."""

    def __init__(self) -> None:
        self.volume = 1000
        self.splits = "[]"

    def __call__(self, request: ProviderRequest) -> Response:
        if request.provider == "eodhd" and request.path.startswith("/eod/"):
            return ok(
                json.dumps(
                    [
                        {
                            "date": day.isoformat(),
                            "close": float(price),
                            "high": float(price),
                            "low": float(price),
                            "volume": self.volume,
                        }
                        for day, price in zip(weekdays(len(UP)), UP, strict=True)
                    ]
                )
            )
        if request.provider == "eodhd" and request.path.startswith("/splits/"):
            return ok(self.splits)
        return good_answers(request)


def build(
    loaded_base: Settings,
    db: DatabaseSettings,
    answers: Answers,
    **edits: Any,
) -> World:
    return world(
        loaded_base,
        db,
        answers=answers,
        **{**symbols_for(2), **SMALL, **edits},
    )


def stored(db: DatabaseSettings, table: str = "structure_results") -> list[Any]:
    with connected(db) as connection:
        return connection.execute(f"select * from {table} order by id").fetchall()


def sent(w: World) -> list[tuple[str, str]]:
    return [(r.provider, r.path) for r in w.requests()]


def test_a_second_update_adds_nothing_and_changes_no_indicator(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
) -> None:
    # US4-AS1 and SC-006
    seed(settings, held=2)
    answers = Answers()
    build(base, settings, answers).run()
    before = stored(settings), stored(settings, "indicator_values")

    summary = build(base, settings, answers).run()

    assert len(before[0]) == 6
    assert (stored(settings), stored(settings, "indicator_values")) == before
    assert summary.structure["eodhd"].already_stored == 6
    assert summary.structure["eodhd"].computed == 0


def test_a_changed_setting_adds_results_and_sends_no_request(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
) -> None:
    # US4-AS2, SC-007
    seed(settings, held=2)
    answers = Answers()
    build(base, settings, answers).run()
    old = stored(settings)
    indicators = stored(settings, "indicator_values")

    # A second update with no change, and one after the change: the same requests
    plain = build(base, settings, answers)
    plain.run()
    changed = build(
        base,
        settings,
        answers,
        technicals__structure__zones__width_pct=Decimal("2.5"),
    )
    summary = changed.run()

    assert sent(changed) == sent(plain) == []
    assert stored(settings)[: len(old)] == old
    assert len(stored(settings)) == 2 * len(old)
    assert summary.structure["eodhd"].computed > 0
    assert stored(settings, "indicator_values") == indicators


def old_rows(db: DatabaseSettings, owners: list[int]) -> None:
    """Zones stored under the rule of spec 021, each with another series key."""
    with connected(db) as connection:
        for owner in owners:
            add(
                connection,
                "structure_results",
                instrument_id=owner,
                as_of=THURSDAY,
                kind="zones",
                status="ok",
                parameters=Jsonb(OLD_PARAMETERS),
                parameters_key=OLD_KEY,
                content=Jsonb([OLD_ZONE]),
                source_series=Jsonb({"provider": "eodhd", "adjustment": "split"}),
                series_key="e" * 64,
                computed_at=IMPORT_NOW,
            )


def test_an_update_over_rows_of_the_old_rule_adds_current_results_and_keeps_them(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
) -> None:
    # US5-AS1
    ids = seed(settings, held=2)["holding"]
    old_rows(settings, ids)
    before = stored(settings)
    w = build(base, settings, Answers())

    summary = w.run()

    assert summary.structure["eodhd"].computed == 6
    after = stored(settings)
    assert after[: len(before)] == before
    assert len(after) == len(before) + 6
    current = w.structure_store.current_structure(adjusted=True, parameters_key=_key(w))
    assert len(current) == 6
    assert all(each.parameters.strong_min_gap_sessions is not None for each in current)
    # The old rows are still readable under their own key
    assert (
        len(w.structure_store.current_structure(adjusted=True, parameters_key=OLD_KEY))
        == 2
    )


def shape(db: DatabaseSettings) -> list[Any]:
    """What spec 021 stored, without what spec 032 adds: swings and market states as
    they are, zones without their strength and assessment."""
    with connected(db) as connection:
        found = connection.execute(
            "select instrument_id, as_of, kind, status, content from structure_results "
            "where parameters_key <> %s order by id",
            (OLD_KEY,),
        ).fetchall()
    return [
        (
            owner,
            as_of,
            kind,
            status,
            [
                {k: v for k, v in each.items() if k not in ("strength", "assessment")}
                for each in content
            ]
            if kind == "zones" and content is not None
            else content,
        )
        for owner, as_of, kind, status, content in found
    ]


@pytest.mark.parametrize(
    "setting",
    [
        ("min_gap_sessions", 5),
        ("break_margin_pct", Decimal("2.0")),
        ("rejection_sessions", 5),
        ("rejection_min_atr", Decimal("1.0")),
        ("atr_sessions", 7),
    ],
    ids=lambda found: found[0],
)
def test_a_changed_strength_setting_adds_results_and_sends_the_same_requests(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
    setting: tuple[str, object],
) -> None:
    # US5-AS3, SC-005, SC-006
    seed(settings, held=2)
    answers = Answers()
    build(base, settings, answers).run()
    old = stored(settings)
    indicators = stored(settings, "indicator_values")
    unchanged = shape(settings)

    plain = build(base, settings, answers)
    plain.run()
    name, value = setting
    changed = build(
        base,
        settings,
        answers,
        **{f"technicals__structure__zones__strong__{name}": value},
    )
    summary = changed.run()

    assert sent(changed) == sent(plain) == []
    assert stored(settings)[: len(old)] == old
    assert len(stored(settings)) == 2 * len(old)
    assert summary.structure["eodhd"].computed == 6
    assert stored(settings, "indicator_values") == indicators
    # Swings, market states, bands, touches and roles are the same under the new keys
    assert shape(settings) == unchanged + unchanged


def test_the_structure_step_sends_no_request(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # US4-AS4, SC-007: structure needs nothing that the update does not fetch
    seed(settings, held=2)
    w = build(base, settings, Answers())
    seen: list[int] = []
    step = structure.compute_and_store_structure

    def watched(*args: Any) -> Any:
        seen.append(len(w.requests()))
        found = step(*args)
        seen.append(len(w.requests()))
        return found

    monkeypatch.setattr(structure, "compute_and_store_structure", watched)
    w.run()

    assert seen[0] > 0
    assert seen[0] == seen[1] == len(w.requests())
    assert len(stored(settings)) == 6


def test_a_new_split_gives_new_current_results_and_keeps_the_old(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
) -> None:
    # US4-AS3
    ids = seed(settings, held=1)["holding"]
    answers = Answers()
    build(base, settings, answers).run()
    old = stored(settings)

    # The next day, before Friday's close: the newest session is still Thursday. The
    # volumes of the stored sessions changed, which signals a split
    answers.volume = 2000
    answers.splits = '[{"date":"2026-12-09","split":"2.000000/1.000000"}]'
    later = build(base, settings, answers)
    at(later, NOW + timedelta(hours=13))
    later.run()

    assert stored(settings)[: len(old)] == old
    assert len(stored(settings)) == 2 * len(old)
    current = later.structure_store.current_structure(
        adjusted=True,
        parameters_key=_key(later),
    )
    assert {each.instrument_id for each in current} == set(ids)
    assert {each.as_of for each in current} == {THURSDAY}
    swings = next(each for each in current if each.result.kind == "swings")
    assert swings.source_series["split_list_id"] != _list_of(old)
    assert [str(p.price) for p in swings.result.content] == [  # type: ignore[union-attr]
        "55",
        "50",
        "60",
        "53",
    ]


def _key(w: World) -> str:
    return structure_parameters_key(w.config.structure)


def _list_of(rows: list[Any]) -> int:
    # `source_series` is the third column from the end
    return int(rows[0][-3]["split_list_id"])


def test_a_failed_step_leaves_the_prices_stored(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed(settings, held=1)

    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("broken")

    monkeypatch.setattr(
        "agentic_investment_research.application.market.structure.compute_and_store_structure",
        broken,
    )

    summary = build(base, settings, Answers()).run()

    assert summary.structure_failed is True
    assert stored(settings) == []
    assert len(stored(settings, "price_points")) == len(UP)


def test_import_counts_the_results_per_provider_also_with_no_file(
    root: Path,
    loaded: LoadedSettings[Settings],  # noqa: F811
) -> None:
    # US6-AS4
    give(root, *DEMO_FILES)
    first = import_demo(loaded)
    (root / "data/imports").mkdir(parents=True, exist_ok=True)

    summary = import_demo(loaded)

    assert summary.outcomes == ()
    assert first.market_data is not None and summary.market_data is not None
    before = first.market_data.structure
    after = summary.market_data.structure
    assert set(before) == set(after) >= {"eodhd"}
    for source, found in before.items():
        assert found.computed + found.unavailable > 0
        assert found.failed == 0
        assert after[source].already_stored == found.computed + found.unavailable


def test_status_reads_the_stored_structure_and_writes_nothing(
    root: Path,
    loaded: LoadedSettings[Settings],  # noqa: F811
) -> None:
    # US6-AS1 and US6-AS3, through the wiring of `status`
    give(root, *DEMO_FILES)
    import_demo(loaded)
    before = stored(loaded.settings.database)

    report = composition.read_status(loaded, FrozenClock(IMPORT_NOW))

    assert report.structure is not None
    computed = [row for row in report.structure.rows if row.as_of is not None]
    assert computed
    assert all(row.state is not None and row.zones is not None for row in computed)
    assert stored(loaded.settings.database) == before
