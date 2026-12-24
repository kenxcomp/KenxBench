"""Provider calls over both wire protocols. Rules: DESIGN.md, Provider calls."""
from __future__ import annotations

import http.client
import json
import math
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Callable, Mapping

from benchmarks.catalog import Model

TIMEOUT_SECS = 60.0
MAX_RESPONSE_BYTES = 4_000_000
RETRY_STATUSES = frozenset({429, 503, 529})
MAX_RETRIES = 2
MAX_RETRY_WAIT_SECS = 30.0
MAX_DETAIL_CHARS = 600
MIN_KEY_CHARS = 8
ANTHROPIC_VERSION = "2023-06-01"
_READ_CHUNK_BYTES = 65_536
_REDACTED = "[redacted]"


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
# (http.client.HTTPException is treated the same) or ResponseTooLarge. If the status was already
# known, the exception carries it as http_status.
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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # urllib then reports the redirect itself as an HTTPError


def _read_limited(response, deadline: float) -> bytes:
    """Read the body within the size limit and the deadline; socket timeouts only cover one read."""
    chunks, size = [], 0
    while chunk := response.read1(_READ_CHUNK_BYTES):
        size += len(chunk)
        if size > MAX_RESPONSE_BYTES:
            raise ResponseTooLarge(f"more than {MAX_RESPONSE_BYTES} bytes")
        if time.monotonic() > deadline:
            raise TimeoutError("the response took too long")
        chunks.append(chunk)
    return b"".join(chunks)


def urllib_transport(request: HttpRequest, timeout: float) -> HttpResponse:
    """The only function that opens a connection. Never follows a redirect."""
    if not request.url.startswith("https://"):
        raise OSError("refusing to send a key without HTTPS")
    deadline = time.monotonic() + timeout
    message = urllib.request.Request(request.url, data=request.body, headers=dict(request.headers), method="POST")
    try:
        response = urllib.request.build_opener(_NoRedirect).open(message, timeout=timeout)
    except urllib.error.HTTPError as error:
        response = error  # any status is an answer
    except urllib.error.URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise TimeoutError("the connection timed out") from None
        raise
    with response:
        headers = {name.lower(): value for name, value in response.headers.items()}
        try:
            body = _read_limited(response, deadline)
        except (OSError, http.client.HTTPException, ResponseTooLarge) as error:
            error.http_status = response.status  # a 200 without a readable body may still be billed
            raise
        return HttpResponse(response.status, headers, body)


def _openai_body(model: Model, system_prompt: str, user_input: str) -> dict:
    options = {"response_format": {"type": "json_object"}} if model.json_mode else {}
    messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_input}]
    return {**options, **_temperature(model), **model.extra_body,
            "model": model.api_model, "messages": messages, model.max_tokens_param: model.max_tokens}


def _anthropic_body(model: Model, system_prompt: str, user_input: str) -> dict:
    return {**_temperature(model), **model.extra_body,
            "model": model.api_model, "system": system_prompt,
            "messages": [{"role": "user", "content": user_input}], "max_tokens": model.max_tokens}


def _temperature(model: Model) -> dict:
    return {} if model.temperature is None else {"temperature": model.temperature}


def build_request(model: Model, key: str, system_prompt: str, user_input: str) -> HttpRequest:
    headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "kenxbench"}
    if model.protocol == "anthropic":
        # The path already carries the version, so a base URL that ends in it must not repeat it.
        url = model.base_url.removesuffix("/v1") + "/v1/messages"
        headers.update({"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION})
        body = _anthropic_body(model, system_prompt, user_input)
    else:
        url = model.base_url + "/chat/completions"
        headers["Authorization"] = f"Bearer {key}"
        body = _openai_body(model, system_prompt, user_input)
    return HttpRequest(url, headers, json.dumps(body).encode("ascii"))


def _reject_constant(name: str) -> None:
    raise ValueError(f"{name} is not JSON")


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("number out of range")
    return value


def _loads(text: str) -> object:
    """Strict JSON: Python would otherwise accept NaN and Infinity. Raises ValueError."""
    try:
        return json.loads(text, parse_constant=_reject_constant, parse_float=_finite_float)
    except RecursionError:
        raise ValueError("nested too deeply") from None


def extract_json(text: str) -> tuple[dict | None, bool]:
    """Return (object or None, whether the text was that object and nothing else)."""
    candidates = [text, *re.findall(r"```[A-Za-z]*\s*\n?(.*?)```", text, re.DOTALL)]
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        candidates.append(text[start:end + 1])
    for position, candidate in enumerate(candidates):
        try:
            value = _loads(candidate)
        except ValueError:
            continue
        # The first candidate that parses decides: an array is a wrong answer, not prose around an object.
        return (value, position == 0) if isinstance(value, dict) else (None, False)
    return None, False


def _is_count(value: object) -> bool:
    return type(value) is int and value >= 0


def _openai_usage(usage: dict) -> tuple[int, int] | None:
    prompt, completion, total = (usage.get(name) for name in ("prompt_tokens", "completion_tokens", "total_tokens"))
    if not _is_count(prompt) or not _is_count(completion):
        return None
    # Some hosts bill reasoning tokens but only show them in the total.
    return prompt, max(completion, total - prompt) if _is_count(total) else completion


def _anthropic_usage(usage: dict) -> tuple[int, int] | None:
    cached = [usage.get(name) for name in ("cache_creation_input_tokens", "cache_read_input_tokens")]
    counts = [usage.get("input_tokens"), *(value for value in cached if value is not None)]
    if not all(map(_is_count, counts)) or not _is_count(usage.get("output_tokens")):
        return None
    return sum(counts), usage["output_tokens"]


def _usage(model: Model, payload: object) -> dict:
    usage = payload.get("usage") if isinstance(payload, dict) else None
    if not isinstance(usage, dict):
        return {}
    counts = _anthropic_usage(usage) if model.protocol == "anthropic" else _openai_usage(usage)
    return {} if counts is None else {"input_tokens": counts[0], "output_tokens": counts[1]}


def _joined_text(blocks: list) -> str:
    return "".join(block["text"] for block in blocks
                   if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str))


def _openai_answer(payload: dict) -> tuple[str, str | None] | None:
    """Return (text, "truncated" | "blocked" | None), or None if the shape is wrong."""
    choices = payload.get("choices")
    choice = choices[0] if isinstance(choices, list) and choices else None
    message = choice.get("message") if isinstance(choice, dict) else None
    if not isinstance(message, dict):
        return None
    content, refusal, finish = message.get("content"), message.get("refusal"), choice.get("finish_reason")
    if isinstance(content, list):
        content = _joined_text(content)
    if content is not None and not isinstance(content, str):
        return None
    if finish == "length":
        return content or "", "truncated"
    if finish in ("content_filter", "sensitive") or (isinstance(refusal, str) and refusal):
        return content or (refusal if isinstance(refusal, str) else ""), "blocked"
    return content or "", None


def _anthropic_answer(payload: dict) -> tuple[str, str | None] | None:
    if not isinstance(payload.get("content"), list):
        return None
    stop = payload.get("stop_reason")
    problem = {"max_tokens": "truncated", "refusal": "blocked"}.get(stop) if isinstance(stop, str) else None
    return _joined_text(payload["content"]), problem


def _redact(text: str, key: str) -> str:
    return text.replace(key, _REDACTED) if key else text


def _detail(text: str, key: str) -> str:
    # Redact first: cutting first could leave half a key at the end.
    return _redact(text, key)[:MAX_DETAIL_CHARS]


def _interpret(model: Model, key: str, response: HttpResponse) -> dict:
    """Turn a final HTTP response into CallResult fields."""
    body = response.body.decode("utf-8", "replace")
    try:
        payload = _loads(body)
    except ValueError:
        payload = None
    common = {"http_status": response.status, **_usage(model, payload)}
    if response.status != 200:
        return {"ok": False, "error_kind": f"http_{response.status}", "error_detail": _detail(body, key), **common}
    read = _anthropic_answer if model.protocol == "anthropic" else _openai_answer
    found = read(payload) if isinstance(payload, dict) else None
    if found is None:
        return {"ok": False, "error_kind": "invalid_response", "error_detail": _detail(body, key), **common}
    text, problem = found
    if len(key) >= MIN_KEY_CHARS:  # replacing a tiny placeholder key would damage ordinary answers
        text = _redact(text, key)
    common["text"] = text
    if problem or not text.strip():
        return {"ok": False, "error_kind": problem or "empty", **common}
    answer, bare = extract_json(text)
    if answer is None:
        return {"ok": False, "error_kind": "not_json", **common}
    return {"ok": True, "answer": answer, "bare_json": bare, **common}


def _retry_wait(headers: Mapping[str, str], attempt: int) -> float:
    value = headers.get("retry-after", "").strip()
    wait = 2.0 ** (attempt - 1)
    if re.fullmatch(r"[0-9]+(\.[0-9]+)?", value):
        wait = float(value)
    elif value:
        try:
            until = parsedate_to_datetime(value)
            if until.tzinfo is None:
                until = until.replace(tzinfo=timezone.utc)
            wait = (until - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            pass
    return min(max(wait, 0.0), MAX_RETRY_WAIT_SECS)


def _attempt(model: Model, key: str, request: HttpRequest, transport: Transport) -> tuple[HttpResponse | None, dict]:
    """Return the response, or None with the CallResult fields of a transport failure."""
    try:
        return transport(request, TIMEOUT_SECS), {}
    except TimeoutError as error:
        kind, cause = "timeout", error
    except ResponseTooLarge as error:
        kind, cause = "oversized", error
    except (OSError, http.client.HTTPException) as error:
        kind, cause = "network", error
    return None, {"ok": False, "error_kind": kind, "http_status": getattr(cause, "http_status", None),
                  "error_detail": _detail(f"{type(cause).__name__}: {cause}", key)}


def call(model: Model, key: str, system_prompt: str, user_input: str, *,
         transport: Transport = urllib_transport,
         clock: Callable[[], float] = time.monotonic,
         sleep: Callable[[float], None] = time.sleep) -> CallResult:
    """One benchmark request with bounded retry. Never raises for a provider failure."""
    request = build_request(model, key, system_prompt, user_input)
    for attempt in range(1, MAX_RETRIES + 2):
        started = clock()
        response, outcome = _attempt(model, key, request, transport)
        latency_ms = round((clock() - started) * 1000)
        if response is None or response.status not in RETRY_STATUSES or attempt > MAX_RETRIES:
            break
        sleep(_retry_wait(response.headers, attempt))
    if response is not None:
        outcome = _interpret(model, key, response)
    return CallResult(latency_ms=latency_ms, attempts=attempt, **outcome)
