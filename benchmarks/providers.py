"""Provider calls over both wire protocols. Rules: DESIGN.md, Provider calls."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Mapping

from benchmarks.catalog import Model

TIMEOUT_SECS = 60.0
MAX_RESPONSE_BYTES = 4_000_000
RETRY_STATUSES = frozenset({429, 503, 529})
MAX_RETRIES = 2
MAX_RETRY_WAIT_SECS = 30.0


class ResponseTooLarge(Exception):
    pass


@dataclass(frozen=True)
class HttpRequest:
    url: str
    headers: Mapping[str, str] = field(repr=False)
    body: bytes = field(repr=False)


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]  # lower-case names
    body: bytes


# Returns a response for any HTTP status, redirects included. Raises TimeoutError, OSError
# (http.client.HTTPException is treated the same) or ResponseTooLarge.
Transport = Callable[[HttpRequest, float], HttpResponse]


@dataclass(frozen=True)
class CallResult:
    ok: bool  # a JSON object was extracted from a complete answer
    error_kind: str | None = None
    http_status: int | None = None
    latency_ms: int = 0
    attempts: int = 1
    input_tokens: int | None = None  # both token counts are set, or neither
    output_tokens: int | None = None
    text: str | None = None
    answer: dict | None = None
    bare_json: bool = False
    error_detail: str | None = None


def urllib_transport(request: HttpRequest, timeout: float) -> HttpResponse:
    """The only function that opens a connection. Never follows a redirect."""
    raise OSError("not implemented")


def build_request(model: Model, key: str, system_prompt: str, user_input: str) -> HttpRequest:
    return HttpRequest("", {}, b"{}")


def extract_json(text: str) -> tuple[dict | None, bool]:
    """Return (object or None, whether the text was that object and nothing else)."""
    return None, False


def call(model: Model, key: str, system_prompt: str, user_input: str, *,
         transport: Transport = urllib_transport,
         clock: Callable[[], float] = time.monotonic,
         sleep: Callable[[float], None] = time.sleep) -> CallResult:
    """One benchmark request with bounded retry. Never raises for a provider failure."""
    return CallResult(ok=False)
