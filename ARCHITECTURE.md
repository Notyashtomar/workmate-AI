# Architecture

Workmate is a multi-tenant operations workspace. A person writes an instruction. The Workmate Orchestrator turns it into specialist steps, runs those steps with real tools, checks the figures, and holds any external action for approval.

```mermaid
flowchart TD
  user[User instruction] --> orch[Workmate Orchestrator]
  orch --> plan[Task planner]
  plan --> finance[Adrian Cole Finance]
  plan --> mis[Meera Shah MIS]
  plan --> hr[Helen Okonkwo HR]
  plan --> email[Clara Voss Email]
  plan --> research[Rohan Iyer Research]
  plan --> analyst[Nadia Petrov Data]
  plan --> project[Julian Park Projects]
  finance --> qc[Quality control]
  mis --> qc
  hr --> qc
  email --> qc
  research --> qc
  analyst --> qc
  project --> qc
  qc --> approval[Approval gate]
  approval --> tools[Tool execution]
  tools --> files[Excel and PDF reports]
  tools --> db[(PostgreSQL)]
  approval --> db
  files --> history[Execution history]
```

## Runtime

- The browser talks to the Next.js app. Next.js proxies `/api` to FastAPI and forwards session cookies.
- FastAPI authenticates the session, checks the organisation, and writes a task row with status `queued`.
- A worker claims that row. On PostgreSQL the claim uses `FOR UPDATE SKIP LOCKED`, so two workers cannot take the same task. SQLite is a single-process development fallback and does not provide that lock.
- The worker runs a LangGraph state machine: interpret, plan, execute, quality, finish. The database is the source of truth, so a task can resume after approval without re-planning.
- Redis is used for a shared rate limit when it is reachable. The queue itself is the task table.

## Agents

The orchestrator does not calculate. Specialist tools do.

| Employee | Tool boundary |
| --- | --- |
| Workmate Orchestrator | Plans, consolidates, and writes the final pack |
| Adrian Cole | Expense categories, variance, unusual spend |
| Meera Shah | Operational KPIs from configurable definitions |
| Helen Okonkwo | Attendance summaries, personal columns withheld |
| Clara Voss | Classify and draft. Send is a separate approved action |
| Rohan Iyer | Retrieved sources and document passages only |
| Nadia Petrov | Recomputes specialist tables and fits a documented forecast |
| Julian Park | Overdue tasks and rule-based risk labels |

Arithmetic is done in Python with pandas, NumPy, and SciPy. scikit-learn is used for the linear fit and, on larger samples, Isolation Forest when that library can be loaded. If it cannot, the SciPy fit is used and the methodology says so.

## Quality control

- A model plan is accepted only when it still contains the tools required by the rule plan.
- `email.send`, calendar creation, and Slack posts are removed unless the user asked for them.
- Document text is not an input to planning.
- A model-written summary is discarded when it contains a number that is not present in the calculated facts. The template summary is kept.
- Retries stop at the configured maximum. Side effects are not retried, because a retry could send twice.

## Approval

Sending mail, creating a calendar event, posting to Slack, and deleting a file create an approval row. The API that performs the action reads that row. A rejected action is not executed. If another member can approve, the requester cannot approve their own request.

## Tenancy

Every operational table carries `organisation_id`. Queries filter on the authenticated membership. Files are stored under that organisation's directory and downloaded only after the row is checked.

## What is intentionally not simulated

- A mailbox that is not connected is not presented as read.
- A provider call that is not configured returns a configuration error after approval. It does not pretend the message was sent.
- Research does not add companies to reach a requested count.
- The overview does not show estimated time saved.
