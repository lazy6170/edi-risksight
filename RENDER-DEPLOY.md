# Hosting RiskSight on Render (free)

1. Push this folder to GitHub (`.gitignore` keeps `.env` and `data/` out).
2. On https://dashboard.render.com click **New > Blueprint**, connect GitHub, pick the repo, click **Apply**.
   Render reads `render.yaml` and asks for `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`: paste them from your `.env`.
3. When the deploy finishes you get a URL like `https://risksight.onrender.com`.
4. Google Sign-In: in Google Cloud Console > APIs & Services > Credentials > your OAuth client,
   add that URL (no trailing slash) under **Authorized JavaScript origins** and save.

## Things to know about the free plan
- The app sleeps after 15 minutes without visitors; the first visit after that takes about a minute.
- The disk is temporary. Without `DATABASE_URL`, accounts and portfolios (the SQLite file) are wiped on every
  redeploy or restart. For data that lasts, set `DATABASE_URL` to a free Neon PostgreSQL connection string
  (steps in VERCEL-RENDER-DEPLOY.md, step 0).
- Every push to `main` redeploys automatically.
