# PrepOS (Crackstack) — Interview Preparation Reference

> **Purpose of this file**: This is a self-contained reference document for a full-stack software
> engineering interview. Give this file to ChatGPT (or use it yourself) to run mock interviews,
> deep-dive Q&A, and behavioral (STAR) practice. Everything below is derived from the actual
> codebase — file paths, function names, and implementation details are real.

---

## 1. Elevator Pitch (60 seconds)

> "I built a full-stack exam-preparation platform called **Crackstack**. It lets a user set a
> study goal — for example 'Software Engineer at Google' — and the backend calls an LLM
> (OpenAI/Groq/DeepSeek) to auto-generate a **multi-week study roadmap** with 42–70 concrete
> tasks per week. A **daily task scheduler** then distributes those tasks onto a calendar,
> backfills self-study time to meet the user's daily hour target, and tracks completion.
> The app also has a **streaming AI mentor chat** that knows the user's goal and streak,
> progress dashboards with heatmaps, weekly AI-generated reports, notifications, and an admin
> panel for managing AI providers. Backend is **FastAPI + async SQLAlchemy + PostgreSQL + Redis**,
> frontend is **React + TypeScript + Zustand + TanStack Query**, deployed on Render/Vercel with
> Neon and Upstash."

---

## 2. Tech Stack (know versions & why)

### Backend
| Layer | Choice | Why / Notes |
|-------|--------|-------------|
| API framework | FastAPI 0.115+ | Async-native, auto OpenAPI docs, Pydantic v2 validation |
| ORM | SQLAlchemy 2.0 (asyncio) | Type-annotated `Mapped[]` columns, async sessions |
| DB driver | asyncpg | Async PostgreSQL driver |
| Migrations | Alembic 1.14 | 6 migration files in `alembic/versions/` |
| Validation/config | Pydantic v2 + pydantic-settings | `Settings` class reads `.env`, has computed `@property` for DB/Redis URLs |
| Auth | python-jose (JWT), bcrypt | HS256 or RS256 (if RSA key paths set), access + refresh rotation |
| Cache/blacklist | redis (async) + hiredis | Token blacklist, graceful degradation when Redis down |
| Background jobs | APScheduler 3.x (`AsyncIOScheduler`) | Daily 00:01 cron job |
| AI client | openai (AsyncOpenAI) | OpenAI-compatible factory (`core/ai.py`) |
| Async HTTP | httpx | Health checks, external calls |
| Email | SMTP (config present) + SendGrid | Env-driven |
| Error tracking | sentry-sdk | `SENTRY_DSN` optional |
| Prod server | gunicorn + uvicorn workers | `start.sh`: `alembic upgrade head` then gunicorn |

### Frontend
| Layer | Choice | Why / Notes |
|-------|--------|-------------|
| UI | React 18 + TypeScript 5.7 | Strict typing |
| Build | Vite 6 | Fast dev + build |
| Routing | react-router-dom 7 | Nested routes via `<AppLayout />` outlet |
| Server state | @tanstack/react-query 5 | `useQuery`/`useMutation`, cache invalidation |
| Client state | Zustand 5 | `authStore`, `goalStore`, `notificationStore` |
| HTTP | Axios | Interceptors attach JWT + auto-refresh on 401 |
| Styling | Tailwind CSS 3.4 | Custom classes in `index.css` (glass, shimmer, glow) |
| Dates | date-fns | (in package.json) |

### Infra
- Docker Compose (dev + prod), multi-stage Dockerfiles
- CI: GitHub Actions (`.github/workflows/ci.yml`) — ruff + mypy, pytest w/ coverage (real Postgres service), tsc build
- Deploy targets: Render (backend), Vercel (frontend), Neon (Postgres), Upstash (Redis)

---

## 3. Architecture (draw this from memory)

```
Browser (React SPA)
   │  HTTPS + JWT Bearer / REST + SSE streaming
   ▼
FastAPI (Gunicorn/Uvicorn, Render)
   │
   ├── AI client factory ──────────────► OpenAI / Groq / DeepSeek (OpenAI-compatible)
   ├── APScheduler (00:01 daily job)
   ├── Redis (Upstash) ── token blacklist
   └── PostgreSQL (Neon) ── SQLAlchemy async
```

**Layering on the backend** (this is important to be able to explain):
```
api/v1 routers  (HTTP concerns)
      │
deps.py         (get_current_user, require_superuser, get_db)
      │
services/       (business logic: task, roadmap, auth, chat, dashboard, report...)
      │
repositories/   (data access; base.py has generic CRUD, e.g. create/get/update/delete)
      │
models/         (SQLAlchemy ORM)
core/           (config, security, ai, redis, rate_limit, logging, exceptions)
```

---

## 4. Core Domain: How "daily tasks" actually work

This is the **most technical** part — expect deep questions here.

### Flow
1. User completes onboarding → a `Goal` is created (`target_role`, `target_company`,
   `duration_months`, `daily_study_hours`, `skill_level`, `weak_areas`, `start_date`, `target_date`).
2. `POST /roadmap/generate` → `RoadmapService.generate_roadmap()` builds a detailed prompt from
   the goal (`_build_prompt`) → calls `_call_ai_api` → LLM returns JSON `{weeks: [{week_number,
   title, description, tasks: [{task_text, category, time_estimate}]}]}`.
   - Weeks are persisted as `RoadmapWeek` with `start_date = get_week_start_from_goal(goal.start_date, week_number)`
     (Monday-start week derived from the goal's start date).
   - Tasks persisted as `RoadmapTask` with `assigned_date = week_start + (day_offset - 1)`.
   - **Fallback**: if no AI provider or the AI call fails, `_fallback_roadmap()` returns 4 static
     template weeks (fundamentals → intermediate → advanced → mock tests). No AI = still works.
3. Daily materialization: `TaskService.generate_daily_tasks_for_week()` (`services/task.py`)
   - Finds the active roadmap + target week (`week_id` or `auto_select_week` based on
     `(today - goal.start_date).days // 7`).
   - **Idempotent**: checks existing daily tasks by `source_task_id` before creating new ones;
     reuses/moves dates instead of duplicating.
   - Distributes roadmap tasks without `assigned_date` across the week (`i % 7`).
   - **`_fill_daily_target()`** fills each day up to `daily_study_hours * 60` minutes with
     ad-hoc tasks `"Self-study: {week_title} ({remaining} min)"`, `source="ad-hoc"`.
     - **Race-condition fix (key bug story)**: it deletes all undone ad-hoc tasks for the week
       *before* recreating, to prevent duplicate fillers when the job runs repeatedly.
   - Writes a `progress_snapshot` for today.
4. Scheduled: `tasks/scheduler.py` → `daily_task_sync_job()` at 00:01 UTC runs
   `sync_active_week()` (marks weeks done/active/pending by comparing dates to today) then
   regenerates daily tasks for each active goal's active week.
5. Lazy on-demand: `GET /tasks/today` auto-generates the week if nothing exists yet
   (`dashboard_service.get_dashboard` also triggers `assign_weekly_tasks`).

### Toggling a task → progress + streak
`toggle_task()` flips `is_done`, then recomputes today's completed/total/study-time and calls
`progress_repository.update_snapshot()` + `update_streak()`.

- `progress_snapshots`: one row per `(user_id, snapshot_date)` (unique constraint), holds
  `tasks_completed`, `tasks_total`, `study_time_minutes`, `categories_*`.
- `user_streaks`: `current_streak`, `best_streak`, `last_active_date`.

### Topic coverage (dashboard)
- Computed live from `daily_tasks` categories over the last 30 days
  (`daily_task_repository.get_category_stats`), **not** from snapshots — this was a bug fix
  (snapshots were stale).
- Categories: `study`, `practice`, `review`, `project`, `reading` (from task `category`).

### Dashboard metrics
- `overall_progress = max(time_progress, task_progress)`
- `completion_rate = overall_progress * 100`
- `avg_study_time = total_study_minutes / snapshot_count`
- Activity heatmap: last 30 days, backfilled to 0 for missing days.

---

## 5. Auth & Security (deep-dive material)

- **Registration** → bcrypt-hashed password, creates email-verification token, issues access+refresh.
- **Access token**: 15 min (HS256 w/ SECRET_KEY, or RS256 if `RSA_PRIVATE_KEY_PATH` set).
  Claims: `exp`, `sub`, `type`, `iat`, `jti`.
- **Refresh token**: 30 days, `type=refresh`; SHA-256 hash stored in `refresh_tokens` table
  (never store the raw token). **Rotation**: on `/auth/refresh`, old token hash is revoked and a
  new pair issued → replaying a used refresh token fails.
- **Logout**: access token blacklisted in Redis with TTL = remaining expiry (`blacklist:{token}`);
  refresh token revoked in DB. Redis uses `setex`, so blacklist is self-expiring.
- **Dependencies** (`api/deps.py`):
  - `get_current_user`: verifies Bearer token → checks Redis blacklist → decodes JWT → loads user.
  - `require_superuser`: checks `is_superuser` flag (403 if not).
- **Redis resilience**: `get_redis()` pings on first use; if it fails, sets `_redis_unavailable`
  and the app runs degraded (blacklist checks return False, no crash). Good "graceful degradation"
  talking point.
- **Password reset / email verify tokens**: stored with expiry (1h / 24h).
- **OAuth**: Google via `google-auth` id_token verification; links account by provider id or
  matches existing email.
- **Security headers middleware** in `main.py`: `nosniff`, `DENY` frame options, HSTS,
  `Cache-Control: no-store`.
- **CORS**: `ALLOWED_ORIGINS` from env (JSON array parsed by a Pydantic validator).
- **Rate limiting**: `core/rate_limit.py` is an in-memory per-IP sliding window
  (`BaseHTTPMiddleware`). Note: **in-memory = per-process**, not distributed — a good
  "what would you improve" answer (move to Redis-based, e.g. SlowAPI).

---

## 6. AI Integration

- `core/ai.py::get_active_ai_client(db)` reads the **active** `ai_providers` row
  (name, api_key, base_url, active_model) and returns an `AsyncOpenAI` client pointed at any
  OpenAI-compatible base URL. So adding a provider = inserting a DB row; the admin UI
  (`AdminProviders.tsx`) does this.
- **Chat** (`services/chat.py`): `send_message` persists the user message → builds a
  **context-aware system prompt** (user's goal + streak, JSON payload) → streams LLM tokens →
  persists assistant message. Streaming is implemented with SSE frames:
  `{type:"session_id"}`, `{type:"chunk", content}`, `{type:"done"}`. Frontend `ChatPage.tsx`
  reads the stream with `fetch` + `ReadableStream` reader + manual SSE parser (split on `\n`,
  lines starting with `data: `).
- **Roadmap generation** & **weekly reports** both use the same `get_active_ai_client` with
  `response_format={"type":"json_object"}` and strict JSON schema validation, plus fallback
  templates on failure.
- If no provider is configured, chat returns a friendly message; roadmap/report use fallbacks.

---

## 7. Database Schema (know the relationships)

- `users` — auth + profile; `is_superuser`, `is_verified`, `auth_provider`.
- `goals` — one **active** goal per user enforced by **partial unique index**
  (`ix_unique_active_goal_per_user` WHERE `is_active = true`). Nice detail to mention.
- `roadmaps` → `roadmap_weeks` (1:N, cascade delete) → `roadmap_tasks` (1:N, cascade delete).
  `roadmap_tasks` also carry `goal_id`, `user_id`, `day_offset`, `assigned_date`, `is_completed`.
- `daily_tasks` — materialized per-day tasks; `source` = `roadmap` | `ad-hoc`;
  `source_task_id` links back to `roadmap_tasks`; `week_id` → `roadmap_weeks`.
- `progress_snapshots` — daily rollup, unique `(user_id, snapshot_date)`.
- `user_streaks` — one per user.
- `chat_sessions` → `chat_messages` (session_id, role, content, extra_metadata JSON).
- `ai_providers` — LLM config (api_key, base_url, models list, active_model, is_active, is_enabled).
- `notifications`, `audit_logs`, `refresh_tokens`, `email_verifications`, `password_resets`,
  `oauth_accounts`, `reports`, `user_preferences`.

---

## 8. Frontend Architecture (be ready to explain)

- **Routing** (`App.tsx`): public routes (`/login`, `/register`, `/forgot-password`,
  `/reset-password`) + protected routes nested inside `<AppLayout />` (sidebar/header/drawer,
  admin-aware menu).
- **Auth flow**: `authStore` persists access + refresh tokens in `localStorage`;
  `loadUser()` on app boot restores the session; axios request interceptor attaches Bearer token;
  **response interceptor** catches 401 → calls `/auth/refresh` → retries original request
  (single-flight not implemented — improvement idea). On refresh failure → clear + redirect `/login`.
- **State split**: React Query for server state (goals, sessions, dashboards) + Zustand for
  client/global state (auth, active goal, unread notifications). `queryClient.clear()` on
  login/logout to drop stale cache.
- **Chat SSE**: native `fetch` (not axios) because of streaming; manual `data:` line parsing.
- **Admin page** (`AdminProviders.tsx`): lists provider cards, activate/edit modal — gated in UI
  by `is_superuser`.

---

## 9. Deployment & Ops

- **Backend (Render)**: Docker build from `backend/Dockerfile` (multi-stage:
  builder → development → production; production uses non-root `app` user, healthcheck on
  `/api/v1/health`). Entrypoint `start.sh`: `alembic upgrade head` then
  `gunicorn ... --worker-class uvicorn.workers.UvicornWorker --workers 4`.
- **Frontend (Vercel)**: Vite build → `dist/`; `vercel.json` SPA rewrites `/(.*) → /index.html`.
  Env var `VITE_API_BASE_URL` (no dev proxy; client calls API directly).
- **DB (Neon)**: `DATABASE_URL=postgresql://...?sslmode=require`; config strips query params for
  asyncpg and rewrites `postgresql://` → `postgresql+asyncpg://` automatically.
- **Redis (Upstash)**: REST URL + token converted to `rediss://` connection in `config.redis_url`.
- **Prod compose** (`docker-compose.prod.yml`): 2 backend replicas (deploy limits),
  container healthchecks, log rotation (json-file, 10m x3), `restart: unless-stopped`.
- **CI**: GitHub Actions on push/PR to main → backend lint (ruff, mypy) → backend tests with
  real Postgres service container + coverage → frontend typecheck + build → deploy stub.

---

## 10. Recent Bug Fixes & Changelog (perfect behavioral material)

| Bug | Root cause | Fix |
|-----|-----------|-----|
| Duplicate filler tasks | `_fill_daily_target()` recreated ad-hoc tasks each run | Delete all undone ad-hoc tasks for the week **before** recreating (`services/task.py`) |
| Stale topic coverage | Dashboard read categories from old snapshots | Compute category stats live from `daily_tasks` last 30 days |
| Avg study time = 0 | Study time never written to snapshots | `toggle_task()` now writes `study_time_minutes` to `progress_snapshots` |
| Logout on reload | `loadUser()` treated any error as auth failure | Only clear tokens on 401; preserve tokens on other errors |
| Report completion_rate wrong | Pydantic field alias mismatch | Fixed field alias between schema and service |
| asyncpg URL rejects libpq params | `?sslmode=` etc. passed to asyncpg | Strip query params / convert prefix in `config.database_url` |
| Admin missing | No way to promote users | `ADMIN_EMAIL` env var promoted to superuser on startup; dev seed `admin@crackstack.dev / admin123` |

---

## 11. Design Decisions & Trade-offs (own these)

1. **Materialize daily tasks vs compute on the fly** — we denormalize roadmap tasks into
   `daily_tasks` per day so a user can *edit/delete/complete* a specific day without affecting
   the canonical plan. Trade-off: must keep the two in sync (idempotent generation, lazy + cron).
2. **Provider-agnostic AI** — instead of hardcoding one LLM, store provider config in DB and use
   `AsyncOpenAI` against any compatible base_url. Trade-off: only OpenAI-compatible APIs work,
   but adds OpenAI, Groq, DeepSeek, and any proxy for free.
3. **Refresh token rotation + DB hash** — store only SHA-256 hashes; revoke on use. Trade-off:
   one extra DB write per refresh; security win (detect replay, no raw tokens leaked).
4. **In-memory rate limiter** — simple, zero infra; not shared across processes. Would replace
   with Redis (SlowAPI) at scale.
5. **SSE for streaming chat** — simpler than WebSockets for one-way token streaming, works
   through standard proxies; we persist the full message after streaming completes.
6. **Async end-to-end** — FastAPI + asyncpg + async SQLAlchemy + async Redis for high concurrency
   with modest resources.
7. **Fallback content when AI is down** — roadmap/report generation degrades to static templates
   so core product flow still works (availability > perfect personalization).

---

## 12. Behavioral (STAR) — suggested stories

**S1 — Duplicate filler tasks (bug fix, race condition)**
- *Situation*: Users saw repeated "Self-study" tasks appearing after the daily cron ran.
- *Task*: Make daily-task generation idempotent and safe under repeated/concurrent runs.
- *Action*: Traced `_fill_daily_target()` in `services/task.py`; implemented delete-before-create
  for undone ad-hoc tasks; made roadmap-task materialization idempotent by matching
  `source_task_id`; added fallback to `week_start` for out-of-range dates.
- *Result*: No more duplicates; regeneration reuses/moves existing rows instead of inserting.

**S2 — Stale dashboard topic coverage**
- *Situation*: Topic coverage numbers disagreed with actual completed tasks.
- *Action*: Investigated the snapshot pipeline, found snapshots weren't being updated on all
  paths. Switched topic coverage to compute live from `daily_tasks` over the last 30 days.
- *Result*: Dashboard now reflects real-time completion.

**S3 — Logout-on-reload regression**
- *Situation*: A non-auth API error (e.g. transient 5xx) cleared the user's session on page reload.
- *Action*: Fixed `loadUser()` in `authStore` to only clear tokens on 401, keep them otherwise.
- *Result*: Sessions survive transient errors; UX stabilized.

**S4 — Deployment config for managed services**
- *Situation*: asyncpg rejected Neon's `?sslmode=require` and Upstash's REST URL.
- *Action*: Added computed properties in `config.py` (`database_url`, `redis_url`) to normalize
  URLs, strip libpq params, and translate Upstash REST creds into `rediss://`.
- *Result*: Same codebase runs locally with Docker and in production on Render/Neon/Upstash.

---

## 13. Likely Technical Questions + One-Line Answers

**Backend**
- "Why FastAPI?" → async, typed, auto-docs, Pydantic v2 integration.
- "How do you manage DB sessions?" → `async_session_factory` + `get_db` dependency (commit/rollback/close in `finally`), `expire_on_commit=False`.
- "How is auth enforced?" → JWT via OAuth2PasswordBearer dependency; Redis blacklist; `require_superuser` for admin.
- "How do you handle concurrent task generation?" → idempotent by `source_task_id`; delete-before-create for fillers.
- "How would you scale the scheduler?" → APScheduler in-process is fine now; move to Celery/Redis queue or serverless cron + idempotent endpoint for scale.
- "What happens if Redis is down?" → degraded mode; blacklist checks skip; no crash.
- "Why store refresh token hashes?" → leak-proof at rest; enables rotation/replay detection.
- "How do you keep roadmap ↔ daily tasks consistent?" → single generation function used by both cron and lazy path; matches on `source_task_id`; startup backfill repair.
- "Explain the partial unique index on goals." → enforces at most one active goal per user *only when is_active=true* (Postgres `WHERE` clause).

**Frontend**
- "Why both React Query and Zustand?" → Query = server cache/keying; Zustand = client-wide auth/goal/notifications; avoid putting server state in Zustand.
- "How does token refresh on 401 work?" → axios response interceptor calls `/auth/refresh`, updates storage, retries original request.
- "How is streaming chat parsed?" → `fetch` + `ReadableStream.getReader()` + `TextDecoder` + manual `data:` line splitting.

**General**
- "How would you add a feature X?" (e.g. email reminders) → add notification type + APScheduler job or background worker; reuse notification table + frontend badge store.
- "What would you improve?" → Redis-based rate limiting, distributed task queue, tests for SSE parser, frontend E2E (Playwright), CDN caching, real-time notifications (SSE/WebSocket for unread count).

---

## 14. Commands (be ready to demonstrate)

```bash
# Backend
cd backend
pip install -r requirements/dev.txt
alembic revision --autogenerate -m "desc"   # new migration
alembic upgrade head                         # apply
uvicorn app.main:app --reload --port 8000
pytest -v                                   # backend tests
ruff check . && ruff format .

# Frontend
cd frontend
npm install
npm run dev
npm run typecheck      # tsc --noEmit
npm run build          # tsc -b && vite build

# Docker
docker compose up -d postgres redis     # infra only
docker compose up -d --build            # full dev stack
docker build -t prep-backend ./backend  # prod image build
```

---

## 15. Testing (know what's covered)

- `backend/app/tests/test_api/` — endpoint tests: auth, chat, dashboard, goals, health,
  notifications, reports, roadmap, tasks, users (FastAPI TestClient against real Postgres).
- `backend/app/tests/test_services/` — unit-ish service tests: auth, dashboard, goal,
  notification, report, roadmap, task.
- `conftest.py` — fixtures (DB session, test client, auth helpers).
- CI runs with a **real Postgres 16 service container** (`RATE_LIMIT_ENABLED=false` in tests),
  uploads coverage to Codecov.
- Frontend: `tsc --noEmit` + build in CI (no component tests yet — improvement opportunity).

---

## 16. Quick Numbers to Memorize

- Access token: **15 min** · Refresh token: **30 days** · Email verify: **24h** · Reset: **1h**
- Daily cron: **00:01 UTC** · Rate limits: default **100/min**, auth **10/min**
- Tasks per week generated: **42–70** (6–10/day) · Daily target: `daily_study_hours × 60` min
- DB pool: `pool_size=20`, `max_overflow=10`, `pool_pre_ping=True`
- Gunicorn: 4 workers, `--max-requests 10000`
- Heatmap window: 30 days · Topic coverage window: 30 days

---

## 17. Vocabulary / Buzzwords to Use Correctly

`JWT rotation`, `refresh token replay protection`, `token blacklist (Redis TTL)`, `partial unique
index`, `materialized daily tasks`, `idempotent generation`, `race condition / delete-before-create`,
`graceful degradation`, `SSE token streaming`, `context-aware prompting`,
`provider-agnostic LLM adapter (OpenAI-compatible)`, `multi-stage Docker build`, `non-root container`,
`service healthcheck`, `structured JSON logging`, `pydantic-settings env-driven config`,
`async end-to-end`, `N+1 avoidance via joinedload`, `SPA rewrites`.

---

## 18. Potential Weaknesses / Gaps (be honest, then turn into growth plans)

1. Frontend has **no component/E2E tests** yet → plan: add Vitest + React Testing Library + Playwright.
2. Rate limiter is **in-memory** → plan: Redis/SlowAPI.
3. Chat context is limited (only goal + streak, no history beyond current message) → plan: send
   recent session messages as context, cap tokens, add prompt-token budgeting.
4. Scheduler is **in-process APScheduler** → multi-replica risk of duplicate runs (mitigated by
   idempotency); plan: distributed lock or cron + queued jobs.
5. No refresh-token single-flight on the client (concurrent 401s → multiple refresh calls).
6. AI responses are not validated against a hard schema for roadmap tasks in all paths (some
   runtime tolerance) → plan: Pydantic model + retry with repaired prompt.

---

*Prepared from the actual codebase. Use with mock interviews, and make sure you can reproduce the
core `task.py` generation flow from memory — it is the heart of the product.*
