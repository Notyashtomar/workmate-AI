# Security

## Identity and tenancy

Passwords are hashed with bcrypt. Sessions use an access JWT and a rotating refresh token stored only as a SHA-256 hash. The browser receives both in `HttpOnly` cookies. Direct API clients may use the bearer token returned at login.

Every operational query filters on the organisation in the authenticated membership. A file or task from another organisation returns 404. Roles are owner, admin, manager, analyst, and member. Analysts can create work. They cannot approve external actions.

If another member has `approvals.decide`, the requester cannot approve their own request.

## Tool boundaries

The planner sees the user instruction and file names, not the contents of uploaded documents. A proposed plan may use only known tools. `email.send`, calendar creation, and Slack posts are stripped unless the instruction asks for them. The executor checks the employee tool allow-list again before running a tool.

Email sending allows one recipient. Documents containing instructions are treated as data. Research fetches only public HTTP(S) URLs after resolving the host and rejecting private, loopback, and link-local addresses. Redirects are checked again. Downloads stop at 1 MB.

External SQL must be a single `SELECT` without comments. The connection is opened with PostgreSQL `default_transaction_read_only`. The connection string is encrypted and is not returned to the browser.

Uploaded files are limited to xlsx, csv, pdf, docx, txt, and eml. Macro projects inside Office files are rejected. Paths are resolved under the storage directory.

## What still needs a deployment decision

- Set `SECRET_KEY`, `TOKEN_ENCRYPTION_KEY`, and `COOKIE_SECURE=true` behind HTTPS.
- The SQLite development fallback is not a multi-worker queue. Use PostgreSQL for more than one worker.
- Rate limits are shared only when Redis is connected. Otherwise each process keeps its own window.
- There is no malware scanner beyond type checks.
- OAuth access includes send and write scopes so an approved action can be executed. The application still refuses the action without an approval row.
- A model summary is checked for new numbers. It is not a complete defence against every misleading sentence that avoids digits.

## Prompt injection

Uploaded files, email, and web pages cannot grant permissions. The tests assert that a document telling the system to email an attacker does not add a send step, and that an unknown tool is dropped.
