"""CA1: the committed catalog and what a catalog may contain."""
import json
import tempfile
from pathlib import Path

from benchmarks import ROOT, catalog, keystore
from benchmarks.testkit import OfflineTestCase

FAKE_KEY = "sk-" + "invented" * 4


def entry(**changes):
    return {"id": "fern-1", "label": "Fern 1 (fast)", "provider": "Fern Lab", "api_model": "lab/fern-1",
            "protocol": "openai", "base_url": "https://api.fern.example/v1", "api_key_env": "OPENAI_API_KEY",
            "pricing": {"input_usd_per_1m": 1, "output_usd_per_1m": 2.5, "as_of": "2031-01-02",
                        "source_url": "https://fern.example/pricing#fast"}, **changes}


def price(**changes):
    return {**entry()["pricing"], **changes}


def parse(*entries):
    return catalog.parse_catalog({"schema_version": 1, "models": list(entries)})


class CommittedCatalogTest(OfflineTestCase):
    def test_committed_catalog_is_valid_and_its_keys_are_in_the_template(self):
        catalog.load_catalog()  # also compares every api_key_env with the template

    def test_template_is_blank(self):
        text = (ROOT / keystore.TEMPLATE).read_text(encoding="utf-8")
        self.assertEqual(keystore.parse_env(text), {})
        self.assertIn("\nOPENAI_API_KEY=\n", text)


class ParseTest(OfflineTestCase):
    def assert_refused(self, *entries, hides=None):
        with self.assertRaises(catalog.CatalogError) as caught:
            parse(*entries)
        if hides:
            self.assertNotIn(hides, str(caught.exception))

    def test_defaults_and_order(self):
        models = parse(entry(id="z"), entry(id="a", pricing=None))
        self.assertEqual(list(models), ["z", "a"])
        model = models["z"]
        self.assertEqual((model.json_mode, model.temperature, model.max_tokens, model.max_tokens_param,
                          model.extra_body), (False, 0.0, 2048, "max_tokens", {}))
        self.assertEqual(model.pricing.output_usd_per_1m, 2.5)
        self.assertIsNone(models["a"].pricing)

    def test_document_shape(self):
        for data in (None, [], {}, {"schema_version": 1}, {"schema_version": 2, "models": []},
                     {"schema_version": True, "models": []}, {"schema_version": 1, "models": {}},
                     {"schema_version": 1, "models": [], "extra": 1}):
            with self.assertRaises(catalog.CatalogError):
                catalog.parse_catalog(data)

    def test_unknown_missing_and_duplicate(self):
        self.assert_refused(entry(surprise=1))
        self.assert_refused({key: value for key, value in entry().items() if key != "pricing"})
        self.assert_refused(entry(), entry())
        self.assert_refused("text")

    def test_names(self):
        for bad in ("", "a" * 81, "caf\u00e9", "a|b", "a\nb", " a", "a\n", 4, None):
            self.assert_refused(entry(label=bad))
        parse(entry(label="a" * 80))

    def test_base_url(self):
        for bad in ("http://api.fern.example", "https://api.fern.example/", "https://u:p@api.fern.example",
                    "https://api.fern.example?x=1", "https://api.fern.example#x", "https://127.0.0.1/v1",
                    "https://[::1]/v1", "https://2130706433", "https://localhost", "https://box.internal/v1",
                    "https://box.LOCAL", "https://api.fern.example/v1\n", "https://api.fern.example//v1", None):
            self.assert_refused(entry(base_url=bad))

    def test_key_name(self):
        for bad in ("lower", "1A", "A B", "", None):
            self.assert_refused(entry(api_key_env=bad))

    def test_options(self):
        for bad in ({"protocol": "grpc"}, {"json_mode": 1}, {"temperature": True}, {"temperature": -1},
                    {"temperature": "0"}, {"max_tokens": 0}, {"max_tokens": 1.0}, {"max_tokens_param": "limit"},
                    {"protocol": "anthropic", "json_mode": True},
                    {"protocol": "anthropic", "max_tokens_param": "max_completion_tokens"}, {"extra_body": []}):
            self.assert_refused(entry(**bad))
        self.assertIsNone(parse(entry(temperature=None))["fern-1"].temperature)

    def test_extra_body(self):
        for name in ("model", "messages", "system", "stream", "max_tokens", "max_completion_tokens"):
            self.assert_refused(entry(extra_body={name: 1}))
        for bad in ({"api_key": "x"}, {"a": [{"Access-Token": "x"}]}, {"headers": {"Authorization": "x"}}):
            self.assert_refused(entry(extra_body=bad))
        self.assert_refused(entry(extra_body={"note": FAKE_KEY}), hides=FAKE_KEY)
        thinking = {"thinking": {"type": "disabled", "budget_tokens": 0}}
        self.assertEqual(parse(entry(extra_body=thinking))["fern-1"].extra_body, thinking)

    def test_pricing(self):
        for bad in ({"input_usd_per_1m": -1}, {"input_usd_per_1m": True}, {"output_usd_per_1m": float("nan")},
                    {"output_usd_per_1m": 10**400}, {"as_of": "2031-02-30"}, {"as_of": "20310102"},
                    {"source_url": "http://fern.example"}, {"source_url": ""}, {"note": 3}, {"extra": 1}):
            self.assert_refused(entry(pricing=price(**bad)))
        self.assertEqual(parse(entry(pricing=price(note="tier one")))["fern-1"].pricing.note, "tier one")


class LoadTest(OfflineTestCase):
    def load(self, text, template="OPENAI_API_KEY=\n"):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("benchmarks", "config"):
                Path(folder, name).mkdir()
            path = Path(folder, "benchmarks", "models.json")
            path.write_text(text, encoding="utf-8")
            Path(folder, keystore.TEMPLATE).write_text(template, encoding="utf-8")
            return catalog.load_catalog(path)

    def test_key_name_must_be_in_the_template(self):
        text = json.dumps({"schema_version": 1, "models": [entry()]})
        self.assertEqual(list(self.load(text)), ["fern-1"])
        with self.assertRaises(catalog.CatalogError):
            self.load(text, template="OTHER_API_KEY=\n")

    def test_unreadable_files(self):
        for text in ("{", '{"schema_version": 1, "models": [], "models": []}', "[" * 100_000):
            with self.assertRaises(catalog.CatalogError):
                self.load(text)
        with self.assertRaises(catalog.CatalogError):
            catalog.load_catalog(Path("/nonexistent/models.json"))


class FingerprintTest(OfflineTestCase):
    def test_only_request_settings_change_it(self):
        def mark(**changes):
            return catalog.request_fingerprint(next(iter(parse(entry(**changes)).values())))

        base = mark()
        self.assertRegex(base, r"\A[0-9a-f]{12}\Z")
        for same in ({"label": "Other"}, {"pricing": None}, {"provider": "Other"}, {"temperature": 0}):
            self.assertEqual(mark(**same), base)
        for other in ({"api_model": "x"}, {"base_url": "https://b.example"}, {"protocol": "anthropic"},
                      {"json_mode": True}, {"temperature": None}, {"max_tokens": 9},
                      {"max_tokens_param": "max_completion_tokens"}, {"extra_body": {"top_k": 1}}):
            self.assertNotEqual(mark(**other), base)
