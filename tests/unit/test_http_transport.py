"""The real provider transport, on `httpx.MockTransport`: no network (R2, REQ-006).

The key and the path are made up. They must never be in an error or a log record.
"""

import hashlib
import logging
from typing import Any

import httpx
import pytest

from agentic_investment_research.application.settings.settings_models import (
    ProviderSettings,
    ProvidersSettings,
)
from agentic_investment_research.application.transport import (
    ProviderRequest,
    TransportFailed,
    TransportTimeout,
)
from agentic_investment_research.infrastructure.market_data.http import (
    HttpProviderTransport,
)

KEY = "FakeKeyQz7Xw9Kd2"
PATH_SYMBOL = "PlantedSymbolQx"


@pytest.fixture
def providers(documented: dict[str, dict[str, Any]]) -> ProvidersSettings:
    values = {
        **documented["providers"],
        "twelvedata_api_key": KEY + "T",
        "eodhd_api_key": KEY + "E",
        "massive_api_key": KEY + "M",
    }
    return ProvidersSettings.model_validate(values)


class Server:
    """A fake service that keeps what it was asked and answers as told."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.answer: Any = httpx.Response(200, json={"ok": True})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer  # type: ignore[no-any-return]


@pytest.fixture
def server() -> Server:
    return Server()


def transport(providers: ProvidersSettings, server: Server) -> HttpProviderTransport:
    return HttpProviderTransport(providers, httpx.MockTransport(server))


def test_twelve_data_gets_its_address_the_parameters_and_the_key(
    providers: ProvidersSettings, server: Server
) -> None:
    request = ProviderRequest(
        "twelvedata", "GET", "/time_series", {"symbol": "SYNT", "interval": "1day"}
    )

    response = transport(providers, server).send(request)

    (sent,) = server.requests
    assert sent.method == "GET"
    assert (sent.url.scheme, sent.url.host, sent.url.path) == (
        "https",
        "api.twelvedata.com",
        "/time_series",
    )
    assert dict(sent.url.params) == {
        "symbol": "SYNT",
        "interval": "1day",
        "apikey": KEY + "T",
    }
    assert (response.status, response.body) == (200, '{"ok":true}')


def test_eodhd_gets_its_key_as_api_token_and_its_path_under_api(
    providers: ProvidersSettings, server: Server
) -> None:
    request = ProviderRequest("eodhd", "GET", "/eod/SYN.CO", {"fmt": "json"})

    transport(providers, server).send(request)

    (sent,) = server.requests
    assert (sent.url.host, sent.url.path) == ("eodhd.com", "/api/eod/SYN.CO")
    assert dict(sent.url.params) == {"fmt": "json", "api_token": KEY + "E"}


def test_massive_gets_its_key_as_api_key_and_its_address(
    providers: ProvidersSettings, server: Server
) -> None:
    request = ProviderRequest(
        "massive", "GET", "/v3/reference/splits", {"ticker": "SYN", "limit": "1000"}
    )

    transport(providers, server).send(request)

    (sent,) = server.requests
    assert (sent.url.host, sent.url.path) == ("api.massive.com", "/v3/reference/splits")
    assert dict(sent.url.params) == {
        "ticker": "SYN",
        "limit": "1000",
        "apiKey": KEY + "M",
    }


def test_massive_errors_and_logs_hold_no_key_or_address(
    providers: ProvidersSettings,
    server: Server,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    server.answer = httpx.ReadTimeout("took too long")
    request = ProviderRequest("massive", "GET", f"/v2/aggs/ticker/{PATH_SYMBOL}")

    with pytest.raises(TransportTimeout) as timed_out:
        transport(providers, server).send(request)
    server.answer = httpx.ConnectError("refused")
    with pytest.raises(TransportFailed) as failed:
        transport(providers, server).send(request)

    for error in (timed_out.value, failed.value):
        for text in (str(error), repr(error)):
            for secret in (KEY, PATH_SYMBOL, "api.massive.com"):
                assert secret not in text
    assert str(timed_out.value) == "massive timed out"
    assert str(failed.value) == "massive could not be reached"
    for record in caplog.records:
        assert KEY not in record.getMessage()
        assert PATH_SYMBOL not in record.getMessage()


def test_frankfurter_gets_no_key(providers: ProvidersSettings, server: Server) -> None:
    request = ProviderRequest(
        "frankfurter", "GET", "/latest", {"base": "USD", "symbols": "DKK"}
    )

    transport(providers, server).send(request)

    (sent,) = server.requests
    assert (sent.url.host, sent.url.path) == ("api.frankfurter.dev", "/v1/latest")
    assert dict(sent.url.params) == {"base": "USD", "symbols": "DKK"}
    assert KEY not in str(sent.url)


def test_the_response_is_returned_as_it_came_whatever_its_status(
    providers: ProvidersSettings, server: Server
) -> None:
    server.answer = httpx.Response(429, headers={"Retry-After": "60"}, text="slow down")

    response = transport(providers, server).send(
        ProviderRequest("eodhd", "GET", "/eod/X")
    )

    assert response.status == 429
    assert response.body == "slow down"
    assert response.headers["retry-after"] == "60"


def test_a_redirect_is_not_followed(
    providers: ProvidersSettings, server: Server
) -> None:
    server.answer = httpx.Response(302, headers={"Location": "https://elsewhere.test/"})

    response = transport(providers, server).send(
        ProviderRequest("eodhd", "GET", "/eod/X")
    )

    assert response.status == 302
    assert len(server.requests) == 1


def test_the_provider_timeout_is_the_total_timeout(
    providers: ProvidersSettings, server: Server
) -> None:
    changed = providers.model_copy(
        update={
            "eodhd": ProviderSettings.model_validate(
                {**providers.eodhd.model_dump(), "timeout_seconds": 7}
            )
        }
    )

    transport(changed, server).send(ProviderRequest("eodhd", "GET", "/eod/X"))

    (sent,) = server.requests
    assert sent.extensions["timeout"] == {
        "connect": 7.0,
        "read": 7.0,
        "write": 7.0,
        "pool": 7.0,
    }


def test_a_timeout_becomes_a_transport_timeout_without_address_or_key(
    providers: ProvidersSettings, server: Server
) -> None:
    server.answer = httpx.ReadTimeout("took too long")
    request = ProviderRequest("eodhd", "GET", f"/eod/{PATH_SYMBOL}")

    with pytest.raises(TransportTimeout) as raised:
        transport(providers, server).send(request)

    assert_no_secret_text(raised.value)
    assert str(raised.value) == "eodhd timed out"


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("refused"),
        httpx.ReadError("reset"),
        httpx.RemoteProtocolError("bad"),
    ],
)
def test_a_connection_error_becomes_a_transport_failure_without_address_or_key(
    providers: ProvidersSettings, server: Server, error: Exception
) -> None:
    server.answer = error
    request = ProviderRequest("twelvedata", "GET", f"/time_series/{PATH_SYMBOL}")

    with pytest.raises(TransportFailed) as raised:
        transport(providers, server).send(request)

    assert_no_secret_text(raised.value)
    assert str(raised.value) == "twelvedata could not be reached"


def assert_no_secret_text(error: BaseException) -> None:
    texts = [str(error), repr(error)]
    # The cause is dropped, because the library's own message can hold the address
    assert error.__cause__ is None
    for text in texts:
        for secret in (KEY, PATH_SYMBOL, "api.twelvedata.com", "eodhd.com"):
            assert secret not in text


def test_no_log_record_holds_the_key_or_the_path(
    providers: ProvidersSettings,
    server: Server,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = transport(providers, server)
    caplog.set_level(logging.DEBUG)

    client.send(ProviderRequest("twelvedata", "GET", f"/time_series/{PATH_SYMBOL}"))
    server.answer = httpx.ConnectError("refused")
    with pytest.raises(TransportFailed):
        client.send(ProviderRequest("eodhd", "GET", f"/eod/{PATH_SYMBOL}"))

    for record in caplog.records:
        assert KEY not in record.getMessage()
        assert PATH_SYMBOL not in record.getMessage()
    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("httpcore").level == logging.WARNING


def test_an_unknown_provider_is_refused_by_name_only(
    providers: ProvidersSettings, server: Server
) -> None:
    with pytest.raises(ValueError, match="no address for provider nowhere"):
        transport(providers, server).send(ProviderRequest("nowhere", "GET", "/x"))

    assert server.requests == []


# Spec 024: the SEC answers on two hosts and needs a contact in every request

CONTACT = "FakeContactQz7Xw9@example.test"


@pytest.fixture
def sec_providers(documented: dict[str, dict[str, Any]]) -> ProvidersSettings:
    return ProvidersSettings.model_validate(
        {**documented["providers"], "sec_edgar_contact": CONTACT}
    )


def test_the_sec_hosts_are_reached_by_area(
    sec_providers: ProvidersSettings, server: Server
) -> None:
    client = transport(sec_providers, server)

    client.send(ProviderRequest("sec_edgar", "GET", "/files/x.json", area="archives"))
    client.send(ProviderRequest("sec_edgar", "GET", "/submissions/x.json", area="data"))

    first, second = server.requests
    assert (first.url.scheme, first.url.host, first.url.path) == (
        "https",
        "www.sec.gov",
        "/files/x.json",
    )
    assert (second.url.host, second.url.path) == ("data.sec.gov", "/submissions/x.json")


def test_the_response_carries_the_hash_of_the_bytes_as_received(
    sec_providers: ProvidersSettings, server: Server
) -> None:
    # Bytes that are not text: decoding replaces them, so the text cannot be hashed back
    raw = b"<html>\xff\xfe caf\xc3\xa9 \r\n</html>"
    server.answer = httpx.Response(200, content=raw)

    response = transport(sec_providers, server).send(
        ProviderRequest("sec_edgar", "GET", "/files/x.htm", area="archives")
    )

    assert response.raw_sha256 == hashlib.sha256(raw).hexdigest()
    assert hashlib.sha256(response.body.encode("utf-8")).hexdigest() != (
        response.raw_sha256
    )


def test_every_sec_request_carries_the_product_and_the_contact(
    sec_providers: ProvidersSettings, server: Server
) -> None:
    transport(sec_providers, server).send(
        ProviderRequest("sec_edgar", "GET", "/files/x.json", area="archives")
    )

    (sent,) = server.requests
    assert sent.headers["user-agent"] == f"agentic-investment-research {CONTACT}"


def test_other_providers_get_no_contact_and_no_user_agent_of_the_sec(
    sec_providers: ProvidersSettings, server: Server
) -> None:
    transport(sec_providers, server).send(ProviderRequest("eodhd", "GET", "/eod/X"))

    (sent,) = server.requests
    assert CONTACT not in sent.headers["user-agent"]
    assert "agentic-investment-research" not in sent.headers["user-agent"]


@pytest.mark.parametrize("area", ["archives", "data"])
def test_no_contact_means_no_request_is_sent(
    providers: ProvidersSettings, server: Server, area: str
) -> None:
    request = ProviderRequest("sec_edgar", "GET", "/files/x.json", area=area)

    with pytest.raises(TransportFailed) as raised:
        transport(providers, server).send(request)

    assert server.requests == []
    assert str(raised.value) == "sec_edgar has no contact"


def test_a_blank_contact_is_no_contact(
    documented: dict[str, dict[str, Any]], server: Server
) -> None:
    blank = ProvidersSettings.model_validate(
        {**documented["providers"], "sec_edgar_contact": "   "}
    )

    with pytest.raises(TransportFailed):
        transport(blank, server).send(
            ProviderRequest("sec_edgar", "GET", "/x", area="data")
        )

    assert server.requests == []


def test_a_sec_request_needs_a_known_area(
    sec_providers: ProvidersSettings, server: Server
) -> None:
    for area in (None, "elsewhere"):
        with pytest.raises(ValueError, match="no address for provider sec_edgar"):
            transport(sec_providers, server).send(
                ProviderRequest("sec_edgar", "GET", "/x", area=area)
            )

    assert server.requests == []


def test_a_sec_redirect_is_not_followed(
    sec_providers: ProvidersSettings, server: Server
) -> None:
    server.answer = httpx.Response(
        301, headers={"Location": "https://elsewhere.test/x"}
    )

    response = transport(sec_providers, server).send(
        ProviderRequest("sec_edgar", "GET", "/files/x.json", area="archives")
    )

    assert response.status == 301
    assert len(server.requests) == 1


def test_the_contact_is_in_no_exception_log_record_or_repr(
    sec_providers: ProvidersSettings,
    server: Server,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = transport(sec_providers, server)
    caplog.set_level(logging.DEBUG)
    request = ProviderRequest("sec_edgar", "GET", "/x", area="data")

    client.send(request)
    server.answer = httpx.ConnectError("refused")
    with pytest.raises(TransportFailed) as failed:
        client.send(request)
    server.answer = httpx.ReadTimeout("slow")
    with pytest.raises(TransportTimeout) as timed_out:
        client.send(request)

    for error in (failed.value, timed_out.value):
        assert CONTACT not in str(error) + repr(error)
        assert error.__cause__ is None
    assert CONTACT not in repr(client) + repr(request) + repr(sec_providers)
    for record in caplog.records:
        assert CONTACT not in record.getMessage()
    assert "FakeContactQz7Xw9" not in str(vars(client).get("_providers"))


def test_the_area_is_not_part_of_the_request_identity() -> None:
    assert ProviderRequest("sec_edgar", "GET", "/x", area="data") == ProviderRequest(
        "sec_edgar", "GET", "/x", area="archives"
    )


# Spec 025: feeds and news. A size cap, no cookie, no redirect, and Finnhub's key

NEWS_KEY = "FakeFinnhubKeyQz7Xw9"


@pytest.fixture
def feed_providers(documented: dict[str, dict[str, Any]]) -> ProvidersSettings:
    return ProvidersSettings.model_validate(
        {**documented["providers"], "finnhub_api_key": NEWS_KEY}
    )


def test_the_nasdaq_feeds_are_reached_on_their_base_with_no_key(
    providers: ProvidersSettings, server: Server
) -> None:
    transport(providers, server).send(
        ProviderRequest("nasdaq_nordic_rss", "GET", "/news/rss/mainMarketNotices")
    )

    (sent,) = server.requests
    assert (sent.url.scheme, sent.url.host, sent.url.path) == (
        "https",
        "api.news.eu.nasdaq.com",
        "/news/rss/mainMarketNotices",
    )
    assert dict(sent.url.params) == {}


def test_finnhub_gets_its_key_as_token_in_the_parameters_only(
    feed_providers: ProvidersSettings, server: Server
) -> None:
    request = ProviderRequest(
        "finnhub", "GET", "/company-news", {"symbol": "SYNT", "from": "2026-12-01"}
    )

    transport(feed_providers, server).send(request)

    (sent,) = server.requests
    assert (sent.url.host, sent.url.path) == ("finnhub.io", "/api/v1/company-news")
    assert dict(sent.url.params) == {
        "symbol": "SYNT",
        "from": "2026-12-01",
        "token": NEWS_KEY,
    }
    assert NEWS_KEY not in repr(request)
    assert NEWS_KEY not in {*map(str, sent.headers.values())}


def test_finnhub_without_a_key_sends_nothing(
    providers: ProvidersSettings, server: Server
) -> None:
    with pytest.raises(TransportFailed) as raised:
        transport(providers, server).send(
            ProviderRequest("finnhub", "GET", "/company-news")
        )

    assert server.requests == []
    assert str(raised.value) == "finnhub has no key"


def test_the_key_is_in_no_exception_and_no_log_record(
    feed_providers: ProvidersSettings,
    server: Server,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = transport(feed_providers, server)
    caplog.set_level(logging.DEBUG)
    request = ProviderRequest("finnhub", "GET", f"/company-news/{PATH_SYMBOL}")
    client.send(request)

    for error in (
        httpx.ReadTimeout("took too long"),
        httpx.ConnectError("refused"),
    ):
        server.answer = error
        with pytest.raises((TransportTimeout, TransportFailed)) as raised:
            client.send(request)
        for text in (str(raised.value), repr(raised.value)):
            assert NEWS_KEY not in text
            assert "finnhub.io" not in text
        assert raised.value.__cause__ is None

    for record in caplog.records:
        assert NEWS_KEY not in record.getMessage()
        assert PATH_SYMBOL not in record.getMessage()


def test_a_body_over_max_bytes_is_cut_and_flagged(
    providers: ProvidersSettings, server: Server
) -> None:
    server.answer = httpx.Response(200, content=b"x" * 1000)

    response = transport(providers, server).send(
        ProviderRequest("nasdaq_nordic_rss", "GET", "/news/rss/a", max_bytes=100)
    )

    assert response.cut is True
    assert len(response.body) == 100


def test_a_body_at_or_under_max_bytes_is_whole(
    providers: ProvidersSettings, server: Server
) -> None:
    server.answer = httpx.Response(200, content=b"x" * 100)

    at_the_limit = transport(providers, server).send(
        ProviderRequest("nasdaq_nordic_rss", "GET", "/news/rss/a", max_bytes=100)
    )
    under = transport(providers, server).send(
        ProviderRequest("nasdaq_nordic_rss", "GET", "/news/rss/a", max_bytes=101)
    )

    assert (at_the_limit.cut, len(at_the_limit.body)) == (False, 100)
    assert (under.cut, len(under.body)) == (False, 100)


@pytest.mark.parametrize("max_bytes", [None, 5000])
def test_a_gzip_body_is_decompressed_once(
    providers: ProvidersSettings, server: Server, max_bytes: int | None
) -> None:
    import gzip

    text = "z" * 300
    server.answer = httpx.Response(
        200, content=gzip.compress(text.encode()), headers={"content-encoding": "gzip"}
    )

    response = transport(providers, server).send(
        ProviderRequest("nasdaq_nordic_rss", "GET", "/news/rss/a", max_bytes=max_bytes)
    )

    assert response.body == text


def test_a_request_with_no_cap_reads_the_whole_body(
    providers: ProvidersSettings, server: Server
) -> None:
    server.answer = httpx.Response(200, content=b"y" * 5000)

    response = transport(providers, server).send(
        ProviderRequest("nasdaq_nordic_rss", "GET", "/news/rss/a")
    )

    assert response.cut is False
    assert len(response.body) == 5000


def test_the_cap_and_the_cut_are_not_part_of_the_identity() -> None:
    from agentic_investment_research.application.transport import Response

    plain = ProviderRequest("finnhub", "GET", "/company-news", {"symbol": "A"})
    capped = ProviderRequest(
        "finnhub", "GET", "/company-news", {"symbol": "A"}, max_bytes=5
    )

    assert plain == capped
    assert Response(200, {}, "x") == Response(200, {}, "x", cut=True)


def test_a_cut_answer_is_cut_on_a_character_boundary(
    providers: ProvidersSettings, server: Server
) -> None:
    # Two bytes per character: a cap in the middle of one must not leave half of it
    server.answer = httpx.Response(200, content=("\u00e6" * 50).encode("utf-8"))

    response = transport(providers, server).send(
        ProviderRequest("nasdaq_nordic_rss", "GET", "/news/rss/a", max_bytes=11)
    )

    assert response.cut is True
    assert "\ufffd" not in response.body
    assert set(response.body) == {"\u00e6"}


def test_no_cookie_is_sent_and_a_set_cookie_answer_is_ignored(
    providers: ProvidersSettings, server: Server
) -> None:
    client = transport(providers, server)
    server.answer = httpx.Response(
        200, headers={"Set-Cookie": "session=abc123; Path=/"}, text="<rss/>"
    )

    client.send(ProviderRequest("nasdaq_nordic_rss", "GET", "/news/rss/a"))
    client.send(ProviderRequest("nasdaq_nordic_rss", "GET", "/news/rss/b"))
    client.send(ProviderRequest("eodhd", "GET", "/eod/X"))

    assert len(server.requests) == 3
    for sent in server.requests:
        assert "cookie" not in sent.headers


def test_a_redirect_of_a_feed_is_not_followed(
    providers: ProvidersSettings, server: Server
) -> None:
    server.answer = httpx.Response(301, headers={"Location": "https://elsewhere.test/"})

    response = transport(providers, server).send(
        ProviderRequest("nasdaq_nordic_rss", "GET", "/news/rss/a")
    )

    assert response.status == 301
    assert [r.url.host for r in server.requests] == ["api.news.eu.nasdaq.com"]


def test_an_answer_from_another_host_is_refused_by_name_only(
    feed_providers: ProvidersSettings,
    server: Server,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        httpx.Response, "url", property(lambda _: httpx.URL("https://elsewhere.test/"))
    )

    with pytest.raises(TransportFailed) as raised:
        transport(feed_providers, server).send(
            ProviderRequest("finnhub", "GET", "/company-news")
        )

    assert str(raised.value) == "finnhub answered from another address"
    assert "elsewhere" not in repr(raised.value)
    assert NEWS_KEY not in repr(raised.value)
