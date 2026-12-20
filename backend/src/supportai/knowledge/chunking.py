"""Structure-aware chunking.

Chunks never cross a heading, so each one belongs to one topic. Long sections are split on
paragraphs, then sentences, with a small overlap so an answer that spans a boundary is still
found. The heading path ("Billing > Refunds") is kept with each chunk and prepended to the text
that is embedded, which helps short chunks ("Within 30 days.") match the right question.

Sizes are counted in words. The embedding model reads at most 512 tokens; English text averages
about 1.3 tokens per word, so the defaults stay well inside that.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from supportai.knowledge.parsing import Block

TARGET_WORDS = 260  # ~350 tokens
MAX_WORDS = 380  # ~500 tokens
OVERLAP_WORDS = 40  # ~15% of a chunk
TOKENS_PER_WORD = 1.3

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


@dataclass(slots=True)
class Chunk:
    heading_path: str
    content: str
    page: int | None
    token_count: int

    def embedding_text(self) -> str:
        return f"{self.heading_path}\n\n{self.content}" if self.heading_path else self.content


def estimate_tokens(text: str) -> int:
    return max(1, round(len(text.split()) * TOKENS_PER_WORD))


def _pieces(text: str) -> list[str]:
    """Split an oversized paragraph into sentences, and oversized sentences into word runs."""
    out: list[str] = []
    for sentence in _SENTENCE.split(text):
        words = sentence.split()
        for start in range(0, len(words), MAX_WORDS):
            out.append(" ".join(words[start : start + MAX_WORDS]))
    return [p for p in out if p]


def _tail(text: str, words: int) -> str:
    return " ".join(text.split()[-words:])


def chunk_blocks(blocks: list[Block]) -> list[Chunk]:
    chunks: list[Chunk] = []
    path: list[tuple[int, str]] = []  # (level, heading) stack
    parts: list[str] = []
    count = 0
    page: int | None = None

    def heading_path() -> str:
        return " > ".join(h for _, h in path)

    def emit(carry_overlap: bool) -> None:
        nonlocal parts, count, page
        if not parts:
            return
        content = "\n\n".join(parts)
        chunks.append(Chunk(heading_path(), content, page, estimate_tokens(content)))
        if carry_overlap:
            overlap = _tail(content, OVERLAP_WORDS)
            parts, count = [overlap], len(overlap.split())
        else:
            parts, count = [], 0
        page = None

    for block in blocks:
        if block.heading_level:
            emit(carry_overlap=False)
            while path and path[-1][0] >= block.heading_level:
                path.pop()
            path.append((block.heading_level, block.text[:200]))
            continue
        words = len(block.text.split())
        pieces = [block.text] if words <= MAX_WORDS else _pieces(block.text)
        for piece in pieces:
            n = len(piece.split())
            if count and count + n > TARGET_WORDS:
                emit(carry_overlap=True)
            if page is None:
                page = block.page
            parts.append(piece)
            count += n
    emit(carry_overlap=False)

    # A heading followed by nothing yields no chunk; a source of headings only is still text.
    if not chunks and path:
        text = heading_path()
        chunks.append(Chunk("", text, None, estimate_tokens(text)))
    return chunks


def faq_chunk(question: str, answer: str) -> list[Chunk]:
    """An FAQ entry is one chunk: the question with its answer, never split."""
    content = f"Q: {question}\nA: {answer}"
    return [Chunk("", content, None, estimate_tokens(content))]
