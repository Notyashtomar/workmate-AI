# Development log

## Decisions

- The durable queue is the task table. PostgreSQL claims a row with `FOR UPDATE SKIP LOCKED`. Redis is only the shared rate-limit store. A separate Celery broker would duplicate the audit trail.
- LangGraph 0.2.76 runs the interpret, plan, execute, quality, and finish nodes. Later LangGraph releases pulled a native JSON library that this Windows application-control policy blocks.
- SQLAlchemy is pinned below 2.1 for the same reason.
- scikit-learn is preferred for the regression and for Isolation Forest on larger samples. If its native module cannot load, SciPy's linear fit is used and named in the methodology.
- Numbers are calculated in Python. A model may write the summary only when every number already exists in the tool output.
- Development can fall back to SQLite and says so. Production does not fall back.
- OAuth and external database credentials are encrypted with Fernet. If the key is absent, the connect action fails instead of storing plaintext.

## Loop status

| Loop | Result |
| --- | --- |
| 1 Architecture | Models, tenancy, agent catalogue, and this log |
| 2 Foundation | FastAPI, Next.js shell, auth, roles, twelve navigation sections |
| 3 Orchestrator | LangGraph plan, delegation, retries, and execution history |
| 4 Specialists | Seven employees plus the orchestrator, each with a tool allow-list |
| 5 Files | Excel, CSV, PDF, DOCX, and text reading. Formula cells without cached values stay empty |
| 6 Workflows | Sequence, parallel ready waves, conditions, retries, manual runs, and cron templates that stay disabled until copied |
| 7 Integrations | OAuth and Graph/Gmail/Slack clients. Unconfigured providers expose the missing settings |
| 8 Approvals | Backend enforcement for send, calendar, Slack, and file deletion, with separation of duties |
| 9 Reporting | Excel and PDF packs, charts, and overview counts from recorded tasks |
| 10 Security tests | Isolation, injection, private URLs, and approval refusal |
| 11 Verification | 16 automated tests passed. Browser sign-in and a completed operational run were checked. Finance, project, and email runs completed through the API |

## Known limits

- Docker is not installed on the development machine, so the Compose stack was not started here.
- No live mailbox or search API was configured, so those calls were not executed.
- The public search parser depends on the current DuckDuckGo HTML markup. A markup change fails the research task instead of inventing sources.
- Workflow schedules are checked by the worker. A stopped worker does not fire them.
- Average execution time is the recorded start-to-finish interval of a task. It is not an estimate of time saved.

## Pending

- Production email invite flow for members.
- A dedicated malware scan for uploads.
- Calendar and Slack execution against a real connected tenant.
- Screenshot assets committed in the repository. The interface was reviewed in the browser rather than exported as image files.
