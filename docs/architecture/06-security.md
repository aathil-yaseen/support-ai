# 06 — Security Design

Status: **Proposed (Phase 3)**

## 1. Threat model (summary)

| Asset | Threats | Primary controls |
|---|---|---|
| Customer data (tickets, messages, attachments, profiles) | Cross-tenant access, cross-customer access (v1 had this bug in messages), IDOR | Org-scoped services + PostgreSQL RLS, ownership checks for customers, UUIDv7 IDs, 404 for foreign resources, security test suite |
| Accounts | Credential stuffing, brute force, token theft, session fixation | Argon2id, rate limits + lockout backoff, short access tokens, rotating refresh tokens with reuse detection, httpOnly cookies |
| Internal knowledge & notes | Leakage to customers via API or AI | Separate customer serializers, visibility filter in SQL retrieval, chatbot tools scoped to session |
| AI system | Prompt injection, data exfiltration via tools, cost abuse | Least-privilege tools, untrusted data never in system prompt, budgets and rate limits, safety eval suite |
| Infrastructure | SSRF via URL import, malicious uploads, XSS, CSRF | SSRF guard, upload validation + worker-only parsing, output encoding + sanitized Markdown + CSP, SameSite=Strict cookies + custom header on refresh |
| Secrets | Leaks via repo, logs, errors | pydantic-settings, `.env` ignored, secret scanning in CI, log redaction, generic 500 responses |

## 2. Authentication

| Item | Design |
|---|---|
| Password hashing | Argon2id (argon2-cffi defaults or stronger), rehash on login when parameters change. |
| Password policy | Min 10 characters, max 128, blocked if in a common-passwords list. No composition rules. |
| Access token | JWT (HS256, 256-bit secret from env), 15 min, claims: `sub`, `org`, `role`, `principal` (staff/customer), `jti`, `iat`, `exp`. Re-validated against DB status for sensitive actions (disabled member → 401). |
| Refresh token | 256-bit random, SHA-256 hashed in DB, 30 days sliding, rotated on every use. Reuse of a rotated token revokes the entire family and audits `auth.refresh_reuse`. |
| Cookie | `HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth`. |
| CSRF | Only the refresh/logout endpoints use cookies. They require `X-Requested-With: supportai` (not sendable cross-site without a CORS preflight that the API rejects) plus SameSite=Strict. |
| Password reset | Single-use token (hashed, 30 min). Response is identical whether the email exists or not. Success revokes all sessions. |
| Invitations | Single-use hashed token, 7 days, bound to the invited email. |
| Widget | Conversation token: JWT scoped to `{org, conversation_id}`, 24 h, cannot call any other endpoint. |

## 3. Authorization

- Role → permission map in one module (`core/permissions.py`), unit-tested as a table.
- FastAPI dependency `require(permission)` on every staff route; a test enumerates all routes
  and fails if a route has neither an auth dependency nor an explicit `public=True` marker.
- Customer routes resolve the customer from the token and filter by `customer_id` in the query
  itself.
- RLS (see [02-database-schema.md](02-database-schema.md#tenancy-and-row-level-security)) as a
  second layer.

## 4. Input and output handling

- Pydantic models with `extra="forbid"`, max lengths on every string, bounded lists, enum
  validation. Query params allow-listed for sort/filter.
- SQL only through SQLAlchemy expressions / bound parameters (v1's raw vector SQL becomes
  typed pgvector expressions).
- Message bodies stored as text and rendered client-side through a Markdown renderer with
  HTML disabled + sanitization. No `dangerouslySetInnerHTML` with user content.
- Error responses never include stack traces or SQL. `request_id` links them to logs.

## 5. Files and documents

| Control | Detail |
|---|---|
| Allow-list | Attachments: images (png, jpg, webp, gif), pdf, txt, csv, docx, xlsx, zip off by default. Knowledge: pdf, docx, txt, md, csv. |
| Validation | Size limit, extension and magic-byte type must agree, filename sanitized (display only). |
| Storage | Random keys, outside any web root, private bucket in production. |
| Download | Authorized endpoint, `Content-Disposition: attachment`, `nosniff`, strict CSP on the response. Images may be inline with a sandboxed CSP. |
| Parsing | Worker process only, with time, page, decompressed-size and text-size limits; encrypted/macro documents rejected. |
| Malware scanning | Optional ClamAV hook (interface + `scan_status` column), off by default in dev. |

## 6. URL import (SSRF)

Resolve DNS, then reject loopback, private (RFC 1918), link-local (incl. `169.254.169.254`),
CGNAT, multicast, reserved and IPv6 equivalents. Connect to the vetted IP (prevents DNS
rebinding), re-check on every redirect (max 3), only ports 80/443, 10 s timeout, 5 MB cap,
`text/html` only.

## 7. Rate limits

Redis sliding-window counters. Exceeding a limit returns 429 with `Retry-After`.

| Route group | Limit (initial values, configurable) |
|---|---|
| `POST /auth/login` | 5/min per IP+email, 20/min per IP; progressive delay after failures |
| `POST /auth/register`, `/password/forgot` | 5/hour per IP |
| Widget conversation start | 10/hour per IP per org |
| Widget/portal chat messages | 20/min per conversation, 60/min per IP |
| AI endpoints (draft, summary) | 30/min per user |
| File upload | 30/min per user |
| General authenticated API | 300/min per user |
| AI token budget | Per-org daily cap (org setting), enforced in the LLM gateway |

## 8. Transport and headers

HTTPS only in production (HSTS). Next.js sets CSP (self + API, no inline scripts other than
hashed/nonce'd), `X-Content-Type-Options`, `Referrer-Policy: strict-origin-when-cross-origin`,
`Permissions-Policy`. The widget embed route sets `frame-ancestors` to the org's allowed origins.
CORS: the browser talks to the same origin (Next.js proxy), so the API's CORS allow-list contains
only the web origin.

## 9. Secrets and configuration

- All secrets from environment variables, loaded by pydantic-settings. `.env.example` lists
  every variable with safe dev defaults.
- In `APP_ENV=production` the app refuses to start if `JWT_SECRET` is shorter than 32 bytes
  or equals a known default, if docs are exposed unintentionally, or if cookies would be
  non-Secure.
- CI: gitleaks secret scan, `pip-audit`, `npm audit --omit=dev` (high severity fails), Dependabot.

## 10. Audit logging

Audited actions: login success/failure, logout, refresh reuse, password reset/change, member
invite/role change/disable, settings changes (AI, SLA, widget), ticket merge/delete, knowledge
source create/delete/visibility change, CSV exports. Audit rows are append-only for the app role
and visible to OWNER/ADMIN in Settings → Audit log.

## 11. Security tests (in CI)

- Two-org isolation: every list/detail endpoint as org A returns nothing from org B (a
  parametrized test over the route table).
- Customer A cannot read customer B's tickets, messages, attachments or conversations; customers
  never receive INTERNAL messages or AI fields.
- Every route requires auth unless explicitly public.
- Refresh-token reuse revokes the family. A disabled member is rejected.
- Upload validation rejects mismatched types and oversize files. The SSRF guard rejects
  private targets (including redirect chains).
- AI safety eval suite (prompt injection / exfiltration), run nightly.
