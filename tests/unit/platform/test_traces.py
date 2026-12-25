import _thread
import json
import os
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import (
    LoggingSettings,
    Settings,
)
from agentic_investment_research.application.update.importing import (
    ConfirmAsOf,
    ImportSummary,
    import_exports,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.telemetry.logs import (
    silence,
    start_logging,
)
from agentic_investment_research.infrastructure.telemetry.traces import Tracing
from agentic_investment_research.interfaces.cli.main import main
from tests.support.importing import planted_import

pytestmark = pytest.mark.usefixtures("restored_process")

APP = main.__module__
LIBRARY = "yaml.connection"
RUN_ID = "0123456789abcdef0123456789abcdef"
IDS = {"run_id": RUN_ID, "correlation_id": RUN_ID}
RESOURCE = {
    "service.name": "agentic-investment-research",
    "telemetry.sdk.name": "opentelemetry",
    "telemetry.sdk.language": "python",
    "telemetry.sdk.version": version("opentelemetry-sdk"),
}

type Start = Callable[..., Tracing]
type Lines = Callable[[], list[dict[str, Any]]]


@pytest.fixture
def start(documented: dict[str, dict[str, Any]]) -> Start:
    def start(without: str = "", **tracing: object) -> Tracing:
        values = documented["logging"]
        fields = [field for field in values["allowed_fields"] if field != without]
        chosen = {**values["tracing"], "exporter": "console", **tracing}
        settings = LoggingSettings.model_validate(
            {**values, "allowed_fields": fields, "tracing": chosen}
        )
        silence()
        start_logging(settings, RUN_ID)
        return Tracing(settings, RUN_ID)

    return start


@pytest.fixture
def lines(capsys: pytest.CaptureFixture[str], fake_values: dict[str, str]) -> Lines:
    """Return the spans and log lines, after checking that there is nothing else."""

    def lines() -> list[dict[str, Any]]:
        output = capsys.readouterr()
        assert output.out == ""
        for value in fake_values.values():
            assert value.removesuffix(" DKK") not in output.err
        assert output.err == "" or output.err.endswith("\n")
        return [json.loads(line) for line in output.err.splitlines()]

    return lines


def test_console_span_is_one_line_with_only_known_parts(
    start: Start, lines: Lines
) -> None:
    span = start().provider.get_tracer(APP).start_span("config show")
    span.set_attributes({"outcome": "ok", "command": "config show", "profile": "dev"})
    span.end()

    (line,) = lines()
    assert line["name"] == "config show"
    assert line["attributes"] == {
        **IDS,
        "command": "config show",
        "profile": "dev",
        "outcome": "ok",
    }
    assert line["resource"] == {"attributes": RESOURCE, "schema_url": ""}
    assert line["status"] == {"status_code": "UNSET"}
    assert line["kind"] == "SpanKind.INTERNAL"
    assert line["start_time"] <= line["end_time"]
    assert int(line["context"]["trace_id"], 16)
    assert int(line["context"]["span_id"], 16)
    assert line["events"] == line["links"] == []


@pytest.mark.parametrize("name", [APP, LIBRARY])
def test_private_values_in_a_span_are_not_exported(
    start: Start, lines: Lines, fake_values: dict[str, str], name: str
) -> None:
    tracing = start()

    record_private_span(tracing, name, fake_values)

    (line,) = lines()
    assert line["name"] == "library_span"
    assert line["attributes"] == IDS
    assert line["resource"] == {"attributes": RESOURCE, "schema_url": ""}
    assert line["status"] == {"status_code": "ERROR"}
    assert line["kind"] == "SpanKind.INTERNAL"
    assert line["parent_id"] == f"0x{1:016x}"
    assert line["events"] == line["links"] == []


def test_no_exporter_writes_nothing(start: Start, lines: Lines) -> None:
    start(exporter="none").provider.get_tracer(APP).start_span("health").end()

    assert lines() == []


def test_library_span_has_no_name_or_fields_of_its_own(
    start: Start, lines: Lines
) -> None:
    for name in (LIBRARY, "agentic_investment_research_other"):
        tracer = start().provider.get_tracer(name)
        tracer.start_span("health", attributes={"outcome": "ok"}).end()

    for line in lines():
        assert line["name"] == "library_span"
        assert line["attributes"] == IDS


@pytest.mark.parametrize("field", ["command", "profile", "outcome"])
def test_field_removed_from_the_setting_is_not_in_the_span(
    start: Start, lines: Lines, field: str
) -> None:
    attributes = {"command": "health", "profile": "dev", "outcome": "ok"}

    for without in ("", field):
        tracer = start(without=without).provider.get_tracer(APP)
        tracer.start_span("health", attributes=attributes).end()

    before, after = lines()
    assert before["attributes"].keys() - after["attributes"].keys() == {field}
    assert after["name"] == "health"


def test_span_is_exported_whatever_its_parent_decided(
    start: Start, lines: Lines
) -> None:
    from opentelemetry import trace

    parent = trace.NonRecordingSpan(trace.SpanContext(1, 1, is_remote=True))
    context = trace.set_span_in_context(parent)

    start().provider.get_tracer(APP).start_span("health", context).end()

    assert len(lines()) == 1


OTEL_VARIABLES = {
    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:9",
    "OTEL_EXPORTER_OTLP_HEADERS": "synthetic=header",
    "OTEL_RESOURCE_ATTRIBUTES": "synthetic=resource",
    "OTEL_SDK_DISABLED": "true",
    "OTEL_TRACES_EXPORTER": "none",
    "OTEL_TRACES_SAMPLER": "always_off",
}


@pytest.mark.parametrize("variable", OTEL_VARIABLES)
def test_opentelemetry_variable_changes_nothing(
    start: Start, lines: Lines, monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    monkeypatch.setenv(variable, OTEL_VARIABLES[variable])

    start().provider.get_tracer(APP).start_span("health").end()

    (line,) = lines()
    assert line["name"] == "health"
    assert line["attributes"] == IDS
    assert line["resource"] == {"attributes": RESOURCE, "schema_url": ""}


def record_private_span(
    tracing: Tracing, tracer: str, fake_values: dict[str, str]
) -> None:
    """Put the fake values in every part of a span that can hold them."""
    # Not at the top: the app imports OpenTelemetry only after `silence()`
    from opentelemetry import trace

    text = " ".join(fake_values.values())
    token, number = fake_values["token"], int(fake_values["quantity"])
    state = trace.TraceState([("state", token)])
    remote = trace.SpanContext(
        1, 1, is_remote=True, trace_flags=trace.TraceFlags(1), trace_state=state
    )
    private = {
        **fake_values,
        token: token,
        "outcome": text,
        "command": f"allocate {number}",
        "profile": token,
        "event": token,
        "run_id": token,
        "error_type": token,
        "error_location": token,
        "settings_hash": token,
        "duration_ms": number,
        "settings_version": number,
    }
    other = tracing.provider.get_tracer(
        tracer, token, f"http://localhost/{token}", private
    )
    span = other.start_span(
        f"allocate {text}",
        trace.set_span_in_context(trace.NonRecordingSpan(remote)),
        kind=token,  # type: ignore[arg-type]
        attributes=private,
        links=[trace.Link(remote, private)],
    )
    span.add_event(text, private)
    error = ValueError(text)
    error.add_note(text)
    span.record_exception(error, private)
    span.set_status(trace.StatusCode.ERROR, text)
    span.end()


@dataclass
class Receiver:
    """An OTLP receiver on this machine."""

    endpoint: str = ""
    answer: int | str = 200
    requests: list[tuple[str, dict[str, str], bytes]] = field(default_factory=list)
    stopped: threading.Event = field(default_factory=threading.Event)


@pytest.fixture
def receiver() -> Iterator[Receiver]:
    receiver = Receiver()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            headers = {name.lower(): value for name, value in self.headers.items()}
            receiver.requests.append((self.path, headers, body))
            if isinstance(receiver.answer, int):
                self.send_response(receiver.answer)
                if receiver.answer == 307:
                    self.send_header("Location", receiver.endpoint)
                self.send_header("Content-Length", "0")
                self.end_headers()
            elif receiver.answer == "nothing":
                receiver.stopped.wait()
            else:
                # Never finishes, but never pauses long enough for a socket timeout
                with suppress(OSError):
                    while not receiver.stopped.wait(0.1):
                        self.wfile.write(b"H")

        def log_message(self, *arguments: object) -> None:
            """Print nothing."""

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.daemon_threads = True
        receiver.endpoint = f"http://127.0.0.1:{server.server_port}/synthetic//traces"
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        yield receiver
        receiver.stopped.set()
        server.shutdown()
        thread.join()


def decoded(body: bytes) -> Any:
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
        ExportTraceServiceRequest,
    )

    return ExportTraceServiceRequest.FromString(body)


def test_otlp_span_reaches_the_receiver(
    start: Start, lines: Lines, receiver: Receiver
) -> None:
    tracing = start(exporter="otlp", otlp_endpoint=receiver.endpoint)
    tracing.provider.get_tracer(APP).start_span("health").end()

    assert lines() == []
    ((path, headers, body),) = receiver.requests
    assert path == "/synthetic//traces"
    assert headers["content-type"] == "application/x-protobuf"
    (resource_spans,) = decoded(body).resource_spans
    resource = resource_spans.resource.attributes
    assert {item.key: item.value.string_value for item in resource} == RESOURCE
    ((span,),) = [scope.spans for scope in resource_spans.scope_spans]
    assert span.name == "health"
    assert {item.key: item.value.string_value for item in span.attributes} == IDS


@pytest.mark.parametrize("exporter", ["console", "otlp"])
def test_status_code_that_is_not_real_is_not_exported(
    start: Start,
    lines: Lines,
    receiver: Receiver,
    fake_values: dict[str, str],
    exporter: str,
) -> None:
    tracing = start(exporter=exporter, otlp_endpoint=receiver.endpoint)
    from opentelemetry.trace import Status

    token = fake_values["token"]
    code: Any = SimpleNamespace(name=token, value=token)
    span = tracing.provider.get_tracer(APP).start_span("health")
    span.set_status(Status(code))

    span.end()

    written = lines()
    if exporter == "console":
        assert [line["status"] for line in written] == [{"status_code": "UNSET"}]
        return
    assert written == []
    ((_, _, body),) = receiver.requests
    assert token not in f"{body!r}"
    assert decoded(body).resource_spans[0].scope_spans[0].spans[0].status.code == 0


@pytest.mark.parametrize(
    ("endpoint", "kind", "host", "port", "path"),
    [
        ("http://synthetic.invalid", "HTTPConnection", "synthetic.invalid", 80, "/"),
        ("https://synthetic.invalid", "HTTPSConnection", "synthetic.invalid", 443, "/"),
        ("http://[::1]/traces", "HTTPConnection", "::1", 80, "/traces"),
        ("https://[::1]:4318", "HTTPSConnection", "::1", 4318, "/"),
    ],
)
def test_endpoint_without_a_port_or_path_uses_the_defaults(
    start: Start,
    lines: Lines,
    monkeypatch: pytest.MonkeyPatch,
    endpoint: str,
    kind: str,
    host: str,
    port: int,
    path: str,
) -> None:
    """The connection is replaced, so nothing is sent."""
    calls: list[tuple[object, ...]] = []

    class Connection:
        default_port = {"HTTPConnection": 80, "HTTPSConnection": 443}[kind]

        def __init__(self, host: str, port: int | None, timeout: float) -> None:
            calls.append((host, port))

        def request(self, method: str, path: str, *others: object) -> None:
            calls.append((method, path))

        def getresponse(self) -> SimpleNamespace:
            return SimpleNamespace(status=200)

        def close(self) -> None:
            """Nothing is open."""

    for name in ("HTTPConnection", "HTTPSConnection"):
        # Using the wrong one fails
        replacement = Connection if name == kind else None
        monkeypatch.setattr(f"{Tracing.__module__}.{name}", replacement)
    tracing = start(exporter="otlp", otlp_endpoint=endpoint)

    tracing.provider.get_tracer(APP).start_span("health").end()

    assert lines() == []
    assert calls == [(host, port), ("POST", path)]


@pytest.mark.parametrize("name", [APP, LIBRARY])
def test_private_values_in_a_span_are_not_sent(
    start: Start,
    lines: Lines,
    receiver: Receiver,
    fake_values: dict[str, str],
    name: str,
) -> None:
    tracing = start(exporter="otlp", otlp_endpoint=receiver.endpoint)

    record_private_span(tracing, name, fake_values)

    assert lines() == []
    ((path, headers, body),) = receiver.requests
    # Decoded too, because numbers are not sent as text
    sent = f"{path} {headers} {body!r} {decoded(body)}"
    assert "library_span" in sent
    for value in fake_values.values():
        assert value.removesuffix(" DKK") not in sent


def test_variables_do_not_change_the_request(
    start: Start, lines: Lines, receiver: Receiver, monkeypatch: pytest.MonkeyPatch
) -> None:
    proxies = {"HTTP_PROXY": "http://127.0.0.1:9", "http_proxy": "http://127.0.0.1:9"}

    for variables in ({}, {**OTEL_VARIABLES, **proxies}):
        for name, value in variables.items():
            monkeypatch.setenv(name, value)
        tracing = start(exporter="otlp", otlp_endpoint=receiver.endpoint)
        tracing.provider.get_tracer(APP).start_span("health").end()

    assert lines() == []
    before, after = receiver.requests
    assert before[:2] == after[:2]
    assert len(before[2]) == len(after[2])


@pytest.mark.parametrize(
    ("answer", "error_types"),
    [
        ("closed", {"ConnectionRefusedError", "TimeoutError"}),
        ("nothing", {"TimeoutError"}),
        (500, {None}),
        (307, {None}),
    ],
)
def test_failed_export_gives_one_warning_in_time(
    start: Start,
    lines: Lines,
    receiver: Receiver,
    answer: int | str,
    error_types: set[str | None],
) -> None:
    with socket.socket() as unused:
        # Bound but not listening, so nothing else can use the port
        unused.bind(("127.0.0.1", 0))
        if answer == "closed":
            receiver.endpoint = f"http://127.0.0.1:{unused.getsockname()[1]}/"
        receiver.answer = answer
        tracing = start(
            exporter="otlp", otlp_endpoint=receiver.endpoint, otlp_timeout_seconds=1
        )
        span = tracing.provider.get_tracer(APP).start_span("health")
        before = time.perf_counter()

        span.end()

    assert time.perf_counter() - before < 2
    (line,) = lines()
    assert line["event"] == "trace_export_failed"
    assert line["level"] == "WARNING"
    assert line.get("error_type") in error_types
    assert "error_location" not in line
    # No retry, and the redirect is not followed
    assert len(receiver.requests) == (0 if answer == "closed" else 1)


@pytest.mark.parametrize("answer", ["slowly", "no lookup"])
def test_export_that_is_given_up_on_writes_nothing_afterwards(
    start: Start,
    lines: Lines,
    receiver: Receiver,
    fake_values: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    answer: str,
) -> None:
    """Neither of these ends with a socket timeout."""

    def look_up(*arguments: object) -> None:
        receiver.stopped.wait(10)
        raise OSError(fake_values["token"])

    receiver.answer = answer
    if answer == "no lookup":
        monkeypatch.setattr(socket, "getaddrinfo", look_up)
    tracing = start(
        exporter="otlp", otlp_endpoint=receiver.endpoint, otlp_timeout_seconds=1
    )
    span = tracing.provider.get_tracer(APP).start_span("health")
    stop = threading.Timer(10, receiver.stopped.set)
    stop.daemon = True
    stop.start()
    others = set(threading.enumerate())
    before = time.perf_counter()

    span.end()

    assert time.perf_counter() - before < 2
    (line,) = lines()
    assert line["event"] == "trace_export_failed"
    assert "error_type" not in line
    (export,) = (
        thread
        for thread in set(threading.enumerate()) - others
        if "process_request" not in thread.name
    )
    # Python waits for other threads before it ends
    assert export.daemon
    receiver.stopped.set()
    export.join(10)
    assert not export.is_alive()
    assert lines() == []


# The second is too large for a `float`
@pytest.mark.parametrize("seconds", [10**10, 10**400], ids=["large", "huge"])
def test_timeout_beyond_the_limits_of_the_platform_still_exports(
    start: Start, lines: Lines, receiver: Receiver, seconds: int
) -> None:
    tracing = start(
        exporter="otlp", otlp_endpoint=receiver.endpoint, otlp_timeout_seconds=seconds
    )

    tracing.provider.get_tracer(APP).start_span("health").end()

    assert lines() == []
    assert len(receiver.requests) == 1


def test_ctrl_c_ends_the_wait_at_once(start: Start, receiver: Receiver) -> None:
    receiver.answer = "nothing"
    tracing = start(
        exporter="otlp", otlp_endpoint=receiver.endpoint, otlp_timeout_seconds=8
    )
    span = tracing.provider.get_tracer(APP).start_span("health")
    ctrl_c = threading.Timer(0.5, _thread.interrupt_main)
    ctrl_c.start()
    before = time.perf_counter()

    with pytest.raises(KeyboardInterrupt):
        span.end()

    assert time.perf_counter() - before < 4


# Spec 009: the span of a whole import holds no name, hash, account or cell
# (US3-AS7, SC-005)

IMPORT_NOW = datetime(2026, 12, 9, 20, 15, tzinfo=UTC)


def test_the_import_command_span_holds_only_known_fields(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(root)
    for name in list(os.environ):
        if name.upper().startswith("AIR_"):
            monkeypatch.delenv(name)
    tracing = {
        "exporter": "console",
        "otlp_endpoint": "http://localhost:4318/v1/traces",
        "otlp_timeout_seconds": 5,
    }
    monkeypatch.setenv("AIR_LOGGING__TRACING", json.dumps(tracing))
    account = {"id": "depot", "broker": "nordnet", "type": "regular", "label": "A"}
    monkeypatch.setenv("AIR_PORTFOLIO__ACCOUNTS", json.dumps([account]))
    planted = planted_import(IMPORT_NOW)

    def run_import(
        loaded: LoadedSettings[Settings],
        confirm_as_of: ConfirmAsOf,
        clock: Clock,
        *,
        on_wait: object = None,
        sleeper: object = None,
        retry_failed: bool = False,
        on_progress: object = None,
    ) -> ImportSummary:
        return import_exports(
            folder=planted.folder,
            reader=planted.reader,
            store=planted.store,
            clock=FrozenClock(IMPORT_NOW),
            zone=ZoneInfo(loaded.settings.markets.timezone),
            confirm_as_of=confirm_as_of,
            accounts=loaded.settings.portfolio.accounts,
            max_file_mb=loaded.settings.brokers.max_file_mb,
            imports_days=loaded.settings.retention.imports_days,
            overrides=(),
            markets={},
        )

    monkeypatch.setattr(f"{APP}.prepare_database", lambda loaded: None)
    monkeypatch.setattr(f"{APP}.run_update", run_import)
    monkeypatch.setattr("sys.argv", ["agentic-investment-research", "import"])

    assert main() == 1

    output = capsys.readouterr()
    written = [json.loads(line) for line in output.err.splitlines()]
    spans = [line for line in written if "event" not in line]
    (span,) = spans
    assert span["name"] == "import"
    assert span["attributes"]["command"] == "import"
    assert span["attributes"]["outcome"] == "failed"
    assert set(span["attributes"]) <= {
        "command",
        "profile",
        "settings_hash",
        "settings_version",
        "duration_ms",
        "outcome",
        "error_type",
        "error_location",
        "run_id",
        "correlation_id",
    }
    events = [line["event"] for line in written if "event" in line]
    assert events.count("import_file_failed") == 3
    for value in planted.secrets:
        assert value not in output.err, value


# Spec 010, research R13: the counts of a resolution run on the span


def test_the_counts_of_a_resolution_run_are_on_the_span_and_nothing_private(
    start: Start, lines: Lines, fake_values: dict[str, str]
) -> None:
    counts = {
        "instruments": 14,
        "instruments_new": 2,
        "instruments_completed": 1,
        "instruments_unresolved": 3,
        "links_changed": 9,
        "skipped": 1,
        "isin_gaps": 4,
    }
    private = {"name": "Planted Name Ltd", "isin": "DK0000000019", **fake_values}

    span = start().provider.get_tracer(APP).start_span("import")
    span.set_attributes({"command": "import", **counts, **private})
    span.end()

    (line,) = lines()
    assert line["attributes"] == {**IDS, "command": "import", **counts}


def test_a_count_that_is_text_is_not_on_the_span(start: Start, lines: Lines) -> None:
    span = start().provider.get_tracer(APP).start_span("import")
    span.set_attributes(
        {"instruments": "Planted Name Ltd", "links_changed": -1, "isin_gaps": "2"}
    )
    span.end()

    (line,) = lines()
    assert line["attributes"] == IDS


def test_a_count_removed_from_the_setting_is_not_on_the_span(
    start: Start, lines: Lines
) -> None:
    span = start(without="instruments").provider.get_tracer(APP).start_span("import")
    span.set_attributes({"instruments": 3, "instruments_new": 1})
    span.end()

    (line,) = lines()
    assert line["attributes"] == {**IDS, "instruments_new": 1}
