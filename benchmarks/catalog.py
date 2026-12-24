"""Models, endpoints, request options and list prices. Rules: DESIGN.md, Catalog."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

CATALOG_PATH = Path(__file__).with_name("models.json")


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


def parse_catalog(data: object) -> dict[str, Model]:
    """Validate a decoded catalog; keep file order. Fields without a default above are required."""
    return {}


def load_catalog(path: Path = CATALOG_PATH) -> dict[str, Model]:
    return {}


def request_fingerprint(model: Model) -> str:
    """12 hex digits over everything that shapes a request. Label and price do not change it."""
    return ""
