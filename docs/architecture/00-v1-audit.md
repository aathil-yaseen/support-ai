# 00 — v1 Audit (Phase 1)

Audit of the `master` branch (commit `69d788e`) performed on 2026-12-14 before the v2 redesign.
Every finding below was confirmed by reading the source.

## v1 architecture

Next.js 16 (client-only pages) → NestJS 12 + Prisma 7 → PostgreSQL + pgvector, plus a Python
FastAPI "AI service" called over HTTP. About 4,700 lines of frontend code in 11 page files and
about 1,100 lines of backend code. No Docker, CI, or Python dependency file.

## Findings

### AI implementation
- Classification, sentiment, summarization and response generation in `ai-service/main.py`
  are keyword `if/else` rules with hard-coded confidence values (0.85 / 0.90). There is no LLM.
- "Summary" concatenates the title and description. "Response" pastes retrieved chunks into a
  fixed template.
- The only real model is `all-MiniLM-L6-v2` for embeddings. Vector search has no ANN index,
  the 0.5 similarity cutoff was never measured, and the search query is duplicated.

### Security
| ID | Issue | Location |
|---|---|---|
| S1 | Any authenticated user can read or post messages on any ticket (no ownership check) | `messages.controller.ts`, `messages.service.ts` |
| S2 | Customers receive internal AI analyses and can trigger AI endpoints | `tickets.service.ts#getTicketById` |
| S3 | All knowledge documents and chunks visible to customers | `GET /knowledge/documents` |
| S4 | AI service unauthenticated, address hard-coded in 6 places | tickets/knowledge services |
| S5 | 1-day JWT stored in `localStorage`; no refresh/revocation; client-only logout | auth, all pages |
| S6 | No rate limiting, 6-char passwords, no reset flow, no security headers, public Swagger | `main.ts`, DTOs |
| S7 | Non-integer IDs on message routes cause 500 errors | `messages.controller.ts` |

### Correctness
- All 8 unit spec files are unmodified scaffolds that cannot resolve their dependencies. The
  e2e test expects `GET /` but `AppController` is not registered.
- Migrations never run `CREATE EXTENSION vector`, so a fresh database fails.
- Knowledge ingestion is not transactional (partial chunks on failure). Documents cannot be
  updated or deleted.
- `Notification` model unused. Audit covers ticket actions only. No assignee/SLA/category fields.
- Frontend: "Forgot password", "Remember me" and Google sign-in do nothing; message avatar
  decided by `userId === 1`; client sends `userId: 1` in message bodies; no UI to change
  ticket status/priority; page title "Create Next App"; metrics computed client-side from
  an unpaginated list; `console.log` of ticket and retrieval data.

### Kept for v2
Roles, ticket statuses and priorities, ownership rules, validation limits, sentence-aware
chunking idea, pgvector, the green brand identity and screen concepts, the privacy/terms pages.
