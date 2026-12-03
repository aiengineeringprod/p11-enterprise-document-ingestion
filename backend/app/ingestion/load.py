"""Stage 1 - load: accept bytes, enforce type, size and encoding rules, never trust the name."""

import re
from dataclasses import dataclass

from ..contracts import PipelineFailure

ALLOWED_EXTENSIONS: dict[str, str] = {
    ".txt": "text",
    ".md": "markdown",
    ".markdown": "markdown",
    ".html": "html",
    ".htm": "html",
}
_UNSAFE_NAME_CHARS = re.compile(r"[^A-Za-z0-9 ._-]")


@dataclass(frozen=True)
class LoadedDocument:
    filename: str
    kind: str  # text | markdown | html
    text: str  # decoded UTF-8, not yet normalized


def sanitize_filename(raw: str) -> str:
    """Keep only the final path segment with safe characters. Reject unknown extensions."""
    leaf = re.split(r"[\\/]", raw)[-1]
    name = _UNSAFE_NAME_CHARS.sub("_", leaf).strip(" .")
    if not name:
        raise PipelineFailure("FILENAME_INVALID", "Filename has no usable characters")
    extension = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if extension not in ALLOWED_EXTENSIONS:
        raise PipelineFailure(
            "UNSUPPORTED_FILE_TYPE", "Allowed types: .txt, .md, .markdown, .html, .htm"
        )
    return name[:255]


def load_document(filename: str, data: bytes, max_bytes: int) -> LoadedDocument:
    name = sanitize_filename(filename)
    if len(data) > max_bytes:
        raise PipelineFailure("DOCUMENT_TOO_LARGE", f"Limit is {max_bytes} bytes")
    if b"\x00" in data:
        raise PipelineFailure("BINARY_CONTENT_REJECTED", "NUL bytes indicate binary content")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PipelineFailure("ENCODING_INVALID", "Content must be UTF-8 text") from exc
    if not text.strip():
        raise PipelineFailure("EMPTY_DOCUMENT", "Document has no text")
    extension = "." + name.rsplit(".", 1)[-1].lower()
    return LoadedDocument(filename=name, kind=ALLOWED_EXTENSIONS[extension], text=text)
