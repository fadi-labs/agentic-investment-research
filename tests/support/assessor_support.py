"""The reference portfolio R on the throwaway database, for the assessor tool tests
(spec 036). Every name, account, price and amount is made up.

R is that of spec 019 with every quantity multiplied by 73.9125, so that the weights are
those of R and each size is a number that is easy to find in a result.
"""

from datetime import date
from decimal import Decimal
from typing import Any

from agentic_investment_research.application.assessor.assessor_tools import (
    AssessorTools,
    ToolError,
    ToolResult,
)
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import (
    AccountSettings,
    DatabaseSettings,
    Settings,
)
from agentic_investment_research.domain.market.market_data import PricePoint
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.market_data import (
    PostgresMarketDataStore,
)
from agentic_investment_research.infrastructure.database.price_history import (
    PostgresPriceHistoryStore,
)
from agentic_investment_research.interfaces.composition import make_assessor_tools
from tests.integration.portfolio.test_instrument_store import add
from tests.integration.portfolio.test_ledger import (
    account,
    connected,
    import_file,
    insert,
    transaction,
)
from tests.support.assessor_cases import DAYS, FACTS, MOVES, O1, O2, WIDE, B, C, D, N, S
from tests.support.brokers import loaded_mapping
from tests.support.ledger_helpers import M
from tests.support.research_fakes import shipped_settings
from tests.support.research_seed import add_instrument
from tests.support.research_support import keys_of
from tests.support.returns_app import NOW, store_list

__all__ = ["SENSITIVE", "every_call", "keys_of", "loaded_for", "seed", "tools_for"]

SCALE = Decimal("73.9125")
# identity: (quantity in R, average cost)
ROWS = {
    S: (100, 80),
    D: (125, 100),
    B: (480, 100),
    N: (160, 100),
    O1: (125, 100),
    O2: (80, 100),
}
ACCOUNT_NUMBER = "SE-9988-7766-5544"
LABEL = "Synthetic Savings 7788"
FEE = Decimal("29.17")
DIVIDEND = Decimal("4321.09")
REALISED = Decimal("98765.43")
CASH = Decimal("112233.44")

SENSITIVE = {
    "account_number": ACCOUNT_NUMBER,
    "account_label": LABEL,
    "quantity_s": "7391.25",
    "quantity_d": "9239.0625",
    "quantity_b": "35478",
    "quantity_n": "11826",
    "value_s": "591300",
    "value_d": "739125",
    "value_b": "3547800",
    "value_n": "1182600",
    "portfolio_value": "7391250",
    "cost_total_d": "923906.25",
    "fee": str(FEE),
    "dividend": str(DIVIDEND),
    "realised_gain": str(REALISED),
    "cash": str(CASH),
}


def _money(value: Decimal | None, name: str) -> dict[str, Any]:
    return {name: value, f"{name}_currency": None if value is None else "DKK"}


def _rows(
    number: int,
    kind: str,
    isin: str | None,
    quantity: Decimal | None,
    price: Decimal | None,
    amount: Decimal,
    *,
    fee: Decimal | None = None,
    realised: Decimal | None = None,
    on: date = date(2026, 11, 2),
) -> dict[str, Any]:
    return {
        "row_number": number + 2,
        "dedup_key": f"nordnet:id:90000010{number}",
        "broker_txn_id": f"90000010{number}",
        "trade_date": on,
        "settle_date": on,
        "booking_date": on,
        "type": kind,
        "isin": isin,
        "ticker": None,
        "quantity": quantity,
        "amount": amount,
        **_money(price, "price"),
        **_money(fee, "brokerage"),
        **_money(realised, "realised_result"),
        "text": f"Synthetic row from account {ACCOUNT_NUMBER}",
    }


def seed(db: DatabaseSettings) -> None:
    """R with a candidate, stored prices and split lists, and the sensitive values of an
    account: a number, fees, a dividend, a realised gain and a cash balance."""
    ids = {}
    for identity in (*ROWS, C, M):
        kind, etf_kind, sector, _ = FACTS.get(identity, ("stock", None, None, "1"))
        ids[identity] = add_instrument(
            db,
            identity.isin,
            name=f"Synthetic {identity.isin}",
            ticker=None,
            type=kind,
            etf_kind=etf_kind,
            sector=sector,
            country="DK",
        )
    prices = PostgresMarketDataStore(db)
    history = PostgresPriceHistoryStore(db)
    for identity in (*ROWS, C):
        moves = WIDE if identity == C else MOVES
        for day, move in zip(DAYS, moves, strict=True):
            prices.add_price(
                PricePoint(
                    instrument_id=ids[identity],
                    as_of=day,
                    close=Decimal(FACTS[identity][3]) * Decimal(move),
                    volume=None,
                    currency="DKK",
                    adjusted=False,
                    source="eodhd",
                    retrieved_at=NOW,
                    published_at=NOW,
                )
            )
        store_list(history, ids[identity], "eodhd")  # type: ignore[arg-type]

    rows = []
    for number, (identity, (quantity, cost)) in enumerate(ROWS.items()):
        held = SCALE * quantity
        fee = FEE if identity == S else None
        rows.append(
            _rows(
                number,
                "buy",
                identity.isin,
                held,
                Decimal(cost),
                -(held * cost + (fee or 0)),
                fee=fee,
            )
        )
    # A position that was closed with a gain, and a dividend
    rows.append(_rows(6, "buy", M.isin, Decimal(500), Decimal(100), Decimal(-50000)))
    rows.append(
        _rows(
            7,
            "sell",
            M.isin,
            Decimal(500),
            Decimal("297.53086"),
            Decimal("148765.43"),
            realised=REALISED,
            on=date(2026, 11, 9),
        )
    )
    rows.append(_rows(8, "dividend", S.isin, None, None, DIVIDEND))
    balance = sum((row["amount"] for row in rows), Decimal(0))
    rows.append(_rows(9, "deposit", None, None, None, CASH - balance))

    with connected(db) as connection:
        owner = insert(connection, "accounts", **account(account_ref=ACCOUNT_NUMBER))
        file_id = insert(connection, "import_files", **import_file(owner))
        for row in rows:
            number = insert(
                connection, "transactions", **transaction(owner, file_id, **row)
            )
            linked = next((ids[each] for each in ids if each.isin == row["isin"]), None)
            if linked is not None:
                add(
                    connection,
                    "instrument_links",
                    transaction_id=number,
                    instrument_id=linked,
                    isin_source="broker",
                    exchange_source="mapping",
                )


def loaded_for(db: DatabaseSettings, **edits: Any) -> LoadedSettings[Settings]:
    settings = shipped_settings(
        analytics__min_history_days=4,
        portfolio__sleeve_rules={
            "broad_etf": "core",
            "narrow_etf": "core",
            "stock": "core_stock",
            O1.isin: "opportunity",
            O2.isin: "opportunity",
        },
        portfolio__accounts=[
            AccountSettings(id="main", broker="nordnet", type="x", label=LABEL)
        ],
        **edits,
    ).model_copy(update={"database": db})
    return LoadedSettings(
        settings=settings,
        profile="dev",
        broker_mappings=(loaded_mapping("nordnet"),),
    )


def tools_for(db: DatabaseSettings, **edits: Any) -> AssessorTools:
    """The tools as `interfaces/composition.py` builds them, over this database."""
    return make_assessor_tools(loaded_for(db, **edits), FrozenClock(NOW))


def _named(isin: str, **more: Any) -> dict[str, Any]:
    return {"isin": isin, "exchange": None, **more}


# Every tool in every form, and every kind of error
CALLS: tuple[tuple[str, dict[str, Any], bool], ...] = (
    ("get_exposure", {}, True),
    ("check_policy", _named(D.isin, weight_pct=None), True),
    ("check_policy", _named(D.isin, weight_pct=5), True),
    ("check_policy", _named(C.isin, weight_pct=None), True),
    ("check_policy", _named(C.isin, weight_pct=10), True),
    ("get_risk", {"isin": None, "exchange": None}, True),
    ("get_risk", _named(D.isin), True),
    ("get_risk", _named(C.isin), True),
    ("simulate_purchase", _named(C.isin, weight_pct=10), True),
    ("simulate_purchase", _named(D.isin, weight_pct=2.5), True),
    ("simulate_sale", _named(D.isin, weight_pct=5), True),
    ("simulate_sale", _named(N.isin, weight_pct=16.00), True),
    ("simulate_sale", _named(D.isin, weight_pct=99), False),
    ("simulate_sale", _named(C.isin, weight_pct=1), False),
    ("simulate_purchase", _named("US0000000002", weight_pct=1), False),
    ("simulate_purchase", _named(C.isin, weight_pct="739125"), False),
    ("check_policy", _named(D.isin, weight_pct=5, quantity=7391), False),
    ("check_policy", {"isin": D.isin}, False),
    ("get_risk", {"isin": None, "exchange": "XCSE"}, False),
    ("sell_all", {}, False),
)


def every_call(tools: AssessorTools) -> list[tuple[str, ToolResult | ToolError]]:
    """The answer of every form of every tool, each as expected to work or to fail."""
    found = []
    for name, arguments, works in CALLS:
        result = tools.call(name, arguments)
        assert isinstance(result, ToolResult if works else ToolError), (
            name,
            result.payload,
        )
        found.append((name, result))
    return found
