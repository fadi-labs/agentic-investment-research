"""Export spans that hold only known fields, whatever is recorded.

OpenTelemetry is imported inside functions, because it reads some `OTEL_*` variables when
it is imported. `silence()` has removed them by then.
"""

import logging
import threading
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPSConnection
from time import monotonic
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from agentic_investment_research.application.log_fields import (
    Command,
    Event,
    Outcome,
    deployment_names,
    safe_fields,
)
from agentic_investment_research.application.models.spans import (
    SPAN_NAMES,
    FieldValue,
    SpanHandle,
    SpanName,
)
from agentic_investment_research.application.settings.settings import (
    SETTINGS_VERSION,
    LoadedSettings,
    settings_hash,
)
from agentic_investment_research.application.settings.settings_models import (
    LogFieldName,
    LoggingSettings,
    Settings,
    TracingSettings,
)
from agentic_investment_research.infrastructure.telemetry.logs import (
    chosen_fields,
    error_fields,
    is_in_app,
    write_line,
)

if TYPE_CHECKING:
    from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
    from opentelemetry.trace import Span, SpanContext

_logger = logging.getLogger(__name__)
_EXPORT_FAILED: Event = "trace_export_failed"
_SERVICE = "agentic-investment-research"
_LIBRARY_SPAN = "library_span"
# Lets a socket timeout end the export first, because that gives an error type
_EXTRA_SECONDS = 0.5
_WAIT_STEP_SECONDS = 0.1
# Some platforms count a socket timeout as milliseconds in 32 bits
_MAX_SOCKET_SECONDS = (2**31 - 1) // 1000


class Tracing:
    """Makes spans, and rebuilds each one from known parts before it is exported."""

    provider: "TracerProvider"

    def __init__(
        self,
        settings: LoggingSettings,
        run_id: str,
        models: Collection[str] = (),
        sink: "Callable[[ReadableSpan], None] | None" = None,
    ) -> None:
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
        from opentelemetry.sdk.trace.sampling import ALWAYS_ON
        from opentelemetry.sdk.version import __version__

        class Processor(SpanProcessor):
            def on_end(_, span: "ReadableSpan") -> None:
                self._export(span)

        self._settings = settings.tracing
        self._allowed = settings.allowed_fields
        self._run_id = run_id
        self._models = models
        # For tests: it gets each rebuilt span instead of the console or the receiver.
        # No setting selects it
        self._sink = sink
        # Fields that callers may not supply, by span id
        self.own_fields: dict[int, Mapping[LogFieldName, str | int | None]] = {}
        # Not `Resource.create()`, which adds a random id and more
        self._resource = Resource(
            {
                "service.name": _SERVICE,
                "telemetry.sdk.name": "opentelemetry",
                "telemetry.sdk.language": "python",
                "telemetry.sdk.version": __version__,
            }
        )
        self.provider = TracerProvider(
            ALWAYS_ON, self._resource, shutdown_on_exit=False
        )
        if settings.tracing.exporter != "none" or sink is not None:
            self.provider.add_span_processor(Processor())

    @contextmanager
    def span(self, name: SpanName, **fields: FieldValue) -> Iterator[SpanHandle]:
        """A span under the current one (the command's, once it is active), ended on every
        path. It is exported only as rebuilt: a name from `SpanName` and table fields."""
        tracer = self.provider.get_tracer(__name__)
        with tracer.start_as_current_span(
            name,
            attributes=dict(fields),
            record_exception=False,
            set_status_on_exception=True,
        ) as span:
            yield _Handle(span)

    def _export(self, span: "ReadableSpan") -> None:
        """Write or send the span. A failure never changes the result of a command."""
        try:
            rebuilt = self._rebuilt(span)
            if self._sink is not None:
                self._sink(rebuilt)
            elif self._settings.exporter == "console":
                write_line(rebuilt.to_json(indent=None))
            elif not _send(rebuilt, self._settings):
                _logger.warning(_EXPORT_FAILED)
        except Exception as error:
            # Only the type: the location is always in this module
            _logger.warning(_EXPORT_FAILED, exc_info=error.with_traceback(None))

    def _rebuilt(self, span: "ReadableSpan") -> "ReadableSpan":
        """Copy only the parts that cannot hold free text."""
        from opentelemetry.sdk.trace import ReadableSpan
        from opentelemetry.trace import SpanKind, Status, StatusCode

        code = span.status.status_code
        scope = span.instrumentation_scope
        # Only app code can supply a name and fields
        is_app_span = scope is not None and is_in_app(scope.name)
        name = str(
            safe_fields({"command": span.name} if is_app_span else {}, ["command"]).get(
                "command",
                span.name if is_app_span and span.name in SPAN_NAMES else _LIBRARY_SPAN,
            )
        )
        supplied = {
            key: value
            for key, value in span.attributes.items()
            if is_app_span and key != "event"
        }
        fields: dict[LogFieldName, str | int | None] = {
            **safe_fields(supplied, self._allowed, self._models),
            "run_id": self._run_id,
            "correlation_id": self._run_id,
            **self.own_fields.get(span.context.span_id, {}),
        }
        return ReadableSpan(
            name=name,
            context=_rebuilt_context(span.context),
            parent=_rebuilt_context(span.parent),
            resource=self._resource,
            attributes={
                key: value
                for key, value in chosen_fields(fields, self._allowed).items()
            },
            # Nothing checks the kind and status code that a caller passes
            kind=span.kind if isinstance(span.kind, SpanKind) else SpanKind.INTERNAL,
            status=Status(code if isinstance(code, StatusCode) else StatusCode.UNSET),
            start_time=span.start_time,
            end_time=span.end_time,
        )


class _Handle:
    """What a caller can do with an open span: add fields. Only table fields with an
    accepted value are exported, whatever is set."""

    def __init__(self, span: "Span") -> None:
        self._span = span

    def set(self, **fields: FieldValue) -> None:
        self._span.set_attributes(dict(fields))


class CommandSpan:
    """The span of one command."""

    def __init__(
        self,
        loaded: LoadedSettings[Settings],
        run_id: str,
        command: Command,
        sink: "Callable[[ReadableSpan], None] | None" = None,
    ) -> None:
        self._tracing = Tracing(
            loaded.settings.logging,
            run_id,
            deployment_names(loaded.settings),
            sink,
        )
        self._settings_hash = settings_hash(loaded.settings, loaded.broker_mappings)
        self._span = self._tracing.provider.get_tracer(__name__).start_span(
            command, attributes={"command": command, "profile": loaded.profile}
        )

    @property
    def spans(self) -> Tracing:
        """The spans of the command: opened under its span while `activate` holds."""
        return self._tracing

    @contextmanager
    def activate(self) -> Iterator[None]:
        """Make the command span the current one, so that the spans that follow are its
        children. It does not end the span."""
        from opentelemetry.trace import use_span

        with use_span(self._span, end_on_exit=False):
            yield

    def set_counts(self, counts: Mapping[str, int]) -> None:
        """Add counts of a run. Only whole numbers under known names are exported."""
        self._span.set_attributes(dict(counts))

    def end(self, outcome: Outcome, error: BaseException | None) -> None:
        """End the span, which exports it. The error is what ended the command."""
        from opentelemetry.trace import StatusCode

        self._span.set_attribute("outcome", outcome)
        self._span.set_status(StatusCode.OK if outcome == "ok" else StatusCode.ERROR)
        self._tracing.own_fields[self._span.get_span_context().span_id] = {
            "settings_hash": self._settings_hash,
            "settings_version": SETTINGS_VERSION,
            **error_fields(error),
        }
        self._span.end()


def _rebuilt_context(context: "SpanContext | None") -> "SpanContext | None":
    """Copy the ids without the trace state."""
    from opentelemetry.trace import SpanContext

    if context is None:
        return None
    return SpanContext(
        context.trace_id, context.span_id, context.is_remote, context.trace_flags
    )


def _send(span: "ReadableSpan", settings: TracingSettings) -> bool:
    """Return whether the receiver accepted the span in time.

    A socket timeout covers neither a name lookup nor a receiver that answers slowly, so
    a thread does the work. It only reports back, and Python does not wait for it.
    """
    seconds = min(settings.otlp_timeout_seconds, threading.TIMEOUT_MAX)
    deadline = monotonic() + seconds + _EXTRA_SECONDS
    from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans

    body = encode_spans([span]).SerializeToString()
    results: list[int | Exception] = []

    def post() -> None:
        try:
            results.append(_post(body, settings))
        except Exception as error:
            results.append(error)

    thread = threading.Thread(target=post, daemon=True)
    thread.start()
    # In short steps, because Ctrl+C does not interrupt a wait on Windows
    while thread.is_alive() and (left := deadline - monotonic()) > 0:
        thread.join(min(left, _WAIT_STEP_SECONDS))
    result = results[0] if results else None
    if isinstance(result, Exception):
        raise result
    return result is not None and 200 <= result <= 299


def _post(body: bytes, settings: TracingSettings) -> int:
    """Post once, without a proxy or redirect, and return the status."""
    url = urlsplit(settings.otlp_endpoint)
    kind = HTTPSConnection if url.scheme == "https" else HTTPConnection
    # Without a port, `http.client` looks for one in an IPv6 address
    port = url.port or kind.default_port
    timeout = min(settings.otlp_timeout_seconds, _MAX_SOCKET_SECONDS)
    connection = kind(url.hostname or "", port, timeout=timeout)
    try:
        headers = {"Content-Type": "application/x-protobuf"}
        connection.request("POST", url.path or "/", body, headers)
        return connection.getresponse().status
    finally:
        connection.close()
