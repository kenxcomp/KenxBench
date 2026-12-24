from dataclasses import replace
from http.client import HTTPException
import json

from benchmarks.catalog import Model
from benchmarks.providers import HttpResponse, ResponseTooLarge, call, extract_json
from benchmarks.testkit import OfflineTestCase


PROMPT = "Classify imaginary bakery purchases."
INPUT = ' {"purchase":"tart"}\n'
KEY = "test" + "-provider-fixture-value"
MODEL = Model(
    "tart", "Tart", "Bakery", "tart-v1", "openai", "https://provider.example/v1",
    "TEST_TOKEN", None,
)
ANSWER = {"intent": "record"}
RAW = json.dumps(ANSWER)
DEFAULT_USAGE = {"prompt_tokens": 11, "completion_tokens": 3, "total_tokens": 14}


def response(data, status=200, headers=None):
    return HttpResponse(status, headers or {}, json.dumps(data).encode())


def compatible(text=RAW, finish="stop", usage=DEFAULT_USAGE, **message):
    document = {"choices": [{"message": {"content": text, **message}, "finish_reason": finish}]}
    if usage is not None:
        document["usage"] = usage
    return response(document)


class ProviderTests(OfflineTestCase):
    def invoke(self, *script, model=MODEL):
        self.requests = []
        self.waits = []
        self.time = 0
        steps = iter(script)

        def transport(request, timeout):
            self.requests.append((request, timeout))
            elapsed, outcome = next(steps)
            self.time += elapsed
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        def sleep(seconds):
            self.waits.append(seconds)
            self.time += seconds

        return call(model, KEY, PROMPT, INPUT, transport=transport, clock=lambda: self.time, sleep=sleep)

    def test_openai_request_preserves_messages_and_applies_model_options(self):
        model = replace(
            MODEL, temperature=None, json_mode=True, max_tokens=96,
            max_tokens_param="max_completion_tokens", extra_body={"thinking": {"type": "disabled"}},
        )
        result = self.invoke((0.125, compatible()), model=model)
        self.assertTrue(result.ok)
        self.assertEqual(len(self.requests), 1)
        request, timeout = self.requests[0]
        self.assertEqual(request.url, MODEL.base_url + "/chat/completions")
        self.assertEqual(timeout, 60)
        self.assertEqual({k.lower(): v for k, v in request.headers.items()}["authorization"], f"Bearer {KEY}")
        body = json.loads(request.body)
        self.assertEqual(body["model"], model.api_model)
        self.assertEqual(body["messages"], [
            {"role": "system", "content": PROMPT}, {"role": "user", "content": INPUT},
        ])
        self.assertEqual(body["max_completion_tokens"], 96)
        self.assertNotIn("max_tokens", body)
        self.assertNotIn("temperature", body)
        self.assertEqual(body["thinking"], {"type": "disabled"})
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertNotIn(KEY, request.url)
        self.assertNotIn(KEY.encode(), request.body)
        self.assertNotIn(KEY, repr(request))
        self.assertEqual((result.attempts, result.http_status, result.latency_ms), (1, 200, 125))
        self.assertEqual((result.text, result.answer, result.bare_json), (RAW, ANSWER, True))

    def test_anthropic_request_and_text_blocks_include_cache_usage(self):
        model = replace(MODEL, protocol="anthropic", max_tokens=96, temperature=0.25)
        reply = response({
            "content": [{"type": "text", "text": RAW[:1]}, {"type": "text", "text": RAW[1:]}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 10, "cache_read_input_tokens": 20,
                      "cache_creation_input_tokens": 30, "output_tokens": 4},
        })
        result = self.invoke((0, reply), model=model)
        self.assertTrue(result.ok)
        request, timeout = self.requests[0]
        self.assertEqual(request.url, MODEL.base_url + "/messages")
        self.assertEqual(timeout, 60)
        headers = {k.lower(): v for k, v in request.headers.items()}
        self.assertEqual(headers["x-api-key"], KEY)
        self.assertEqual(headers["anthropic-version"], "2023-06-01")
        self.assertNotIn("authorization", headers)
        body = json.loads(request.body)
        self.assertEqual(body["model"], model.api_model)
        self.assertEqual(body["system"], PROMPT)
        self.assertEqual(body["messages"], [{"role": "user", "content": INPUT}])
        self.assertEqual(body["max_tokens"], 96)
        self.assertEqual(body["temperature"], 0.25)
        self.assertNotIn(KEY.encode(), request.body)
        self.assertEqual(result.answer, ANSWER)
        self.assertEqual((result.input_tokens, result.output_tokens), (60, 4))

    def test_openai_bills_hidden_reasoning_and_does_not_reduce_reported_completion(self):
        for total, output in ((21, 10), (12, 3), (None, 3)):
            with self.subTest(total=total):
                usage = {"prompt_tokens": 11, "completion_tokens": 3}
                if total is not None:
                    usage["total_tokens"] = total
                result = self.invoke((0, compatible(usage=usage)))
                self.assertTrue(result.ok)
                self.assertEqual((result.input_tokens, result.output_tokens), (11, output))

    def test_unusable_usage_is_a_missing_pair_without_invalidating_answers(self):
        for usage in (
            None, {"prompt_tokens": 11}, {"prompt_tokens": True, "completion_tokens": 3},
            {"prompt_tokens": 11, "completion_tokens": False},
            {"prompt_tokens": -1, "completion_tokens": 3},
            {"prompt_tokens": 11, "completion_tokens": "3"},
            {"prompt_tokens": 11, "completion_tokens": 3.5},
            {"prompt_tokens": 0, "completion_tokens": 0},
        ):
            with self.subTest(usage=usage):
                result = self.invoke((0, compatible(usage=usage)))
                self.assertTrue(result.ok)
                expected = (0, 0) if usage == {"prompt_tokens": 0, "completion_tokens": 0} else (None, None)
                self.assertEqual((result.input_tokens, result.output_tokens), expected)
        model = replace(MODEL, protocol="anthropic")
        for usage in ({}, {"input_tokens": True, "output_tokens": 5}, {"input_tokens": 4, "output_tokens": True}):
            with self.subTest(anthropic_usage=usage):
                reply = response({"content": [{"type": "text", "text": RAW}], "usage": usage})
                result = self.invoke((0, reply), model=model)
                self.assertTrue(result.ok)
                self.assertEqual((result.input_tokens, result.output_tokens), (None, None))

    def test_rate_limit_then_success_excludes_wait_and_prior_attempt_from_latency(self):
        retry = response({}, 429, {"retry-after": "7"})
        result = self.invoke((0.25, retry), (0.125, compatible()))
        self.assertTrue(result.ok)
        self.assertEqual((result.attempts, result.latency_ms), (2, 125))
        self.assertEqual(self.waits, [7])
        self.assertEqual(len(self.requests), 2)

    def test_all_retryable_statuses_stop_after_two_retries_and_cap_waits(self):
        for status in (429, 503, 529):
            with self.subTest(status=status):
                retry = response({}, status, {"retry-after": "800"})
                result = self.invoke((0.5, retry), (0.25, retry), (0.125, retry))
                self.assertEqual((result.error_kind, result.http_status), (f"http_{status}", status))
                self.assertFalse(result.ok)
                self.assertEqual((len(self.requests), result.attempts, result.latency_ms), (3, 3, 125))
                self.assertEqual(self.waits, [30, 30])

    def test_redirect_and_bad_request_are_final(self):
        for status in (302, 307, 400, 401, 500):
            with self.subTest(status=status):
                model = replace(MODEL, json_mode=True)
                reply = response({"error": "response_format rejected"}, status,
                                 {"location": "https://redirect.example/v1"})
                result = self.invoke((0, reply), model=model)
                self.assertEqual((result.ok, result.error_kind, result.http_status),
                                 (False, f"http_{status}", status))
                self.assertEqual((len(self.requests), self.waits), (1, []))

    def test_key_is_redacted_from_bounded_http_and_transport_error_details(self):
        for outcome, kind in (
            (response({"error": KEY + "x" * 900}, 401), "http_401"),
            (OSError(KEY + "x" * 900), "network"),
        ):
            with self.subTest(kind=kind):
                result = self.invoke((0, outcome))
                self.assertEqual(result.error_kind, kind)
                if result.error_detail is not None:
                    self.assertLessEqual(len(result.error_detail), 600)
                    self.assertNotIn(KEY, result.error_detail)
                self.assertNotIn(KEY, repr(result))

    def test_extraction_distinguishes_bare_objects_fences_and_prose(self):
        for text, expected in (
            (" \n" + RAW + "\t", (ANSWER, True)),
            ('```json\n' + RAW + '\n```', (ANSWER, False)),
            ("Here is the object: " + RAW + " Done.", (ANSWER, False)),
            ("No braces", (None, False)), ("[1, 2]", (None, False)), ("true", (None, False)),
        ):
            with self.subTest(text=text):
                self.assertEqual(extract_json(text), expected)

    def test_reply_errors_keep_reported_usage(self):
        for outcome, kind in (
            (compatible(finish="length"), "truncated"),
            (compatible(text=None, finish="content_filter"), "blocked"),
            (compatible(text=" \n"), "empty"),
            (compatible(text="No object here."), "not_json"),
        ):
            with self.subTest(kind=kind):
                result = self.invoke((0, outcome))
                self.assertEqual((result.ok, result.error_kind), (False, kind))
                self.assertEqual((result.input_tokens, result.output_tokens), (11, 3))
                self.assertIsNone(result.answer)
        reply = response({
            "content": [{"type": "text", "text": RAW}], "stop_reason": "max_tokens",
            "usage": {"input_tokens": 4, "output_tokens": 5},
        })
        result = self.invoke((0, reply), model=replace(MODEL, protocol="anthropic"))
        self.assertEqual((result.ok, result.error_kind), (False, "truncated"))
        self.assertEqual((result.input_tokens, result.output_tokens), (4, 5))

    def test_transport_failures_and_unreadable_envelopes_have_distinct_error_kinds(self):
        for outcome, kind in (
            (TimeoutError(), "timeout"), (OSError(), "network"), (HTTPException(), "network"),
            (ResponseTooLarge(), "oversized"), (HttpResponse(200, {}, b"{"), "invalid_response"),
            (response({"unrelated": "value"}), "invalid_response"),
        ):
            with self.subTest(kind=kind, outcome=outcome):
                result = self.invoke((0, outcome))
                self.assertEqual((result.ok, result.error_kind), (False, kind))
                self.assertEqual((result.attempts, self.waits), (1, []))
