"""The urllib transport without a socket, and parser edges."""
import email.message
import http.client
import io
import json
import urllib.error
import urllib.request
import urllib.response
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from unittest import mock

from benchmarks import providers
from benchmarks.catalog import Model, Pricing
from benchmarks.metrics import Sample, aggregate
from benchmarks.testkit import OfflineTestCase

KEY = "invented-key-value-1"
REQUEST = providers.HttpRequest("https://api.fern.example/v1", {"Authorization": KEY}, b"{}")


def model(**changes):
    return Model(**{"id": "fern", "label": "Fern", "provider": "Fern Lab", "api_model": "fern-1", "protocol": "openai",
                    "base_url": "https://api.fern.example/v1", "api_key_env": "OPENAI_API_KEY", "pricing": None, **changes})


def completion(content="{}", finish="stop", **message):
    return {"choices": [{"message": {"content": content, **message}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5}}


def response(payload, status=200, **headers):
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return providers.HttpResponse(status, headers, body)


class UrllibTransportTest(OfflineTestCase):
    def send(self, status=200, body=b"ok", headers=(), error=None):
        """Replace only the step that opens the connection; urllib's own redirect handling stays."""
        self.opened = []

        def https_open(_handler, request):
            self.opened.append(request.full_url)
            if error:
                raise error
            message = email.message.Message()
            for name, value in headers:
                message[name] = value
            answer = urllib.response.addinfourl(io.BytesIO(body), message, request.full_url, status)
            answer.msg = "status"
            return answer

        with mock.patch.object(urllib.request.HTTPSHandler, "https_open", https_open):
            return providers.urllib_transport(REQUEST, 5)

    def test_success_and_lower_case_headers(self):
        result = self.send(headers=[("Retry-After", "3")])
        self.assertEqual((result.status, result.body, result.headers), (200, b"ok", {"retry-after": "3"}))

    def test_redirects_are_returned_and_never_followed(self):
        for status in (301, 302, 303, 307, 308):
            result = self.send(status, headers=[("Location", "https://other.example/")])
            self.assertEqual((result.status, len(self.opened)), (status, 1))

    def test_error_status_is_an_answer(self):
        self.assertEqual(self.send(500, b"broken").body, b"broken")

    def test_size_limit(self):
        with mock.patch.object(providers, "MAX_RESPONSE_BYTES", 10):
            self.assertEqual(len(self.send(body=b"x" * 10).body), 10)
            for status in (200, 500):
                with self.assertRaises(providers.ResponseTooLarge):
                    self.send(status, b"x" * 11)

    def test_timeouts_while_connecting_and_while_reading(self):
        with self.assertRaises(TimeoutError):
            self.send(error=urllib.error.URLError(TimeoutError()))
        with mock.patch.object(providers.time, "monotonic", side_effect=[0, 99]), self.assertRaises(TimeoutError):
            self.send()
        with self.assertRaises(OSError):
            self.send(error=urllib.error.URLError("no route"))

    def test_a_body_that_cannot_be_read_keeps_the_status_and_marks_the_cost(self):
        def slow(_request, _timeout):
            with mock.patch.object(providers.time, "monotonic", side_effect=[0, 99]):
                return self.send()

        failed = providers.call(model(), KEY, "s", "u", transport=slow, clock=lambda: 0.0)
        self.assertEqual((failed.error_kind, failed.http_status, failed.input_tokens), ("timeout", 200, None))
        unreached = providers.call(model(), KEY, "s", "u", clock=lambda: 0.0,
                                   transport=lambda *_: self.send(error=urllib.error.URLError("no route")))
        self.assertEqual((unreached.error_kind, unreached.http_status), ("network", None))
        with mock.patch.object(providers, "MAX_RESPONSE_BYTES", 1):
            large = providers.call(model(), KEY, "s", "u", transport=lambda *_: self.send(503), clock=lambda: 0.0)
        self.assertEqual((large.error_kind, large.http_status, large.attempts), ("oversized", 503, 1))

        priced = providers.call(model(), KEY, "s", "u", transport=lambda *_: response(completion()), clock=lambda: 0.0)
        samples = [Sample(result.ok, result.http_status, result.latency_ms, result.input_tokens, result.output_tokens,
                          result.bare_json, result.ok, 1.0, 1.0, None) for result in (failed, priced)]
        cost = aggregate(samples, Pricing(1.0, 4.0, "2031-01-02", "https://fern.example"))
        self.assertEqual((cost["usage_missing"], cost["cost_estimated"]), (True, True))

    def test_plain_http_is_refused(self):
        with self.assertRaises(OSError):
            providers.urllib_transport(providers.HttpRequest("http://api.fern.example", {}, b""), 5)


class BuildRequestTest(OfflineTestCase):
    def test_anthropic_version_prefix_is_not_repeated(self):
        for base in ("https://api.fern.example", "https://api.fern.example/v1"):
            request = providers.build_request(model(protocol="anthropic", base_url=base), KEY, "s", "u")
            self.assertEqual(request.url, "https://api.fern.example/v1/messages")

    def test_extra_body_can_override_options_but_not_the_prompt(self):
        body = json.loads(providers.build_request(
            model(extra_body={"temperature": 1, "messages": [], "model": "x"}), KEY, "s", "u").body)
        self.assertEqual((body["temperature"], body["model"], len(body["messages"])), (1, "fern-1", 2))

    def test_repr_hides_the_key_and_the_prompt(self):
        text = repr(providers.build_request(model(), KEY, "private words", "u"))
        self.assertNotIn(KEY, text)
        self.assertNotIn("private words", text)


class ExtractTest(OfflineTestCase):
    def test_extraction(self):
        for text, wanted in (
            ('{"a": 1}', ({"a": 1}, True)), (' {"a": 1}\n', ({"a": 1}, True)),
            ('```json\n{"a": 1}\n```', ({"a": 1}, False)), ('```\n{"a": 1}```', ({"a": 1}, False)),
            ('Here: {"a": {"b": 2}} done', ({"a": {"b": 2}}, False)),
            ('```json\n{"a": "```"}\n```', ({"a": "```"}, False)),
            ('[{"a": 1}]', (None, False)), ("no", (None, False)), ("", (None, False)), ("} {", (None, False)),
            ('{"a": NaN}', (None, False)), ('{"a": 1e999}', (None, False)), ("[" * 100_000, (None, False)),
        ):
            self.assertEqual(providers.extract_json(text), wanted, text[:40])


class CallTest(OfflineTestCase):
    def call(self, *answers, key=KEY, **changes):
        self.waits, queue = [], list(answers)

        def transport(_request, _timeout):
            answer = queue.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        ticks = iter(range(100))
        return providers.call(model(**changes), key, "s", "u", transport=transport,
                              clock=lambda: next(ticks), sleep=self.waits.append)

    def test_waits(self):
        later = format_datetime(datetime.now(timezone.utc) + timedelta(hours=1))
        for value, wait in (("7", 7), ("9" * 400, 30), ("0", 0), (later, 30), ("Thu, 01 Jan 1970 00:00:00 GMT", 0),
                            ("soon", 1), ("-5", 1), ("nan", 1)):
            self.call(response({}, 429, **{"retry-after": value}), response(completion()))
            self.assertEqual(self.waits, [wait], value)
        result = self.call(*[response({}, 503)] * 3)
        self.assertEqual((self.waits, result.error_kind, result.attempts, result.latency_ms), ([1, 2], "http_503", 3, 1000))

    def test_error_kinds(self):
        for answer, kind in (
            (TimeoutError(), "timeout"), (ConnectionResetError(), "network"), (http.client.IncompleteRead(b""), "network"),
            (providers.ResponseTooLarge(), "oversized"), (response(b"\xff"), "invalid_response"),
            (response([]), "invalid_response"), (response({"choices": []}), "invalid_response"),
            (response({"error": "x"}), "invalid_response"), (response(completion(5)), "invalid_response"),
            (response(completion('{"a": 1', "length")), "truncated"), (response(completion("{}", "content_filter")), "blocked"),
            (response(completion(None, refusal="No.")), "blocked"), (response(completion(None)), "empty"),
            (response(completion("  ")), "empty"), (response(completion("hello")), "not_json"),
            (response({}, 302), "http_302"), (response({}, 400), "http_400"),
        ):
            result = self.call(answer)
            self.assertEqual((result.ok, result.error_kind, result.answer, result.attempts), (False, kind, None, 1))

    def test_text_parts_and_refusal_text_are_kept(self):
        parts = [{"type": "text", "text": '{"a"'}, {"type": "text", "text": ": 1}"}]
        self.assertEqual(self.call(response(completion(parts))).answer, {"a": 1})
        self.assertEqual(self.call(response(completion(None, refusal="No."))).text, "No.")

    def test_usage_edges(self):
        for usage, wanted in (
            ({"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 40}, (10, 30)),
            ({"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 3}, (10, 5)),
            ({"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": None}, (10, 5)),
            ({"prompt_tokens": 10, "total_tokens": 40}, (None, None)), ({"prompt_tokens": True, "completion_tokens": 5}, (None, None)),
            ({"prompt_tokens": 10, "completion_tokens": 5.0}, (None, None)), (None, (None, None)), ([], (None, None)),
        ):
            result = self.call(response({**completion("x"), "usage": usage}))
            self.assertEqual((result.input_tokens, result.output_tokens), wanted, usage)

    def test_anthropic_cache_counters(self):
        for extra, wanted in (({"cache_read_input_tokens": 7, "cache_creation_input_tokens": None}, 17),
                              ({"cache_read_input_tokens": -1}, None)):
            payload = {"content": [{"type": "thinking"}, {"type": "text", "text": "{}"}], "stop_reason": "end_turn",
                       "usage": {"input_tokens": 10, "output_tokens": 5, **extra}}
            result = self.call(response(payload), protocol="anthropic")
            self.assertEqual((result.ok, result.input_tokens), (True, wanted))

    def test_key_is_redacted_before_the_detail_is_cut(self):
        body = ("x" * 590 + KEY + "y" * 50).encode()
        result = self.call(response(body, 401))
        self.assertLessEqual(len(result.error_detail), 600)
        self.assertNotIn(KEY[:8], result.error_detail)
        self.assertNotIn(KEY, self.call(OSError(f"bad {KEY}")).error_detail)
        self.assertNotIn(KEY, repr(self.call(response(completion(json.dumps({"a": KEY}))))))

    def test_test_failures_are_not_swallowed(self):
        with self.assertRaises(AssertionError):
            self.call(AssertionError("network used in a test"))
