#!/usr/bin/env python3
"""Generate in-depth interview answer PDF for Crackstack Architecture Q1-Q15."""

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.lib.colors import HexColor
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, PageBreak, Table, TableStyle, KeepTogether
)
from reportlab.lib.enums import TA_LEFT, TA_CENTER, TA_JUSTIFY

OUTPUT_PATH = "C:/Users/ACER/Desktop/PrepOs/Crackstack_Interview_Answers_Q1-15.pdf"

PRIMARY_TEAL = HexColor("#1D9E75")
CORAL = HexColor("#D85A30")
DARK_GRAY = HexColor("#2D3748")
MEDIUM_GRAY = HexColor("#4A5568")
LIGHT_GRAY = HexColor("#F5F7FA")
WHITE = HexColor("#FFFFFF")
CODE_BG = HexColor("#F0F4F8")
BORDER = HexColor("#D8DEE7")


def q(question, answer_paragraphs):
    return {"question": question, "answer": answer_paragraphs}


ANSWERS = []

ANSWERS.append(q(
    "Q1. Describe the overall architecture of Crackstack. How do the frontend, backend, database, Redis, and AI services interact?",
    [
        "Crackstack is a two-tier web application. The <b>frontend</b> is a React 18 + Vite + TypeScript SPA hosted on Vercel. The <b>backend</b> is a Python FastAPI application (async, SQLAlchemy 2.0) hosted as a container on Render. The <b>database</b> is PostgreSQL (Neon serverless), and <b>Redis</b> (Upstash) is used as a lightweight cache/blacklist store. AI is <b>provider-agnostic</b>: the backend talks to whichever LLM provider is configured as active (Groq, DeepSeek, OpenAI, Claude, Gemini) through an OpenAI-compatible HTTP client.",
        "Layering inside the backend follows API → Service → Repository → ORM:",
        "• <b>API layer</b> (<code>backend/app/api/v1/</code>): FastAPI routers (auth, users, goals, roadmap, tasks, dashboard, reports, chat, notifications, onboarding, admin, health). Each router only parses HTTP, declares dependencies (auth, DB session), and delegates to a service.",
        "• <b>Service layer</b> (<code>backend/app/services/</code>): business logic such as roadmap generation (<code>services/roadmap.py</code>), daily task generation (<code>services/task.py</code>), chat streaming (<code>services/chat.py</code>).",
        "• <b>Repository layer</b> (<code>backend/app/repositories/</code>): data-access helpers over the SQLAlchemy async session.",
        "• <b>Models</b> (<code>backend/app/models/</code>): ORM models (User, Goal, Roadmap, RoadmapWeek, RoadmapTask, DailyTask, ChatSession, AIProvider, etc.) mapped by Alembic migrations.",
        "Interaction flow: the browser calls <code>/api/v1/*</code> through an axios client (<code>frontend/src/api/client.ts</code>) that attaches a JWT from localStorage and transparently refreshes on 401. The only non-axios streaming call is the AI chat, which uses the native <code>fetch</code> API to consume a Server-Sent Events (SSE) stream from <code>POST /api/v1/chat/message</code> (see Q9). The backend resolves the active AI provider from the <code>ai_providers</code> table (see Q4).",
        "Background work runs via APScheduler (daily task sync at 00:01 UTC) plus startup-time backfill in the FastAPI <code>lifespan</code> (see Q6 and Q11). Redis is only used for JWT token blacklisting and the health check; the database is the source of truth for all domain data.",
    ],
))

ANSWERS.append(q(
    "Q2. Why was a microservice-like separation chosen between frontend (Vercel) and backend (Render) instead of a monolithic deployment?",
    [
        "This is a <b>two-service split, not full microservices</b>: a static SPA (Vercel) and a stateless API (Render). The motivation is deployment reality, not service discovery or message queues.",
        "1. <b>Frontend on Vercel</b>: the React build is pure static output served by a global CDN (<code>vercel.json</code> rewrites all routes to <code>index.html</code> for SPA routing). This gives us free edge caching, HTTPS, and instant deploys with zero backend involvement.",
        "2. <b>Backend on Render</b>: FastAPI runs in a Docker container (see <code>backend/Dockerfile</code> and <code>backend/start.sh</code>, which runs <code>alembic upgrade head</code> then gunicorn + uvicorn workers). Render provides container lifecycle, health checks, and env-var management.",
        "3. <b>Independent release cadence</b>: frontend changes (styling, UX) do not require a backend deploy and vice-versa. The contract between them is only the HTTP API.",
        "Why not a monolith? A true monolith would still need the SPA served somewhere. Splitting at this boundary keeps the API process free of static-asset concerns, lets each side scale independently, and keeps the deployment surface small.",
        "Why not more services? The workload is a CRUD + AI application. Breaking the API into auth/roadmap/task/chat services would add network hops, distributed-transaction complexity, and operational overhead without tangible benefit. The existing <b>process-level</b> layers (API/service/repository) already give separation of concerns. PostgreSQL (Neon) and Redis (Upstash) are managed separately, so the 'datastores as services' angle is already covered.",
        "Trade-off acknowledged: two platforms to configure (env vars, CORS, domains), and the frontend must always know the backend origin. CORS is therefore explicitly configured (see Q8).",
    ],
))

ANSWERS.append(q(
    "Q3. Explain the data flow when a user visits `/tasks/today` for the first time in a new week.",
    [
        "The endpoint is <code>GET /api/v1/tasks/today</code> in <code>backend/app/api/v1/tasks.py</code> (mounted under the <code>/api/v1</code> prefix). The flow:",
        "1. <b>Auth dependency</b>: <code>get_current_user</code> (<code>api/deps.py</code>) reads the Bearer token, checks Redis blacklist, decodes the JWT, and loads the user row. If invalid, a structured 401 is returned.",
        "2. <b>DB session</b>: the <code>get_db</code> dependency (<code>core/database.py</code>) yields an <code>AsyncSession</code> from a 20-connection pool (max_overflow 10) and commits/rolls back around the request.",
        "3. <b>Service call</b>: <code>task_service.get_today_tasks(db, user_id, task_date)</code> delegates to <code>daily_task_repository.get_today(...)</code>, which selects <code>DailyTask</code> rows for that user and date.",
        "4. <b>First visit of a new week</b>: no daily tasks exist yet for today, so the repository returns an empty list. This is by design: the filling of the week happens <b>outside the request path</b>, by the scheduler. At 00:01 UTC <code>daily_task_sync_job</code> (<code>tasks/scheduler.py</code>) iterates all active goals and:",
        "   a. calls <code>sync_active_week(db, user_id, goal_id, today)</code> (<code>services/roadmap.py</code>), which flips each <code>RoadmapWeek.status</code> to <code>pending / active / done</code> based on its <code>start_date</code>;",
        "   b. resolves the active week via <code>_get_active_week(...)</code> (status == 'active');",
        "   c. calls <code>task_service.generate_daily_tasks_for_week(db, user_id, week_id)</code> (<code>services/task.py</code>), which creates the 7-day plan.",
        "5. <b>Generation algorithm</b>: roadmap tasks (sorted by <code>sort_order</code>) are assigned a <code>task_date</code> within the week (falling back to <code>assigned_date</code> if set, else week start, or distributed via <code>i % 7</code> for tasks missing a date). Tasks without an existing daily-task match are created with <code>source='roadmap'</code>. Then <code>_fill_daily_target</code> adds one 'Self-study: ... (N min)' ad-hoc filler per day so each day sums to <code>daily_study_hours × 60</code> minutes (see Q32).",
        "6. <b>Snapshot update</b>: after generation, a <code>progress_snapshot</code> for today is written (tasks_completed=0, tasks_total, study_time_minutes) so the dashboard reflects the plan immediately.",
        "7. <b>Response</b>: the now-populated list is returned to the SPA, which renders it with React Query and skeleton loaders. Because generation is idempotent (matches on <code>source_task_id</code>, <code>week_id</code>, <code>source='roadmap'</code>), re-runs do not duplicate roadmap tasks.",
        "Note: if the app starts mid-week (e.g., after a deploy), the startup <code>lifespan</code> also runs <code>sync_active_week</code> for active goals and backfills <code>assigned_date</code> (see Q11), so a user opening the app is not blocked even if the scheduler hasn't run yet.",
    ],
))

ANSWERS.append(q(
    "Q4. How does the system handle timezone differences between the user, the server (UTC), and the database?",
    [
        "The strategy is: <b>store nothing timezone-aware; compute dates per-user on the way out</b>.",
        "• <b>Server default</b>: the scheduler uses <code>date.today()</code> (<code>tasks/scheduler.py</code>) which, in the server's UTC container, is the UTC date. Token expiry and other absolute times use <code>datetime.now(timezone.utc)</code> (<code>core/security.py</code>).",
        "• <b>User timezone detection</b>: <code>utils/timezone.py</code> exposes <code>get_user_timezone(request, user_timezone)</code>. It reads the <code>X-User-Timezone</code> HTTP header (falling back to the user's stored timezone, else UTC), validates it against <code>zoneinfo.available_timezones()</code>, and returns a <code>ZoneInfo</code> object. The frontend sends this header so <code>get_today_in_timezone(tz)</code> can compute the user's actual 'today'.",
        "• <b>Week boundaries</b>: <code>get_current_week_start</code> returns the Monday of the current week, and <code>get_week_start_from_goal(goal.start_date, week_number)</code> computes week N's Monday from the goal start. Roadmap weeks store concrete <code>start_date</code> values; <code>sync_active_week</code> marks a week active when <code>start_date &lt;= today &lt;= start_date+6</code>.",
        "• <b>Why the header, not the DB</b>: PostgreSQL <code>DATE</code> columns and Python <code>date</code> objects have no timezone; interpreting a date is inherently user-specific. By keeping <code>task_date</code> as a plain date computed in the user's zone, we avoid storing fragile offsets and stay correct across server location changes.",
        "• <b>DST</b>: because we compare dates (not instants) and use <code>zoneinfo</code> for the user's wall-clock date, daylight-saving transitions don't shift a 'day' — the user's calendar date is what matters. The one caveat is that a UTC 00:01 scheduler run can occur at a slightly different local time for the user, which is acceptable for daily task generation.",
    ],
))

ANSWERS.append(q(
    "Q5. What are the trade-offs of using a single PostgreSQL database vs. splitting read/write replicas for this workload?",
    [
        "Currently: <b>one PostgreSQL database</b>, accessed asynchronously via <code>create_async_engine</code> (<code>core/database.py</code>) with <code>pool_size=20</code>, <code>max_overflow=10</code>, <code>pool_pre_ping=True</code>. No replicas.",
        "<b>Why single DB is fine right now:</b>",
        "• The traffic is low and mixed; there is no hot-spot read path that outpaces writes. The chat/roadmap features are latency-tolerant (AI dominates response time).",
        "• Simplicity: one connection string, one migration target, no replication lag, no failover routing, no write/read split logic in repositories.",
        "• Data integrity: multi-table transactions (goal → roadmap → weeks → tasks → snapshots) stay ACID in one engine without distributed-transaction concerns.",
        "<b>When replicas would pay off:</b>",
        "• <b>Read-heavy scale</b>: dashboards, reports, and session history are read-mostly. A read replica serving <code>GET</code> endpoints (dashboard, reports, chat sessions) would offload the primary.",
        "• <b>Analytics isolation</b>: heavy report scans could run on a replica so OLTP queries aren't starved.",
        "<b>Costs of replicas:</b>",
        "• <b>Replication lag</b>: async replicas can serve stale data — a 'mark done' toggle followed by an immediate dashboard read could show old numbers. Mitigation: route post-write reads to the primary, or accept eventual consistency on non-critical reads.",
        "• <b>Operational complexity</b>: failover, replica promotion, and connection routing need tooling; Neon makes replicas easy but still adds surface area.",
        "• <b>Write path unchanged</b>: replicas don't help writes at all; our writes are the transactional core.",
        "Verdict: single database is the right call for this workload. The future lever is PostgreSQL's built-in logical replication + a tiny read-router in <code>get_db</code>, not a premature split (pgvector is already a future RAG need on the same primary).",
    ],
))

ANSWERS.append(q(
    "Q6. Describe how the `daily_task_sync_job` scheduler works at 00:01 UTC. What happens if the server is down at that time?",
    [
        "<b>Mechanism</b>: APScheduler's <code>AsyncIOScheduler</code> (<code>tasks/scheduler.py</code>) is created at module level and started in <code>setup_scheduler()</code>, which is called from the FastAPI lifespan (so it lives and dies with the app process). The job <code>daily_task_sync_job</code> is registered as a cron trigger: <code>hour=0, minute=1</code> (UTC).",
        "At runtime it opens its own <code>async_session_factory()</code> session (independent of request sessions) and:",
        "1. Selects all goals where <code>is_active == True</code>.",
        "2. For each goal: calls <code>sync_active_week(db, goal.user_id, goal.id, today)</code> to roll week statuses (pending/active/done). Errors are caught per-goal so one bad goal can't abort the batch.",
        "3. For each goal: resolves the active week (<code>_get_active_week</code>: joins Roadmap on user+goal+is_active, filters <code>status == 'active'</code>) and calls <code>generate_daily_tasks_for_week</code> to materialize the 7-day plan (idempotent — see Q3).",
        "4. Commits once at the end; the whole job is wrapped in try/except and logged.",
        "<b>If the server is down at 00:01 UTC:</b> the run is simply missed — APScheduler's in-process scheduler has no persisted store configured (no SQLAlchemyJobStore), so there is no catch-up execution. Consequences are limited because of three safety nets:",
        "• <b>Startup backfill</b>: the <code>lifespan</code> in <code>main.py</code> runs <code>sync_active_week</code> for all active goals and backfills <code>assigned_date</code> on roadmap tasks missing one, so week status is corrected on next boot.",
        "• <b>Idempotent generation</b>: when the job runs the following day, <code>generate_daily_tasks_for_week</code> detects existing roadmap daily tasks via <code>source_task_id</code> and only fills gaps (and ad-hoc filler targets), so a missed day self-heals without duplicating roadmap tasks.",
        "• <b>No data loss</b>: the plan is derivable from roadmap data at any time; daily tasks are a materialized view of roadmap tasks.",
        "Improvement to propose in an interview: move the schedule to a separate worker/renderer (one process owns the scheduler) or persist jobs with APScheduler's SQLAlchemy store + misfire_grace_time, so missed runs are recovered. Also consider lazy generation on first <code>GET /tasks/today</code> for the week as a belt-and-braces fallback.",
    ],
))

ANSWERS.append(q(
    "Q7. How would you scale the backend horizontally? What stateful components need special handling?",
    [
        "The backend is <b>mostly stateless</b>, which is what makes horizontal scaling feasible. To scale: run N gunicorn/uvicorn processes (or N Render instances) behind a load balancer, all pointed at the same PostgreSQL and Redis.",
        "<b>What is already safe to duplicate:</b>",
        "• <b>JWT auth</b> is stateless — any instance can verify a token with the shared key (or RSA public key). No session stickiness needed.",
        "• <b>Database sessions</b>: SQLAlchemy pools per-process; <code>pool_pre_ping=True</code> drops dead connections. Add <code>pool_recycle</code> tuning and keep <code>pool_size</code> per instance reasonable so N instances don't exhaust Neon's connection limit.",
        "• <b>File-free domain logic</b>: roadmap/task/chat services hold no local state.",
        "<b>Stateful components that need special handling:</b>",
        "• <b>APScheduler</b> (the big one): the daily job is registered in every process's lifespan. With multiple instances all running <code>daily_task_sync_job</code>, they would race to generate the same tasks. Generation is idempotent (roadmap tasks match on <code>source_task_id</code>) and <code>_fill_daily_target</code> now deletes-then-creates ad-hoc fillers to avoid duplicates, but the clean fix is to run the scheduler in exactly one process — e.g., a dedicated 'worker' service, or guard with a Redis lock (<code>SET key EX 60 NX</code>) so only one instance executes the batch.",
        "• <b>In-memory rate limiter</b> (<code>core/rate_limit.py</code>): per-process state means limits are per-instance, not global. At scale, move limits to Redis with a fixed-window or token-bucket counter so the limit holds across instances.",
        "• <b>Redis client</b>: <code>core/redis.py</code> creates one shared connection; fine per process. The blacklist is in Redis, so it's already shared.",
        "• <b>Migrations</b>: <code>alembic upgrade head</code> runs on every instance start (<code>start.sh</code>). With rolling deploys this is usually fine (idempotent, short), but a better pattern is a separate one-shot migration step before scaling out to avoid brief lock contention.",
        "• <b>Logging/observability</b>: structured JSON logs should be centralized (Sentry/Logtail), otherwise debugging spans instances.",
    ],
))

ANSWERS.append(q(
    "Q8. Explain the CORS configuration strategy. Why is `ALLOWED_ORIGINS` a JSON array instead of a comma-separated string?",
    [
        "<b>Configuration</b> (<code>core/config.py</code>):",
        "<code>ALLOWED_ORIGINS: List[str] = [\"http://localhost:5173\", \"http://localhost:3000\"]</code>",
        "A Pydantic <code>field_validator(..., mode=\"before\")</code> on <code>parse_allowed_origins</code> normalizes the raw env value: if it's already a list it's used as-is; otherwise it tries <code>json.loads</code>; and only as a last resort splits on commas. The middleware registration in <code>main.py</code> passes <code>allow_origins=settings.ALLOWED_ORIGINS</code>, <code>allow_credentials=True</code>, <code>allow_methods=[\"*\"]</code>, <code>allow_headers=[\"*\"]</code> to Starlette's <code>CORSMiddleware</code>.",
        "<b>Why a JSON array instead of a comma-separated string?</b>",
        "• <b>Type safety</b>: Pydantic validates a <code>List[str]</code> — a malformed value fails loudly at startup instead of silently producing a wrong origin string.",
        "• <b>Origins contain no commas, but they do contain colons and slashes</b>; comma-splitting is lossy if anyone ever needs an origin with a comma (path variants, multiple ports). JSON is unambiguous and self-describing in env files.",
        "• <b>Validation-first, fallback-tolerant</b>: the validator still supports legacy comma-separated input (e.g., in local dev), so this is backward compatible.",
        "<b>How the middleware uses it</b>: on an incoming request with an <code>Origin</code> header, Starlette checks whether the origin is in the list. If matched and <code>allow_credentials=True</code>, it echoes the exact origin in <code>Access-Control-Allow-Origin</code> and sets <code>Access-Control-Allow-Credentials: true</code>. This is why we can't use <code>\"*\"</code> — wildcards are forbidden with credentials — so an explicit allow-list is mandatory given the frontend sends JWT cookies/headers.",
        "Preflight: browser sends <code>OPTIONS</code> for non-simple requests (e.g., JSON POST with Authorization header); the middleware short-circuits it with the appropriate allow headers before it reaches routers.",
        "<b>Production</b>: the env var must list the Vercel domain(s) (e.g., <code>[\"https://crackstack.vercel.app\"]</code>) while keeping localhost origins for dev. That's why it's configurable rather than hardcoded.",
    ],
))

ANSWERS.append(q(
    "Q9. How does the frontend communicate with the AI chat streaming endpoint? What protocol is used?",
    [
        "<b>Protocol</b>: Server-Sent Events (SSE) over plain HTTP POST. The endpoint <code>POST /api/v1/chat/message</code> (<code>api/v1/chat.py</code>) returns <code>StreamingResponse(..., media_type=\"text/event-stream\")</code>.",
        "<b>Backend streaming</b> (<code>services/chat.py</code>):",
        "• <code>stream_response</code> first yields a control event <code>{\"type\": \"session_id\", \"session_id\": ...}</code> (creating a session if none was supplied), then iterates <code>send_message</code>.",
        "• <code>send_message</code> persists the user message, builds a context object (<code>build_context</code>: active goal + current/best streak), constructs messages as <code>[system, user]</code>, and calls <code>stream_response(messages, db)</code> (the AI generator) which opens the OpenAI-compatible client (<code>core/ai.get_active_ai_client</code>), sets <code>stream=True</code>, and yields each <code>delta.content</code> chunk as it arrives.",
        "• After the stream completes, the assistant reply is persisted (with <code>extra_metadata.context</code>) and, if the session was still titled 'New Chat', it is auto-titled from the first 50 chars of the user message.",
        "• Events are formatted as <code>data: {json}\n\n</code> — each line is an SSE data frame.",
        "<b>Frontend consumption</b> (<code>ChatPage.tsx</code>):",
        "• Uses native <code>fetch</code> (not axios) because the axios client would buffer the whole body; we need the stream. It POSTs <code>{message, session_id}</code> with the Bearer token.",
        "• Reads via <code>response.body.getReader()</code> + <code>TextDecoder</code>, accumulates bytes into a line buffer, splits on <code>\\n</code>, and processes lines starting with <code>data: </code>. Malformed lines are skipped in a try/catch.",
        "• For <code>type === \"session_id\"</code> it updates <code>sessionId</code> state (and back-fills the optimistic user bubble); for <code>type === \"chunk\"</code> it appends content to the optimistic assistant bubble, giving the typewriter effect.",
        "• On network/HTTP failure it removes the optimistic messages; <code>isStreaming</code> gates re-entry.",
        "Why SSE over WebSockets? SSE is a one-way server→client stream over a normal POST — no persistent connection, no new protocol, auto-reconnects are trivial, and the request carries the JWT like any other call. WebSockets would be overkill for a single response stream.",
    ],
))

ANSWERS.append(q(
    "Q10. What happens when the AI provider API is unavailable? How is error handling implemented?",
    [
        "There are two distinct consumers of the AI client, each with its own degradation strategy.",
        "<b>1. Chat streaming</b> (<code>services/chat.py</code>):",
        "• <code>get_active_ai_client(db)</code> (<code>core/ai.py</code>) wraps provider lookup in try/except: if there is no active provider row, or the client construction fails, it returns <code>(None, None, None)</code>.",
        "• If the client is None, <code>stream_response</code> yields the plain-text message: <i>'AI chat is not configured. Please configure an AI provider in the admin panel.'</i> This is streamed as an SSE chunk so the UI still shows a graceful message.",
        "• If the client exists but the call fails (invalid key, network, 5xx), the exception is caught in <code>stream_response</code>, logged, and a chunk is yielded: <i>'Sorry, I encountered an error: {exc}'</i>. The HTTP connection itself stays 200 (SSE), so the frontend renders the message rather than crashing.",
        "• The user message was already persisted before the call; the error text is persisted as the assistant message too, so history is consistent.",
        "<b>2. Roadmap generation</b> (<code>services/roadmap.py</code>):",
        "• <code>_call_ai_api</code> calls the client and requests JSON via <code>response_format={\"type\": \"json_object\"}</code>. On any exception, or if the JSON is missing a <code>weeks</code> array, it logs a warning and returns <code>_fallback_roadmap()</code> — a built-in 4-week template with concrete study/practice/review tasks.",
        "• <code>RoadmapService.generate_roadmap</code> even guards the top-level call: if the first AI call raises, it retries with an empty prompt, which again degrades to the fallback.",
        "• The fallback is silently used, so the user still gets a usable roadmap — at the cost of it being generic.",
        "<b>Key design points</b>: AI failures never take down the API; failures are logged with <code>logger.warning</code>/<code>logger.error</code>; the API returns structured HTTP errors for pre-call conditions but keeps streaming for in-flight AI errors. There is no retry/backoff against the provider yet — a candidate improvement would add exponential backoff and, for roadmap generation, surfacing a notice that a template was used.",
    ],
))

ANSWERS.append(q(
    "Q11. How does the `startup` lifespan in `main.py` coordinate DB migrations, provider seeding, and backfill tasks?",
    [
        "<code>main.py</code> defines an async context manager <code>lifespan(app)</code> registered on <code>FastAPI(..., lifespan=lifespan)</code>. Its startup half runs once when the app begins, opening a single <code>async_session_factory()</code> session and performing, in order:",
        "1. <code>setup_logging(level, fmt)</code> — configure structured logging before anything logs.",
        "2. <code>setup_scheduler()</code> — start APScheduler (registers the daily job). Done early so background jobs exist for the process's lifetime.",
        "3. <code>await seed_default_providers(db)</code> (<code>core/seed_providers.py</code>) — inserts Groq, DeepSeek, OpenAI, Claude, Gemini provider rows if they don't exist; the first provider with a non-empty API key is marked active. This makes AI usable right after first boot without manual admin setup.",
        "4. <b>Backfill missing week start dates</b> — selects <code>RoadmapWeek</code> rows where <code>start_date IS NULL</code> and recomputes them from the goal via <code>get_week_start_from_goal(goal.start_date, week.week_number)</code>.",
        "5. <b>Backfill missing task dates</b> — selects <code>RoadmapTask</code> where <code>assigned_date IS NULL</code> and <code>week_id IS NOT NULL</code>, then sets <code>assigned_date = week.start_date + (sort_order % 7)</code> and <code>day_offset = day + 1</code>.",
        "6. <code>sync_active_week</code> for every active goal — ensures week statuses are correct before any user reads them (covers scheduler downtime).",
        "7. <b>Admin promotion</b> — if <code>ADMIN_EMAIL</code> is configured and that user exists, flip <code>is_superuser = True</code>. In <code>development</code> with no <code>ADMIN_EMAIL</code>, it seeds a local admin <code>admin@crackstack.dev / admin123</code> (verified + superuser).",
        "8. <code>db.commit()</code>.",
        "The entire block is wrapped in try/except: a failure logs a warning but <b>does not crash the app</b> — FastAPI still starts, and requests can proceed (the scheduler and DB pool are already up). The shutdown half (<code>yield</code> then <code>await close_redis()</code>) cleanly closes the Redis client.",
        "<b>Relationship to Alembic migrations</b>: migrations are not run here — they run at container start in <code>start.sh</code> (<code>alembic upgrade head</code>) before gunicorn launches. So the ordering is: migrate schema → start app → lifespan backfills data-level inconsistencies (idempotent, so safe to run on every boot).",
    ],
))

ANSWERS.append(q(
    "Q12. What is the role of the `APScheduler` in the application? How does it integrate with FastAPI's lifespan?",
    [
        "<b>Role</b>: APScheduler (<code>AsyncIOScheduler</code>, <code>tasks/scheduler.py</code>) owns all time-based background work — currently exactly one job, <code>daily_task_sync_job</code>, a cron that fires at 00:01 UTC daily. It is the engine that 'fills' each user's week so that by the time a user opens the app, today's plan already exists. Without it, daily tasks would never be created (they are generated in batches, not per-request — see Q3).",
        "<b>Integration with FastAPI's lifespan</b>:",
        "• <code>scheduler = AsyncIOScheduler()</code> is module-level, and <code>setup_scheduler()</code> registers the job (<code>id='daily_task_sync'</code>, <code>replace_existing=True</code>) and calls <code>scheduler.start()</code>.",
        "• <code>setup_scheduler()</code> is invoked from the <code>lifespan</code> in <code>main.py</code>. Because <code>AsyncIOScheduler</code> runs coroutines on the same event loop, and the lifespan guarantees the loop is active during app lifetime, the job can safely use the async engine.",
        "• The scheduler is intentionally NOT created per-request; it's a long-lived singleton aligned with process lifecycle. The lifespan's shutdown half (<code>yield</code>) lets us do cleanup like <code>close_redis()</code>; APScheduler would also stop when the loop closes.",
        "• The job opens its own DB session from <code>async_session_factory()</code>, so it never competes with request sessions and never depends on a request to run.",
        "<b>Why a scheduler and not just lazy generation?</b> Lazy generation on <code>GET /tasks/today</code> would work but pushes batch work into the request path and creates a stampede at '8am local' peaks. The scheduler prefetches the plan at a quiet hour. The trade-off (a batch can be missed if down — see Q6) is mitigated by idempotent generation and startup backfill.",
        "Candidate improvements for scale: single-worker ownership or a Redis lock to prevent duplicate execution across instances (see Q7), and a SQLAlchemy job store for durable cron state.",
    ],
))

ANSWERS.append(q(
    "Q13. Describe the health check endpoint. What dependencies does it verify (DB, Redis)?",
    [
        "<code>GET /api/v1/health</code> (<code>api/v1/health.py</code>):",
        "1. <b>Database check</b>: executes <code>SELECT 1</code> via the <code>get_db</code> session dependency. On exception, <code>db_status = \"unhealthy\"</code>.",
        "2. <b>Redis check</b>: calls <code>get_redis()</code> and then <code>r.ping()</code>. On exception (or if Redis was already marked unavailable — <code>core/redis.py</code> sets <code>_redis_unavailable</code> after a failed connect), <code>redis_status = \"unhealthy\"</code>.",
        "3. Returns a JSON body:",
        "<code>{ \"status\": \"healthy\" | \"degraded\", \"version\": \"0.1.0\", \"checks\": { \"database\": ..., \"redis\": ... } }</code>",
        "<b>Status semantics</b>: <code>healthy</code> only when BOTH database and Redis are healthy; otherwise <code>degraded</code> (never hard-fails — the app is designed to run without Redis, so 'degraded' is honest).",
        "<b>Usage</b>: Render's container health-check probes this endpoint; it is also used by uptime monitors and by operators to distinguish app-alive vs. dependencies-alive.",
        "<b>Design note</b>: it's a <i>readiness/liveness</i> probe, not a deep-diagnostic endpoint. For richer ops you'd add per-dependency latency, DB connection pool stats, and maybe a check that the AI provider row is present. Note that in the current local setup, with Redis down, the endpoint correctly returns <code>degraded</code> while the app keeps serving requests — demonstrating graceful degradation.",
    ],
))

ANSWERS.append(q(
    "Q14. How would you implement a feature flag system for gradual rollouts of new AI models?",
    [
        "Crackstack already has the seed of this: the <code>ai_providers</code> table has <code>is_active</code>, <code>is_enabled</code>, <code>active_model</code>, and <code>models</code> columns, and <code>core/ai.get_active_ai_client</code> resolves exactly one provider/model per call. A rollout system would build on this. Design options:",
        "<b>Option A — percent rollout (recommended first step)</b>:",
        "Add fields to <code>ai_providers</code>: <code>rollout_percent int default 100</code> and <code>rollout_bucket_base int</code>. In <code>get_active_ai_client</code>, compute a stable hash of the user_id (e.g., <code>hash(user_id) % 100</code>) and pick the new model only when the bucket &lt; rollout_percent. This is deterministic per user, so a user doesn't flap between models on consecutive calls (important for chat consistency).",
        "<b>Option B — user allow-list / admin opt-in</b>:",
        "Add <code>User.ai_provider_id</code> (or a per-user model override). If set, it wins; otherwise fall back to the global active provider. This enables targeted beta groups and A/B testing (see also: log which model answered each chat message via <code>extra_metadata</code>).",
        "<b>Option C — env-config + DB overrides</b>:",
        "Keep <code>settings.GROQ_MODEL</code>/<code>DEEPSEEK_MODEL</code> etc. as defaults but let the DB row override them. Feature flags like <code>FEATURE_*</code> in env could gate 'experimental models only in dev'.",
        "<b>Implementation details</b>:",
        "• A small <code>feature_flags</code> table (<code>name</code>, <code>value</code>/<code>JSONB</code>, <code>rollout_percent</code>) with a cached lookup (Redis) read per request, falling back to DB.",
        "• For AI specifically, a <code>model_promotions</code> table linking provider_id + model + percentage, with a promotion scheduler ('promote to 100% after 3 days at 5% error-free').",
        "• <b>Observability</b>: every chat/roadmap call must record which provider+model was used (already partially possible via <code>extra_metadata.context</code> on chat messages) and error rates, so you can compare before/after.",
        "• <b>Kill switch</b>: setting <code>is_active</code> or the promotion percent to 0 is an instant global rollback, and <code>is_enabled=False</code> fully removes a provider from selection.",
        "The existing single-active-provider model means the cheapest v1 is: add <code>rollout_percent</code> to <code>ai_providers</code>, hash user_id in <code>get_active_ai_client</code>, and monitor via the logged provider/model.",
    ],
))

ANSWERS.append(q(
    "Q15. What is the request/response cycle for a typical API call? Include middleware, dependencies, and error handling.",
    [
        "Trace for a typical authenticated read, e.g. <code>GET /api/v1/tasks/today</code>:",
        "1. <b>HTTP → ASGI</b>: Uvicorn (via gunicorn <code>UvicornWorker</code> in prod, or <code>uvicorn</code> in dev) accepts the request and builds the Starlette <code>Request</code>.",
        "2. <b>Security-headers middleware</b> (<code>main.py</code>): the response passes back through <code>add_security_headers</code>, which sets <code>X-Content-Type-Options: nosniff</code>, <code>X-Frame-Options: DENY</code>, <code>X-XSS-Protection: 1; mode=block</code>, <code>Strict-Transport-Security</code>, and <code>Cache-Control: no-store</code>. (Applied on the way out.)",
        "3. <b>Rate-limit middleware</b> (<code>core/rate_limit.py</code>): an in-memory <code>InMemoryRateLimiter</code> (BaseHTTPMiddleware) counts requests per client IP in a 60s sliding window (default 100). Over limit → immediate <code>429</code> JSON <code>{\"error\":\"Too Many Requests\",\"code\":\"RATE_LIMIT_EXCEEDED\",...}</code>. Disabled via <code>RATE_LIMIT_ENABLED</code>.",
        "4. <b>CORS middleware</b>: for requests with an <code>Origin</code>, matches against <code>ALLOWED_ORIGINS</code>; non-matching origins are rejected by the browser (no CORS headers), matching ones get the allow-origin + credentials headers. <code>OPTIONS</code> preflights short-circuit here.",
        "5. <b>Routing</b>: path <code>/api/v1/tasks/today</code> matches the <code>tasks</code> router; dependencies resolve:",
        "   a. <code>get_db</code> yields an <code>AsyncSession</code> (pooled, <code>pool_pre_ping</code>).",
        "   b. <code>get_current_user</code> (<code>api/deps.py</code>): OAuth2PasswordBearer extracts the token; checks Redis blacklist; <code>decode_token</code> verifies signature/expiry; loads the user; raises structured 401s otherwise.",
        "6. <b>Endpoint → Service → Repository</b>: <code>tasks.today</code> calls <code>task_service.get_today_tasks</code> → <code>daily_task_repository.get_today</code> → SQLAlchemy SELECT.",
        "7. <b>Response</b>: FastAPI serializes the Pydantic response model to JSON; <code>get_db</code> commits the session on success; middleware stack sends the response back.",
        "8. <b>Error handling</b> (<code>main.py</code> exception handlers):",
        "   • <code>HTTPException</code> → status + <code>detail</code> (kept as-is if it's already a dict like <code>{\"error\",\"code\",\"details\"}</code>, else wrapped).",
        "   • <code>AppException</code> (<code>core/exceptions.py</code>) → <code>exc.to_dict()</code> structured body.",
        "   • Unhandled <code>Exception</code> → <code>500</code> with code <code>INTERNAL_ERROR</code>; message hidden unless <code>DEBUG</code>.",
        "   • Inside <code>get_db</code>: any exception triggers rollback before the handler returns the error response, so partial writes never leak.",
        "On streaming endpoints (<code>/chat/message</code>) the same cycle applies up to the endpoint, but the endpoint returns a <code>StreamingResponse</code> so the body is produced incrementally and AI errors are streamed inline (see Q10) rather than raising an HTTP error mid-stream.",
    ],
))


def build_pdf():
    doc = SimpleDocTemplate(
        OUTPUT_PATH,
        pagesize=A4,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        'Title', parent=styles['Title'], fontSize=26, leading=32,
        textColor=PRIMARY_TEAL, spaceAfter=6, alignment=TA_CENTER, fontName='Helvetica-Bold',
    )
    subtitle_style = ParagraphStyle(
        'Subtitle', parent=styles['Normal'], fontSize=13, leading=17,
        textColor=CORAL, spaceAfter=18, alignment=TA_CENTER, fontName='Helvetica-Oblique',
    )
    section_style = ParagraphStyle(
        'SectionHeader', parent=styles['Heading1'], fontSize=17, leading=21,
        textColor=PRIMARY_TEAL, spaceBefore=14, spaceAfter=6, fontName='Helvetica-Bold',
    )
    body_style = ParagraphStyle(
        'Body', parent=styles['Normal'], fontSize=10.5, leading=16,
        textColor=DARK_GRAY, spaceBefore=4, spaceAfter=6, alignment=TA_JUSTIFY,
    )
    footer_style = ParagraphStyle(
        'Footer', parent=styles['Normal'], fontSize=8, leading=10,
        textColor=HexColor("#9AA3B2"), alignment=TA_CENTER,
    )

    story = []

    # Cover
    story.append(Spacer(1, 1.2 * inch))
    story.append(Paragraph("Crackstack", title_style))
    story.append(Paragraph("In-Depth Interview Answers - Architecture &amp; System Design (Q1-Q15)", subtitle_style))
    story.append(Spacer(1, 0.3 * inch))
    story.append(Paragraph(
        "Detailed, codebase-grounded answers to the first 15 interview questions. Each answer cites the "
        "actual files and functions implemented in this repository (FastAPI, SQLAlchemy, React, PostgreSQL, Redis).",
        ParagraphStyle('CoverDesc', parent=styles['Normal'], fontSize=11, leading=16,
                       textColor=MEDIUM_GRAY, alignment=TA_CENTER),
    ))
    story.append(Spacer(1, 0.5 * inch))
    story.append(Paragraph(
        "Stack: FastAPI / React 18 / PostgreSQL / Redis / Tailwind / Vercel / Render / Neon / Upstash",
        ParagraphStyle('CoverMeta', parent=styles['Normal'], fontSize=10, leading=14,
                       textColor=HexColor("#9AA3B2"), alignment=TA_CENTER),
    ))
    story.append(PageBreak())

    # TOC
    story.append(Paragraph("Table of Contents", section_style))
    toc_data = [["#", "Question"]]
    for i, a in enumerate(ANSWERS, 1):
        toc_data.append([str(i), a["question"].split(". ", 1)[1]])
    toc_table = Table(toc_data, colWidths=[0.4 * inch, 6.1 * inch])
    toc_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), PRIMARY_TEAL),
        ('TEXTCOLOR', (0, 0), (-1, 0), WHITE),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 10),
        ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 1), (-1, -1), 9.5),
        ('TEXTCOLOR', (0, 1), (-1, -1), DARK_GRAY),
        ('GRID', (0, 0), (-1, -1), 0.5, colors_grey()),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [WHITE, LIGHT_GRAY]),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
    ]))
    story.append(toc_table)
    story.append(PageBreak())

    # Answers
    for i, a in enumerate(ANSWERS, 1):
        block = []
        block.append(Paragraph(a["question"], section_style))
        for para in a["answer"]:
            block.append(Paragraph(para, body_style))
        block.append(Spacer(1, 0.12 * inch))
        story.append(KeepTogether(block))

    story.append(Spacer(1, 0.5 * inch))
    story.append(Paragraph(
        "— End of Document —",
        ParagraphStyle('EndMark', parent=styles['Normal'], fontSize=10, leading=14,
                       textColor=CORAL, alignment=TA_CENTER, fontName='Helvetica-BoldOblique'),
    ))
    story.append(Paragraph(
        f"Generated for Crackstack Project - In-Depth Answers Q1-Q15 - {len(ANSWERS)} questions",
        footer_style,
    ))

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    print(f"PDF generated: {OUTPUT_PATH}")


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont('Helvetica', 8)
    canvas.setFillColor(HexColor("#9AA3B2"))
    canvas.drawCentredString(A4[0] / 2.0, 0.5 * inch, f"Page {doc.page}")
    canvas.restoreState()


def colors_grey():
    from reportlab.lib import colors
    return colors.lightgrey


if __name__ == "__main__":
    build_pdf()
