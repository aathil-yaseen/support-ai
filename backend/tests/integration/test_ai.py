"""AI features: triage, summaries, similar tickets and cited reply drafts.

OpenAI is replaced by a scripted stand-in that returns real SDK response types, so the code
that reads responses (status, refusals, structured output, citations, usage) runs unchanged.
The real API is never called in tests.
"""

from __future__ import annotations

import re
from typing import Any

import pytest
from sqlalchemy import text

from supportai.ai.schemas import DraftOutput, TriageOutput
from supportai.core.config import get_settings

from .conftest import Session, register
from .openai_stub import refusal, response, structured
from .openai_stub import text as reply_text
from .test_knowledge_search import add_faq
from .test_portal import signup, slug_of

API = "/api/v1"


def triage_output(**overrides: Any) -> TriageOutput:
    values: dict[str, Any] = {
        "priority": "HIGH",
        "sentiment": "NEGATIVE",
        "intent": "Login Problem",
        "language": "en",
        "summary": "Customer cannot log in after resetting the password twice.",
        "urgency_signals": [],
        "suggested_tags": ["login", "Password"],
        "confidence": "high",
    }
    return TriageOutput(**(values | overrides))


async def staff_ticket(owner: Session, subject: str, body: str) -> dict:
    res = await owner.client.post(
        f"{API}/tickets",
        headers=owner.headers,
        json={
            "customer": {"email": "jane@customer.example.com", "name": "Jane Customer"},
            "subject": subject,
            "body": body,
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


async def runs(owner_engine) -> list[dict]:
    async with owner_engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT feature, status, model, input_tokens, cost_usd, error_code FROM ai_runs")
        )
        return [dict(r._mapping) for r in rows]


# ------------------------------------------------------------------------------ no AI key


async def test_without_api_key_ai_is_off_but_similar_tickets_work(client, owner_engine):
    owner = await register(client, "owner@acme.example.com")
    first = await staff_ticket(
        owner, "Cannot log in", "I reset my password and still cannot log in."
    )
    second = await staff_ticket(owner, "Login fails", "I cannot log in after a password reset.")
    await staff_ticket(owner, "Invoice address", "Please change the address on my invoices.")
    url = f"{API}/tickets/{second['id']}/ai"

    ai = (await client.get(url, headers=owner.headers)).json()
    assert ai == {"configured": False, "triage": None, "triaged_at": None, "summary": None}

    similar = (await client.get(f"{url}/similar", headers=owner.headers)).json()
    assert [s["number"] for s in similar] == [first["number"]]
    assert similar[0]["same_customer"] is True

    for path in ("/draft", "/summary"):
        res = await client.post(f"{url}{path}", headers=owner.headers, json={})
        assert res.status_code == 503 and res.json()["code"] == "ai.not_configured"
    assert await runs(owner_engine) == []


# ---------------------------------------------------------------------------------- triage


async def test_portal_ticket_is_triaged_and_priority_applied(client, app, llm, owner_engine):
    owner = await register(client, "owner@acme.example.com")
    maria = await signup(app, slug_of(owner), "maria@customer.example.com")
    llm.replies.append(structured(triage_output(urgency_signals=["security", "security"])))

    res = await maria.client.post(
        maria.url("/tickets"),
        headers=maria.headers,
        json={"subject": "Someone logged in to my account", "body": "I see logins from abroad."},
    )
    assert res.status_code == 201, res.text
    number = res.json()["number"]
    ticket = (await client.get(f"{API}/tickets/by-number/{number}", headers=owner.headers)).json()

    # The request sent to OpenAI: structured output, low effort, nothing stored there.
    request = llm.requests[0]
    assert request["text_format"] is TriageOutput
    assert request["reasoning"] == {"effort": "low"} and request["store"] is False
    assert request["model"] == "gpt-6.2-sol"
    assert "logins from abroad" in request["input"][0]["content"]

    ai = (await client.get(f"{API}/tickets/{ticket['id']}/ai", headers=owner.headers)).json()
    triage = ai["triage"]
    assert triage["intent"] == "login_problem"
    assert triage["urgency_signals"] == ["security"]
    assert triage["suggested_tags"] == ["login", "password"]
    assert triage["applied"] == {"priority": "HIGH"}
    assert ticket["priority"] == "HIGH"

    events = (
        await client.get(f"{API}/tickets/{ticket['id']}/events", headers=owner.headers)
    ).json()
    change = next(e for e in events if e["type"] == "priority_changed")
    assert change["actor_type"] == "AI" and change["data"]["reason"] == "ai_triage"

    [run] = await runs(owner_engine)
    assert run["feature"] == "TRIAGE" and run["status"] == "SUCCESS"
    # gpt-6.2-sol: 1200 input tokens at $2/M plus 300 output at $10/M.
    assert run["input_tokens"] == 1200 and float(run["cost_usd"]) == pytest.approx(0.0054)
    assert run["model"] == "gpt-6.2-sol"


async def test_triage_never_overrides_people(client, llm):
    owner = await register(client, "owner@acme.example.com")
    llm.replies.append(structured(triage_output(priority="CRITICAL")))
    # An agent opened it: the priority they chose stays.
    ticket = await staff_ticket(owner, "Cannot log in", "Locked out.")
    assert ticket["priority"] == "MEDIUM"
    ai = (await client.get(f"{API}/tickets/{ticket['id']}/ai", headers=owner.headers)).json()
    assert ai["triage"]["priority"] == "CRITICAL" and ai["triage"]["applied"] == {}


async def test_refusal_and_api_errors_are_recorded_not_applied(client, app, llm, owner_engine):
    import httpx2
    import openai

    owner = await register(client, "owner@acme.example.com")
    maria = await signup(app, slug_of(owner), "maria@customer.example.com")
    llm.replies.append(refusal())
    res = await maria.client.post(
        maria.url("/tickets"), headers=maria.headers, json={"subject": "Help", "body": "..."}
    )
    assert res.status_code == 201  # the ticket is created whatever the AI does
    ticket_id = res.json()["id"]

    request = httpx2.Request("POST", "https://api.openai.com/v1/responses")
    llm.replies.append(
        openai.InternalServerError(
            "overloaded", response=httpx2.Response(503, request=request), body=None
        )
    )
    res = await client.post(f"{API}/tickets/{ticket_id}/ai/triage", headers=owner.headers)
    assert res.status_code == 502 and res.json()["code"] == "ai.error"

    ai = (await client.get(f"{API}/tickets/{ticket_id}/ai", headers=owner.headers)).json()
    assert ai["triage"] is None
    statuses = sorted((r["status"], r["error_code"]) for r in await runs(owner_engine))
    assert statuses == [("ERROR", "http_503"), ("REFUSAL", "refusal")]


async def test_cut_off_and_malformed_replies_are_not_used(client, llm, owner_engine):
    owner = await register(client, "owner@acme.example.com")
    llm.replies.append(structured(triage_output()))
    ticket = await staff_ticket(owner, "Cannot log in", "Locked out.")
    url = f"{API}/tickets/{ticket['id']}/ai"

    llm.replies.append(response([], status="incomplete", incomplete="max_output_tokens"))
    res = await client.post(f"{url}/summary", headers=owner.headers)
    assert res.status_code == 502 and res.json()["code"] == "ai.truncated"

    llm.replies.append(reply_text("not json"))  # structured output that does not parse
    res = await client.post(f"{url}/triage", headers=owner.headers)
    assert res.status_code == 502 and res.json()["code"] == "ai.invalid_output"

    statuses = sorted(r["status"] for r in await runs(owner_engine))
    assert statuses == ["INVALID_OUTPUT", "SUCCESS", "TRUNCATED"]


async def test_daily_budget_stops_ai_calls(client, llm, monkeypatch):
    owner = await register(client, "owner@acme.example.com")
    monkeypatch.setattr(get_settings(), "ai_daily_token_budget", 1000)
    llm.replies.append(structured(triage_output()))
    ticket = await staff_ticket(owner, "Cannot log in", "Locked out.")  # uses 1500 tokens
    res = await client.post(f"{API}/tickets/{ticket['id']}/ai/summary", headers=owner.headers)
    assert res.status_code == 429 and res.json()["code"] == "ai.budget_exceeded"


# --------------------------------------------------------------------------------- summary


async def test_summary_is_stored_and_marked_outdated(client, llm):
    owner = await register(client, "owner@acme.example.com")
    llm.replies.append(structured(triage_output()))
    ticket = await staff_ticket(owner, "Cannot log in", "I reset my password twice.")
    await client.post(
        f"{API}/tickets/{ticket['id']}/messages",
        headers=owner.headers,
        json={"body": "Checked the auth logs: account locked.", "visibility": "INTERNAL"},
    )
    llm.replies.append(reply_text("Jane cannot log in. Locked."))
    url = f"{API}/tickets/{ticket['id']}/ai"

    res = await client.post(f"{url}/summary", headers=owner.headers)
    assert res.status_code == 200, res.text
    assert res.json()["text"] == "Jane cannot log in. Locked."
    sent = llm.requests[-1]["input"][0]["content"]
    assert "[Internal note (staff only)" in sent and "I reset my password twice." in sent

    await client.post(
        f"{API}/tickets/{ticket['id']}/messages",
        headers=owner.headers,
        json={"body": "I unlocked the account."},
    )
    summary = (await client.get(url, headers=owner.headers)).json()["summary"]
    assert summary["text"] == "Jane cannot log in. Locked." and summary["outdated"] is True


# ----------------------------------------------------------------------------------- draft


async def test_draft_cites_knowledge_passages(client, llm, owner_engine):
    owner = await register(client, "owner@acme.example.com")
    await add_faq(owner, "Can I get a refund?", "Yes, refunds are possible within 30 days.")
    await add_faq(
        owner,
        "Can I get a refund approved without a manager?",
        "Agents may approve a refund up to 200 EUR without a manager.",
        visibility="INTERNAL",
    )
    llm.replies.append(structured(triage_output()))
    ticket = await staff_ticket(owner, "Refund", "Can I get a refund for my order from last week?")
    url = f"{API}/tickets/{ticket['id']}/ai/draft"

    def answer(request: dict[str, Any]) -> Any:
        assert request["text_format"] is DraftOutput
        sent = request["input"][0]["content"]
        assert "shorter please" in sent
        # Passages are numbered; the internal one is marked for the agent only.
        numbers = re.findall(r'<passage number="(\d)" title="([^"]+)"( internal="true")?', sent)
        refund = next(int(n) for n, title, _ in numbers if title == "Can I get a refund?")
        assert any(internal for _, _, internal in numbers)
        return structured(
            {
                "segments": [
                    {"text": "Hi Jane,\n\n", "sources": []},
                    # 9 was never sent: it is dropped, not shown as a source.
                    {"text": "Yes, you can get a refund within 30 days.", "sources": [refund, 9]},
                    {"text": " [Agent: confirm the order date]", "sources": []},
                ]
            }
        )

    llm.replies.append(answer)

    res = await client.post(url, headers=owner.headers, json={"instruction": "shorter please"})
    assert res.status_code == 200, res.text
    draft = res.json()
    assert draft["text"].startswith("Hi Jane,") and "[Agent:" in draft["text"]
    assert draft["warnings"] == ["needs_input"]
    cited = next(s for s in draft["segments"] if s["sources"])
    source = next(s for s in draft["sources"] if s["index"] == cited["sources"][0])
    assert source["title"] == "Can I get a refund?" and source["visibility"] == "PUBLIC"
    assert cited["sources"] == [cited["sources"][0]]
    assert llm.requests[-1]["reasoning"] == {"effort": "medium"}

    draft_run = [r for r in await runs(owner_engine) if r["feature"] == "DRAFT"]
    assert len(draft_run) == 1 and draft_run[0]["status"] == "SUCCESS"


async def test_draft_without_matching_knowledge_warns(client, llm):
    owner = await register(client, "owner@acme.example.com")
    llm.replies.append(structured(triage_output()))
    ticket = await staff_ticket(owner, "Office dog", "What is the name of your office dog?")
    llm.replies.append(structured({"segments": [{"text": "Hi, thanks!", "sources": []}]}))
    res = await client.post(
        f"{API}/tickets/{ticket['id']}/ai/draft", headers=owner.headers, json={}
    )
    assert res.status_code == 200, res.text
    assert res.json()["warnings"] == ["no_sources"] and res.json()["sources"] == []
    sent = llm.requests[-1]["input"][0]["content"]
    assert "<passages>" not in sent and "No knowledge base passages matched" in sent


async def test_ai_routes_need_ticket_permissions(client, app):
    owner = await register(client, "owner@acme.example.com")
    ticket = await staff_ticket(owner, "Cannot log in", "Locked out.")
    maria = await signup(app, slug_of(owner), "maria@customer.example.com")
    # A customer's portal token is not a staff token.
    res = await maria.client.get(f"{API}/tickets/{ticket['id']}/ai", headers=maria.headers)
    assert res.status_code == 401
    other = await register(client, "other@globex.example.com")
    res = await client.get(f"{API}/tickets/{ticket['id']}/ai/similar", headers=other.headers)
    assert res.status_code == 404
