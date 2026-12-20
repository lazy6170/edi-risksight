# Frontend on Vercel, backend on Render

The page (`frontend/`) is served by Vercel. Every `/api/...` call is forwarded by Vercel to the
FastAPI backend on Render (see `rewrites` in `vercel.json`). To the browser everything comes from
one address, so the sign-in cookie works and no CORS setup is needed.

## 1. Backend on Render (do this first)

1. Go to https://dashboard.render.com, click **New > Blueprint**, connect GitHub, pick `edi-risksight`, click **Apply**.
2. When asked, paste `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` from your `.env` (or leave them empty to use email login only).
3. Wait for **Live**, then copy the URL at the top, for example `https://risksight.onrender.com`.
   Open `<that URL>/api/health`: it should show `"status": "ok"`.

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
- The free Render disk is temporary: accounts and portfolios are wiped on each redeploy or restart.
- Every push to `main` redeploys both sites automatically.
- The Render URL still works on its own too (it serves the same page).
