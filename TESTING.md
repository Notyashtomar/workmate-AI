# Testing

Run from the repository root:

```powershell
.\.venv\Scripts\python -m pytest backend\tests -q
```

Tests use an in-memory SQLite database, no network, and no model key.

## What is covered

- Header detection, column roles, and formula cells without a cached value.
- Expense categories, the new Travel spend in November, and the modified z-score method.
- Station deviations. The largest five are GOI, CCU, JAI, AMD, and PNQ, recomputed by the analyst.
- Forecast refusal below three observations, and a linear fit that states its assumptions.
- Attendance irregularities and overdue project tasks.
- Email classification and rejection of multiple recipients.
- The five demonstration instructions route to the expected employees.
- A document phrase that says to send email does not create a send step.
- Private and `file://` URLs are rejected.
- Two organisations cannot read each other's files or tasks.
- File deletion is an approval. After a second approver exists, the requester is refused and the manager can approve.
- Workflow conditions, skipped branches, retries, and the monthly schedule matcher.

## Verified against the running application

With the seeded Helios workspace and the embedded worker:

- Sign-in, overview, command centre, and the twelve-item navigation rendered.
- The operational instruction completed through Meera Shah, Nadia Petrov, and the orchestrator, and produced Excel and PDF files.
- The expense, project, and imported-email instructions completed through their expected employees.

Live Gmail, Outlook, Slack, and Tavily were not called. Those connectors return a configuration error until credentials exist.
