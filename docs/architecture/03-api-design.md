# 03 — API Design

Status: **Proposed (Phase 3)** · Base path: `/api/v1` · Spec: generated OpenAPI 3.1

## Conventions

| Topic | Rule |
|---|---|
| Style | REST resources, JSON bodies, `snake_case` fields. Actions that are not CRUD use sub-resources (`POST /tickets/{id}/merge`). |
| Versioning | URL prefix `/api/v1`. Breaking changes need a new prefix. |
| Auth (staff and portal) | `Authorization: Bearer <access JWT>` (15 min). Refresh token lives in an httpOnly cookie scoped to `/api/v1/auth`. |
| Auth (widget) | `Authorization: Bearer <conversation token>`, valid for one conversation only. |
| Validation | Pydantic models with explicit limits (lengths, enums, ranges). Unknown fields are rejected (`extra="forbid"`). |
| Errors | RFC 9457 problem details, see below. |
| Pagination | Cursor-based: `?limit=25&cursor=<opaque>` → `{ "items": [...], "next_cursor": "..." \| null }`. Cursor = encoded `(sort_key, id)`. Lists that need a total return `total` only when `?include_total=true`. |
| Filtering / sorting | Explicit query params per resource (`status`, `priority`, `assignee`, `q`…), `sort=-created_at`. Sort fields are allow-listed. |
| Timestamps | ISO 8601 UTC. |
| IDs | UUID strings. Tickets can also be fetched by number: `GET /tickets/by-number/1042`. |
| Idempotency | `Idempotency-Key` header supported on ticket creation and message send (stored 24 h in Redis), so client retries never create duplicates. |
| Rate limits | `429` with `Retry-After`. Limits per route group (see [06-security.md](06-security.md#7-rate-limits)). |
| Docs | Swagger UI and ReDoc at `/api/docs` in development; disabled in production unless `EXPOSE_DOCS=true`. |

**Error format**

```json
{
  "type": "https://supportai.dev/errors/ticket-invalid-transition",
  "title": "Invalid status transition",
  "status": 409,
  "code": "ticket.invalid_transition",
  "detail": "A CLOSED ticket cannot move to IN_PROGRESS.",
  "request_id": "01JF...",
  "errors": [ { "field": "status", "message": "..." } ]
}
```

Status codes: 400 malformed, 401 unauthenticated, 403 forbidden, 404 not found (also returned
for resources in another org; never 403, which would reveal they exist), 409 conflict/state,
413 too large, 415 unsupported file type, 422 validation, 429 rate limited, 503 dependency
unavailable (e.g. AI provider) with `code: "ai.unavailable"`.

---

## Roles and permissions

| Permission | OWNER | ADMIN | AGENT | CUSTOMER |
|---|:-:|:-:|:-:|:-:|
| View/assign/update any ticket in org | ✔ | ✔ | ✔ | — |
| Write internal notes, use AI copilot | ✔ | ✔ | ✔ | — |
| Merge / link tickets | ✔ | ✔ | ✔ | — |
| Manage knowledge base | ✔ | ✔ | ✔ (if `knowledge:write` granted in org settings) | — |
| View analytics (team-wide; export: owners and admins) | ✔ | ✔ | ✔ | — |
| Manage members, teams, categories, SLA, AI settings, widget | ✔ | ✔ | — | — |
| Transfer ownership, delete org | ✔ | — | — | — |
| Create/view own tickets, reply publicly, rate, chat | — | — | — | ✔ |

Permissions are checked by a FastAPI dependency (`require("tickets:assign")`). Ownership checks
(customer ↔ own ticket) are made in the service layer.

---

## Endpoints

### Auth: `/auth`

| Method | Path | Description |
|---|---|---|
| POST | `/auth/register` | Create a user **and** a new organization (the user becomes OWNER). |
| POST | `/auth/login` | Email + password (+ optional `org_id` if the user belongs to several). Returns access token, user, memberships; sets refresh cookie. |
| POST | `/auth/refresh` | Rotates the refresh token, returns a new access token. Requires `X-Requested-With` header (CSRF defense). |
| POST | `/auth/logout` | Revokes the token family; clears the cookie. |
| POST | `/auth/switch-org` | Issues tokens for another org the user is a member of. |
| GET | `/auth/me` | Current principal, org, role, permissions. |
| POST | `/auth/password/forgot` | Always returns 202 (no account enumeration); emails a reset link if the account exists. |
| POST | `/auth/password/reset` | Token + new password; revokes all sessions. |
| POST | `/auth/password/change` | Authenticated change. |
| POST | `/auth/invitations/accept` | Accept a staff invitation (creates the user if needed). |

### Organization and staff: `/org`

| Method | Path | Description |
|---|---|---|
| GET/PATCH | `/org` | Org profile and settings (AI toggles, business hours, timezone, AI budget). |
| GET | `/org/members` | List members (role, availability, open-ticket count). |
| POST | `/org/invitations` | Invite by email with a role. |
| PATCH/DELETE | `/org/members/{id}` | Change role / disable a member. |
| PATCH | `/org/members/me/availability` | ONLINE / AWAY / OFFLINE. |
| CRUD | `/org/teams`, `/org/categories`, `/org/tags`, `/org/sla-policies` | Configuration resources. |
| GET/PATCH | `/org/widget` | Public key, allowed origins, greeting, install snippet. |

### Customers: `/customers`

| Method | Path | Description |
|---|---|---|
| GET | `/customers?q=&cursor=` | Search by name/email/company. |
| POST | `/customers` | Agent creates a customer (e.g. for phone-in tickets). |
| GET/PATCH | `/customers/{id}` | Profile + attributes. |
| GET | `/customers/{id}/activity` | Tickets, conversations, CSAT history (interaction history). |

### Tickets: `/tickets` (staff)

| Method | Path | Description |
|---|---|---|
| GET | `/tickets` | Filters: `status`, `priority`, `assignee=me\|unassigned\|{id}`, `team`, `category`, `tag`, `customer`, `sla=at_risk\|breached`, `sentiment`, `q` (full-text), `created_from/to`. Sort: `created_at`, `updated_at`, `priority`, `resolution_due_at`. |
| POST | `/tickets` | Agent creates a ticket on behalf of a customer. |
| GET | `/tickets/{id}` | Ticket + customer summary + SLA state + AI triage. |
| PATCH | `/tickets/{id}` | Status (validated transitions), priority, assignee, team, category, tags. Each change writes a `ticket_event`; an override of an AI-set field also records `ai_feedback`. |
| GET | `/tickets/{id}/messages` | Public replies **and** internal notes. |
| POST | `/tickets/{id}/messages` | `{ body, visibility: PUBLIC\|INTERNAL, attachment_ids[], ai_run_id? }`. A public reply sets `first_responded_at` and may move the status. |
| GET | `/tickets/{id}/events` | Timeline. |
| POST | `/tickets/{id}/merge` | `{ target_ticket_id }`: moves messages, links, closes the source. |
| POST/DELETE | `/tickets/{id}/links` | Link related / duplicate tickets. |
| POST | `/tickets/bulk` | Bulk status/assignee/tag update (max 100 IDs). |
| GET | `/tickets/export.csv` | *(planned, not built: the export lives at `/analytics/tickets.csv`)* |

### Ticket AI: `/tickets/{id}/ai` (staff)

| Method | Path | Description |
|---|---|---|
| GET | `/tickets/{id}/ai` | `{ configured, triage, triaged_at, summary }`. `summary.outdated` is true when messages arrived after it was written. |
| POST | `/tickets/{id}/ai/triage` | Run triage again (normally automatic for new tickets). TICKETS_WRITE. |
| POST | `/tickets/{id}/ai/summary` | Write or refresh the conversation summary. |
| POST | `/tickets/{id}/ai/draft` | Reply draft grounded in the knowledge base. Body: `{ instruction?: "keep it short" }`. Returns `{ text, segments: [{ text, sources }], sources, warnings, run_id, model }`. Not streamed in pass one. TICKETS_WRITE. |
| GET | `/tickets/{id}/ai/similar` | Up to 5 earlier tickets that read alike (local embeddings, no AI call). |

AI errors: 503 `ai.not_configured` (no API key), 429 `ai.budget_exceeded` (daily token budget),
502 `ai.refusal` / `ai.truncated` / `ai.invalid_output` / `ai.error`. AI routes share a rate
limit of 20 calls per minute per user. Planned for pass two: `/tickets/{id}/ai/duplicates` and
`/ai/feedback`.

### Attachments: `/files`

| Method | Path | Description |
|---|---|---|
| POST | `/files` | Multipart upload (max 15 MB; allow-listed types; magic-byte check). Returns `attachment_id` to reference in a message. |
| GET | `/files/{id}` | Authorized download, `Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`. |

### Knowledge base: `/knowledge`

| Method | Path | Description |
|---|---|---|
| GET | `/knowledge/sources?type=&status=&q=` | List sources with status, version, chunk count. |
| POST | `/knowledge/sources/files` | Upload PDF/DOCX/TXT/MD/CSV (max 20 MB) → `PENDING` + ingestion job. |
| POST | `/knowledge/sources/url` | `{ url, recrawl_interval_hours? }` → SSRF-checked fetch job. |
| POST | `/knowledge/sources/faq` | `{ question, answer, visibility }`. |
| POST | `/knowledge/sources/article` | `{ title, content (markdown), visibility }`. |
| GET | `/knowledge/sources/{id}` | Detail + versions. |
| PATCH | `/knowledge/sources/{id}` | Title, visibility, content (FAQ/article → new version). |
| POST | `/knowledge/sources/{id}/reingest` | Re-parse/re-crawl now. |
| GET | `/knowledge/sources/{id}/chunks` | Inspect chunks (debugging retrieval). |
| DELETE | `/knowledge/sources/{id}` | Soft delete + chunk removal (immediately excluded from retrieval). |
| POST | `/knowledge/search` | Search playground: `{ query, limit, mode: hybrid\|vector\|keyword, rerank, include_internal }` → hits with similarity, vector and keyword ranks, fused score, re-rank score (if on), candidate count, thresholds and per-stage timings. |
| GET | `/knowledge/insights?days=30` | Portal suggestion outcomes: sessions, resolved by the customer, sent as a ticket anyway, left without either. |

### Conversations (staff view): `/conversations`

| Method | Path | Description |
|---|---|---|
| GET | `/conversations?status=` | Review customer chats (TICKETS_READ): first message, message count, outcome, linked ticket. |
| GET | `/conversations/{id}` | Transcript with cited sources and the tools used per answer. |
| GET | `/ai/usage?days=30` | AI calls, failures, tokens and estimated cost per feature and per day; chats answered by AI or handed off (AUDIT_READ). |

### Customer portal: `/portal/{org_slug}`

| Method | Path | Description |
|---|---|---|
| POST | `/portal/{org_slug}/auth/register` · `/login` | Customer accounts scoped to the org. Refresh/logout reuse `/auth/*`. |
| GET | `/portal/{org_slug}/tickets` | Own tickets only. |
| POST | `/portal/{org_slug}/tickets` | Create ticket (subject, description, attachments). |
| GET | `/portal/{org_slug}/tickets/{id}` | Own ticket, **public messages only**, no AI internals. |
| POST | `/portal/{org_slug}/tickets/{id}/messages` | Public reply (reopens a RESOLVED ticket within the reopen window). |
| POST | `/portal/{org_slug}/tickets/{id}/csat` | Rating 1–5 + comment, once, after RESOLVED. |
| POST | `/portal/{org_slug}/suggestions` | `{ query, session_key }` → up to 3 public articles (one passage each) while the customer writes a new request; records what was shown under the session key. |
| POST | `/portal/{org_slug}/suggestions/{session_key}/resolved` | Customer says a suggestion answered the question (204; 404 if the session isn't theirs). Creating the ticket with `suggestion_session` records "sent anyway". |
| GET · POST | `/portal/{org_slug}/conversations` | The customer's chats (newest first) · start a chat. |
| GET | `/portal/{org_slug}/conversations/{id}` | One of the customer's chats (404 for anyone else's). |
| POST | `/portal/{org_slug}/conversations/{id}/messages` | `{ text }` → the chat with the assistant's answer (citations as numbered sources). Not streamed yet. 409 `chat.busy` while a reply is being written, `chat.ended` after handoff or resolution, `chat.too_long` after 30 questions. |
| POST | `/portal/{org_slug}/conversations/{id}/handoff` | Talk to a person: opens a request with the transcript (works without AI). |
| POST | `/portal/{org_slug}/conversations/{id}/resolved` | The customer says the assistant answered (counts as resolved by AI). |

`GET /portal/{org_slug}` returns `chat_enabled`, false when no API key is set.

### Widget (public): `/widget/{public_key}` (planned, not built)

The chat for anonymous website visitors. Not built yet: the portal chat covers signed-in
customers. Design:

| Method | Path | Description |
|---|---|---|
| GET | `/widget/{public_key}/config` | Greeting, brand color, whether the bot is enabled. |
| POST | `/widget/{public_key}/conversations` | Start a conversation → conversation token. Checks the `Origin` header against the allowed origins. |
| POST | `/widget/{public_key}/conversations/{id}/messages` | **SSE stream** of the bot reply. |
| POST | `/widget/{public_key}/conversations/{id}/handoff` | `{ email, name? }` → creates or links the customer and opens a ticket with the transcript. |
| POST | `/widget/{public_key}/conversations/{id}/feedback` | Helpful / not helpful, resolved yes/no. |

### Analytics: `/analytics` (staff)

**As built (M5).** Two endpoints; both take `days` (1–365, default 30), counted back from now.
Days are bucketed in the workspace's time zone. Durations are elapsed time, not business hours.

| Path | Who | Returns |
|---|---|---|
| `/analytics/overview` | `tickets:read` | Created and resolved counts (resolve events, so a ticket resolved twice counts twice), open and unassigned now, reopened, first response and resolution median / p90, SLA met share (only tickets whose target is final: met or missed), CSAT average, count, 1–5 distribution and response rate, daily created/resolved series, counts by channel and priority, and a per-agent table (open now, resolved, first response median, CSAT). Shares are `null` when nothing can be measured, never 0. |
| `/analytics/tickets.csv` | `audit:read` | Tickets created in the period, one row each (times, SLA misses, rating, tags). Audited as `analytics.tickets_exported`. Cells that start with `= + - @` are prefixed with `'` so spreadsheets don't run them. |

The AI figures (cost, tokens, failures, chats answered vs handed off) are at `/ai/usage`.
*Planned, not built:* the team/agent/channel filters, `/analytics/categories`, the triage
override and draft acceptance rates, and latency percentiles.

### Notifications: `/notifications`

`GET /notifications?unread=true`, `POST /notifications/{id}/read`, `POST /notifications/read-all`.

### Audit: `/audit` (OWNER/ADMIN)

`GET /audit?action=&actor=&from=&to=`.

### Health

`GET /health/live` (process up), `GET /health/ready` (DB + Redis reachable; reports AI
provider "configured" without calling it).

---

## Real-time

### WebSocket: `GET /api/v1/ws`

- The client first calls `POST /api/v1/realtime/ticket` (authenticated) to get a single-use,
  30-second ticket, then connects to `/api/v1/ws?ticket=...`. Access tokens never appear in
  URLs or proxy logs.
- On connect, the server subscribes the socket to the user's channels:
  `org:{org_id}:staff` (agents) or `customer:{customer_id}` (portal), plus `user:{user_id}`.
- Clients can subscribe to `ticket:{id}` while viewing a ticket (server checks access).
- Messages are JSON envelopes: `{ "type": "...", "data": {...}, "ts": "..." }`.

| Event | Audience | Payload |
|---|---|---|
| `ticket.created` | staff | ticket summary |
| `ticket.updated` | staff, ticket subscribers | changed fields |
| `ticket.assigned` | assignee | ticket summary |
| `message.created` | ticket subscribers (customers get PUBLIC only) | message |
| `ticket.typing` | ticket subscribers | `{ author_name }` (rate-limited) |
| `sla.warning` / `sla.breached` | assignee, admins | ticket + due time |
| `notification.created` | user | notification |
| `knowledge.source_status` | staff | `{ source_id, status, error? }` |
| `presence.changed` | staff | `{ membership_id, availability }` |

API replicas share events through Redis pub/sub, so any replica can deliver any event.

### Server-Sent Events (LLM streaming)

Used for chat replies and reply drafts (one-way stream, works through proxies, simple
reconnect semantics). Event types:

```
event: status      data: {"stage":"retrieving"}            # retrieving | thinking | tool:<name>
event: delta       data: {"text":"You can request a refund within 30 days"}
event: citation    data: {"index":1,"source_id":"…","title":"Refund policy","cited_text":"…"}
event: tool        data: {"name":"escalate_to_human","status":"done","ticket_number":1042}
event: done        data: {"message_id":"…","ai_run_id":"…","confidence":0.82,"handoff_suggested":false}
event: error       data: {"code":"ai.unavailable","message":"…"}
```

---

## Typed client generation

FastAPI's OpenAPI document is the contract. `make openapi` exports `openapi.json`;
the frontend generates `src/lib/api/schema.d.ts` with `openapi-typescript`, and
`openapi-fetch` provides typed calls. CI fails if the committed types are out of date.
