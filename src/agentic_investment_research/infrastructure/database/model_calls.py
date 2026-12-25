"""Research runs, model call records, the month's spend and stored rates on PostgreSQL
(spec 023, data-model.md).

Nothing here logs or traces, and no error text is read. A call holds hashes, counts,
names and numbers only. The totals of a run are summed in SQL, so they are exact.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Connection, func, literal, select, update
from sqlalchemy.dialects.postgresql import insert

from agentic_investment_research.application.models.model_calls import (
    CallRecord,
    RunCommand,
    RunStatus,
    RunTotals,
)
from agentic_investment_research.domain.model_calls import FxQuote, inverse_quote
from agentic_investment_research.infrastructure.database.market_data import Connected
from agentic_investment_research.infrastructure.database.tables import (
    agent_calls,
    fx_rates,
    research_runs,
)

_RUNNING: RunStatus = "running"


class RunNotOpen(RuntimeError):
    """A run was closed that does not exist or is already closed."""


class PostgresCallStore(Connected):
    """A `CallStore`. Each call has its own connection and transaction."""

    def open_run(
        self,
        command: RunCommand,
        started_at: datetime,
        settings_hash: str,
        settings_version: int,
    ) -> int:
        statement = (
            insert(research_runs)
            .values(
                command=command,
                status=_RUNNING,
                gaps=[],
                started_at=started_at,
                settings_hash=settings_hash,
                settings_version=settings_version,
            )
            .returning(research_runs.c.id)
        )
        with self._connect() as connection, connection.begin():
            return int(connection.execute(statement).scalar_one())

    def run_is_open(self, run_id: int) -> bool:
        statement = select(research_runs.c.id).where(
            research_runs.c.id == run_id, research_runs.c.status == _RUNNING
        )
        with self._connect() as connection:
            return connection.execute(statement).first() is not None

    def record_call(self, record: CallRecord) -> None:
        usage, fx = record.usage, record.fx
        values = {
            "run_id": record.run_id,
            "agent": record.agent,
            "agent_version": record.agent_version,
            "instructions_hash": record.instructions_hash,
            "model": record.model,
            "schema_version": record.schema_version,
            "input_hash": record.input_hash,
            "tool_calls": list(record.tool_calls),
            "input_tokens": None if usage is None else usage.input_tokens,
            "output_tokens": None if usage is None else usage.output_tokens,
            "reasoning_tokens": None if usage is None else usage.reasoning_tokens,
            "cost_budget": record.cost_budget,
            "price_currency": record.price_currency,
            "budget_currency": record.budget_currency,
            "fx_rate": None if fx is None else fx.rate,
            "fx_as_of": None if fx is None else fx.as_of,
            "fx_source": None if fx is None else fx.source,
            "fx_inverted": None if fx is None else fx.inverted,
            "attempts": record.attempts,
            "latency_ms": record.latency_ms,
            "outcome": record.outcome.value,
            "failure_reason": None
            if record.failure_reason is None
            else record.failure_reason.value,
            "safety_outcome": record.safety_outcome.value,
            "safety_categories": list(record.safety_categories),
            "started_at": record.started_at,
        }
        with self._connect() as connection, connection.begin():
            connection.execute(insert(agent_calls).values(values))

    def close_run(
        self, run_id: int, finished_at: datetime, *, failed: bool = False
    ) -> RunTotals:
        """Set the finish time, the status and the totals, once.

        The totals are the sums of the run's calls, made in SQL. A call without a
        reported usage adds nothing to either.
        """
        calls = agent_calls
        sums = select(
            func.coalesce(func.sum(calls.c.cost_budget), 0),
            func.coalesce(
                func.sum(
                    func.coalesce(calls.c.input_tokens, 0)
                    + func.coalesce(calls.c.output_tokens, 0)
                ),
                0,
            ),
            func.coalesce(
                func.bool_or(calls.c.outcome == literal("budget_reached")), False
            ),
        ).where(calls.c.run_id == run_id)
        with self._connect() as connection, connection.begin():
            # Locked, so that two closes cannot both succeed
            current = connection.execute(
                select(research_runs.c.status)
                .where(research_runs.c.id == run_id)
                .with_for_update()
            ).scalar_one_or_none()
            if current != _RUNNING:
                raise RunNotOpen("the run does not exist or is already closed")
            cost, tokens, reached = connection.execute(sums).one()
            status: RunStatus = (
                "failed" if failed else "budget_reached" if reached else "completed"
            )
            connection.execute(
                update(research_runs)
                .where(research_runs.c.id == run_id)
                .values(
                    status=status,
                    finished_at=finished_at,
                    cost=cost,
                    tokens=tokens,
                )
            )
        return RunTotals(status, Decimal(cost), int(tokens))

    def month_spend(self, start: datetime, end: datetime) -> Decimal:
        statement = select(func.coalesce(func.sum(agent_calls.c.cost_budget), 0)).where(
            agent_calls.c.started_at >= start, agent_calls.c.started_at < end
        )
        with self._connect() as connection:
            return Decimal(connection.execute(statement).scalar_one())


class PostgresRateSource(Connected):
    """A `RateSource` over the daily rates of `fx_rates` (spec 012)."""

    def rate(self, base: str, quote: str, on_or_before: date) -> FxQuote | None:
        with self._connect() as connection:
            direct = self._latest(connection, base, quote, on_or_before)
            opposite = self._latest(connection, quote, base, on_or_before)
        if opposite is not None and opposite.rate > 0:
            inverse = inverse_quote(opposite)
            # The newer rate wins; the stored pair itself on a tie
            if direct is None or inverse.as_of > direct.as_of:
                return inverse
        return direct

    @staticmethod
    def _latest(
        connection: Connection, base: str, quote: str, on: date
    ) -> FxQuote | None:
        statement = (
            select(fx_rates.c.rate, fx_rates.c.as_of, fx_rates.c.source)
            .where(
                fx_rates.c.base == base,
                fx_rates.c.quote == quote,
                fx_rates.c.as_of <= on,
            )
            .order_by(fx_rates.c.as_of.desc(), fx_rates.c.retrieved_at.desc())
            .limit(1)
        )
        row = connection.execute(statement).first()
        if row is None:
            return None
        return FxQuote(Decimal(row.rate), row.as_of, row.source)
