# RiskSight: AI-Based Portfolio Risk Analysis
# Arnav

EDI project (CS-DS-A, Group 7, AY 2026-27). Risk score (0-100), volatility, max drawdown, 95% VaR, correlation and crash-date detection (IsolationForest), with live NSE/BSE prices.

## What runs where

| Part | Folder | Where it runs |
|---|---|---|
| App demo with sample data (same look as the real app) | `docs/` | GitHub Pages: https://lazy6170.github.io/edi-risksight/ |
| Original landing page | `docs/landing/` | GitHub Pages: https://lazy6170.github.io/edi-risksight/landing/ |
| Full app (FastAPI + SQLite, login, live prices, PDF/CSV) | `backend/`, `frontend/` | Your PC, Render, or Vercel (page) + Render (API) |

GitHub Pages only serves static files, so the Python backend cannot run there.

## Run the full app locally (Windows)

Install Python 3.12, copy `.env.example` to `.env` and fill it in, then double-click `run.bat`
(or `./run.sh` on macOS/Linux). Open http://localhost:8000.

## Host the full app online

- Everything on Render: [RENDER-DEPLOY.md](RENDER-DEPLOY.md) (free plan, uses `render.yaml`).
- Page on Vercel, API on Render: [VERCEL-RENDER-DEPLOY.md](VERCEL-RENDER-DEPLOY.md) (uses `vercel.json`).

## Tests

```
pip install -r requirements.txt
pytest
```

> Educational project. Not investment advice.
