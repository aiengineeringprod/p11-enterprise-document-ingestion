import pytest

from app.ingestion.chunk import chunk_text


def test_empty_and_short_inputs():
    assert chunk_text("") == []
    assert [c.text for c in chunk_text("Short note.")] == ["Short note."]


def test_length_boundary_at_max_chars():
    exact = "word " * 160  # 800 characters after strip
    text = exact.strip()
    assert len(text) == 799
    single = chunk_text(("a" * 400) + " " + ("b" * 399), max_chars=800, overlap=0)
    assert len(single) == 1
    split = chunk_text(("a" * 400) + " " + ("b" * 400) + " c", max_chars=800, overlap=0)
    assert len(split) == 2


def test_no_chunk_exceeds_limit_for_long_multi_paragraph_text():
    paragraphs = [f"Paragraph {i}. " + ("sentence number one. " * 30) for i in range(12)]
    chunks = chunk_text("\n\n".join(paragraphs), max_chars=400, overlap=60)
    assert len(chunks) > 3
    assert all(len(c.text) <= 400 for c in chunks)
    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_zero_overlap_partitions_every_word_exactly_once():
    words = [f"w{i}" for i in range(400)]
    chunks = chunk_text(" ".join(words), max_chars=200, overlap=0)
    assert sum(len(c.text.split()) for c in chunks) == len(words)


def test_overlap_repeats_boundary_words_between_neighbours():
    words = [f"w{i}" for i in range(400)]
    chunks = chunk_text(" ".join(words), max_chars=200, overlap=60)
    assert sum(len(c.text.split()) for c in chunks) > len(words)
    last_words = chunks[0].text.split()[-3:]
    assert any(word in chunks[1].text.split() for word in last_words)


def test_paragraph_boundary_is_preferred_when_it_fits():
    first, second = "a" * 500, "b" * 500
    chunks = chunk_text(f"{first}\n\n{second}", max_chars=800, overlap=0)
    assert [c.text for c in chunks] == [first, second]


def test_oversized_single_token_is_hard_split():
    chunks = chunk_text("x" * 2000, max_chars=800, overlap=0)
    assert [len(c.text) for c in chunks] == [800, 800, 400]


@pytest.mark.parametrize(("max_chars", "overlap"), [(49, 0), (800, -1), (800, 400)])
def test_invalid_parameters_are_rejected(max_chars, overlap):
    with pytest.raises(ValueError):
        chunk_text("text", max_chars=max_chars, overlap=overlap)


def test_chunking_and_hashes_are_deterministic():
    text = "Policy clause. " * 200
    first = chunk_text(text, max_chars=300, overlap=50)
    second = chunk_text(text, max_chars=300, overlap=50)
    assert [(c.text, c.content_hash) for c in first] == [(c.text, c.content_hash) for c in second]
