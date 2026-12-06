# Deploy

Three separate pieces: **database** (Neon Postgres), **backend** (Render, Docker), **frontend** (Vercel).

## 1. Database — Neon
1. Create a Neon project (Postgres 16+).
2. Copy the **direct** connection string (host without `-pooler`), keep `?sslmode=require`.
   Migrations take a session-level advisory lock at startup; PgBouncer transaction pooling breaks that.
3. Nothing else to run: `database/migrations/*.sql` are applied by the API on startup.

## 2. Backend — Render
1. Render → New → Blueprint → this repo. It reads `render.yaml`.
2. Fill the secret env vars: `DATABASE_URL` (Neon direct URL), `OPENROUTER_API_KEY`, `ALLOWED_ORIGINS`
   (set after step 3; `https://<your-app>.vercel.app`).
3. Check: `curl https://<api>.onrender.com/health` → `{"status":"ok","db":"ok","llm_mode":"live"}`.
4. Check concurrency on the live API: `python scripts/concurrency_test.py --api https://<api>.onrender.com`.

Free Render instances sleep after inactivity; the first request after sleep takes ~30-60 s.

## 3. Frontend — Vercel
1. Vercel → New Project → this repo, **Root Directory `frontend`** (Vite preset).
2. Env var `VITE_API_URL=https://<api>.onrender.com`.
3. Put the Vercel URL into the backend's `ALLOWED_ORIGINS` and redeploy the backend.
4. Test in an incognito window: a fresh session must load posts, accept a report, show a draft, approve.
