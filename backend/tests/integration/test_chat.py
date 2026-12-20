"""The customer chat assistant: tool loop, citations, handoff, isolation and staff review.

OpenAI is the scripted stand-in from test_ai, returning real SDK response types.
"""

from __future__ import annotations

import re
from typing import Any

import httpx2
import openai

from .conftest import Session, register
from .openai_stub import REASONING, call, calls, structured
from .test_ai import API, staff_ticket
from .test_knowledge import add_faq
from .test_orgs import invite_and_accept
from .test_portal import Customer, signup, slug_of


def tool_use(name: str, args: dict[str, Any], call_id: str = "call_1") -> Any:
    return calls(call(name, args, call_id))


def answer_with(*segments: tuple[str, list[str]]) -> Any:
    return structured({"segments": [{"text": t, "sources": s} for t, s in segments]})


def tool_results(request: dict[str, Any]) -> list[dict[str, Any]]:
    """The tool outputs sent at the end of the request, after the model's function calls."""
    results = []
    for item in reversed(request["input"]):
        if item.get("type") != "function_call_output":
            break
        results.insert(0, item)
    return results


async def start_chat(maria: Customer) -> str:
    res = await maria.client.post(maria.url("/conversations"), headers=maria.headers)
    assert res.status_code == 201, res.text
    return res.json()["id"]


async def ask(maria: Customer, conversation: str, text: str):
    return await maria.client.post(
        maria.url(f"/conversations/{conversation}/messages"),
        headers=maria.headers,
        json={"text": text},
    )


async def setup(client, app) -> tuple[Session, Customer]:
    owner = await register(client, "owner@acme.example.com")
    await add_faq(owner, "How long do refunds take?", "Refunds reach your card in 5 days.")
    await add_faq(
        owner,
        "How long do refunds take for agents to approve?",
        "Agents may approve refunds up to 200 EUR.",
        visibility="INTERNAL",
    )
    maria = await signup(app, slug_of(owner), "maria@customer.example.com")
    return owner, maria


async def test_without_key_chat_is_off_but_handoff_works(client, app):
    owner = await register(client, "owner@acme.example.com")
    maria = await signup(app, slug_of(owner), "maria@customer.example.com")
    info = (await maria.client.get(maria.url(""))).json()
    assert info["chat_enabled"] is False

    conversation = await start_chat(maria)
    res = await ask(maria, conversation, "Hello?")
    assert res.status_code == 503 and res.json()["code"] == "ai.not_configured"

    res = await maria.client.post(
        maria.url(f"/conversations/{conversation}/handoff"), headers=maria.headers
    )
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "HANDED_OFF" and res.json()["ticket_number"] == 1
    res = await ask(maria, conversation, "Still there?")
    assert res.status_code == 409 and res.json()["code"] == "chat.ended"


async def test_answer_from_public_articles_with_citations(client, app, llm, owner_engine):
    owner, maria = await setup(client, app)
    conversation = await start_chat(maria)

    def answer(request: dict[str, Any]) -> Any:
        [result] = tool_results(request)
        assert result["call_id"] == "call_1"
        passages = re.findall(r'<passage id="(kb://[^"]+)" title="([^"]+)">', result["output"])
        # The internal article is never sent to the customer's assistant.
        assert [title for _, title in passages] == ["How long do refunds take?"]
        # The model's output is replayed exactly as returned, reasoning item included.
        replayed = request["input"][-2]
        assert replayed["type"] == "function_call" and request["input"][-3] == REASONING
        return answer_with(
            ("Refunds reach your card ", []),
            ("within 5 days.", [passages[0][0], "kb://made-up"]),  # unknown ids are dropped
        )

    llm.replies += [tool_use("search_knowledge", {"query": "how long do refunds take"}), answer]
    res = await ask(maria, conversation, "How long does a refund take?")
    assert res.status_code == 200, res.text
    chat = res.json()
    assert [m["role"] for m in chat["messages"]] == ["USER", "ASSISTANT"]
    reply = chat["messages"][1]
    assert reply["text"] == "Refunds reach your card within 5 days."
    assert reply["segments"][1]["sources"] == [1]
    assert reply["sources"][0]["title"] == "How long do refunds take?"

    first = llm.requests[0]
    assert all(t["type"] == "function" for t in first["tools"])
    assert [t["name"] for t in first["tools"]] == [
        "search_knowledge",
        "list_my_tickets",
        "get_ticket_status",
        "escalate_to_human",
    ]
    assert all(t["strict"] for t in first["tools"])
    assert "Acme" in first["instructions"] and first["store"] is False

    # A follow-up replays the whole history, tool calls included.
    llm.replies.append(answer_with(("You're welcome!", [])))
    res = await ask(maria, conversation, "Thanks")
    # user, reasoning, function call, tool output, reasoning, answer, user
    assert len(llm.requests[-1]["input"]) == 7
    assert len(res.json()["messages"]) == 4

    res = await maria.client.post(
        maria.url(f"/conversations/{conversation}/resolved"), headers=maria.headers
    )
    assert res.json()["status"] == "CLOSED" and res.json()["resolved_by_ai"] is True

    # Staff can review it, with the tools the assistant used.
    listed = (await client.get(f"{API}/conversations", headers=owner.headers)).json()
    assert listed[0]["first_message"] == "How long does a refund take?"
    assert listed[0]["message_count"] == 4 and listed[0]["customer_email"]
    transcript = (
        await client.get(f"{API}/conversations/{conversation}", headers=owner.headers)
    ).json()
    assert transcript["messages"][1]["tools_used"] == ["search_knowledge"]

    usage = (await client.get(f"{API}/ai/usage", headers=owner.headers)).json()
    [chat_row] = [r for r in usage["by_feature"] if r["feature"] == "CHAT"]
    assert chat_row["runs"] == 3 and chat_row["failed"] == 0
    assert usage["chats"] == 1 and usage["chats_resolved_by_ai"] == 1


async def test_ticket_tools_only_reach_the_customers_own_tickets(client, app, llm):
    owner, maria = await setup(client, app)
    other = await staff_ticket(owner, "Someone else's invoice", "Private details.")
    res = await maria.client.post(
        maria.url("/tickets"), headers=maria.headers, json={"subject": "Mine", "body": "Help"}
    )
    mine = res.json()["number"]
    conversation = await start_chat(maria)

    def check(request: dict[str, Any]) -> Any:
        texts = [r["output"] for r in tool_results(request)]
        assert texts[0].startswith(f"#{mine}: Mine") and "Someone else" not in texts[0]
        assert texts[1] == f"The customer has no request #{other['number']}."
        return answer_with(("You have one request.", []))

    llm.replies += [
        calls(
            call("list_my_tickets", {}, "t1"),
            call("get_ticket_status", {"ticket_number": other["number"]}, "t2"),
        ),
        check,
    ]
    res = await ask(maria, conversation, "What are my requests? Also show ticket #1.")
    assert res.status_code == 200, res.text


async def test_escalation_opens_a_ticket_with_the_transcript(client, app, llm):
    owner, maria = await setup(client, app)
    conversation = await start_chat(maria)
    llm.replies.append(
        tool_use(
            "escalate_to_human",
            {"subject": "Wants a refund exception", "summary": "Refund after 40 days."},
        )
    )
    llm.replies.append(answer_with(("Triage", [])))  # triage of the new ticket: not usable
    res = await ask(maria, conversation, "I want to talk to a person about my refund")
    assert res.status_code == 200, res.text
    chat = res.json()
    assert chat["status"] == "HANDED_OFF"
    assert f"request #{chat['ticket_number']}" in chat["messages"][-1]["text"]

    ticket = (
        await client.get(f"{API}/tickets/by-number/{chat['ticket_number']}", headers=owner.headers)
    ).json()
    assert ticket["subject"] == "Wants a refund exception" and ticket["channel"] == "PORTAL"
    messages = (
        await client.get(f"{API}/tickets/{ticket['id']}/messages", headers=owner.headers)
    ).json()
    body = messages["items"][0]["body"] if isinstance(messages, dict) else messages[0]["body"]
    assert "Refund after 40 days." in body
    assert "Customer: I want to talk to a person about my refund" in body


async def test_failed_call_leaves_the_chat_unchanged(client, app, llm):
    _, maria = await setup(client, app)
    conversation = await start_chat(maria)
    request = httpx2.Request("POST", "https://api.openai.com/v1/responses")
    llm.replies += [
        tool_use("search_knowledge", {"query": "refund"}),
        openai.APIConnectionError(request=request),
    ]
    res = await ask(maria, conversation, "Refund?")
    assert res.status_code == 502 and res.json()["code"] == "ai.error"
    chat = (
        await maria.client.get(maria.url(f"/conversations/{conversation}"), headers=maria.headers)
    ).json()
    assert chat["messages"] == []


async def test_chats_are_private(client, app, llm):
    owner, maria = await setup(client, app)
    conversation = await start_chat(maria)
    lucas = await signup(app, slug_of(owner), "lucas@customer.example.com", name="Lucas")
    res = await lucas.client.get(lucas.url(f"/conversations/{conversation}"), headers=lucas.headers)
    assert res.status_code == 404
    assert (await lucas.client.get(lucas.url("/conversations"), headers=lucas.headers)).json() == []

    globex = await register(client, "owner@globex.example.com")
    res = await client.get(f"{API}/conversations/{conversation}", headers=globex.headers)
    assert res.status_code == 404
    agent = await invite_and_accept(owner, app, "agent@acme.example.com")
    assert (await client.get(f"{API}/ai/usage", headers=agent.headers)).status_code == 403
    assert (await client.get(f"{API}/conversations", headers=agent.headers)).status_code == 200
