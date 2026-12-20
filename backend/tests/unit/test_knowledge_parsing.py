"""Parsers, chunking and the safe page fetcher (no database, no network, no model)."""

from __future__ import annotations

import io
import zipfile

import docx
import httpx
import pytest
from pypdf import PdfWriter

from supportai.knowledge.chunking import MAX_WORDS, chunk_blocks, faq_chunk
from supportai.knowledge.fetch import UnsafeUrl, check_url, fetch_page, is_public_address
from supportai.knowledge.parsing import (
    Block,
    ParseError,
    parse_csv,
    parse_docx,
    parse_file,
    parse_html,
    parse_markdown,
    parse_pdf,
)

# ---------------------------------------------------------------- Markdown and chunking


def test_markdown_headings_become_heading_paths():
    blocks = parse_markdown(
        "# Billing\n\nWe bill monthly.\n\n## Refunds\n\nRefunds within 30 days.\n\n"
        "# Account\n\n```\n# not a heading\n```\n"
    )
    chunks = chunk_blocks(blocks)
    assert [(c.heading_path, c.content) for c in chunks] == [
        ("Billing", "We bill monthly."),
        ("Billing > Refunds", "Refunds within 30 days."),
        ("Account", "```\n# not a heading\n```"),
    ]
    assert chunks[1].embedding_text() == "Billing > Refunds\n\nRefunds within 30 days."


def test_long_sections_split_with_overlap_and_size_limit():
    sentence = "Customers can change their plan at any time from the billing page. "
    blocks = [Block("Plans", heading_level=1)] + [Block(sentence * 12) for _ in range(6)]
    chunks = chunk_blocks(blocks)
    assert len(chunks) > 2
    assert all(c.heading_path == "Plans" for c in chunks)
    assert all(len(c.content.split()) <= MAX_WORDS + 60 for c in chunks)
    # Each chunk after the first starts with the end of the previous one.
    first_tail = " ".join(chunks[0].content.split()[-10:])
    assert first_tail in chunks[1].content


def test_one_huge_paragraph_is_split_by_sentences():
    text = " ".join(f"Sentence number {i} explains a detail." for i in range(400))
    chunks = chunk_blocks(parse_markdown(text))
    assert len(chunks) > 3
    assert all(len(c.content.split()) <= MAX_WORDS + 60 for c in chunks)


def test_faq_is_a_single_chunk():
    [chunk] = faq_chunk("How do I reset my password?", "Use the Forgot password link.")
    assert chunk.content == "Q: How do I reset my password?\nA: Use the Forgot password link."
    assert chunk.token_count > 0


def test_empty_text_is_rejected():
    with pytest.raises(ParseError):
        parse_markdown("   \n\n ")


# ---------------------------------------------------------------- files


def _pdf(text: str) -> bytes:
    """A minimal one-page PDF with a line of text (pypdf cannot write text itself)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(
        b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    )
    return out.getvalue()


def test_pdf_text_and_page_numbers():
    blocks = parse_pdf(_pdf("Refunds are issued within 30 days."))
    assert blocks == [Block("Refunds are issued within 30 days.", page=1)]


def test_pdf_without_text_and_encrypted_pdf_are_rejected():
    writer = PdfWriter()
    writer.add_blank_page(612, 792)
    blank = io.BytesIO()
    writer.write(blank)
    with pytest.raises(ParseError, match="No text found"):
        parse_pdf(blank.getvalue())

    writer.encrypt("secret", algorithm="RC4-128")
    locked = io.BytesIO()
    writer.write(locked)
    with pytest.raises(ParseError, match="password protected"):
        parse_pdf(locked.getvalue())

    with pytest.raises(ParseError, match="could not be read"):
        parse_pdf(b"%PDF-1.4 garbage")


def _docx() -> bytes:
    document = docx.Document()
    document.add_heading("Store policies", level=0)  # the "Title" style
    document.add_heading("Shipping", level=1)
    document.add_paragraph("Orders ship in 2 days.")
    document.add_heading("Returns", level=2)
    document.add_paragraph("Return within 30 days.")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Region", "Days"
    table.cell(1, 0).text, table.cell(1, 1).text = "EU", "3"
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def test_docx_headings_paragraphs_and_tables():
    chunks = chunk_blocks(parse_docx(_docx()))
    assert [(c.heading_path, c.content) for c in chunks] == [
        ("Store policies > Shipping", "Orders ship in 2 days."),
        ("Store policies > Shipping > Returns", "Return within 30 days.\n\nRegion | Days\nEU | 3"),
    ]


def test_docx_with_macros_or_damaged_is_rejected():
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(_docx())) as src, zipfile.ZipFile(out, "w") as dst:
        for item in src.infolist():
            dst.writestr(item, src.read(item))
        dst.writestr("word/vbaProject.bin", b"macro")
    with pytest.raises(ParseError, match="macros"):
        parse_docx(out.getvalue())
    with pytest.raises(ParseError, match="could not be read"):
        parse_docx(b"PK\x03\x04 not really a zip")


def test_csv_one_block_per_row():
    blocks = parse_csv(b"Plan,Price\nStarter,10\nPro,30\n")
    assert [b.text for b in blocks] == ["Plan: Starter\nPrice: 10", "Plan: Pro\nPrice: 30"]
    with pytest.raises(ParseError):
        parse_csv(b"only,a,header\n")


def test_parse_file_by_kind():
    assert parse_file("md", b"# Hi\n\nThere")[1].text == "There"
    with pytest.raises(ParseError, match="UTF-8"):
        parse_file("txt", b"\xff\xfe\x00bad")


def test_html_keeps_main_content_only():
    html = """<html><head><title>Refund policy | Acme</title></head><body>
      <nav><a href="/">Home</a> <a href="/pricing">Pricing</a></nav>
      <article><h1>Refund policy</h1>
        <p>You can ask for a refund within 30 days of purchase. Refunds go back to the
        original payment method and usually arrive within five business days.</p>
        <h2>Exceptions</h2>
        <p>Gift cards and custom orders cannot be refunded once they have been delivered to
        the customer, because they are made to order for that person.</p>
      </article>
      <footer>Copyright Acme. Cookie settings.</footer></body></html>"""
    title, blocks = parse_html(html, "https://acme.example.com/refunds")
    text = "\n".join(b.text for b in blocks)
    assert title and "Refund policy" in title
    assert "within 30 days" in text and "Gift cards" in text
    assert "Cookie settings" not in text and "Pricing" not in text


# ---------------------------------------------------------------- safe fetch


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/file",
        "file:///etc/passwd",
        "https://user:pass@example.com/",
        "https://example.com:8443/",
        "example.com/no-scheme",
    ],
)
def test_check_url_rejects_unsafe_shapes(url):
    with pytest.raises(UnsafeUrl):
        check_url(url)


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("93.184.215.14", True),
        ("2606:4700::1111", True),
        ("127.0.0.1", False),
        ("10.1.2.3", False),
        ("172.16.0.1", False),
        ("192.168.1.1", False),
        ("169.254.169.254", False),
        ("100.64.0.1", False),
        ("0.0.0.0", False),  # noqa: S104
        ("::1", False),
        ("fd00::1", False),
        ("fe80::1", False),
        ("::ffff:127.0.0.1", False),
        ("224.0.0.1", False),
    ],
)
def test_public_address_check(address, public):
    assert is_public_address(address) is public


def _resolver(mapping: dict[str, list[str]]):
    async def resolve(host: str, port: int) -> list[str]:
        return mapping[host]

    return resolve


HTML = b"<html><body><article><p>Hello</p></article></body></html>"


async def test_fetch_connects_to_the_checked_address():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200, headers={"content-type": "text/html; charset=utf-8"}, content=HTML
        )

    page = await fetch_page(
        "https://docs.example.com/help?x=1",
        resolver=_resolver({"docs.example.com": ["93.184.215.14"]}),
        transport=httpx.MockTransport(handler),
    )
    assert page.html.endswith("</html>") and page.url == "https://docs.example.com/help?x=1"
    [request] = seen
    assert request.url.host == "93.184.215.14" and request.url.query == b"x=1"
    assert request.headers["host"] == "docs.example.com"
    assert request.extensions["sni_hostname"] == "docs.example.com"


async def test_fetch_rejects_private_hosts_and_private_redirects():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://metadata.internal/latest"})

    resolver = _resolver(
        {"docs.example.com": ["93.184.215.14"], "metadata.internal": ["169.254.169.254"]}
    )
    with pytest.raises(UnsafeUrl, match="private"):
        await fetch_page(
            "https://docs.example.com/", resolver=resolver, transport=httpx.MockTransport(handler)
        )
    with pytest.raises(UnsafeUrl, match="private"):
        await fetch_page(
            "http://127.0.0.1/admin", resolver=resolver, transport=httpx.MockTransport(handler)
        )
    # A hostname with one private address among public ones is refused too.
    mixed = _resolver({"mixed.example.com": ["93.184.215.14", "10.0.0.5"]})
    with pytest.raises(UnsafeUrl):
        await fetch_page(
            "https://mixed.example.com/", resolver=mixed, transport=httpx.MockTransport(handler)
        )


async def test_fetch_limits_redirects_type_and_size():
    resolver = _resolver({"docs.example.com": ["93.184.215.14"]})

    def loop(request: httpx.Request) -> httpx.Response:
        return httpx.Response(301, headers={"location": "/again"})

    with pytest.raises(ParseError, match="too many"):
        await fetch_page(
            "https://docs.example.com/", resolver=resolver, transport=httpx.MockTransport(loop)
        )

    def pdf(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF")

    with pytest.raises(ParseError, match="Only HTML"):
        await fetch_page(
            "https://docs.example.com/", resolver=resolver, transport=httpx.MockTransport(pdf)
        )

    def huge(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, headers={"content-type": "text/html"}, content=b"<p>" + b"a" * (6 * 1024 * 1024)
        )

    with pytest.raises(ParseError, match="larger than 5 MB"):
        await fetch_page(
            "https://docs.example.com/", resolver=resolver, transport=httpx.MockTransport(huge)
        )

    def missing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, headers={"content-type": "text/html"})

    with pytest.raises(ParseError, match="HTTP 404"):
        await fetch_page(
            "https://docs.example.com/", resolver=resolver, transport=httpx.MockTransport(missing)
        )
