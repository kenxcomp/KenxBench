"""Models, endpoints, request options and list prices. Rules: DESIGN.md, Catalog."""
from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import MISSING, dataclass, field, fields
from datetime import date
from pathlib import Path

from benchmarks.keystore import TEMPLATE, looks_like_key

CATALOG_PATH = Path(__file__).with_name("models.json")
MAX_NUMBER = 1e9  # far above any real price; also rejects infinity

_NAME = re.compile(r"[A-Za-z0-9._:/()-](?:[A-Za-z0-9 ._:/()-]{0,78}[A-Za-z0-9._:/()-])?")
_HOST = r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+(?:[A-Za-z]{2,63}|[Xx][Nn]--[A-Za-z0-9-]{2,59})"
_BASE_URL = re.compile(rf"https://({_HOST})(?::[0-9]{{1,5}})?(?:/[A-Za-z0-9._~-]+)*")
_SOURCE_URL = re.compile(rf"https://({_HOST})(?:[/?#][\x21-\x7e]*)?")
_PRIVATE_SUFFIXES = (".local", ".localhost", ".localdomain", ".internal", ".intranet", ".lan", ".home", ".corp", ".arpa")
_RESERVED_OPTIONS = frozenset({
    "model", "messages", "system", "stream", "max_tokens", "max_completion_tokens", "max_output_tokens",
})
# Matched against the option name in lower case without punctuation. "token" only counts at the
# end, because options such as budget_tokens are legitimate.
_CREDENTIAL_OPTION = re.compile(
    r"apikey|accesskey|privatekey|secret|password|passwd|credential|authorization|bearer|cookie|token$|^auth$|^key$")


class CatalogError(ValueError):
    pass


@dataclass(frozen=True)
class Pricing:
    input_usd_per_1m: float
    output_usd_per_1m: float
    as_of: str  # YYYY-MM-DD
    source_url: str
    note: str = ""


@dataclass(frozen=True)
class Model:
    id: str
    label: str
    provider: str
    api_model: str
    protocol: str  # "openai" | "anthropic"
    base_url: str  # HTTPS root including any version prefix, no trailing slash
    api_key_env: str
    pricing: Pricing | None
    json_mode: bool = False
    temperature: float | None = 0.0
    max_tokens: int = 2048
    max_tokens_param: str = "max_tokens"
    extra_body: dict = field(default_factory=dict)


def _require(condition: object, where: str, rule: str) -> None:
    if not condition:
        raise CatalogError(f"{where}: {rule}")


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= MAX_NUMBER


def _is_date(value: object) -> bool:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _is_public_url(value: object, pattern: re.Pattern) -> bool:
    match = pattern.fullmatch(value) if isinstance(value, str) else None
    return match is not None and not match.group(1).lower().endswith(_PRIVATE_SUFFIXES)


def _check_keys(entry: object, record: type, where: str) -> None:
    _require(isinstance(entry, dict), where, "must be an object")
    known = {item.name for item in fields(record)}
    required = {item.name for item in fields(record) if item.default is MISSING and item.default_factory is MISSING}
    _require(known.issuperset(entry), where, f"unknown field; allowed: {sorted(known)}")
    _require(required.issubset(entry), where, f"missing {sorted(required.difference(entry))}")


def _parse_pricing(entry: object, where: str) -> Pricing | None:
    if entry is None:
        return None
    _check_keys(entry, Pricing, where)
    for name in ("input_usd_per_1m", "output_usd_per_1m"):
        _require(_is_number(entry[name]), f"{where}.{name}", "must be a non-negative number")
    _require(_is_date(entry["as_of"]), f"{where}.as_of", "must be a YYYY-MM-DD date")
    _require(_is_public_url(entry["source_url"], _SOURCE_URL), f"{where}.source_url", "must be a public HTTPS URL")
    note = entry.get("note", "")
    _require(isinstance(note, str), f"{where}.note", "must be a string")
    return Pricing(float(entry["input_usd_per_1m"]), float(entry["output_usd_per_1m"]),
                   entry["as_of"], entry["source_url"], note)


def _names_credential(value: object) -> bool:
    if isinstance(value, dict):
        return any(_CREDENTIAL_OPTION.search(re.sub(r"[^a-z0-9]", "", str(name).lower())) or _names_credential(item)
                   for name, item in value.items())
    return isinstance(value, list) and any(_names_credential(item) for item in value)


def _check_extra_body(options: object, where: str) -> None:
    _require(isinstance(options, dict), where, "must be an object")
    _require(_RESERVED_OPTIONS.isdisjoint(options), where, f"may not set any of {sorted(_RESERVED_OPTIONS)}")
    _require(not _names_credential(options), where, "may not hold a credential")


def _check_options(entry: dict, where: str) -> None:
    json_mode = entry.get("json_mode", False)
    _require(isinstance(json_mode, bool), f"{where}.json_mode", "must be true or false")
    _require(not json_mode or entry["protocol"] == "openai", f"{where}.json_mode", "needs protocol openai")
    temperature = entry.get("temperature", 0.0)
    _require(temperature is None or _is_number(temperature), f"{where}.temperature",
             "must be a non-negative number or null")
    limit = entry.get("max_tokens", 2048)
    _require(type(limit) is int and limit > 0, f"{where}.max_tokens", "must be a positive integer")
    allowed = ("max_tokens", "max_completion_tokens") if entry["protocol"] == "openai" else ("max_tokens",)
    _require(entry.get("max_tokens_param", "max_tokens") in allowed, f"{where}.max_tokens_param",
             f"must be one of {allowed}")
    _check_extra_body(entry.get("extra_body", {}), f"{where}.extra_body")


def _has_key_format(entry: dict) -> bool:
    try:
        return looks_like_key(json.dumps(entry, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError, RecursionError):
        raise CatalogError("a model holds a value that is not plain JSON") from None


def _parse_model(entry: object, where: str) -> Model:
    _check_keys(entry, Model, where)
    _require(not _has_key_format(entry), where, "contains something shaped like an API key")
    for name in ("id", "label", "provider", "api_model"):
        _require(isinstance(entry[name], str) and _NAME.fullmatch(entry[name]), f"{where}.{name}",
                 "must be 1 to 80 letters, digits, inner spaces and . _ : / - ( )")
    _require(entry["protocol"] in ("openai", "anthropic"), f"{where}.protocol", "must be openai or anthropic")
    _require(_is_public_url(entry["base_url"], _BASE_URL), f"{where}.base_url",
             "must be an HTTPS root on a public DNS name, without user info, query, fragment or trailing slash")
    _require(isinstance(entry["api_key_env"], str) and re.fullmatch(r"[A-Z][A-Z0-9_]*", entry["api_key_env"]),
             f"{where}.api_key_env", "must be an upper-case name")
    _check_options(entry, where)
    values = copy.deepcopy(entry)
    values["pricing"] = _parse_pricing(entry["pricing"], f"{where}.pricing")
    if values.get("temperature") is not None:
        values["temperature"] = float(values["temperature"])
    return Model(**values)


def parse_catalog(data: object) -> dict[str, Model]:
    """Validate a decoded catalog; keep file order. Fields without a default above are required."""
    _require(isinstance(data, dict) and set(data) == {"schema_version", "models"}, "catalog",
             "must be an object with exactly schema_version and models")
    _require(type(data["schema_version"]) is int and data["schema_version"] == 1, "schema_version", "must be 1")
    _require(isinstance(data["models"], list), "models", "must be a list")
    models: dict[str, Model] = {}
    for index, entry in enumerate(data["models"]):
        model = _parse_model(entry, f"models[{index}]")
        _require(model.id not in models, f"models[{index}].id", "is already used by an earlier model")
        models[model.id] = model
    return models


def _reject_duplicate_names(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise CatalogError("the catalog repeats a field inside one object")
    return result


def _check_key_names(models: dict[str, Model], template: Path) -> None:
    """The template is where an operator learns which names to fill in."""
    try:
        names = set(re.findall(r"^([A-Z][A-Z0-9_]*)=", template.read_text(encoding="utf-8"), re.MULTILINE))
    except FileNotFoundError:
        return  # a catalog outside a checkout has no template to compare with
    for model in models.values():
        _require(model.api_key_env in names, f"model {model.id}", f"api_key_env is not listed in {TEMPLATE}")


def load_catalog(path: Path = CATALOG_PATH) -> dict[str, Model]:
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_reject_duplicate_names)
    except CatalogError:
        raise
    except OSError:
        raise CatalogError(f"{path.name} cannot be read") from None
    except (ValueError, RecursionError):
        raise CatalogError(f"{path.name} is not valid UTF-8 JSON") from None
    models = parse_catalog(data)
    _check_key_names(models, path.resolve().parent.parent / TEMPLATE)
    return models


def request_fingerprint(model: Model) -> str:
    """12 hex digits over everything that shapes a request. Label and price do not change it."""
    names = ("protocol", "base_url", "api_model", "json_mode", "temperature",
             "max_tokens", "max_tokens_param", "extra_body")
    text = json.dumps({name: getattr(model, name) for name in names}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("ascii")).hexdigest()[:12]
