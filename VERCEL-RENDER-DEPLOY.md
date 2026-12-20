# Frontend on Vercel, backend on Render

The page (`frontend/`) is served by Vercel. Every `/api/...` call is forwarded by Vercel to the
FastAPI backend on Render (see `rewrites` in `vercel.json`). To the browser everything comes from
one address, so the sign-in cookie works and no CORS setup is needed.

## 0. Free database on Neon (so data is saved)

1. Go to https://neon.tech, sign up (GitHub or Google login is fine), and create a project.
   Pick the region closest to your Render region (for example Singapore / AWS ap-southeast-1).
2. On the project dashboard click **Connect**, and copy the connection string. It looks like
   `postgresql://user:password@ep-xxxx.ap-southeast-1.aws.neon.tech/neondb?sslmode=require`.
   Keep it secret: it is the password to your data.

The app creates its tables by itself on first start.

## 1. Backend on Render

1. Go to https://dashboard.render.com, click **New > Blueprint**, connect GitHub, pick `edi-risksight`, click **Apply**.
2. When asked, paste:
   - `DATABASE_URL`: the Neon connection string from step 0.
   - `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` from your `.env` (or leave them empty to use email login only).
3. Wait for **Live**, then copy the URL at the top, for example `https://risksight.onrender.com`.
   Open `<that URL>/api/health`: it should show `"status": "ok"` and `"database": "postgres"`.
   If it says `"sqlite"`, `DATABASE_URL` is missing: add it under the service's **Environment** tab.

## 2. Point Vercel at that URL

`vercel.json` already uses `https://risksight.onrender.com`. If Render gave you a different URL
(for example `https://risksight-ab12.onrender.com`), change that one line in `vercel.json` on GitHub
and commit.

## 3. Frontend on Vercel

1. Go to https://vercel.com/new, sign in with GitHub, and **Import** `edi-risksight`.
2. Leave **Root Directory** as `./` and **Framework Preset** as **Other**. `vercel.json` sets the rest.
3. Click **Deploy**. You get a URL like `https://edi-risksight.vercel.app`.

## 4. Google Sign-In (only if you use it)

Google Cloud Console > APIs & Services > Credentials > your OAuth client > **Authorized JavaScript origins**:
add your Vercel URL (no trailing slash) and save. It can take a few minutes to start working.

## Good to know

- Render's free server sleeps after 15 minutes without visitors. The first request after that takes
  about a minute; the page says "The server is waking up" and works when you retry.
- Accounts, portfolios and settings live in Neon, so they survive Render restarts and redeploys.
  Without `DATABASE_URL` the app falls back to a SQLite file, which Render wipes on every restart.
- Neon's free database sleeps when idle; the first request after a pause takes a second or two longer.
- Every push to `main` redeploys both sites automatically.
- The Render URL still works on its own too (it serves the same page).
