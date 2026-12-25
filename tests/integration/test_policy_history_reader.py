"""Stored recent-high reader uses source-specific bars and the newest split list."""

from datetime import UTC, date, datetime
from decimal import Decimal

from agentic_investment_research.application.market.price_history import (
    StoredHistory,
)
from agentic_investment_research.application.policy.policy import PolicyHistoryRequest
from agentic_investment_research.domain.market.market_data import PricePoint
from agentic_investment_research.domain.market.technicals import (
    HistoryState,
    SplitEvent,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.market_data import (
    PostgresMarketDataStore,
)
from agentic_investment_research.infrastructure.database.policy import (
    PostgresPolicyReader,
)
from agentic_investment_research.infrastructure.database.price_history import (
    PostgresPriceHistoryStore,
)
from agentic_investment_research.infrastructure.database.valuation import (
    PostgresValuationReader,
)
from agentic_investment_research.infrastructure.replay import ReplayProviderTransport
from agentic_investment_research.interfaces import composition
from tests.integration.demo_support import (
    DEMO,
    NOW,
    confirm,
    give,
    loaded,  # noqa: F401
)
from tests.support.market_data_contract import PROVIDERS
from tests.support.market_data_fakes import RecordingSleeper


def test_policy_reader_returns_requested_source_and_current_split_list(
    root,
    loaded,  # noqa: F811
) -> None:  # noqa: F811
    give(
        root,
        DEMO / "nordnet/transactions-2026-h1.csv",
        DEMO / "nordnet/transactions-2026-q2-q3.csv",
        DEMO / "nordnet/holdings.csv",
    )
    summary = composition.run_update(
        loaded,
        confirm,
        FrozenClock(NOW),
        transport=ReplayProviderTransport(PROVIDERS / "demo"),
        sleeper=RecordingSleeper(),
    )
    assert summary.succeeded
    valuation_reader = PostgresValuationReader(loaded.settings.database)
    identities = valuation_reader.instruments()
    identity, info = next(
        (identity, item)
        for identity, item in identities.items()
        if item.name == "Synthetic Software Inc"
    )
    instruments = PostgresPolicyReader(loaded.settings.database)
    market = PostgresMarketDataStore(loaded.settings.database)
    history = PostgresPriceHistoryStore(loaded.settings.database)
    first, last = date(2026, 9, 30), date(2026, 10, 1)
    for day, close in ((first, "100"), (last, "80")):
        market.add_price(
            PricePoint(
                instrument_id=info.id,
                as_of=day,
                close=Decimal(close),
                volume=None,
                currency="USD",
                adjusted=False,
                source="eodhd",
                retrieved_at=datetime(2026, 10, 2, tzinfo=UTC),
                published_at=datetime(day.year, day.month, day.day, 16, tzinfo=UTC),
            )
        )
    market.add_price(
        PricePoint(
            instrument_id=info.id,
            as_of=first,
            close=Decimal("101"),
            volume=None,
            currency="USD",
            adjusted=False,
            source="eodhd",
            retrieved_at=datetime(2026, 10, 3, tzinfo=UTC),
            published_at=datetime(2026, 10, 1, 16, tzinfo=UTC),
        )
    )
    split_id = history.add_split_list(
        info.id,
        "eodhd",
        (SplitEvent(date(2026, 10, 1), Decimal(2), Decimal(1)),),
        datetime(2026, 10, 2, tzinfo=UTC),
    )
    history.save_history_state(
        StoredHistory(
            instrument_id=info.id,
            source="eodhd",
            state=HistoryState.COMPLETE,
            reason=None,
            oldest=first,
            newest=last,
            sessions=2,
            asked_from=first,
            split_list_id=split_id,
            splits_checked_at=datetime(2026, 10, 2, tzinfo=UTC),
            updated_at=datetime(2026, 10, 2, tzinfo=UTC),
        )
    )

    evidence = instruments.recent_histories(
        (PolicyHistoryRequest(identity, info.id, "eodhd", first, last),)
    )[identity]

    assert evidence.source == "eodhd"
    assert evidence.closes == ((first, Decimal(101)), (last, Decimal(80)))
    assert evidence.split_list_id == split_id
    assert evidence.split_events == (
        SplitEvent(date(2026, 10, 1), Decimal(2), Decimal(1)),
    )
    assert evidence.split_list_available and evidence.history_available
