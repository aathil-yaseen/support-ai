"""Fill a fresh SupportAI install with a demo workspace, using only the public HTTP API.

Everything goes through the same endpoints the app uses: sign-up, invitations, portal sign-up,
knowledge articles, tickets, replies, ratings. Links that arrive by email (invitation, email
check) are read from the development mail inbox:

    # Docker stack (Mailpit on :8025)
    uv run python scripts/seed_demo.py --api http://localhost:8000 --mailpit http://localhost:8025

    # The end-to-end test server (scripts/e2e_server.py) exposes its captured emails instead
    uv run python scripts/seed_demo.py --api http://localhost:8020 --e2e-inbox

The password for every demo account comes from DEMO_PASSWORD (or --password); if neither is set,
a random one is generated. Accounts and the password are written to var/demo-accounts.txt.
Everything happens "now": the API has no way to backdate, so the demo shows one day of activity.
"""

from __future__ import annotations

import argparse
import os
import re
import secrets
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

API = "/api/v1"
OUT = Path(__file__).resolve().parents[1] / "var" / "demo-accounts.txt"

ORG = "Lumen Cloud"
OWNER = ("Dana Owner", "owner@lumen.example.com")
AGENTS = [("Sam Agent", "sam@lumen.example.com"), ("Priya Agent", "priya@lumen.example.com")]
CUSTOMERS = [
    ("Maria Lopez", "maria@customer.example.com"),
    ("Kenji Sato", "kenji@customer.example.com"),
    ("Amara Okafor", "amara@customer.example.com"),
]

ARTICLES = [
    (
        "Resetting your password",
        "If you forgot your password, open the sign-in page and choose **Forgot password**. "
        "We email a reset link that works for one hour. Links can only be used once. If the "
        "email does not arrive within five minutes, check your spam folder, then ask us for help.",
    ),
    (
        "Refunds and duplicate charges",
        "Duplicate charges are refunded in full. Refunds go back to the original card and "
        "appear within 5 to 10 business days, depending on your bank. Annual plans can be "
        "refunded within 30 days of purchase. Monthly plans are not refunded for partial months, "
        "but you keep access until the end of the paid month.",
    ),
    (
        "Storage limits by plan",
        "The Starter plan includes 100 GB, Team includes 2 TB shared across the workspace, and "
        "Business includes 10 TB. When you reach the limit, uploads pause but existing files "
        "stay available. You can upgrade at any time from Billing; the extra storage is "
        "available immediately.",
    ),
    (
        "Sharing files with people outside your team",
        "Open a file or folder and choose **Share link**. Links can be set to expire, require a "
        "password, or allow view-only access. Admins can turn off external links for the whole "
        "workspace under Settings, Security.",
    ),
]
FAQS = [
    (
        "How do I cancel my subscription?",
        "Go to Billing and choose Cancel plan. Your files stay available until the end of the "
        "paid period, then the workspace becomes read-only for 30 days before deletion.",
    ),
    (
        "Do you support two-factor authentication?",
        "Yes. Each person can turn on two-factor authentication under Profile, Security, using "
        "any authenticator app. Admins can require it for the whole workspace.",
    ),
]
INTERNAL = (
    "Escalation: refunds over $500",
    "Refunds above $500 need approval from the billing lead before they are issued. Add the tag "
    "billing-approval and assign the ticket to Dana.",
)

# customer index, subject, body, then what happens: (actor, action, text)
STORIES: list[tuple[int, str, str, list[tuple[str, str, str]]]] = [
    (
        0,
        "Charged twice for March",
        "Hi, I see two charges of $49 on my card for March. Can you refund one?",
        [
            ("sam", "note", "Confirmed in billing: two charges, the second is a retry bug."),
            (
                "sam",
                "resolve",
                "Sorry about that! I refunded the second charge. It shows "
                "in 5 to 10 business days.",
            ),
            ("customer", "rate", "5|Fast and friendly, thanks!"),
        ],
    ),
    (
        1,
        "Cannot upload files larger than 2 GB",
        "Uploads of large video files stop at 99% and then fail. Smaller files work fine.",
        [
            (
                "priya",
                "reply",
                "Thanks Kenji. Which browser are you using? Large uploads work "
                "best in the desktop app, which resumes interrupted uploads.",
            ),
            ("customer", "reply", "Chrome on Windows. I'll try the desktop app."),
        ],
    ),
    (
        2,
        "How do I share a folder with a contractor?",
        "We work with an outside designer. What is the safest way to give them access to one "
        "folder only?",
        [
            (
                "sam",
                "resolve",
                "Open the folder, choose Share link, and set it to view-only "
                "with an expiry date. They won't see anything else in your workspace.",
            ),
            ("customer", "rate", "4|"),
        ],
    ),
    (
        0,
        "Workspace is read-only after upgrading",
        "We upgraded to Business an hour ago but the workspace still says read-only. Our team "
        "can't save anything. This is urgent.",
        [("priya", "note", "Upgrade webhook failed. Asked engineering to replay it.")],
    ),
    (
        1,
        "Password reset email never arrives",
        "I asked for a reset link three times today and nothing arrived, not even in spam.",
        [
            (
                "sam",
                "resolve",
                "Your address had bounced earlier, so our mail provider paused "
                "it. I cleared that; please request a new link now.",
            ),
            ("customer", "rate", "3|Worked, but took a while."),
            ("customer", "reply", "Actually the new link says it has expired already."),
        ],
    ),
    (
        2,
        "Invoice needs our VAT number",
        "Could you add our VAT number to last month's invoice? It is GB123456789.",
        [],
    ),
    (
        0,
        "Feature request: folder colours",
        "It would help a lot if we could colour-code folders by project.",
        [("priya", "resolve", "Great idea, I've passed it to our product team. Thank you!")],
    ),
]


@dataclass
class Staff:
    name: str
    token: str
    member_id: str = ""

    @property
    def h(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}


class Inbox:
    """Finds the newest email to an address and returns its plain text."""

    def __init__(self, http: httpx.Client, mailpit: str | None, e2e_api: str | None) -> None:
        self.http, self.mailpit, self.e2e_api = http, mailpit, e2e_api

    def _latest(self, to: str) -> str | None:
        if self.e2e_api:
            res = self.http.get(f"{self.e2e_api}/__e2e/emails", params={"to": to})
            res.raise_for_status()
            items = res.json()
            return items[-1]["text"] if items else None
        res = self.http.get(f"{self.mailpit}/api/v1/search", params={"query": f'to:"{to}"'})
        res.raise_for_status()
        messages = res.json().get("messages") or []
        if not messages:
            return None
        msg = self.http.get(f"{self.mailpit}/api/v1/message/{messages[0]['ID']}")
        msg.raise_for_status()
        return msg.json()["Text"]

    def link(self, to: str, pattern: str, timeout: float = 30) -> str:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            text = self._latest(to)
            if text and (m := re.search(pattern, text)):
                return m.group(1)
            time.sleep(0.5)
        sys.exit(f"No email with {pattern!r} reached {to} within {timeout:.0f}s.")


def ok(res: httpx.Response, *codes: int) -> Any:
    if res.status_code not in (codes or (200, 201)):
        sys.exit(f"{res.request.method} {res.request.url.path} -> {res.status_code}: {res.text}")
    return res.json() if res.content else None


def seed(api: str, inbox: Inbox, password: str) -> list[str]:
    http = inbox.http
    res = http.post(
        f"{api}{API}/auth/register",
        json={
            "name": OWNER[0],
            "email": OWNER[1],
            "password": password,
            "organization_name": ORG,
        },
    )
    if res.status_code == 409:
        sys.exit(f"{OWNER[1]} already exists: this database is already seeded.")
    body = ok(res, 201)
    owner = Staff(OWNER[0], body["access_token"])
    slug = body["organization"]["slug"]
    print(f"workspace {ORG!r} (portal /portal/{slug})")

    staff = {"dana": owner}
    for name, email in AGENTS:
        ok(
            http.post(
                f"{api}{API}/org/invitations",
                headers=owner.h,
                json={"email": email, "role": "AGENT"},
            ),
            201,
        )
        token = inbox.link(email, r"/invite/([\w-]+)")
        accepted = ok(
            http.post(
                f"{api}{API}/auth/invitations/accept",
                json={"token": token, "password": password, "name": name},
            )
        )
        staff[name.split()[0].lower()] = Staff(name, accepted["access_token"])
    for member in ok(http.get(f"{api}{API}/org/members", headers=owner.h)):
        for s in staff.values():
            if s.name == member["name"]:
                s.member_id = member["id"]
    print(f"staff: {', '.join(s.name for s in staff.values())}")

    for title, content in ARTICLES:
        ok(
            http.post(
                f"{api}{API}/knowledge/sources/article",
                headers=owner.h,
                json={"title": title, "content": content},
            ),
            201,
        )
    for question, answer in FAQS:
        ok(
            http.post(
                f"{api}{API}/knowledge/sources/faq",
                headers=owner.h,
                json={"question": question, "answer": answer},
            ),
            201,
        )
    ok(
        http.post(
            f"{api}{API}/knowledge/sources/article",
            headers=owner.h,
            json={"title": INTERNAL[0], "content": INTERNAL[1], "visibility": "INTERNAL"},
        ),
        201,
    )
    print(f"knowledge: {len(ARTICLES)} articles, {len(FAQS)} FAQs, 1 internal article")

    portal = f"{api}{API}/portal/{slug}"
    customers: list[dict[str, str]] = []
    for name, email in CUSTOMERS:
        ok(
            http.post(
                f"{portal}/auth/register",
                json={"name": name, "email": email, "password": password},
            ),
            202,
        )
        token = inbox.link(email, r"/verify\?token=([\w-]+)")
        verified = ok(http.post(f"{portal}/auth/verify", json={"token": token}))
        customers.append({"Authorization": f"Bearer {verified['access_token']}"})
    print(f"customers: {', '.join(n for n, _ in CUSTOMERS)}")

    for who, subject, text, steps in STORIES:
        ticket = ok(
            http.post(
                f"{portal}/tickets",
                headers=customers[who],
                json={"subject": subject, "body": text},
            ),
            201,
        )
        number = ticket["number"]
        staff_id = None
        for actor, action, words in steps:
            if actor == "customer":
                if action == "rate":
                    score, _, comment = words.partition("|")
                    ok(
                        http.post(
                            f"{portal}/tickets/{number}/csat",
                            headers=customers[who],
                            json={"score": int(score), "comment": comment or None},
                        ),
                        200,
                        201,
                    )
                else:
                    ok(
                        http.post(
                            f"{portal}/tickets/{number}/messages",
                            headers=customers[who],
                            json={"body": words},
                        ),
                        200,
                        201,
                    )
                continue
            agent = staff[actor]
            if staff_id is None:
                found = ok(
                    http.get(
                        f"{api}{API}/tickets",
                        headers=agent.h,
                        params={"view": "all_open", "q": f"#{number}"},
                    )
                )
                staff_id = next(t["id"] for t in found["items"] if t["number"] == number)
                ok(
                    http.patch(
                        f"{api}{API}/tickets/{staff_id}",
                        headers=agent.h,
                        json={"assignee_id": agent.member_id},
                    )
                )
            message: dict[str, Any] = {"body": words}
            if action == "note":
                message["visibility"] = "INTERNAL"
            elif action == "resolve":
                message["status"] = "RESOLVED"
            ok(
                http.post(f"{api}{API}/tickets/{staff_id}/messages", headers=agent.h, json=message),
                201,
            )
    print(f"tickets: {len(STORIES)} with replies, notes, resolutions and ratings")

    return [
        f"Staff sign-in: /login, workspace {ORG}",
        *(f"  {n:<12} {e}" for n, e in [OWNER, *AGENTS]),
        f"Customer portal: /portal/{slug}/login",
        *(f"  {n:<12} {e}" for n, e in CUSTOMERS),
        f"Password for every account: {password}",
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--api", default="http://localhost:8000", help="API base URL")
    parser.add_argument("--mailpit", default="http://localhost:8025", help="Mailpit base URL")
    parser.add_argument(
        "--e2e-inbox", action="store_true", help="read emails from the E2E test server"
    )
    parser.add_argument("--password", default=os.environ.get("DEMO_PASSWORD"))
    args = parser.parse_args()
    password = args.password or secrets.token_urlsafe(12)

    with httpx.Client(timeout=30) as http:
        inbox = Inbox(
            http, None if args.e2e_inbox else args.mailpit, args.api if args.e2e_inbox else None
        )
        lines = seed(args.api.rstrip("/"), inbox, password)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"done. Accounts and password: {OUT}")


if __name__ == "__main__":
    main()
