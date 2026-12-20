"""Turn knowledge files and pages into structured text blocks (headings, paragraphs, pages).

Parsing runs in the worker, never in the API process. Every parser enforces limits (pages,
decompressed size, extracted text), and failures raise ParseError with a message that is safe to
show to the user.
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass

MAX_PDF_PAGES = 500
MAX_DOCX_UNZIPPED = 50 * 1024 * 1024
MAX_TEXT_CHARS = 2_000_000
MAX_CSV_ROWS = 5_000


class ParseError(Exception):
    """A problem with the content itself; the message is shown to the user."""


@dataclass(slots=True)
class Block:
    text: str
    heading_level: int = 0  # 0 = body text, 1..6 = heading
    page: int | None = None


def normalize(text: str) -> str:
    """NFC, unified line endings, no control characters, collapsed spaces."""
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _check_size(blocks: list[Block]) -> list[Block]:
    total = sum(len(b.text) for b in blocks)
    if total == 0:
        raise ParseError("No text could be found in this source.")
    if total > MAX_TEXT_CHARS:
        raise ParseError("This source has too much text (more than 2 million characters).")
    return blocks


# ---------------------------------------------------------------- Markdown and plain text

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")


def parse_markdown(text: str) -> list[Block]:
    """Headings (#) become heading blocks; blank lines separate paragraphs. Plain text works too."""
    blocks: list[Block] = []
    paragraph: list[str] = []
    in_code = False

    def flush() -> None:
        if paragraph:
            body = normalize("\n".join(paragraph))
            if body:
                blocks.append(Block(body))
            paragraph.clear()

    for line in normalize(text).split("\n"):
        if _FENCE.match(line):
            in_code = not in_code
            paragraph.append(line)
            continue
        heading = None if in_code else _HEADING.match(line)
        if heading:
            flush()
            blocks.append(Block(heading.group(2).strip(), heading_level=len(heading.group(1))))
        elif not line.strip() and not in_code:
            flush()
        else:
            paragraph.append(line)
    flush()
    return _check_size(blocks)


def decode_text(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ParseError("The file is not valid UTF-8 text.") from exc


# ---------------------------------------------------------------- PDF


def parse_pdf(data: bytes) -> list[Block]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ParseError("This PDF is password protected. Upload an unprotected copy.")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise ParseError(f"PDFs can have at most {MAX_PDF_PAGES} pages.")
        blocks: list[Block] = []
        for number, page in enumerate(reader.pages, start=1):
            text = normalize(page.extract_text() or "")
            # Paragraphs are separated by blank lines; single line breaks inside a paragraph
            # are layout, not meaning.
            for para in re.split(r"\n\s*\n", text):
                para = re.sub(r"(?<!\n)\n(?!\n)", " ", para).strip()
                if para:
                    blocks.append(Block(para, page=number))
    except ParseError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError) as exc:
        raise ParseError("This PDF could not be read. It may be damaged.") from exc
    if not blocks:
        raise ParseError(
            "No text found in this PDF. Scanned documents need text recognition (OCR) first."
        )
    return _check_size(blocks)


# ---------------------------------------------------------------- DOCX


def _check_docx_archive(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
    except zipfile.BadZipFile as exc:
        raise ParseError("This Word file could not be read. It may be damaged.") from exc
    if sum(i.file_size for i in infos) > MAX_DOCX_UNZIPPED:
        raise ParseError("This Word file is too large once unpacked.")
    if any(i.filename.lower().endswith("vbaproject.bin") for i in infos):
        raise ParseError("Word files with macros are not accepted.")


def parse_docx(data: bytes) -> list[Block]:
    _check_docx_archive(data)
    import docx
    from docx.opc.exceptions import PackageNotFoundError

    try:
        document = docx.Document(io.BytesIO(data))
    except (PackageNotFoundError, KeyError, ValueError) as exc:
        raise ParseError("This Word file could not be read. It may be damaged.") from exc

    blocks: list[Block] = []
    for para in document.paragraphs:
        text = normalize(para.text)
        if not text:
            continue
        style = (para.style.name if para.style is not None else "") or ""
        # The document Title sits above Heading 1, so sections keep it in their path.
        level = 0
        if style == "Title":
            level = 1
        else:
            match = re.match(r"Heading (\d)", style)
            if match:
                level = min(int(match.group(1)) + 1, 6)
        blocks.append(Block(text, heading_level=level))
    for table in document.tables:
        rows = []
        for row in table.rows:
            cells = [normalize(c.text) for c in row.cells]
            if any(cells):
                rows.append(" | ".join(cells))
        if rows:
            blocks.append(Block("\n".join(rows)))
    return _check_size(blocks)


# ---------------------------------------------------------------- CSV


def parse_csv(data: bytes) -> list[Block]:
    """One block per row as `column: value` lines, so each row is retrievable on its own."""
    text = decode_text(data)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    rows = list(reader)
    if len(rows) < 2:
        raise ParseError("The CSV file needs a header row and at least one data row.")
    if len(rows) > MAX_CSV_ROWS + 1:
        raise ParseError(f"CSV files can have at most {MAX_CSV_ROWS} rows.")
    header = [normalize(h) or f"Column {i + 1}" for i, h in enumerate(rows[0])]
    blocks = []
    for row in rows[1:]:
        lines = [
            f"{header[i] if i < len(header) else f'Column {i + 1}'}: {normalize(value)}"
            for i, value in enumerate(row)
            if normalize(value)
        ]
        if lines:
            blocks.append(Block("\n".join(lines)))
    return _check_size(blocks)


# ---------------------------------------------------------------- HTML (web pages)


def parse_html(html: str, url: str) -> tuple[str | None, list[Block]]:
    """Main content only (no navigation, footers or cookie banners), as Markdown blocks."""
    import trafilatura

    extracted = trafilatura.extract(
        html,
        url=url,
        output_format="markdown",
        include_comments=False,
        include_tables=True,
        include_links=False,
        include_images=False,
        favor_precision=True,
    )
    if not extracted:
        raise ParseError("No readable article text was found on this page.")
    metadata = trafilatura.extract_metadata(html, default_url=url)
    title = normalize(metadata.title) if metadata and metadata.title else None
    return title, parse_markdown(extracted)


# ---------------------------------------------------------------- by file type

KNOWLEDGE_FILE_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain",
    "md": "text/markdown",
    "csv": "text/csv",
}


def parse_file(kind: str, data: bytes) -> list[Block]:
    if kind == "pdf":
        return parse_pdf(data)
    if kind == "docx":
        return parse_docx(data)
    if kind == "csv":
        return parse_csv(data)
    if kind in ("txt", "md"):
        return parse_markdown(decode_text(data))
    raise ParseError("Unsupported file type.")
