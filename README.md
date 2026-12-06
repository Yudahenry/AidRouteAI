# AidRoute AI

**AI that never erases a victim.** A human-approved triage and dispatch agent for disaster relief.

> **LLM plans, deterministic rules guard, a human decides.**

During a flood or an earthquake, relief coordinators receive hundreds of reports from hotlines, radio and SMS. Many describe the same incident; some say "no one is trapped"; some forget to say where they are. Two classic failures cost lives: a keyword filter escalates "no one is trapped" while a dedup step silently merges two different families on two different roofs into one. AidRoute triages every report, groups duplicates **without ever auto-merging a critical one**, drafts a dispatch with a tool-calling agent behind hard guardrails, and moves stock only when a person approves.

- **Live demo:** <https://aidrouteai.vercel.app> (works in an incognito window; every browser tab gets its own isolated session)
- **Demo video:** [`docs/video/aidroute-demo.mp4`](docs/video/aidroute-demo.mp4) (78 s, silent walkthrough: triage, merge seam, double-tap approve, 3D map)
- **Data:** all reports, places and stock levels are **synthetic, created and labeled by the AidRoute team**.

---

## Architecture

```mermaid
flowchart LR
    subgraph FE["frontend/ — React console (Vercel)"]
        UI[Dispatch board]
    end
    subgraph BE["backend/ — FastAPI (Render, Docker)"]
        F1["F1 Gate<br/>negation-aware, deterministic"]
        F2["F2 Dedup<br/>P0 never auto-merged"]
        F3["F3 Verify<br/>LLM summary, status by code"]
        F4["F4 Planner agent<br/>OpenRouter tool calling"]
        G{{"Guardrails<br/>deterministic"}}
        R["Rule planner<br/>fallback"]
        F5["F5 Human approve<br/>idempotent, row locks"]
    end
    subgraph DB["database/ — PostgreSQL (Neon)"]
        T[(raw_reports · incident_clusters<br/>relief_posts · dispatch_plans · agent_traces)]
    end
    LLM[[OpenRouter API<br/>primary → fallback model]]

    UI -- "X-Session-ID" --> F1 --> F2 --> F3 --> F4 --> G
    G -- "violation ×2 / LLM down / outage / P2" --> R
    G -- ok --> DRAFT[DRAFT plan]
    R --> DRAFT
    DRAFT --> UI
    UI -- "Approve + Idempotency-Key" --> F5
    F3 -. JSON .-> LLM
    F4 -. tools .-> LLM
    F1 & F2 & F3 & F4 & G & F5 -- "F6 traces" --> T
```

The repository is split into three parts:

| Folder | What it is | Deploys to |
|---|---|---|
| [`database/`](database/migrations) | Plain SQL migrations. Invariants live in the schema (CHECK, FK, partial unique index, forward-only status trigger). Applied by the API at startup. | Neon Postgres |
| [`backend/`](backend) | FastAPI + raw SQL (psycopg 3, no ORM), pipeline F1–F6, tests. | Render (Docker) |
| [`frontend/`](frontend) | React + Vite + TypeScript console, vanilla CSS. | Vercel |

Shared synthetic data lives in [`data/`](data); evaluation in [`eval/`](eval); operational scripts in [`scripts/`](scripts).

## How the judging criteria are met

**Technical architecture & engineering depth.**
- Invariants are enforced by PostgreSQL, not only by code: `quantity >= 0`, people stored as a valid range, `UNIQUE (session_id, idempotency_key)`, and a trigger that makes plan status forward-only (`DRAFT → APPROVED | REJECTED`).
- The approve transaction locks plan and post rows with `SELECT … FOR UPDATE`, replays stored responses per idempotency key, and handles the concurrent-commit race. A 20-request concurrency test proves stock is cut exactly once ([output below](#concurrency-test)).
- The LLM never runs inside a transaction. Gate and dedup commit first, the LLM call follows with no lock held, and a second short transaction applies the result. A 12 s LLM call cannot stall a session.
- A layered failure chain: primary model, then fallback model, then one JSON-repair call, then a deterministic fallback.

**Innovation & originality.**
- **Victim-safe dedup.** A report that might duplicate a critical incident is never merged automatically. The console shows the two cards joined by a dashed seam, with the reason (`same location_key riverside, need rescue, similarity 0.38`), and a person chooses *Merge* or *Keep separate*.
- **Negation-aware gate.** "No one is trapped, we need water" never becomes P0, while "no one is injured, but a man is trapped next door" still does.
- **Evidence status computed by code.** `CORROBORATED` requires two distinct sources. The LLM writes summaries; it cannot set a status, even if a report contains a prompt injection asking for one (tested).

**Real-world utility & scalability.**
- People counts are ranges ("8–15 people"), never sums of duplicate reports.
- P0 plans size for the worst case (`max_people`).
- During an LLM outage, triage keeps working: every P0 still gets a draft plan from the rule planner.
- The API is stateless, all queries are session-scoped and indexed, and the path to scale is described [below](#scalability).

**Execution & demo clarity.**
- One-click demo scenario, an outage toggle in the header, and a live agent trace showing each stage, model, tool call, latency and error.
- The test suite has 105 tests: 10 skeleton and demo, 41 gate, 18 dedup, 14 LLM/verify and 22 planner/approve.

## Pipeline

| Stage | File | LLM? | What it does |
|---|---|---|---|
| **F1** Gate | [`gate.py`](backend/app/pipeline/gate.py) | no | Splits text into clauses; a clause with a negation pattern (`no one`, `nobody`, `not injured`, `everyone is safe`, `don't need`, `no evacuation`, …) cannot trigger a priority keyword or a need. Critical keywords → `P0_CRITICAL`; injured / no water / no food / shelter / ≥ 50 people → `P1_HIGH`; else `P2_STANDARD`. Normalizes location via a synthetic gazetteer, needs via keyword map, people as a range (families ×3–×5, "dozens" 24–60). Flags incomplete reports. |
| **F2** Dedup | [`dedup.py`](backend/app/pipeline/dedup.py) | no | Candidates: same session, same `location_key`, overlapping need, last 6 h. Jaccard similarity on stopword-free tokens (counts ignored, because duplicates often disagree on numbers). If either side is P0 → new cluster + merge **suggestion**. Otherwise merge at similarity ≥ `DEDUP_THRESHOLD` (0.35, tuned on the calibration set only). Ranges are min of mins / max of maxes. |
| **F3** Verify | [`verify.py`](backend/app/pipeline/verify.py), [`llm.py`](backend/app/pipeline/llm.py) | yes | LLM writes a one-sentence neutral summary and up to 3 field-check questions; reports are passed as untrusted `<report>` data. Status is computed by code: `CORROBORATED` (≥ 2 sources), `SINGLE_SOURCE_READY`, `NEEDS_FIELD_CHECK` (missing location/needs), `UNVERIFIED_DRAFT` (LLM unavailable or outage, summary = first 140 chars). |
| **F4** Planner | [`planner.py`](backend/app/pipeline/planner.py), [`tools.py`](backend/app/pipeline/tools.py), [`rule_planner.py`](backend/app/pipeline/rule_planner.py) | yes (P0/P1) | OpenRouter tool calling, max 6 iterations, 4 read-only session-scoped tools: `get_cluster`, `find_posts_with_item`, `estimate_need`, `propose_plan`. Guardrails: item in catalog, item serves a cluster need, post belongs to session, 0 < qty ≤ stock, P0 covers the `max_people` estimate. One retry with the violation fed back, then the rule planner. Guardrails are re-checked under lock with fresh stock before the DRAFT is stored. |
| **F5** Approve | [`dispatch.py`](backend/app/routes/dispatch.py) | no | The only place stock moves. See [approve transaction](#approve-transaction). |
| **F6** Observability | [`traces.py`](backend/app/pipeline/traces.py), [`logging.py`](backend/app/logging.py) | — | Every stage writes `agent_traces` (stage, model, tool, input, output, latency, error). JSON logs with `request_id`, hashed session id, route, status, duration. `GET /health` runs `SELECT 1` and reports LLM mode. |

### Approve transaction

```
BEGIN
  stored response for (session, Idempotency-Key)?  → return it (replayed: true)
  SELECT plan FOR UPDATE                           → 404 if not in this session
  plan not DRAFT?   same key won the race          → return its stored response
                    otherwise                      → 409 PLAN_ALREADY_DECIDED
  SELECT post FOR UPDATE
  post.quantity < plan.quantity                    → 409 INSUFFICIENT_STOCK
  UPDATE relief_posts  (quantity - q, version + 1)
  UPDATE dispatch_plans (APPROVED, key, approved_at, response_snapshot)
COMMIT
UniqueViolation on the key → read and return the stored response
```

## API

All `/v1/*` routes require `X-Session-ID` (UUID v4, generated by the console and kept in `sessionStorage`). Errors always use `{"error": {"code", "message", "request_id"}}`.

| Method & path | Behavior |
|---|---|
| `GET /health` | `{status, db, llm_mode}` |
| `GET /v1/state` | Clusters with reports, plans, posts stock, last 100 traces, outage flag (this session only). Seeds relief posts on first call. |
| `POST /v1/reports` | `{text (1–2000), source}` → runs F1 → F2 → F3 → F4, returns report, cluster, draft plan. 30/min/session → `429 RATE_LIMITED`. |
| `POST /v1/reports/{id}/unmerge` | Move a report to its own cluster; recompute both clusters and re-plan. `409 REPORT_ALREADY_ALONE` if it is alone. |
| `POST /v1/clusters/{id}/accept-merge` | Human accepts a merge suggestion; range = min of mins / max of maxes; re-plan. |
| `POST /v1/clusters/{id}/dismiss-merge` | Human keeps the incidents separate; suggestion cleared and traced. |
| `POST /v1/dispatch/{plan_id}/approve` | Requires `Idempotency-Key` (`400 IDEMPOTENCY_KEY_REQUIRED`). `409 PLAN_ALREADY_DECIDED`, `409 INSUFFICIENT_STOCK`. |
| `POST /v1/dispatch/{plan_id}/reject` | `DRAFT → REJECTED`. |
| `POST /v1/outage/toggle` | Simulate an LLM outage for this session. |
| `POST /v1/reset` | Delete this session's rows, re-seed posts. Other sessions untouched (tested). |
| `POST /v1/demo/seed` | Run [`data/demo_scenario.json`](data/demo_scenario.json) through the normal pipeline. |

## Run locally

Requirements: Docker, Python 3.11+, Node 22+.

```bash
git clone https://github.com/Yudahenry/AidRouteAI.git && cd AidRouteAI
cp .env.example .env              # add OPENROUTER_API_KEY to use the LLM; without it the app runs in rule-fallback mode
docker compose up -d --build      # Postgres + API on http://localhost:8000
curl http://localhost:8000/health

cd frontend
npm install
echo "VITE_API_URL=http://localhost:8000" > .env.local
npm run dev                       # console on http://localhost:5173
```

Tests (need the Postgres container running):

```bash
docker compose exec db psql -U postgres -c "CREATE DATABASE aidroute_test"
cd backend
python -m venv .venv && . .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pytest -q
```

Other scripts: `python eval/run_eval.py` (evaluation), `python scripts/concurrency_test.py` (needs the API running), `python scripts/llm_smoke.py` (one live OpenRouter call). Deployment: [docs/DEPLOY.md](docs/DEPLOY.md).

## Evaluation

All data is **synthetic, created and labeled by the AidRoute team**.

- The held-out set (60 reports, [`data/heldout_test_set.json`](data/heldout_test_set.json)) was committed on its own, in commit `d1ce120` "Add held-out test set (frozen)", before the current gate, dedup and threshold code (`232e680`) existed. A first prototype commit (`c7e9051`) had an earlier gate and an earlier held-out file; both were replaced. The set has not been edited since `d1ce120`.
- The dedup threshold was tuned only on the 40-report [calibration set](data/calibration_set.json); see [the sweep](eval/calibration_sweep.txt). False merges start at 0.25 and 0.30 is the edge, so 0.35 was chosen to keep a margin.
- `eval/run_eval.py` refuses to sweep on the held-out set.

The pipeline is deterministic (F1 + F2 + evidence status, LLM off) so results are reproducible. Numbers below are copied from [`eval/results.json`](eval/results.json), produced at commit `6fbd0b1`:

| Metric | Held-out result |
|---|---|
| P0 recall | **1.0** (23 / 23 critical reports) |
| P0 miss rate | **0.0** |
| Negation false-positive rate (negation trap escalated to P0) | **0.0** (0 / 11 traps) |
| Dangerous P0 over-merge rate | **0.0** |
| Non-P0 duplicate reduction rate | **0.3333** (8 duplicate groups) |
| Non-P0 false-merge rate | **0.0** |
| Incomplete-report catch rate | **1.0** (6 / 6) |
| Priority accuracy (3 classes) | **0.95** |

Confusion (expected → predicted): P0 23→P0; P1 20→P1, 3→P2; P2 14→P2.

**Read these numbers with care.**
- The same team wrote the gate rules and both datasets. The held-out set was frozen first, but the authors knew its style.
- 60 reports is small. Treat these figures as a regression check, not a field-accuracy claim.
- All 3 priority misses (H09, H13, H29) are "we need food for under 50 people" reports that the gate rates P2 instead of P1. They were left as measured, not patched against the held-out set.
- Duplicate reduction is deliberately conservative. A missed merge costs a coordinator a click; a wrong merge can hide a victim.

## Concurrency test

`scripts/concurrency_test.py` fires 20 simultaneous approves at one draft plan: 10 share one `Idempotency-Key`, 10 use distinct keys. Output against the Docker API, quoted verbatim from [`scripts/concurrency_output.txt`](scripts/concurrency_output.txt):

```
plan: 20 water_kits from Harbor Warehouse
requests: 20 (10 shared key, 10 distinct keys)
outcomes: {'PLAN_ALREADY_DECIDED': 10, 'applied': 1, 'replayed': 9}
stock before: 120, after: 100, expected after: 100
PASS: stock decreased exactly once
```

## Scalability

Built now:
- **Stateless API.** Any instance can serve any request; isolation is by `session_id` on every query.
- **Indexes for every access path:** `(session_id, priority)`, the dedup candidate lookup, `(session_id, created_at DESC)` for traces, and child-side indexes on every FK.
- **Row locks only where money-like state moves.** Approve locks one plan and one post; a per-session advisory lock serializes pipeline writes of one session without blocking others.
- **Bounded LLM cost.** 12 s timeout per call, at most 6 tool iterations, P2 never calls the planner LLM, and outage falls back to rules.

Path to production scale. This is described, not built:
1. Move F3 and F4 to a queue with async workers. `POST /v1/reports` returns after F1 + F2 (milliseconds), and the console already polls for the draft.
2. Serve `GET /v1/state` from a read replica.
3. Move the rate limiter and outage flag from process memory to Redis or a Postgres table. Both are marked `shortcut:` in code because they are per-instance today.
4. Use a real gazetteer (OSM / administrative boundaries) and per-language negation lists.

## 3D situation map

![The 3D situation map with the demo scenario loaded: P0 pillars at Riverside joined by a dashed merge seam with Merge and Keep separate buttons, dashed draft dispatch arcs from relief posts, and the side panel listing incidents and the illustrative flood level.](docs/img/situation-map.jpg)

The console has a second view: **2D board | 3D map**. The map is another way to look at `GET /v1/state`. It never fetches its own data. A pure function, `toSituationModel` (`frontend/src/three/model.ts`, tested with vitest), turns the same state the board renders into what the map draws. So the two views cannot disagree: ranges pass through untouched, nothing is summed, and an incident without a location is listed under **Unplaced: n** instead of being dropped. Selection is shared, so switching views keeps the same incident in focus.

**How to read it**
- **Pillars** are incidents, colored by priority (P0 #C8102E, P1 #B7791F, P2 #5B7083). The solid core is the fewest people reported. The faint shell is the most. Height uses a square-root scale clamped to 8–120, so a camp of 300 does not hide a family of 5.
- **Caps** show verification: solid green means corroborated by 2+ sources, an outline means a single source, a dashed outline means an unverified draft, and a "?" means a field check is needed.
- **The dashed red seam** joins two possible duplicates of a critical incident. They stay two pillars until a person picks **Merge** or **Keep separate**. This is the same decision, with the same reason text and the same API call, as the seam on the 2D board.
- **Arcs** go from a relief post to an incident. Dashed blue is a draft ("AI draft · 45 water kits" or "Rule draft · …"). Solid green is approved.
- **Grey boxes** are relief posts with their stock (up to 3 items, then "+n more").
- **Terrain, river, sea and the flood plane are illustrative.** Heights blend the synthetic gazetteer elevations, so every location sits exactly on its listed elevation. The **Illustrative flood level** slider (0–12 m) is not a forecast.

**Controls.** Drag to pan, scroll or pinch to zoom, right-drag or two-finger drag to tilt (25°–70°). **Focus P0** moves to the selected P0 in 900 ms. **Play tour** visits the merge seam, a P0, a dispatch and the overview, 4 s each. Any pointer, wheel or key input stops it. Approve, Reject, Merge and Keep separate work from the map. Approve goes through the same `approvePlan()` as the board, with the same Idempotency-Key rules: a double tap sends one request.

**Accessibility and devices**
- The canvas has `role="img"` and a one-sentence summary, for example "3 P0 incidents, 2 P1, 1 P2, 1 merge suggestion, …". Every incident is also a focusable button in the side panel.
- With `prefers-reduced-motion` there is no P0 pulse, no pillar growth and no route marker, and camera moves are instant.
- Without WebGL, the map falls back to a flat SVG drawing of the same model with the message "3D view isn't available on this device. Showing the 2D map." `?webgl=0` forces the fallback for testing.
- On narrow screens the dashed seam stays on the map, and the merge decision and stock move to the panel below it.

**Performance**
- three.js loads only when the map is first opened (it starts downloading on hover or focus of the toggle). The 2D board's entry chunk is 239 kB (75 kB gzipped) and contains no three.js. The map chunk is 1,005 kB (273 kB gzipped).
- The canvas renders on demand (`frameloop="demand"`, `dpr` 1–1.75, no shadows). Pillars are instanced, so all of them take 2 draw calls.
- While a P0 is on the map, its pulse keeps the map rendering every frame.
- When you switch back to the board, the map stays mounted with its render loop paused. That keeps the camera where you left it.
- `?debug=1` shows a frame-rate meter.

## Known limitations

- The rule-based gate is English-only and keyword-driven. Reports with no critical keyword, such as "my father cannot walk", are missed. In the calibration set this is C31. Such reports are still flagged incomplete or routed to a field check.
- "Need food" for fewer than 50 people is rated P2, not P1. This is the source of all 3 held-out misses.
- Once a cluster has an approved dispatch, the system stops drafting more plans for it. Later reports on that cluster need a coordinator decision.
- The gazetteer and stock are fictional demo data. Need ratios are configurable demo assumptions, not humanitarian standards.
- No user accounts. Isolation is per browser tab, which is enough for a judged demo and not for production.
- The rate limiter and the outage flag live in process memory, so they apply per API instance.
- On Render's free tier, the first request after idle can take 30–60 s.
- The 3D map's terrain, river and flood level are illustrative, not survey or forecast data. Pillar positions come from the fictional gazetteer.
- The map's drawn labels (overlays on the canvas) are hidden from screen readers. The same information is in the side panel.

## Credits

**Runtime and libraries**
- [FastAPI](https://fastapi.tiangolo.com/) (MIT), [Starlette](https://www.starlette.io/) (BSD-3) and [Uvicorn](https://www.uvicorn.org/) (BSD-3): API framework and server.
- [Pydantic](https://docs.pydantic.dev/) and pydantic-settings (MIT): validation and settings.
- [psycopg 3 and psycopg_pool](https://www.psycopg.org/) (LGPL-3.0): PostgreSQL driver and connection pool.
- [HTTPX](https://www.python-httpx.org/) (BSD-3): OpenRouter HTTP client and test transport.
- [pytest](https://pytest.org/) (MIT): tests.
- [PostgreSQL](https://www.postgresql.org/) (PostgreSQL License) and the `postgres:16-alpine` Docker image: database.
- [React and React DOM](https://react.dev/) (MIT), [Vite](https://vite.dev/) and @vitejs/plugin-react (MIT), [TypeScript](https://www.typescriptlang.org/) (Apache-2.0): console.
- [three.js](https://threejs.org/) 0.187 (MIT), [react-three-fiber](https://github.com/pmndrs/react-three-fiber) 9.8 (MIT) and [drei](https://github.com/pmndrs/drei) 10.7 (MIT) by Poimandres: 3D situation map.
- [Vitest](https://vitest.dev/) (MIT): console tests.
- [Public Sans](https://public-sans.digital.gov/) by the U.S. Web Design System (SIL Open Font License 1.1), via [@fontsource/public-sans](https://fontsource.org/fonts/public-sans) (MIT): typeface.

**APIs and models**
- [OpenRouter](https://openrouter.ai/) API (OpenAI-compatible chat completions with tool calling).
- Models, configured via env:
  - `google/gemini-3.8-flash` (Google Gemini 3.8 Flash, proprietary API), primary;
  - `qwen/qwen4-35b-a3b` (Alibaba Qwen team, open weights; licence on the [model card](https://huggingface.co/Qwen/Qwen4-35B-A3B)), fallback.

**Hosting:** [Neon](https://neon.tech/) (Postgres), [Render](https://render.com/) (API), [Vercel](https://vercel.com/) (console).

**Development assistance:** code was written during the 1–7 Dec 2026 sprint with the help of Claude Code (Anthropic), an AI coding assistant. No code was copied from other projects, and no UI kit or project template was used.

**Data:** every report, place name, stock level and label in `data/` is synthetic, created and labeled by the AidRoute team.
