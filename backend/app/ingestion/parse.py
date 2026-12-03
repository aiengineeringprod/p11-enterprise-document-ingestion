"""Stage 2 - parse: strip markup, normalize, redact PII before anything is stored.

Raw personal data is never persisted: chunks, previews and vectors all derive from
the redacted text. The content hash is keyed by tenant so equal content in two
tenants cannot be detected by hash comparison across tenants.
"""

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from html.parser import HTMLParser

from ..contracts import Classification, max_classification
from .load import LoadedDocument

_BLOCK_TAGS = {
    "p",
    "div",
    "br",
    "li",
    "tr",
    "section",
    "article",
    "header",
    "footer",
    "pre",
    "blockquote",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
}
_SKIP_TAGS = {"script", "style", "noscript", "template"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ARG002
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(data)


def strip_html(markup: str) -> str:
    extractor = _TextExtractor()
    extractor.feed(markup)
    extractor.close()
    return "".join(extractor.parts)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _luhn_valid(digits: str) -> bool:
    total, parity = 0, len(digits) % 2
    for index, char in enumerate(digits):
        value = int(char)
        if index % 2 == parity:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0 and len(digits) >= 13


@dataclass(frozen=True)
class PiiRule:
    kind: str
    pattern: re.Pattern[str]
    token: str
    floor: Classification | None


PII_RULES: tuple[PiiRule, ...] = (
    PiiRule(
        "email",
        re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
        "[EMAIL]",
        Classification.CONFIDENTIAL,
    ),
    PiiRule("us_ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[SSN]", Classification.RESTRICTED),
    PiiRule(
        "payment_card", re.compile(r"\b(?:\d[ -]?){12,18}\d\b"), "[CARD]", Classification.RESTRICTED
    ),
    PiiRule(
        "phone", re.compile(r"\b(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}\b"), "[PHONE]", None
    ),
)
TOKEN_TO_KIND = {rule.token: rule.kind for rule in PII_RULES}


def redact(text: str) -> tuple[str, dict[str, int]]:
    counts: dict[str, int] = {}
    for rule in PII_RULES:

        def replace(match: re.Match[str], rule: PiiRule = rule) -> str:
            if rule.kind == "payment_card" and not _luhn_valid(re.sub(r"\D", "", match.group())):
                return match.group()
            counts[rule.kind] = counts.get(rule.kind, 0) + 1
            return rule.token

        text = rule.pattern.sub(replace, text)
    return text, counts


def pii_kinds_in(text: str) -> list[str]:
    """Kinds whose redaction token appears in (already redacted) text."""
    return sorted({kind for token, kind in TOKEN_TO_KIND.items() if token in text})


@dataclass(frozen=True)
class ParsedDocument:
    filename: str
    kind: str
    text: str  # normalized and redacted
    content_hash: str  # sha256 over tenant + normalized pre-redaction text
    pii_counts: dict[str, int] = field(default_factory=dict)
    pii_floor: Classification | None = None

    @property
    def pii_kinds(self) -> list[str]:
        return sorted(self.pii_counts)


def parse_document(loaded: LoadedDocument, tenant_id: str) -> ParsedDocument:
    source = strip_html(loaded.text) if loaded.kind == "html" else loaded.text
    normalized = normalize(source)
    digest = hashlib.sha256(f"{tenant_id}\x00{normalized}".encode()).hexdigest()
    redacted, counts = redact(normalized)
    floors = [rule.floor for rule in PII_RULES if rule.kind in counts]
    return ParsedDocument(
        filename=loaded.filename,
        kind=loaded.kind,
        text=redacted,
        content_hash=digest,
        pii_counts=counts,
        pii_floor=max_classification(*floors) if floors else None,
    )
