# Security

## Threat model

| Asset | Threats | Controls |
|---|---|---|
| Customer data (tickets, messages, attachments) | Cross-tenant access, cross-customer access, insecure direct object references | `org_id` filters plus PostgreSQL row-level security, customer ownership checks in every portal query, unguessable UUIDv7 ids, 404 for anything outside the caller's scope |
| Accounts | Credential stuffing, brute force, token theft | Argon2id, rate-limited sign-in, short-lived access tokens, rotating refresh tokens with reuse detection, HttpOnly cookies |
| Internal notes and internal knowledge | Leaks to customers through the API or the AI | Separate customer-facing schemas, a visibility filter in SQL for customer search, chat tools scoped to the signed-in customer |
| AI | Prompt injection, data exfiltration through tools, cost abuse | Least-privilege tools, untrusted text kept out of instructions, daily token budgets, rate limits, a safety eval |
| Server | SSRF through URL import, malicious uploads, CSRF | SSRF guard, content-checked uploads parsed only in the worker, `SameSite=Strict` cookies plus a required custom header |

## Authentication

| Item | Implementation |
|---|---|
| Passwords | Argon2id (`argon2-cffi`), 10 to 128 characters, checked against a common-password list, with no composition rules (NIST SP 800-63B style) |
| Access token | JWT, 15 minutes, held in memory by the web app |
| Refresh token | Random, stored hashed, 30 days, rotated on every use. Reusing a rotated token (outside a 20-second grace period for parallel tabs) revokes the session and is written to the audit log. |
| Cookie | `HttpOnly`, `SameSite=Strict`, `Path=/api/v1/auth`, and `Secure` in production |
| CSRF | Only the refresh and logout endpoints read the cookie, and they require an `X-Requested-With: supportai` header, which a cross-site request can't send without a preflight |
| Password reset | Single-use hashed token valid for 30 minutes. The response is the same whether or not the email exists, and a reset signs out every session. |
| Invitations | Single-use hashed token, valid for 7 days |
| Customer portal | Separate customer sessions. The email address must be confirmed (24-hour link) before any ticket is shown, so nobody can claim another person's tickets. |
| Access changes | Disabling a member or changing a password revokes their sessions immediately |

## Authorization

- One role-to-permission map (`core/permissions.py`) for the Owner, Admin and Agent roles,
  enforced by a FastAPI dependency on every staff route.
- Portal routes resolve the customer from the token and filter by that customer in the query
  itself.
- A test walks every registered route and fails if one has no authentication and isn't on an
  explicit public list.
- Row-level security is the second layer (see [Architecture](architecture.md#multi-tenancy)).
  Integration tests read across workspaces both through the API and directly as the app's
  database role, and expect nothing back.

## Input and output handling

- Pydantic request models forbid unknown fields and bound every string and list.
- SQL only goes through SQLAlchemy expressions with bound parameters, including the pgvector and
  full-text queries.
- Error responses never contain stack traces or SQL. Each response carries a `request_id` that
  links it to the structured logs.
- User content is rendered as text by React. No user content goes through
  `dangerouslySetInnerHTML`.

## Files

| Control | Detail |
|---|---|
| Allow-list | Attachments: images, PDF, TXT, CSV, DOCX, XLSX up to 15 MB. Knowledge base: PDF, DOCX, TXT, Markdown, CSV up to 20 MB. |
| Content check | The file's actual content must match its extension |
| Storage | Random storage keys outside any web root. Original filenames are kept for display only. |
| Download | Only through an authorized endpoint, with `Content-Disposition: attachment`, `nosniff`, `Content-Security-Policy: default-src 'none'; sandbox` and `Cache-Control: private, no-store` |
| Parsing | Only in the worker, with limits of 500 PDF pages, 50 MB of unzipped DOCX content, 2 million characters of text and 5,000 CSV rows. Encrypted PDFs and macro-enabled documents are rejected. |

## URL import (SSRF)

Only `http` and `https` on the standard ports, with no credentials in the URL. Every address
the hostname resolves to must be public: private, loopback, link-local, cloud-metadata and
reserved ranges are refused. The connection goes to the address that was checked, which
prevents DNS rebinding. The check repeats on every redirect (at most 3), with a 10-second
timeout, a 5 MB body limit and HTML responses only.

## Rate limits

Redis-backed counters return `429` with `Retry-After`. Some of the limits:

| Action | Limit |
|---|---|
| Sign-in | 5 per minute per IP and email, 20 per minute per IP |
| Sign-up | 5 per hour per IP |
| Password reset request | 5 per hour per IP, 3 per hour per email |
| AI draft, summary, re-triage | 20 per minute per user |
| Portal chat | 20 messages per minute and 20 new chats per hour per customer |
| Portal requests | 10 new requests per hour per customer |
| Uploads | 30 per minute per user or customer |

## Configuration and secrets

- Every setting comes from environment variables through pydantic-settings, and
  `.env.example` documents each one. `.env` files are git-ignored.
- In production the app refuses to start if `JWT_SECRET` is shorter than 32 characters or is the
  development default, if cookies would not be `Secure`, or if a test-only email or embedding
  backend is configured. API docs are hidden by default.
- The web app sends `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: strict-origin-when-cross-origin` and `X-Frame-Options: DENY`.

## Audit log

Audited actions include sign-ups, sign-ins (successful and failed), sign-outs, refresh-token
reuse, password changes and resets, workspace switches, invitations, joins and revocations,
member changes, workspace and SLA settings changes, knowledge source creation, updates and
deletion, portal sign-ins, and CSV exports. The application's database role can insert audit
rows but can't update or delete them, and a test checks this.
