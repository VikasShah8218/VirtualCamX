"""TopicDef (separate module so app.analytics.catalog can use it without an import cycle)."""
from dataclasses import dataclass


@dataclass(frozen=True)
class TopicDef:
    key: str
    path: str  # without the tns1: prefix
    source: tuple[tuple[str, str], ...]  # (SimpleItem name, xsd type)
    data: tuple[tuple[str, str], ...]
    is_property: bool = True
    key_items: tuple[tuple[str, str], ...] = ()  # tt:Key items (e.g. ObjectId for per-object properties)
