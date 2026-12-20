"""Knowledge sources end to end: add, ingest (in-process worker), version, edit, delete, isolate.

The embedder is the deterministic test embedder (EMBEDDING_BACKEND=hashing), so no model is
downloaded; everything else (parsing, chunking, storage, the version switch, RLS) is real.
"""

from __future__ import annotations

import io
import uuid

import docx
from sqlalchemy import text

from supportai.core.config import get_settings
from supportai.knowledge.embeddings import HashingEmbedder
from supportai.knowledge.ingest import ingest_source
from supportai.worker.context import resources

from .conftest import Session, new_client, register
from .test_orgs import invite_and_accept

API = "/api/v1/knowledge"


async def add_faq(s: Session, question: str, answer: str, visibility: str = "PUBLIC") -> dict:
    res = await s.client.post(
        f"{API}/sources/faq",
        headers=s.headers,
        json={"question": question, "answer": answer, "visibility": visibility},
    )
    assert res.status_code == 201, res.text
    return res.json()


async def add_article(s: Session, title: str, content: str) -> dict:
    res = await s.client.post(
        f"{API}/sources/article", headers=s.headers, json={"title": title, "content": content}
    )
    assert res.status_code == 201, res.text
    return res.json()


async def upload(s: Session, name: str, data: bytes, **form: str):
    return await s.client.post(
        f"{API}/sources/files", headers=s.headers, files={"file": (name, data)}, data=form
    )


async def get(s: Session, source_id: str) -> dict:
    res = await s.client.get(f"{API}/sources/{source_id}", headers=s.headers)
    assert res.status_code == 200, res.text
    return res.json()


async def chunks(s: Session, source_id: str) -> list[dict]:
    res = await s.client.get(f"{API}/sources/{source_id}/chunks", headers=s.headers)
    assert res.status_code == 200, res.text
    return res.json()


async def chunk_rows(owner_engine, source_id: str) -> list[tuple]:
    async with owner_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT source_version, visibility::text, embedding_model, "
                "vector_dims(embedding), search @@ plainto_tsquery('simple', 'refund') "
                "FROM knowledge_chunks WHERE source_id = :id ORDER BY chunk_index"
            ),
            {"id": source_id},
        )
        return [tuple(r) for r in rows]


# ---------------------------------------------------------------- adding sources


async def test_faq_is_indexed_with_embedding_and_search_vector(client, owner_engine):
    owner = await register(client, "owner@acme.example.com")
    source = await add_faq(owner, "Can I get a refund?", "Yes, within 30 days of purchase.")
    # The in-process worker has already run by the time the request returns.
    detail = await get(owner, source["id"])
    assert detail["type"] == "FAQ" and detail["status"] == "READY", detail
    assert detail["current_version"] == 1 and detail["chunk_count"] == 1
    assert detail["content"] == "Yes, within 30 days of purchase."
    assert [v["version"] for v in detail["versions"]] == [1]
    [chunk] = await chunks(owner, source["id"])
    assert chunk["content"] == "Q: Can I get a refund?\nA: Yes, within 30 days of purchase."
    assert await chunk_rows(owner_engine, source["id"]) == [
        (1, "PUBLIC", HashingEmbedder.model_name, 384, True)
    ]


async def test_article_chunks_by_heading(client):
    owner = await register(client, "owner@acme.example.com")
    source = await add_article(
        owner,
        "Shipping guide",
        "Orders ship from our warehouse.\n\n## Delivery times\n\nEU orders arrive in 3 days.\n\n"
        "## Tracking\n\nTracking links are emailed when the order ships.",
    )
    assert (await get(owner, source["id"]))["status"] == "READY"
    assert [(c["heading_path"], c["content"]) for c in await chunks(owner, source["id"])] == [
        ("Shipping guide", "Orders ship from our warehouse."),
        ("Shipping guide > Delivery times", "EU orders arrive in 3 days."),
        ("Shipping guide > Tracking", "Tracking links are emailed when the order ships."),
    ]


async def test_file_uploads_by_type(client):
    owner = await register(client, "owner@acme.example.com")

    md = await upload(owner, "faq.md", b"# Returns\n\nReturn items within 30 days.")
    assert md.status_code == 201, md.text
    assert md.json()["title"] == "faq" and md.json()["file_name"] == "faq.md"
    assert (await get(owner, md.json()["id"]))["status"] == "READY"

    document = docx.Document()
    document.add_heading("Warranty", level=1)
    document.add_paragraph("Two years on all devices.")
    out = io.BytesIO()
    document.save(out)
    word = await upload(owner, "warranty.docx", out.getvalue(), title="Warranty terms")
    assert word.status_code == 201, word.text
    assert word.json()["title"] == "Warranty terms"
    [chunk] = await chunks(owner, word.json()["id"])
    assert (chunk["heading_path"], chunk["content"]) == ("Warranty", "Two years on all devices.")

    csv = await upload(owner, "plans.csv", b"Plan,Price\nStarter,10\nPro,30\n")
    assert csv.status_code == 201
    # Small rows are grouped into one chunk; a row is never split across chunks.
    assert [c["content"] for c in await chunks(owner, csv.json()["id"])] == [
        "Plan: Starter\nPrice: 10\n\nPlan: Pro\nPrice: 30"
    ]

    # Content problems are reported on the source, not as a request error.
    broken = await upload(owner, "broken.pdf", b"%PDF-1.4 not really a pdf")
    assert broken.status_code == 201
    failed = await get(owner, broken.json()["id"])
    assert failed["status"] == "FAILED" and "could not be read" in failed["error"]

    for name, data in (
        ("image.png", b"\x89PNG\r\n\x1a\n" + b"0" * 10),
        ("notes.md", b"%PDF-1.4 a pdf renamed to .md"),
        ("script.exe", b"MZ\x90\x00binary"),
        ("sheet.xlsx", b"PK\x03\x04" + b"0" * 30),
    ):
        res = await upload(owner, name, data)
        assert res.status_code == 415, (name, res.text)
    assert (await upload(owner, "empty.txt", b"")).status_code == 422

    listed = (await client.get(f"{API}/sources", headers=owner.headers)).json()["items"]
    assert len(listed) == 4
    counts = (await client.get(f"{API}/counts", headers=owner.headers)).json()
    assert counts == {"total": 4, "ready": 3, "processing": 0, "failed": 1, "chunks": 3}
    only_failed = await client.get(f"{API}/sources?status=FAILED", headers=owner.headers)
    assert [s["file_name"] for s in only_failed.json()["items"]] == ["broken.pdf"]
    by_name = await client.get(f"{API}/sources?q=warranty", headers=owner.headers)
    assert [s["title"] for s in by_name.json()["items"]] == ["Warranty terms"]


async def test_url_sources_are_validated_and_internal_addresses_blocked(client):
    owner = await register(client, "owner@acme.example.com")
    for bad in ("ftp://example.com/x", "https://user:pw@example.com/", "https://example.com:8080/"):
        res = await client.post(f"{API}/sources/url", headers=owner.headers, json={"url": bad})
        assert res.status_code == 422, bad
        assert res.json()["code"] in ("knowledge.invalid_url", "validation_error")

    # The address is checked by the worker when it fetches: an internal one fails safely.
    res = await client.post(
        f"{API}/sources/url",
        headers=owner.headers,
        json={"url": "http://127.0.0.1/admin", "visibility": "INTERNAL"},
    )
    assert res.status_code == 201
    assert res.json()["title"] == "http://127.0.0.1/admin"
    failed = await get(owner, res.json()["id"])
    assert failed["status"] == "FAILED" and "private or internal" in failed["error"]
    assert failed["chunk_count"] == 0


async def test_web_page_ingest_uses_page_title(client, owner_engine):
    owner = await register(client, "owner@acme.example.com")
    res = await client.post(
        f"{API}/sources/url",
        headers=owner.headers,
        json={"url": "http://127.0.0.1/help"},
    )
    source_id = res.json()["id"]

    async def fake_fetch(url: str):
        from supportai.knowledge.fetch import FetchedPage

        return FetchedPage(
            url=url,
            html="<html><head><title>Help: refunds</title></head><body><article>"
            "<h1>Refunds</h1><p>Refunds are paid back to the original card within five "
            "business days of approval by our billing team.</p></article></body></html>",
        )

    status = await ingest_source(
        uuid.UUID(owner.org_id),
        uuid.UUID(source_id),
        await revision_of(owner_engine, source_id),
        res=resources(),
        settings=get_settings(),
        embedder=HashingEmbedder(),
        fetch=fake_fetch,
    )
    assert status is not None and status.value == "READY"
    detail = await get(owner, source_id)
    assert (
        detail["title"] == "Refunds"
    )  # the page heading, as trafilatura reads it and detail["chunk_count"] == 1
    assert "original card" in (await chunks(owner, source_id))[0]["content"]


# ---------------------------------------------------------------- versions and edits


async def test_edit_creates_new_version_and_unchanged_reindex_reuses_it(client, owner_engine):
    owner = await register(client, "owner@acme.example.com")
    source = await add_faq(owner, "Do you ship abroad?", "Only within the EU.")

    unchanged = await client.post(f"{API}/sources/{source['id']}/reingest", headers=owner.headers)
    assert unchanged.status_code == 200
    detail = await get(owner, source["id"])
    assert detail["status"] == "READY" and detail["current_version"] == 1  # no re-embedding

    res = await client.patch(
        f"{API}/sources/{source['id']}",
        headers=owner.headers,
        json={"content": "Yes, to the EU, the UK and the US."},
    )
    assert res.status_code == 200, res.text
    detail = await get(owner, source["id"])
    assert detail["current_version"] == 2 and detail["content"].startswith("Yes")
    assert [v["version"] for v in detail["versions"]] == [2, 1]
    # Old chunks are gone; only the new version is searchable.
    rows = await chunk_rows(owner_engine, source["id"])
    assert [r[0] for r in rows] == [2]
    assert "the UK" in (await chunks(owner, source["id"]))[0]["content"]

    # Visibility changes apply to the existing chunks at once, without re-indexing.
    res = await client.patch(
        f"{API}/sources/{source['id']}", headers=owner.headers, json={"visibility": "INTERNAL"}
    )
    assert res.json()["visibility"] == "INTERNAL" and res.json()["current_version"] == 2
    assert [r[1] for r in await chunk_rows(owner_engine, source["id"])] == ["INTERNAL"]

    # Files and pages are not editable as text.
    md = await upload(owner, "a.md", b"Some text")
    res = await client.patch(
        f"{API}/sources/{md.json()['id']}", headers=owner.headers, json={"content": "new"}
    )
    assert res.status_code == 422 and res.json()["code"] == "knowledge.not_editable"


async def test_stale_job_does_not_overwrite_newer_content(client):
    owner = await register(client, "owner@acme.example.com")
    source = await add_faq(owner, "Opening hours?", "9 to 5.")
    await client.patch(
        f"{API}/sources/{source['id']}", headers=owner.headers, json={"content": "8 to 6."}
    )
    # A job for revision 1 that runs late is skipped.
    status = await ingest_source(
        uuid.UUID(owner.org_id),
        uuid.UUID(source["id"]),
        1,
        res=resources(),
        settings=get_settings(),
        embedder=HashingEmbedder(),
    )
    assert status is None
    assert "8 to 6." in (await chunks(owner, source["id"]))[0]["content"]


async def test_embedding_failure_keeps_the_previous_version_searchable(client, owner_engine):
    owner = await register(client, "owner@acme.example.com")
    source = await add_faq(owner, "Phone support?", "Yes, on weekdays.")
    # New content is requested (as an edit would), and the embedder fails on it.
    async with owner_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE knowledge_sources SET content = 'No.', revision = revision + 1 "
                "WHERE id = :id"
            ),
            {"id": source["id"]},
        )

    class Broken(HashingEmbedder):
        async def embed_documents(self, texts):
            raise RuntimeError("model crashed")

    status = await ingest_source(
        uuid.UUID(owner.org_id),
        uuid.UUID(source["id"]),
        await revision_of(owner_engine, source["id"]),
        res=resources(),
        settings=get_settings(),
        embedder=Broken(),
    )
    assert status is not None and status.value == "FAILED"
    failed = await get(owner, source["id"])
    assert failed["error"].startswith("Embedding failed") and failed["current_version"] == 1
    assert "weekdays" in (await chunks(owner, source["id"]))[0]["content"]

    # Re-indexing once the problem is gone publishes the new content.
    res = await client.post(f"{API}/sources/{source['id']}/reingest", headers=owner.headers)
    assert res.status_code == 200
    fixed = await get(owner, source["id"])
    assert fixed["status"] == "READY" and fixed["current_version"] == 2 and fixed["error"] is None


async def revision_of(owner_engine, source_id: str) -> int:
    async with owner_engine.connect() as conn:
        return (
            await conn.execute(
                text("SELECT revision FROM knowledge_sources WHERE id = :id"), {"id": source_id}
            )
        ).scalar_one()


# ---------------------------------------------------------------- delete, permissions, isolation


async def test_delete_removes_chunks_and_file(client, owner_engine):
    owner = await register(client, "owner@acme.example.com")
    res = await upload(owner, "guide.txt", b"Plain text guide about refunds.")
    source_id = res.json()["id"]
    async with owner_engine.connect() as conn:
        key = (
            await conn.execute(
                text("SELECT file_storage_key FROM knowledge_sources WHERE id = :id"),
                {"id": source_id},
            )
        ).scalar_one()
    path = resources().storage.path_for(key)
    assert path.is_file() and len(await chunk_rows(owner_engine, source_id)) == 1

    assert (
        await client.delete(f"{API}/sources/{source_id}", headers=owner.headers)
    ).status_code == 204
    assert (
        await client.get(f"{API}/sources/{source_id}", headers=owner.headers)
    ).status_code == 404
    assert await chunk_rows(owner_engine, source_id) == []
    assert not path.exists()
    assert (await client.get(f"{API}/sources", headers=owner.headers)).json()["items"] == []
    audit = (await client.get("/api/v1/audit", headers=owner.headers)).json()["items"]
    assert {"knowledge.created", "knowledge.deleted"} <= {a["action"] for a in audit}


async def test_agents_can_read_but_not_change_the_knowledge_base(client, app):
    owner = await register(client, "owner@acme.example.com")
    source = await add_faq(owner, "Do you have an API?", "Yes, a REST API.")
    agent = await invite_and_accept(owner, app, "agent@acme.example.com")
    assert (await agent.client.get(f"{API}/sources", headers=agent.headers)).status_code == 200
    assert len(await chunks(agent, source["id"])) == 1
    for method, path, kwargs in (
        ("post", "/sources/faq", {"json": {"question": "Why?", "answer": "Because."}}),
        ("patch", f"/sources/{source['id']}", {"json": {"title": "Changed"}}),
        ("post", f"/sources/{source['id']}/reingest", {}),
        ("delete", f"/sources/{source['id']}", {}),
    ):
        res = await getattr(agent.client, method)(f"{API}{path}", headers=agent.headers, **kwargs)
        assert res.status_code == 403, (method, path)


async def test_sources_and_chunks_are_isolated_between_workspaces(client, app, owner_engine):
    acme = await register(client, "owner@acme.example.com")
    source = await add_faq(acme, "Secret pricing?", "Ask sales.")
    other = await register(
        new_client(app),
        "owner@globex.example.com",
        org="Globex",
    )
    for path in (f"/sources/{source['id']}", f"/sources/{source['id']}/chunks"):
        assert (await other.client.get(f"{API}{path}", headers=other.headers)).status_code == 404
    res = await other.client.delete(f"{API}/sources/{source['id']}", headers=other.headers)
    assert res.status_code == 404
    assert (await other.client.get(f"{API}/sources", headers=other.headers)).json()["items"] == []

    # Row-level security: with Globex's context, Acme's chunks are invisible even unfiltered.
    async with resources().db.sessionmaker() as db:
        from supportai.core.db import set_context

        await set_context(db, org_id=uuid.UUID(other.org_id))
        assert (await db.execute(text("SELECT count(*) FROM knowledge_chunks"))).scalar_one() == 0
        await set_context(db, org_id=uuid.UUID(acme.org_id))
        assert (await db.execute(text("SELECT count(*) FROM knowledge_chunks"))).scalar_one() == 1
