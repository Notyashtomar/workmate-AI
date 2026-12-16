# Workmate AI

Workmate is an operations workspace where a person delegates work in plain language. A manager agent breaks the instruction into specialist steps, those steps run with real tools, and anything that sends or deletes waits for approval.

It is not a chat window. Calculations come from Python. Reports are files the application actually writes. A missing mailbox, model key, or search API is reported as missing.

## What you can delegate

- Compare two operational workbooks, calculate the configured KPIs, and rank the largest deviations.
- Categorise an expense ledger, compare periods, and flag unusual spend.
- Summarise attendance without exposing personal columns unless the role allows it.
- Read imported email, or a connected mailbox, and draft replies. Sending is a separate approval.
- Read a project tracker, list overdue work, and apply explicit risk rules.
- Research a question from pages that were actually retrieved.

The seeded Helios Aviation Group workspace includes October and November station reports, an expense ledger, a project tracker, attendance, and four imported emails.

## Local demonstration accounts

Created on first startup when `DEMO_SEED=true`:

| Email | Role |
| --- | --- |
| demo@workmate.ai | Owner |
| manager@workmate.ai | Manager, can approve |
| analyst@workmate.ai | Analyst, cannot approve |

Password: `ChangeMe-Workmate-19`. Change it before any shared deployment. The owner cannot approve their own request while the manager account exists.

## Run with Docker

PostgreSQL and Redis are the deployment services. Docker Compose starts the database, Redis, the API, a separate worker, and the web app.

```bash
copy .env.example .env
docker compose up --build
```

Open `http://localhost:3000`. The API is on port 8000 inside the Compose network.

## Run without Docker

This machine was verified this way. PostgreSQL is used when `DATABASE_URL` connects. If it does not, development falls back to SQLite and the status API says so. Production refuses to start without the configured database.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r backend\requirements.txt
New-Item -ItemType Directory -Force data | Out-Null
$env:DATABASE_URL = "sqlite+pysqlite:///$((Resolve-Path data).Path.Replace('\','/'))/workmate.db"
$env:SECRET_KEY = "replace-with-a-long-random-string-32b"
$env:EMBEDDED_WORKER = "true"
$env:DEMO_SEED = "true"
.\.venv\Scripts\python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8010
```

In another terminal:

```powershell
cd frontend
npm install
$env:API_PROXY_TARGET = "http://127.0.0.1:8010"
npm run dev -- --port 3010
```

Open `http://localhost:3010`.

## Configuration

Copy `.env.example`. Nothing secret is hardcoded.

| Variable | Effect when empty |
| --- | --- |
| `OPENAI_API_KEY` | Planning and summaries stay on the deterministic rules. The task records `planner: rule`. |
| `TAVILY_API_KEY` | Research tries the public DuckDuckGo HTML endpoint and reports failure if that returns nothing. |
| `TOKEN_ENCRYPTION_KEY` | OAuth tokens and external database URLs cannot be stored. |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | Google connect returns the missing settings. |
| `MICROSOFT_CLIENT_ID` / `MICROSOFT_CLIENT_SECRET` | Microsoft connect returns the missing settings. |
| `SLACK_CLIENT_ID` / `SLACK_CLIENT_SECRET` | Slack connect returns the missing settings. |

Generate an encryption key with:

```powershell
.\.venv\Scripts\python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

OAuth redirect URLs must match the API host, for example `http://127.0.0.1:8010/api/integrations/google/callback`.

## Tests

```powershell
.\.venv\Scripts\python -m pytest backend\tests -q
```

The suite covers KPI ranking, expense variance, forecasts, attendance, projects, the planner, prompt-injection stripping of unrequested sends, private-URL blocking, tenant isolation, approval separation of duties, and a full operational task.

## Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md)
- [API_DOCUMENTATION.md](API_DOCUMENTATION.md)
- [SECURITY.md](SECURITY.md)
- [TESTING.md](TESTING.md)
- [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md)

Interactive API docs are at `/docs` on the API process.
