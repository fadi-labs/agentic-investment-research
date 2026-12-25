"""The safe XML reader on made-up feeds, with the network guard on (spec 025, REQ-010).

Nothing here reads a file or the network: a document with a document type is refused
before the parser is made, which a test shows by making the parser fail the test.
"""

import socket
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from agentic_investment_research.application.transport import ProviderRequest
from agentic_investment_research.domain.market.market_data import Reason
from agentic_investment_research.infrastructure.feeds.safe_xml import (
    InvalidFeed,
    parse,
)
from tests.support.market_data_contract import fetch, replay

ADAPTER = "nasdaq_nordic_rss"
MAIN = ProviderRequest(ADAPTER, "GET", "/news/rss/mainMarketNotices")

PLAIN = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<rss version="2.0"><channel><title>Synthetic &amp; made up</title>'
    "<item><title>Caf\u00e9 &#230;&#248;&#229; notice</title></item></channel></rss>"
)


def body_of(scenario: str) -> str:
    transport = replay(ADAPTER, scenario)
    sent = fetch(transport, MAIN)
    assert sent.response is not None
    return sent.response.body


class ParserMustNotRun:
    def __init__(self, *args: object, **kwargs: object) -> None:
        raise AssertionError("the parser was made for a document type")


def test_a_plain_feed_parses_with_its_text_and_entities() -> None:
    root = parse(PLAIN)

    assert root.tag == "rss"
    assert root.findtext("channel/title") == "Synthetic & made up"
    assert root.findtext("channel/item/title") == "Caf\u00e9 \u00e6\u00f8\u00e5 notice"


def test_a_comment_is_allowed_and_dropped() -> None:
    root = parse("<rss><!-- a comment --><channel/></rss>")

    assert root.find("channel") is not None
    assert len(list(root)) == 1


@pytest.mark.parametrize("scenario", ["notices-doctype", "notices-expansion"])
def test_a_recorded_document_type_is_refused_before_parsing(
    scenario: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = body_of(scenario)
    monkeypatch.setattr(ET, "XMLParser", ParserMustNotRun)

    with pytest.raises(InvalidFeed) as refused:
        parse(text)

    assert refused.value.reason is Reason.INVALID_RESPONSE


@pytest.mark.parametrize(
    "text",
    [
        '<!DOCTYPE rss SYSTEM "http://example.test/rss.dtd"><rss/>',
        '<!DOCTYPE rss [<!ENTITY % p SYSTEM "http://example.test/p">%p;]><rss/>',
        "<!doctype rss><rss/>",
        "<!DocType rss><rss/>",
        '<rss><!ENTITY x "y"></rss>',
        "<rss><!entity x 'y'></rss>",
        "\ufeff\n  <!DOCTYPE rss><rss/>",
    ],
    ids=[
        "external-dtd",
        "parameter-entity",
        "lower-case",
        "mixed-case",
        "entity-declaration",
        "lower-case-entity",
        "after-a-byte-order-mark",
    ],
)
def test_any_document_type_or_entity_declaration_is_refused(
    text: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ET, "XMLParser", ParserMustNotRun)

    with pytest.raises(InvalidFeed) as refused:
        parse(text)

    assert refused.value.reason is Reason.INVALID_RESPONSE


def test_a_refused_document_reads_no_file_and_opens_no_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sentinel = tmp_path / "sentinel.txt"
    sentinel.write_text("SENTINEL-CONTENT-QZ", encoding="utf-8")
    text = (
        f'<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY x SYSTEM "{sentinel.as_uri()}">]>'
        "<rss><title>&x;</title></rss>"
    )
    opened: list[object] = []
    original = Path.read_text

    def spy(self: Path, *args: object, **kwargs: object) -> str:
        opened.append(self)
        return original(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "read_text", spy)
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **k: pytest.fail("a lookup was made")
    )

    with pytest.raises(InvalidFeed) as refused:
        parse(text)

    assert opened == []
    assert "SENTINEL-CONTENT-QZ" not in str(refused.value)
    assert sentinel.read_text(encoding="utf-8") == "SENTINEL-CONTENT-QZ"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not xml at all",
        "<rss><channel></rss>",
        "<rss>",
        "<rss>&undefined;</rss>",
        "<rss>&#0;</rss>",
        '<?xml-stylesheet href="http://example.test/s.xsl"?><rss/>',
        '<rss><?php echo "x"; ?></rss>',
        "<rss/><rss/>",
        "<rss>\x00</rss>",
    ],
    ids=[
        "empty",
        "not-xml",
        "mismatched-tags",
        "unclosed",
        "unknown-entity",
        "null-reference",
        "stylesheet-instruction",
        "inner-instruction",
        "two-roots",
        "nul-character",
    ],
)
def test_a_malformed_document_or_an_instruction_is_an_invalid_response(
    text: str,
) -> None:
    with pytest.raises(InvalidFeed) as refused:
        parse(text)

    assert refused.value.reason is Reason.INVALID_RESPONSE


def test_the_error_holds_no_content_of_the_document() -> None:
    with pytest.raises(InvalidFeed) as refused:
        parse("<rss>Plantedtext Qx &undefined;</rss>")

    assert "Plantedtext" not in str(refused.value)
    assert "Plantedtext" not in repr(refused.value)
    assert refused.value.__cause__ is None


def test_a_deeply_nested_document_is_refused_not_a_crash() -> None:
    text = "<a>" * 100_000 + "</a>" * 100_000

    try:
        parse(text)
    except InvalidFeed as refused:
        assert refused.reason is Reason.INVALID_RESPONSE
