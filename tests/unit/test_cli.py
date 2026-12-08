import pytest

from agentic_investment_research.interfaces.cli.main import main


def test_health_prints_ok_and_returns_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.argv", ["agentic-investment-research", "health"])

    assert main() == 0
    assert capsys.readouterr().out == "ok\n"
