# 02 — Database Schema

Status: **Proposed (Phase 3)** · PostgreSQL 18 + pgvector · Migrations: Alembic

## Conventions

| Rule | Detail |
|---|---|
| Primary keys | `uuid` generated with PostgreSQL 18 `uuidv7()`: time-ordered (index-friendly) and not guessable (v1 used sequential integers, which made IDOR easy). |
| Human-readable IDs | Tickets also get a per-org `number` (`#1042`) for display and search. |
| Tenancy | Every tenant-owned table has `org_id uuid not null` + an RLS policy. Composite indexes start with `org_id`. |
| Timestamps | `timestamptz`, UTC. `created_at` on all tables, `updated_at` where rows change. |
| Enums | PostgreSQL enum types for small stable sets (status, priority); lookup tables for org-configurable sets (categories, tags). |
| Soft delete | Only where history matters (`knowledge_sources.deleted_at`, `memberships.status`). Everything else uses real deletes with FK rules. |
| JSON | `jsonb` only for open-ended data (settings, event payloads, metadata), never for fields we filter on frequently. |
| Text search | Generated `tsvector` columns with GIN indexes. |
| Vectors | `vector(384)` sized to the chosen embedding model. Rows store `embedding_model`, so a model change becomes a re-embed job plus migration. |

v1 values are preserved: ticket statuses `OPEN, IN_PROGRESS, WAITING_FOR_CUSTOMER, RESOLVED,
CLOSED` and priorities `LOW, MEDIUM, HIGH, CRITICAL`.

---

## Entity overview

```mermaid
erDiagram
  organizations ||--o{ memberships : has
  users ||--o{ memberships : joins
  organizations ||--o{ teams : has
  teams ||--o{ team_members : has
  memberships ||--o{ team_members : in
  organizations ||--o{ customers : has
  users |o--o{ customers : "portal login"
  customers ||--o{ tickets : opens
  memberships |o--o{ tickets : "assigned to"
  teams |o--o{ tickets : "routed to"
  categories |o--o{ tickets : classifies
  tickets ||--o{ ticket_messages : contains
  tickets ||--o{ ticket_events : timeline
  tickets ||--o{ attachments : has
  ticket_messages |o--o{ attachments : has
  tickets ||--o{ ticket_links : links
  tickets ||--o| csat_ratings : rated
  tickets }o--o{ tags : tagged
  organizations ||--o{ sla_policies : defines
  organizations ||--o{ knowledge_sources : owns
  knowledge_sources ||--o{ knowledge_chunks : "split into"
  customers |o--o{ conversations : chats
  conversations ||--o{ conversation_messages : contains
  conversations |o--o| tickets : "handed off to"
  ai_runs ||--o{ ai_feedback : receives
  users ||--o{ refresh_tokens : holds
  users ||--o{ notifications : receives
  organizations ||--o{ audit_logs : records
```

---

## Identity and organizations

**organizations**

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| name | text | |
| slug | citext unique | Used in portal URLs: `/portal/{slug}` |
| widget_public_key | text unique | Public identifier embedded in the widget snippet (not a secret). |
| widget_allowed_origins | text[] | Origins allowed to embed the widget (`frame-ancestors`). |
| settings | jsonb | Timezone, business hours, AI toggles (auto-triage, chatbot, auto-routing), daily AI token budget. Validated by a Pydantic model. |
| created_at, updated_at | timestamptz | |

**users** (global identity; one person can belong to several orgs)

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| email | citext unique | |
| password_hash | text | Argon2id |
| name | text | |
| avatar_url | text null | |
| email_verified_at | timestamptz null | |
| is_active | bool | Deactivation blocks login everywhere. |
| last_login_at, created_at, updated_at | timestamptz | |

**memberships** (staff of an org)

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| org_id | uuid FK | |
| user_id | uuid FK | unique (org_id, user_id) |
| role | enum `staff_role`: `OWNER, ADMIN, AGENT` | |
| status | enum: `ACTIVE, DISABLED` | |
| availability | enum: `ONLINE, AWAY, OFFLINE` | Used by routing. |
| max_open_tickets | int default 25 | Workload cap for routing. |
| skills | text[] | Optional: category slugs for skill-based routing. |

**teams**, **team_members**: `teams(id, org_id, name, description)`,
`team_members(team_id, membership_id)` PK on both. Categories can point to a default team.

**invitations**: `(id, org_id, email, role, token_hash, invited_by, expires_at, accepted_at)`.

**customers** (end users of an org)

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| org_id | uuid FK | |
| user_id | uuid FK null | Set when the customer has a portal login. |
| email | citext null | unique (org_id, email) where not null. Widget visitors can be anonymous until handoff. |
| name, phone, company | text null | |
| locale | text null | Detected or provided language. |
| metadata | jsonb | Custom attributes (plan, external ID…). |
| created_at, updated_at | timestamptz | |

A customer of org A has no access to org B. Portal accounts are therefore always resolved
through `customers(org_id, user_id)`, never through the user alone.

**refresh_tokens**

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| user_id | uuid FK | |
| org_id | uuid | The org context the session was issued for. |
| principal | enum `STAFF, CUSTOMER` | |
| family_id | uuid | All rotations of one login share a family. |
| token_hash | text unique | SHA-256 of the random token; raw token only in the httpOnly cookie. |
| expires_at, revoked_at | timestamptz | |
| replaced_by | uuid null | Reusing a replaced token revokes the whole family (theft detection). |
| user_agent, ip | text | |

**auth_tokens**: `(id, user_id, purpose enum(PASSWORD_RESET, EMAIL_VERIFY), token_hash, expires_at, used_at)`.

---

## Tickets

**tickets**

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| org_id | uuid FK | |
| number | int | unique (org_id, number); allocated from a per-org counter row (`org_counters`) inside the insert transaction. |
| subject | text | |
| status | enum `ticket_status` | `OPEN, IN_PROGRESS, WAITING_FOR_CUSTOMER, RESOLVED, CLOSED` |
| priority | enum `ticket_priority` | `LOW, MEDIUM, HIGH, CRITICAL` |
| channel | enum: `PORTAL, WIDGET, EMAIL, AGENT, API` | |
| customer_id | uuid FK | |
| assignee_id | uuid FK → memberships null | |
| team_id | uuid FK null | |
| category_id | uuid FK null | |
| sentiment | enum: `NEGATIVE, NEUTRAL, POSITIVE` null | Latest triage value. |
| intent | text null | Short machine label, e.g. `refund_request`. |
| language | text null | BCP 47 tag. |
| ai_summary | text null | Kept current by the summarize feature. |
| ai_triage | jsonb null | Full triage output + confidences + `ai_run_id` (for display and audit). |
| field_sources | jsonb | Which fields were set by AI vs a person (`{"priority": "ai"}`), so overrides can be measured. |
| first_response_due_at, resolution_due_at | timestamptz null | From the SLA policy. Paused while `WAITING_FOR_CUSTOMER`. |
| first_responded_at, resolved_at, closed_at | timestamptz null | |
| first_response_breached_at, resolution_breached_at | timestamptz null | Set by the SLA job. |
| sla_paused_at | timestamptz null | |
| merged_into_id | uuid FK null | Merged tickets become read-only. |
| embedding | vector(384) null | Subject + first message, for duplicate detection and similar-ticket search. |
| search | tsvector generated | subject (weight A) + first message (weight B) |
| created_at, updated_at | timestamptz | |

Indexes: `(org_id, status, priority, created_at desc)`, `(org_id, assignee_id, status)`,
`(org_id, customer_id, created_at desc)`, `(org_id, resolution_due_at) where status not in
('RESOLVED','CLOSED')` for the SLA job, GIN on `search`, HNSW on `embedding`.

**Lifecycle (enforced in `tickets/state_machine.py`)**

```mermaid
stateDiagram-v2
  [*] --> OPEN
  OPEN --> IN_PROGRESS: agent replies / assigns self
  IN_PROGRESS --> WAITING_FOR_CUSTOMER: agent asks customer
  WAITING_FOR_CUSTOMER --> IN_PROGRESS: customer replies
  OPEN --> RESOLVED
  IN_PROGRESS --> RESOLVED
  WAITING_FOR_CUSTOMER --> RESOLVED: agent resolves / auto-resolve after N days
  RESOLVED --> IN_PROGRESS: customer reopens (within reopen window)
  RESOLVED --> CLOSED: auto-close after N days / agent closes
  CLOSED --> [*]
```

**ticket_messages**

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| org_id, ticket_id | uuid FK | |
| author_type | enum: `CUSTOMER, AGENT, AI, SYSTEM` | |
| author_membership_id | uuid FK null | for AGENT |
| author_customer_id | uuid FK null | for CUSTOMER |
| visibility | enum: `PUBLIC, INTERNAL` | INTERNAL = private agent note. Never returned by customer endpoints. |
| body | text | Plain text / limited Markdown, rendered and sanitized on the client. Max 20,000 chars. |
| ai_run_id | uuid FK null | Set when the message started from an AI draft. |
| created_at, edited_at | timestamptz | |

**attachments**: `(id, org_id, ticket_id, message_id null, filename, content_type, size_bytes,
sha256, storage_key, uploaded_by_type, uploaded_by_id, created_at)`. `storage_key` is random;
original filenames are display-only.

**ticket_events** (timeline and history, append-only)

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| org_id, ticket_id | uuid | |
| actor_type | enum: `CUSTOMER, AGENT, AI, SYSTEM` | |
| actor_id | uuid null | |
| type | text | `created, status_changed, priority_changed, assigned, team_changed, category_changed, tagged, merged, linked, sla_breached, ai_triaged, ai_override, csat_received` |
| data | jsonb | e.g. `{"from": "OPEN", "to": "IN_PROGRESS"}` |
| created_at | timestamptz | Index `(ticket_id, created_at)` |

**ticket_links**: `(id, org_id, source_ticket_id, target_ticket_id, type enum(DUPLICATE_OF, RELATED))`,
unique on the triple.

**categories**: `(id, org_id, name, slug, description, default_team_id null, is_active)`. The
description is fed to the triage prompt, so admins can tune classification without code.

**tags / ticket_tags**: `tags(id, org_id, name)` unique (org_id, lower(name));
`ticket_tags(ticket_id, tag_id)`.

**sla_policies**: `(id, org_id, priority, first_response_minutes, resolution_minutes,
business_hours_only bool)` unique (org_id, priority).

**csat_ratings**: `(id, org_id, ticket_id unique, customer_id, score smallint check 1..5,
comment, created_at)`.

**org_counters**: `(org_id PK, next_ticket_number int)` row-locked on increment.

---

## Knowledge base

**knowledge_sources** (one document, URL, FAQ entry, or text article)

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| org_id | uuid FK | |
| type | enum: `FILE, URL, FAQ, ARTICLE` | |
| title | text | |
| visibility | enum: `PUBLIC, INTERNAL` | INTERNAL sources are never retrieved for customers or the chatbot. |
| status | enum: `PENDING, PROCESSING, READY, FAILED` | |
| error | text null | Safe, user-facing reason for FAILED. |
| current_version | int | Bumped on each successful ingest. |
| source_url | text null | For URL sources. |
| file_storage_key, file_name, mime_type, size_bytes | | For FILE sources. |
| content | text null | For FAQ (question + answer) and ARTICLE sources, edited in the UI. |
| checksum | text | sha256 of normalized content; unchanged content skips re-embedding. |
| recrawl_interval_hours | int null | Optional automatic URL refresh. |
| last_ingested_at | timestamptz null | |
| created_by | uuid FK | |
| created_at, updated_at, deleted_at | timestamptz | |

**knowledge_source_versions**: `(id, source_id, version, checksum, chunk_count, created_by,
created_at)`, the version history shown in the UI.

**knowledge_chunks**

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| org_id | uuid | |
| source_id | uuid FK on delete cascade | |
| source_version | int | |
| chunk_index | int | |
| visibility | enum | Copied from the source so retrieval filters without a join. |
| heading_path | text | e.g. `Billing > Refunds`, prepended to the embedded text for context. |
| content | text | |
| token_count | int | |
| page | int null | For PDFs (citations show the page). |
| embedding | vector(384) | |
| embedding_model | text | |
| search | tsvector generated | `to_tsvector('simple', heading_path || ' ' || content)` (the `simple` config avoids language-specific stemming problems in multilingual KBs) |

Indexes: HNSW `embedding vector_cosine_ops` (m=16, ef_construction=64), GIN on `search`,
`(org_id, source_id, source_version)`.

Re-ingest is atomic: insert the new version's chunks, switch `current_version`, delete old
chunks, all in one transaction. Because old chunks are gone when the transaction commits,
searches never see two versions of a source and need no version filter.

> **Filtered vector search.** With RLS and `org_id` filters, HNSW returns the top-k *before*
> filtering, which can under-fill results when one org is a small fraction of the data.
> pgvector's iterative index scans (`SET hnsw.iterative_scan = relaxed_order`) address this.
> Retrieval tests in CI include a multi-org dataset to catch regressions.

---

## Conversations (chatbot)

**conversations**

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| org_id | uuid | |
| customer_id | uuid FK null | Null for anonymous widget visitors until they share an email. |
| channel | enum: `WIDGET, PORTAL` | |
| status | enum: `ACTIVE, HANDED_OFF, RESOLVED, ABANDONED` | |
| ticket_id | uuid FK null | Set on handoff. |
| summary | text null | Rolling summary for long conversations (memory). |
| resolved_by_ai | bool null | Customer confirmed the answer helped (deflection metric). |
| rating | smallint null | Thumbs up/down at the end. |
| visitor_fingerprint | text null | Hashed, for rate limiting only. |
| created_at, last_message_at | timestamptz | |

**conversation_messages**: `(id, org_id, conversation_id, role enum(USER, ASSISTANT, EVENT),
content, citations jsonb, tool_calls jsonb, provider_content jsonb null, confidence real null,
ai_run_id null, created_at)`. `citations` stores `[{chunk_id, source_id, title, cited_text,
url}]`. `provider_content` keeps the exact content blocks the model returned (including
thinking and tool-use blocks), so the next request replays the history unchanged (see
[04-ai-pipeline.md §6](04-ai-pipeline.md#6-customer-chatbot-agent)).

---

## AI operations

**ai_runs** (one row per LLM or embedding call made by a feature)

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| org_id | uuid | |
| feature | enum: `TRIAGE, SUMMARY, DRAFT, CHAT, CONDENSE_QUERY, EVAL_JUDGE` | |
| prompt_name, prompt_version | text | From the prompt registry. |
| model, model_served | text | Requested vs actually served (differs after a fallback). |
| status | enum: `SUCCESS, ERROR, REFUSAL, FALLBACK, TIMEOUT, SKIPPED` | |
| input_tokens, output_tokens, cache_read_tokens, cache_write_tokens | int | |
| cost_usd | numeric(12,6) | From the pricing table in config. |
| latency_ms, ttft_ms | int | Time to first token for streamed calls. |
| retrieval | jsonb null | Chunk IDs + scores used (for debugging grounding). |
| confidence | real null | Feature-level confidence (see AI pipeline doc). |
| error_code | text null | |
| ticket_id, conversation_id | uuid null | |
| trace_id, request_id | text | Links to logs/traces. |
| created_at | timestamptz | Index `(org_id, created_at)`, `(org_id, feature, created_at)` |

Prompts and completions are **not** stored by default (customer PII). Setting
`AI_STORE_PAYLOADS=true` in development stores redacted payloads in `ai_run_payloads` for
debugging.

**ai_feedback**: `(id, org_id, ai_run_id, membership_id null, customer_id null, kind
enum(DRAFT_SENT_UNCHANGED, DRAFT_SENT_EDITED, DRAFT_DISCARDED, TRIAGE_OVERRIDDEN,
ANSWER_HELPFUL, ANSWER_UNHELPFUL), data jsonb, created_at)`. `data` holds the overridden
field and values or the normalized edit distance.

---

## Notifications and audit

**notifications**: `(id, org_id, user_id, type, title, body, link, read_at, created_at)`.
Index `(user_id, read_at, created_at desc)`.

**audit_logs** (append-only; the app database role has no UPDATE/DELETE grant)

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| org_id | uuid null | Null for global events such as a failed login for an unknown email. |
| actor_user_id | uuid null | |
| action | text | `auth.login`, `auth.login_failed`, `member.role_changed`, `ticket.merged`, `knowledge.deleted`, `export.csv`, `settings.updated`… |
| target_type, target_id | text, uuid null | |
| ip, user_agent | text | |
| data | jsonb | |
| created_at | timestamptz | |

---

## Optional (later phases)

`webhook_endpoints(id, org_id, url, secret_hash, events text[], is_active)`,
`webhook_deliveries(id, endpoint_id, event, payload, status, attempts, next_attempt_at)`,
`api_keys(id, org_id, name, prefix, key_hash, scopes, last_used_at, revoked_at)`,
`email_channels(...)` for inbound email. These are added only when their features are built.

---

## Tenancy and row-level security

Two database roles:

- `supportai_owner` owns the schema and runs migrations.
- `supportai_app` is used by the API and worker. It is not the table owner, so RLS applies.
  It has no UPDATE/DELETE on `audit_logs`.

Each request (and each job) opens a transaction and runs
`SELECT set_config('app.org_id', :org_id, true)`. Policies on every tenant table:

```sql
ALTER TABLE tickets ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON tickets
  USING (org_id = current_setting('app.org_id', true)::uuid)
  WITH CHECK (org_id = current_setting('app.org_id', true)::uuid);
```

If the setting is missing, `current_setting(..., true)` returns NULL and the policy matches no
rows (fail closed). Pre-auth lookups (login by email, widget key → org) go through a small set
of `SECURITY DEFINER` functions instead of disabling RLS.

The application layer still filters by `org_id` explicitly. RLS is the safety net that turns a
forgotten filter into an empty result instead of a data leak. `tests/security/` creates two
orgs and asserts that every list/detail endpoint for org A returns nothing from org B.
