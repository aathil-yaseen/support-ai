# 05 — Frontend Architecture

Status: **Proposed (Phase 3)** · Next.js 16 (App Router) · React 19 · TypeScript (strict)

## 1. Product surfaces

| Surface | Users | Route root |
|---|---|---|
| Agent workspace | OWNER, ADMIN, AGENT | `/app/...` |
| Customer portal | Customers of an org | `/portal/[orgSlug]/...` |
| Chat widget | Website visitors | `/embed/[publicKey]` (rendered inside an iframe) + `public/widget.js` loader |
| Public pages | Everyone | `/`, `/login`, `/register`, `/forgot-password`, `/reset-password`, `/invite/[token]`, `/privacy`, `/terms` |

The v1 pages `/privacy`, `/terms` and `/data-deletion` are kept and restyled.

---

## 2. Routes

```
src/app/
├── (public)/                 page.tsx (product landing), privacy, terms, data-deletion
├── (auth)/                   login, register, forgot-password, reset-password, invite/[token]
├── app/                      agent workspace (requires staff session)
│   ├── layout.tsx            sidebar, top bar (search ⌘K, notifications, availability, user menu)
│   ├── inbox/                ticket views: My open · Unassigned · All · At risk · Breached · Waiting
│   │   └── [view]/page.tsx   list + ticket workspace side by side on wide screens
│   ├── tickets/[number]/     full-page ticket workspace
│   ├── customers/            list + [id] profile with interaction history
│   ├── conversations/        chatbot transcripts (review, handoff status)
│   ├── knowledge/            sources list, upload, URL import, FAQ & article editor
│   │   ├── [sourceId]/       detail: versions, chunks, re-ingest, visibility
│   │   └── playground/       retrieval test console
│   ├── analytics/            Overview · Agents · Categories · AI
│   └── settings/             Organization · Members · Teams · Categories · SLA · AI · Widget · Audit log
├── portal/[orgSlug]/         login, register, tickets, tickets/new (with live deflection), tickets/[id], chat
└── embed/[publicKey]/        widget chat UI (no app chrome, minimal JS)
```

---

## 3. Key screens

**Ticket workspace (the core screen)**

```
┌───────────────┬─────────────────────────────────────────┬────────────────────────────┐
│ Ticket list   │ #1042  Refund not received   [OPEN ▾]   │ AI Assistant               │
│ (filters,     │ HIGH · Billing · NEGATIVE · SLA 2h 14m   │ ┌ Summary ───────────────┐ │
│  saved views, │─────────────────────────────────────────│ │ Customer was charged…  │ │
│  bulk select) │ Thread                                  │ └────────────────────────┘ │
│               │  👤 Customer · 10:02                     │ ┌ Triage (AI) ───────────┐ │
│               │  🔒 Internal note · Sam · 10:15          │ │ Category  Billing  ✎   │ │
│               │  🧑 Agent reply · 10:20                  │ │ Priority  HIGH     ✎   │ │
│               │─────────────────────────────────────────│ └────────────────────────┘ │
│               │ [Reply | Internal note]                 │ ┌ Suggested reply ───────┐ │
│               │ ┌─────────────────────────────────────┐ │ │ streamed draft with    │ │
│               │ │ composer · attachments · macros     │ │ │ [1][2] citations       │ │
│               │ └─────────────────────────────────────┘ │ │ [Insert] [Regenerate]  │ │
│               │ Status on send: [Waiting for customer▾] │ └────────────────────────┘ │
│               │                                         │ Similar resolved · Dups    │
│               │                                         │ Customer · Timeline        │
└───────────────┴─────────────────────────────────────────┴────────────────────────────┘
```

- Live updates through WebSocket: new messages appear, status changes reflect, and a
  "customer is typing" indicator shows.
- Keyboard shortcuts: `j/k` next/prev ticket, `r` reply, `n` note, `a` assign to me,
  `⌘↵` send.
- Internal notes have a distinct background and lock icon, so they can't be confused with
  public replies.

**Knowledge base:** source table with status badges (Pending → Processing → Ready / Failed with
reason, live via WebSocket), drag-and-drop upload, URL import dialog, FAQ editor, source detail
with version history and chunk inspector.

**Retrieval playground:** enter a query, choose audience (customer/agent), see the ranked chunks
with vector, keyword, fused and rerank scores, and which ones pass the threshold. Optional
"Generate answer" shows the grounded answer with citations and the confidence breakdown.

**Analytics:** KPI tiles (FRT, resolution time, SLA compliance, CSAT, AI deflection), trend
charts, agent leaderboard table, category/sentiment breakdown, AI tab (cost per day, tokens,
latency, draft acceptance, triage override rate). Date range picker and CSV export on each
report.

**Customer portal:** branded with the org name, "My tickets" list, ticket thread (public
messages only), new-ticket form that shows matching help articles while the customer types
(deflection), CSAT prompt on resolved tickets, and the chat assistant.

**Widget:** launcher bubble → chat panel with streaming answers, numbered citations linking to
sources, "Was this helpful?", and a "Talk to a human" button that asks for an email and creates a
ticket.

---

## 4. Code structure

```
frontend/src/
├── app/                      routes only: thin pages that compose feature components
├── components/
│   ├── ui/                   shadcn/ui primitives (button, dialog, table, …), owned in-repo
│   └── common/               EmptyState, ErrorState, PageHeader, DataTable, StatusBadge,
│                             PriorityBadge, SlaTimer, Markdown (sanitized), FileDropzone…
├── features/
│   ├── auth/                 session provider, login/register forms, route guards
│   ├── tickets/              api.ts (query/mutation hooks), components/, schemas.ts (zod)
│   ├── ai-assistant/         panel, streaming draft hook (SSE), citation rendering
│   ├── knowledge/  customers/  analytics/  settings/  notifications/  portal/  widget/
├── lib/
│   ├── api/                  schema.d.ts (generated), client.ts (openapi-fetch + auth middleware),
│   │                         sse.ts (typed SSE reader)
│   ├── realtime/             WebSocket client, reconnect with backoff, event → cache updates
│   ├── query-client.ts       TanStack Query defaults
│   └── utils.ts              formatting (dates, durations, relative time)
├── styles/globals.css        design tokens (CSS variables), Tailwind v4 theme
└── tests/                    Vitest unit/component tests; e2e/ for Playwright
```

Rules: pages do not call `fetch` directly; every API call goes through a feature hook
built on the typed client. No API base URL is hard-coded (v1 had it in 11 places). The app calls
relative `/api/v1/...` paths that Next.js rewrites to the backend.

---

## 5. State management

| State | Tool | Notes |
|---|---|---|
| Server data | TanStack Query | Query keys per resource (`['tickets', filters]`, `['ticket', id]`). Optimistic updates for status/assign. |
| Real-time | WebSocket → `queryClient.setQueryData` / `invalidateQueries` | One connection per tab, shared by a React context. |
| Auth session | React context + memory | Access token held in memory only. Refresh happens via httpOnly cookie on load and on 401 (single-flight). |
| URL state | `searchParams` | Filters, sort, selected ticket, date ranges, so views are shareable and survive refresh. |
| Form state | react-hook-form + zod | Zod schemas mirror backend limits. |
| UI-only state | `useState` / small context | Sidebar collapse, theme (next-themes). No global store library needed. |

---

## 6. Auth handling in the browser

1. Login → API returns the access token in the body and sets the refresh cookie
   (`HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth`).
2. The token is kept in memory. On page load, the session provider calls `/auth/refresh` to
   restore the session.
3. The `openapi-fetch` middleware attaches `Authorization`, and on 401 runs one shared
   refresh then retries once. If the refresh fails, it redirects to `/login?next=...`.
4. Route protection: a server-side check in `app/layout.tsx` (presence of the refresh cookie)
   redirects early; the API remains the real authority.
5. Logout calls `/auth/logout` and clears the query cache.

Nothing sensitive is stored in `localStorage` (v1 stored the JWT and the user there).

---

## 7. Design system

- **Brand continuity:** keeps v1's green identity, refined into a restrained palette: neutral
  slate surfaces, one emerald accent for primary actions and focus, semantic colors for
  status, priority and SLA (with text labels, never color alone).
- **Tokens:** CSS variables for color, radius, spacing, shadow, typography, defined for light
  and dark themes (`next-themes`, follows the system by default).
- **Typography:** Geist Sans for UI, Geist Mono for IDs/code; a compact type scale tuned for
  dense agent screens.
- **Components:** shadcn/ui (Base UI primitives = accessible keyboard and screen-reader
  behavior) customized to the tokens; lucide icons; sonner toasts; cmdk command palette;
  TanStack Table for lists; Recharts for analytics.
- **Required states for every data view:** loading (skeletons shaped like the content),
  empty (explains what goes here + primary action), error (message + retry + request ID),
  success feedback (toast), disabled AI state ("AI not configured" with a link to settings).
- **Responsive:** agent workspace collapses to list → ticket → AI panel (as a sheet) on tablet
  and mobile; portal and widget are mobile-first.
- **Accessibility target:** WCAG 2.2 AA. Visible focus, contrast-checked tokens, labelled form
  fields, `aria-live` region for streamed AI text, reduced-motion support.

---

## 8. Widget delivery

- `public/widget.js` (small, framework-free, < 5 KB gzipped) reads
  `data-key` from its `<script>` tag, injects a launcher button and an iframe pointing at
  `/embed/{publicKey}`.
- The iframe isolates styles and scripts from the host site. The API sends
  `Content-Security-Policy: frame-ancestors <allowed origins>` for embed pages, so only
  allowed sites can embed it.
- The host page and iframe communicate through `postMessage` with origin checks (open/close,
  unread count only).

---

## 9. Testing

| Level | Tool | Covers |
|---|---|---|
| Unit / component | Vitest + Testing Library | Badges, SLA timer math, forms + validation, SSE parser, auth refresh middleware |
| E2E | Playwright against Docker Compose stack | Register org → invite agent → customer creates ticket in portal → AI triage visible → agent drafts & sends reply → customer sees reply live → CSAT; KB upload → playground finds it; widget chat → handoff creates ticket |
| Accessibility | `@axe-core/playwright` on key pages | No serious violations |

E2E flows that need the LLM run in the nightly job with a real API key; PR E2E runs with AI
disabled and checks the documented degraded states.
