"""Stage 3 - chunk: paragraph-first packing with a character overlap.

Trade-off: character windows are model-agnostic and cheap to reason about, but they
ignore tokens. Overlap repeats text so a fact spanning a boundary survives in one
chunk, at the cost of extra storage and embedding calls.
"""

import hashlib
import re
from dataclasses import dataclass

_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class Chunk:
    index: int
    text: str
    content_hash: str


def _word_pieces(sentence: str, max_chars: int) -> list[str]:
    """Pack whole words up to max_chars. Only a single word longer than the limit is cut."""
    pieces: list[str] = []
    current = ""
    for word in sentence.split():
        if len(word) > max_chars:
            if current:
                pieces.append(current)
                current = ""
            pieces.extend(word[i : i + max_chars] for i in range(0, len(word), max_chars))
            continue
        candidate = f"{current} {word}" if current else word
        if len(candidate) <= max_chars:
            current = candidate
        else:
            pieces.append(current)
            current = word
    if current:
        pieces.append(current)
    return pieces


def _units(text: str, max_chars: int) -> list[tuple[str, str]]:
    """Split into (separator_before, text) units, each no longer than max_chars."""
    units: list[tuple[str, str]] = []
    for paragraph in (p.strip() for p in text.split("\n\n")):
        if not paragraph:
            continue
        paragraph_separator = "\n\n" if units else ""
        if len(paragraph) <= max_chars:
            units.append((paragraph_separator, paragraph))
            continue
        first_piece = True
        for sentence in _SENTENCE_BREAK.split(paragraph):
            pieces = [sentence] if len(sentence) <= max_chars else _word_pieces(sentence, max_chars)
            for piece in pieces:
                units.append((paragraph_separator if first_piece else " ", piece))
                first_piece = False
    return units


def _overlap_tail(text: str, overlap: int) -> str:
    if overlap <= 0 or len(text) <= overlap:
        return ""
    tail = text[-overlap:]
    if " " in tail:
        tail = tail[tail.index(" ") + 1 :]
    return tail.strip()


def chunk_text(text: str, max_chars: int = 800, overlap: int = 120) -> list[Chunk]:
    if max_chars < 50:
        raise ValueError("max_chars must be at least 50")
    if overlap < 0 or overlap >= max_chars // 2:
        raise ValueError("overlap must be non-negative and below half of max_chars")
    pieces: list[str] = []
    buffer = ""
    # A carried overlap tail plus one unit must fit in one chunk, so units are sized below the limit.
    unit_limit = max_chars if overlap == 0 else max_chars - overlap - 1
    for separator, unit in _units(text.strip(), unit_limit):
        if not buffer:
            buffer = unit
            continue
        candidate = buffer + separator + unit
        if len(candidate) <= max_chars:
            buffer = candidate
            continue
        pieces.append(buffer)
        tail = _overlap_tail(buffer, overlap)
        seeded = f"{tail} {unit}" if tail else unit
        buffer = seeded if len(seeded) <= max_chars else unit
    if buffer:
        pieces.append(buffer)
    return [
        Chunk(index=i, text=piece, content_hash=hashlib.sha256(piece.encode()).hexdigest())
        for i, piece in enumerate(pieces)
    ]
