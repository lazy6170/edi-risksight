# RiskSight: AI-Based Portfolio Risk Analysis

EDI project (CS-DS-A, Group 7, AY 2026-27). Risk score (0-100), volatility, max drawdown, 95% VaR, correlation and crash-date detection (IsolationForest), with live NSE/BSE prices.

## What runs where

| Part | Folder | Where it runs |
|---|---|---|
| Landing page + in-browser demo | `docs/` | GitHub Pages (static) |
| Full app (FastAPI + SQLite, login, live prices, PDF/CSV) | `backend/`, `frontend/` | Your PC, or Render |

GitHub Pages only serves static files, so the Python backend cannot run there.

## Run the full app locally (Windows)

Install Python 3.12, copy `.env.example` to `.env` and fill it in, then double-click `run.bat`
(or `./run.sh` on macOS/Linux). Open http://localhost:8000.

## Host the full app online

See [RENDER-DEPLOY.md](RENDER-DEPLOY.md) (free plan, uses `render.yaml`).

## Tests

```
pip install -r requirements.txt
pytest
```

> Educational project. Not investment advice.
