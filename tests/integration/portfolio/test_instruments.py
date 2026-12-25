"""`import` resolves instruments against a real PostgreSQL (spec 010, US1 and US8).

The samples have made-up market names, so the test mapping lists them. Every ISIN
and name is made up.
"""

import json
import re
from dataclasses import replace
from pathlib import Path

import pytest

from agentic_investment_research.application.portfolio.instruments import StatusFiles
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
    Settings,
)
from agentic_investment_research.application.update import importing
from agentic_investment_research.application.update.importing import ImportSummary
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.ledger import PostgresLedger
from agentic_investment_research.interfaces import composition
from agentic_investment_research.interfaces.cli.main import main
from tests.integration.conftest import Query
from tests.integration.portfolio.test_import import (
    NORDNET,
    NOW,
    accept_file_date,  # noqa: F401
    configured,
    no_fx_wait,
    put,
    run_import,
    use,
)
from tests.support.brokers import SC001_OVERRIDES

TABLES = ("instruments", "instrument_links", "benchmarks", "instrument_resolution")
MARKETS = """markets:
  Synthetic Copenhagen: XCSE
  Synthetic Nasdaq: XNAS
  Synthetic Xetra: XETR
"""


@pytest.fixture
def loaded(
    root: Path,
    migrated: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
) -> LoadedSettings[Settings]:
    """The real settings with one Nordnet account and no override: unlike the other
    importers of the samples, these tests look at the gaps themselves."""
    monkeypatch.chdir(root)
    use(migrated, monkeypatch)
    no_fx_wait(monkeypatch)
    return configured([NORDNET])


@pytest.fixture(autouse=True)
def stored_before_spec_011(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests look at how resolution treats rows without an ISIN, which `import`
    no longer lets in (spec 011). Such rows still exist where they were stored before,
    and `status` keeps listing them (REQ-008), so the import's gap checks are left off
    here, as they were when those rows were stored. The gap checks are tested in
    `test_isin_gaps.py`."""
    for check in ("transaction_gaps", "holding_gaps"):
        monkeypatch.setattr(f"{importing.__name__}.{check}", lambda *a, **k: ())


@pytest.fixture
def test_mapping(root: Path) -> None:
    """The shipped Nordnet mapping, with the markets of the synthetic samples."""
    path = root / "config/brokers/nordnet.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        re.sub(r"(?m)^markets:\n(?:  .*\n)+", MARKETS + "\n", text), encoding="utf-8"
    )


def state(query: Query, loaded: LoadedSettings[Settings]) -> dict[str, object]:
    name = loaded.settings.database.name
    return {
        table: query(name, f"select xmin::text, * from {table} order by 1, 2")  # noqa: S608
        for table in TABLES
    }


@pytest.mark.usefixtures("test_mapping")
def test_importing_holdings_links_every_row_with_a_market_and_an_isin(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    put(root, "nordnet", "holdings")
    name = loaded.settings.database.name

    summary = run_import(loaded)

    assert summary.succeeded
    found = summary.instruments
    assert found is not None
    # Three rows have an ISIN and a market. The fourth has no ISIN yet
    assert (found.in_use, found.new, found.completed, found.unresolved) == (3, 3, 0, 1)
    assert found.changed
    assert query(
        name,
        "select isin, mic, currency, isin_source, exchange_source, name "
        "from instruments order by isin",
    ) == [
        ("DK0000000019", "XCSE", "DKK", "broker", "mapping", "Synthetic Bank A/S"),
        (
            "DK0000000027",
            "XCSE",
            "DKK",
            "broker",
            "mapping",
            "Synthetic Global Index ETF",
        ),
        ("IE0000000012", "XETR", "EUR", "broker", "mapping", "Synthetic World ETF"),
    ]
    assert query(
        name,
        "select row_number, i.isin, l.reason from instrument_links l "
        "left join instruments i on i.id = l.instrument_id order by row_number",
    ) == [
        (2, "DK0000000019", None),
        (3, None, "missing_isin"),
        (4, "IE0000000012", None),
        (5, "DK0000000027", None),
    ]


@pytest.mark.usefixtures("test_mapping")
def test_a_second_import_with_an_empty_folder_writes_nothing_new(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    put(root, "nordnet", "holdings")
    run_import(loaded)
    before = state(query, loaded)

    second: ImportSummary = run_import(loaded)

    assert second.outcomes == ()
    assert second.succeeded
    found = second.instruments
    assert found is not None
    assert (found.in_use, found.new, found.completed, found.unresolved) == (3, 0, 0, 1)
    assert (found.links_changed, found.changed) == (0, False)
    assert state(query, loaded) == before


def test_resolution_runs_even_when_there_is_no_file(
    loaded: LoadedSettings[Settings], query: Query
) -> None:
    summary = run_import(loaded)

    assert summary.outcomes == ()
    found = summary.instruments
    assert found is not None
    assert (found.in_use, found.new, found.unresolved, found.changed) == (
        0,
        0,
        0,
        False,
    )
    assert query(loaded.settings.database.name, "select count(*) from instruments") == [
        (0,)
    ]


def test_the_shipped_mapping_leaves_made_up_markets_unresolved(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    put(root, "nordnet", "holdings")

    summary = run_import(loaded)

    found = summary.instruments
    assert found is not None
    assert (found.in_use, found.unresolved) == (0, 4)
    assert query(
        loaded.settings.database.name,
        "select reason, count(*) from instrument_links group by reason order by 1",
    ) == [("missing_isin", 1), ("unknown_market", 3)]
    (outcome,) = summary.outcomes
    assert len(outcome.warnings) == 4


def test_a_failure_in_resolution_keeps_the_import_and_says_so(
    root: Path,
    loaded: LoadedSettings[Settings],
    query: Query,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Through the command: the formatted log lines hold the error type only."""
    put(root, "nordnet", "holdings")
    account = {"id": "depot", "broker": "nordnet", "type": "regular", "label": "A"}
    monkeypatch.setenv("AIR_PORTFOLIO__ACCOUNTS", json.dumps([account]))
    monkeypatch.setattr("sys.argv", ["agentic-investment-research", "import", "--yes"])

    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Synthetic Bank A/S DK0000000019")

    monkeypatch.setattr(
        "agentic_investment_research.application.update.update_step.resolve_instruments",
        broken,
    )

    assert main() == 1

    output = capsys.readouterr()
    assert "Instruments could not be resolved.\n" in output.out
    name = loaded.settings.database.name
    assert query(name, "select count(*) from snapshot_holdings") == [(4,)]
    assert query(name, "select count(*) from instruments") == [(0,)]
    lines = [json.loads(line) for line in output.err.splitlines()]
    (error,) = [line for line in lines if line.get("event") == "unexpected_error"]
    assert error["error_type"] == "RuntimeError"
    assert "Synthetic Bank" not in output.err
    assert "DK0000000019" not in output.err
    assert "instruments_resolved" not in [line.get("event") for line in lines]


def test_a_failure_in_resolution_inside_status_is_an_unexpected_error(
    root: Path,
    loaded: LoadedSettings[Settings],
    query: Query,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Through the command: exit 1, the error type only, and nothing written."""
    put(root, "nordnet", "holdings")
    run_import(loaded)
    account = {"id": "depot", "broker": "nordnet", "type": "regular", "label": "A"}
    monkeypatch.setenv("AIR_PORTFOLIO__ACCOUNTS", json.dumps([account]))
    monkeypatch.setattr("sys.argv", ["agentic-investment-research", "status"])
    # Something changed since the last run, so that `status` resolves first
    (root / "config/instrument_overrides.yaml").write_text(OVERRIDE, encoding="utf-8")
    before = state(query, loaded)

    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Synthetic Bank A/S DK0000000019")

    monkeypatch.setattr(
        "agentic_investment_research.application.status.status_report.resolve_instruments",
        broken,
    )

    assert main() == 1

    output = capsys.readouterr()
    assert output.out == ""
    lines = output.err.splitlines()
    (plain,) = [line for line in lines if not line.startswith("{")]
    assert re.fullmatch(
        r"Unexpected error: RuntimeError \(run id [0-9a-f]{32}\)", plain
    )
    (error,) = [
        json.loads(line)
        for line in lines
        if line.startswith("{") and json.loads(line).get("event") == "unexpected_error"
    ]
    assert error["error_type"] == "RuntimeError"
    assert "Synthetic Bank" not in output.err
    assert "DK0000000019" not in output.err
    assert state(query, loaded) == before


def identities(
    query: Query, loaded: LoadedSettings[Settings]
) -> dict[str, tuple[int, ...]]:
    """Instrument ids by `isin mic currency`, with `-` for no exchange yet."""
    found: dict[str, list[int]] = {}
    for key, isin, mic, currency in query(
        loaded.settings.database.name,
        "select id, isin, mic, currency from instruments order by id",
    ):
        found.setdefault(f"{isin} {mic or '-'} {currency}", []).append(key)
    return {name: tuple(ids) for name, ids in found.items()}


def links_by_source(
    query: Query, loaded: LoadedSettings[Settings]
) -> dict[str, str | None]:
    """The instrument of each source, as `isin mic currency`, or its reason."""
    rows = query(
        loaded.settings.database.name,
        "select coalesce('h' || l.row_number::text, 't' || t.broker_txn_id), "
        "i.isin || ' ' || coalesce(i.mic, '-') || ' ' || i.currency, l.reason "
        "from instrument_links l "
        "left join instruments i on i.id = l.instrument_id "
        "left join transactions t on t.id = l.transaction_id order by 1",
    )
    return {source: found or reason for source, found, reason in rows}


@pytest.mark.usefixtures("test_mapping")
def test_a_sold_position_is_a_past_instrument_until_a_holding_gives_its_exchange(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    put(root, "nordnet", "transactions")
    run_import(loaded)

    before = identities(query, loaded)
    links = links_by_source(query, loaded)
    # No holding yet, so no exchange is known: every position is a past instrument
    assert set(before) == {
        "DK0000000019 - DKK",
        "IE0000000012 - EUR",
        "US0000000010 - USD",
    }
    assert links["t100000004"] == "DK0000000019 - DKK"  # the cancelled purchase
    assert links["t100000007"] == "DK0000000019 - DKK"  # its dividend
    assert links["t100000003"] == "US0000000010 - USD"

    put(root, "nordnet", "holdings")
    summary = run_import(loaded)

    found = summary.instruments
    assert found is not None
    assert found.completed == 2  # US5-AS6: the bank and the fund get an exchange
    after = identities(query, loaded)
    # The same ids, now with an exchange; no second instrument for either
    assert after["DK0000000019 XCSE DKK"] == before["DK0000000019 - DKK"]
    assert after["IE0000000012 XETR EUR"] == before["IE0000000012 - EUR"]
    assert after["US0000000010 - USD"] == before["US0000000010 - USD"]
    assert "DK0000000019 - DKK" not in after
    # The old transactions and the new holding link to the completed instrument
    links = links_by_source(query, loaded)
    assert links["t100000004"] == "DK0000000019 XCSE DKK"
    assert links["t100000007"] == "DK0000000019 XCSE DKK"
    assert links["t100000014"] == "IE0000000012 XETR EUR"
    assert links["h2"] == "DK0000000019 XCSE DKK"
    assert links["h4"] == "IE0000000012 XETR EUR"
    # The ISIN-less holding is still unresolved, and the US position still past
    assert links["h3"] == "missing_isin"
    assert links["t100000003"] == "US0000000010 - USD"
    # The spin-off has a ticker but no ISIN, which it needs (US5-AS9)
    assert links["t100000012"] == "missing_isin"
    assert found.unresolved == 2


@pytest.mark.usefixtures("test_mapping")
def test_a_second_import_after_completion_writes_nothing(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    put(root, "nordnet", "transactions")
    run_import(loaded)
    put(root, "nordnet", "holdings")
    run_import(loaded)
    before = state(query, loaded)

    again = run_import(loaded)

    assert again.instruments is not None
    assert again.instruments.changed is False
    assert state(query, loaded) == before


@pytest.mark.usefixtures("test_mapping")
def test_an_override_that_changes_the_isin_moves_the_link_and_the_old_instrument_stays(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    put(root, "nordnet", "holdings")
    run_import(loaded)
    before = identities(query, loaded)
    assert links_by_source(query, loaded)["h4"] == "IE0000000012 XETR EUR"
    (root / "config/instrument_overrides.yaml").write_text(
        "instruments:\n"
        "  - match: {name: Synthetic World ETF}\n"
        "    isin: DK0000000092\n",
        encoding="utf-8",
    )

    summary = run_import(configured([NORDNET]))

    found = summary.instruments
    assert found is not None
    assert (found.new, found.changed) == (1, True)  # US8-AS4
    after = identities(query, loaded)
    assert links_by_source(query, loaded)["h4"] == "DK0000000092 XETR EUR"
    # The old instrument keeps its id and stays stored, now without a link
    assert after["IE0000000012 XETR EUR"] == before["IE0000000012 XETR EUR"]
    assert set(after) - set(before) == {"DK0000000092 XETR EUR"}
    assert query(
        loaded.settings.database.name,
        "select count(*) from instrument_links l join instruments i "
        "on i.id = l.instrument_id where i.isin = 'IE0000000012'",
    ) == [(0,)]
    assert query(
        loaded.settings.database.name,
        "select isin_source, exchange_source from instruments "
        "where isin = 'DK0000000092'",
    ) == [("override", "mapping")]


@pytest.mark.usefixtures("test_mapping")
def test_status_reads_the_gaps_of_the_imported_holdings(
    root: Path, loaded: LoadedSettings[Settings]
) -> None:
    put(root, "nordnet", "holdings")
    run_import(loaded)

    report = composition.read_status(loaded, FrozenClock(NOW))

    found = report.instruments
    assert found is not None
    assert found.empty is False
    assert (found.held, found.past) == (3, 0)
    (group,) = found.unresolved
    assert (group.name, group.currency, group.reason.value) == (
        "Synthetic Tech Inc",
        "USD",
        "missing_isin",
    )
    # The market is mapped, so only the ISIN is missing (US7-AS2)
    assert group.override == "{match: {name: Synthetic Tech Inc}, isin: <ISIN>}"
    # None of the three held instruments has a type, so none has a sleeve
    assert sorted(gap.problem.value for gap in found.no_sleeve) == ["missing_type"] * 3
    assert found.markets_without_benchmark == (
        "XCSE",
        "XNAS",
    )
    # The files to change are those that were read: the profile reads no local files
    assert found.files == StatusFiles(
        overrides="config/instrument_overrides.yaml",
        mappings_folder=loaded.settings.brokers.mappings_folder,
        mappings={"nordnet": "config/brokers/nordnet.yaml"},
        cost_allocations="config/cost_allocations.yaml",
    )


def test_status_on_an_empty_database_says_none_yet(
    loaded: LoadedSettings[Settings],
) -> None:
    report = composition.read_status(loaded, FrozenClock(NOW))

    assert report.instruments is not None
    assert report.instruments.empty is True


OVERRIDE = (
    "instruments:\n"
    "  - match: {name: Synthetic Tech Inc}\n"
    "    isin: US0000000010\n"
    "    exchange: XNAS\n"
)


@pytest.mark.usefixtures("test_mapping")
def test_status_resolves_first_when_an_override_was_added(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    put(root, "nordnet", "holdings")
    run_import(loaded)
    assert links_by_source(query, loaded)["h3"] == "missing_isin"
    (root / "config/instrument_overrides.yaml").write_text(OVERRIDE, encoding="utf-8")

    report = composition.read_status(configured([NORDNET]), FrozenClock(NOW))

    # No export is new, and `status` made the link (US8-AS2)
    assert links_by_source(query, loaded)["h3"] == "US0000000010 XNAS USD"
    found = report.instruments
    assert found is not None
    assert found.unresolved == ()
    assert found.import_running is False
    assert found.unused_overrides == ()


@pytest.mark.usefixtures("test_mapping")
def test_import_with_an_empty_folder_resolves_after_an_override_was_added(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    put(root, "nordnet", "holdings")
    run_import(loaded)
    (root / "config/instrument_overrides.yaml").write_text(OVERRIDE, encoding="utf-8")

    summary = run_import(configured([NORDNET]))

    assert summary.outcomes == ()
    assert summary.instruments is not None
    assert (summary.instruments.new, summary.instruments.unresolved) == (1, 0)
    assert links_by_source(query, loaded)["h3"] == "US0000000010 XNAS USD"


@pytest.mark.usefixtures("test_mapping")
def test_neither_import_nor_status_writes_when_nothing_changed(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    put(root, "nordnet", "holdings")
    run_import(loaded)
    before = state(query, loaded)

    report = composition.read_status(loaded, FrozenClock(NOW))
    again = run_import(loaded)
    composition.read_status(loaded, FrozenClock(NOW))

    assert state(query, loaded) == before  # US8-AS3: not a row, not the marker
    assert again.instruments is not None
    assert again.instruments.skipped is True
    assert again.instruments.changed is False
    assert (again.instruments.in_use, again.instruments.unresolved) == (3, 1)
    assert report.instruments is not None
    assert report.instruments.import_running is False


@pytest.mark.usefixtures("test_mapping")
def test_status_shows_a_fresh_result_and_writes_nothing_while_an_import_holds_the_lock(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    put(root, "nordnet", "holdings")
    run_import(loaded)
    (root / "config/instrument_overrides.yaml").write_text(OVERRIDE, encoding="utf-8")
    changed = configured([NORDNET])
    before = state(query, loaded)

    with PostgresLedger(loaded.settings.database).exclusive():
        report = composition.read_status(changed, FrozenClock(NOW))

    assert state(query, loaded) == before  # nothing was resolved, nothing waited for
    found = report.instruments
    assert found is not None
    assert found.import_running is True
    # What is shown is made fresh in memory from the changed settings and the stored
    # sources: the override already fills the holding, which is still stored unresolved
    assert found.unresolved == ()
    assert found.unused_overrides == ()
    assert links_by_source(query, loaded)["h3"] == "missing_isin"
    # After the other session is done, `status` resolves
    after = composition.read_status(changed, FrozenClock(NOW))
    assert after.instruments is not None
    assert after.instruments.import_running is False
    assert links_by_source(query, loaded)["h3"] == "US0000000010 XNAS USD"


def test_a_changed_markets_map_resolves_the_rows_of_that_broker_again(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    put(root, "nordnet", "holdings")
    first = run_import(loaded)
    assert first.instruments is not None
    assert (first.instruments.in_use, first.instruments.unresolved) == (0, 4)
    assert query(
        loaded.settings.database.name,
        "select count(*) from instrument_links where reason = 'unknown_market'",
    ) == [(3,)]
    path = root / "config/brokers/nordnet.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        re.sub(r"(?m)^markets:\n(?:  .*\n)+", MARKETS + "\n", text), encoding="utf-8"
    )

    second = run_import(configured([NORDNET]))

    assert second.instruments is not None
    assert (second.instruments.in_use, second.instruments.unresolved) == (3, 1)
    assert links_by_source(query, loaded)["h2"] == "DK0000000019 XCSE DKK"
    # The warnings stored with the first import stay as they were
    assert query(
        loaded.settings.database.name,
        "select count(*) from import_files where warnings is not null "
        "and jsonb_array_length(warnings::jsonb) > 0",
    ) == [(1,)]


@pytest.mark.usefixtures("test_mapping")
def test_disabling_a_broker_keeps_its_history_resolved(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    put(root, "nordnet", "holdings")
    run_import(loaded)
    before = state(query, loaded)
    disabled = replace(loaded, broker_mappings=())

    second = run_import(disabled)
    report = composition.read_status(disabled, FrozenClock(NOW))

    assert second.instruments is not None
    assert (second.instruments.in_use, second.instruments.unresolved) == (3, 1)
    assert query(
        loaded.settings.database.name,
        "select count(*) from instrument_links where reason = 'unknown_market'",
    ) == [(0,)]
    assert links_by_source(query, loaded)["h2"] == "DK0000000019 XCSE DKK"
    assert report.instruments is not None
    assert [g.reason.value for g in report.instruments.unresolved] == ["missing_isin"]
    # Only the marker's hash and time differ: no instrument or link was touched
    for table in ("instruments", "instrument_links", "benchmarks"):
        assert state(query, loaded)[table] == before[table]


MICS = {
    "Synthetic Bank A/S": "XCSE",
    "Synthetic Tech Inc": "XNAS",
    "Synthetic World ETF": "XETR",
    "Synthetic Global Index ETF": "XCSE",
}


def test_each_planted_gap_is_listed_with_its_override_and_the_override_resolves_it(
    root: Path, loaded: LoadedSettings[Settings]
) -> None:
    """SC-003 and SC-007: with the shipped mapping, the sample has a missing ISIN and
    three markets it does not know; each shows its reason and an entry to copy."""
    put(root, "nordnet", "holdings")
    run_import(loaded)

    found = composition.read_status(loaded, FrozenClock(NOW)).instruments

    assert found is not None
    reasons = {g.name: g.reason.value for g in found.unresolved}
    assert reasons == {
        "Synthetic Bank A/S": "unknown_market",
        "Synthetic Tech Inc": "missing_isin",
        "Synthetic World ETF": "unknown_market",
        "Synthetic Global Index ETF": "unknown_market",
    }
    entries = []
    for group in found.unresolved:
        assert group.override is not None
        assert group.name is not None
        filled = group.override.replace("<MIC>", MICS[group.name])
        entries.append(f"  - {filled.replace('<ISIN>', 'US0000000010')}\n")
    # Nothing was guessed: no instrument exists before the investor answers
    assert found.held == 0
    (root / "config/instrument_overrides.yaml").write_text(
        "instruments:\n" + "".join(entries), encoding="utf-8"
    )

    after = composition.read_status(configured([NORDNET]), FrozenClock(NOW))

    resolved = after.instruments
    assert resolved is not None
    assert resolved.unresolved == ()
    assert resolved.held == 4
    assert resolved.unused_overrides == ()


def sc001_report(
    root: Path, loaded: LoadedSettings[Settings], overrides: str
) -> composition.StatusReport:
    put(root, "nordnet", "holdings")
    put(root, "nordnet", "transactions")
    (root / "config/instrument_overrides.yaml").write_text(overrides, encoding="utf-8")
    run_import(configured([NORDNET]))
    return composition.read_status(configured([NORDNET]), FrozenClock(NOW))


@pytest.mark.usefixtures("test_mapping")
def test_the_nordnet_samples_with_their_overrides_resolve_fully_and_have_sleeves(
    root: Path, loaded: LoadedSettings[Settings]
) -> None:
    """SC-001: holdings and transactions, with overrides for the planted gaps,
    leave 0 unresolved sources and a sleeve for every held instrument."""
    report = sc001_report(root, loaded, SC001_OVERRIDES)

    found = report.instruments
    assert found is not None
    assert found.unresolved == ()
    assert found.no_sleeve == ()
    assert found.held >= 4
    assert found.unused_overrides == ()


@pytest.mark.usefixtures("test_mapping")
@pytest.mark.parametrize("dropped", [1, 2])
def test_dropping_an_override_of_the_samples_leaves_a_gap(
    root: Path, loaded: LoadedSettings[Settings], dropped: int
) -> None:
    lines = SC001_OVERRIDES.splitlines(keepends=True)
    del lines[dropped]

    found = sc001_report(root, loaded, "".join(lines)).instruments

    assert found is not None
    assert found.unresolved or found.no_sleeve


@pytest.mark.usefixtures("test_mapping")
def test_without_its_currency_the_spin_off_is_listed_with_the_override_to_copy(
    root: Path, loaded: LoadedSettings[Settings]
) -> None:
    without = SC001_OVERRIDES.replace(" currency: USD,", "")
    assert without != SC001_OVERRIDES

    found = sc001_report(root, loaded, without).instruments

    assert found is not None
    (group,) = found.unresolved
    assert group.reason.value == "missing_currency"
    assert group.override == "{match: {ticker: SYNSP}, currency: <CCY>}"
    # Copying it, with the currency filled in, resolves it
    (root / "config/instrument_overrides.yaml").write_text(
        SC001_OVERRIDES, encoding="utf-8"
    )
    after = composition.read_status(configured([NORDNET]), FrozenClock(NOW))
    assert after.instruments is not None
    assert after.instruments.unresolved == ()
