# API

Base path: `/api`. The browser calls this through the Next.js proxy so the session cookie stays on the web origin. Direct clients may send `Authorization: Bearer <access_token>`.

Mutating requests that also carry a session cookie must include `X-Workmate-Request: 1`.

## Authentication

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/auth/register` | Create a user, organisation, employees, and owner session |
| POST | `/auth/login` | Start a session |
| POST | `/auth/refresh` | Rotate the refresh token |
| POST | `/auth/logout` | Revoke the refresh token |
| GET | `/auth/me` | Current user, organisation, and permissions |
| POST | `/auth/switch-organisation` | Issue a session for another membership |

## Work

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/tasks` | Queue an instruction. Optional `file_ids` and `idempotency_key` |
| GET | `/tasks` | Recent tasks for the organisation |
| GET | `/tasks/{id}` | Plan, subtasks, result, and generated documents |
| POST | `/tasks/{id}/cancel` | Cancel queued work, or request cancellation of running work |
| POST | `/files` | Multipart upload. Optional `tags` |
| GET | `/files` | Organisation files and tabular profiles |
| GET | `/files/{id}/download` | Download one file after an organisation check |
| POST | `/files/{id}/delete-request` | Create a deletion approval. The file is not deleted yet |
| POST | `/files/ask` | Queue a document question against specific files |
| GET | `/documents` | Generated Excel and PDF reports |
| GET | `/documents/{id}/download` | Download a generated report |

A task response includes `status`, `planner` (`rule` or `model`), `narrative_source`, `subtasks`, and `documents`. Subtask output omits raw file paths.

## Workflows and approvals

| Method | Path | Purpose |
| --- | --- | --- |
| GET, POST | `/workflows` | List or create a workflow |
| PATCH | `/workflows/{id}` | Update a non-template workflow |
| POST | `/workflows/{id}/clone` | Copy a template. The copy is not enabled |
| POST | `/workflows/{id}/run` | Queue a manual run |
| GET | `/workflow-executions/{id}` | Node results |
| GET | `/approvals` | Approval requests |
| POST | `/approvals/{id}/decide` | `{ "decision": "approved" or "rejected", "edited_payload": {} }` |

`email.send` accepts one recipient. The edited payload may change that recipient before approval. Bulk addresses are rejected.

## Memory, people, and integrations

| Method | Path | Purpose |
| --- | --- | --- |
| GET, POST | `/memory` | List or upsert organisation, user, or agent memory |
| DELETE | `/memory/{id}` | Remove a memory the caller may manage |
| GET | `/employees` | Employees and recorded utilisation |
| PATCH | `/employees/{id}` | Pause or edit instructions |
| GET, POST | `/members` | List members or add one |
| PATCH | `/organisation` | Rename the organisation |
| GET | `/integrations` | Catalog, status, granted scopes, missing settings |
| POST | `/integrations/{provider}/connect` | OAuth URL, or `409 configuration_required` |
| POST | `/integrations/{provider}/disconnect` | Delete stored tokens |
| POST | `/integrations/postgresql` | Test and store an encrypted read-only connection |
| POST | `/integrations/postgresql/query` | One SELECT, no comments, row limit 500 |
| GET | `/email/messages` | Live mailbox, or imported `.eml` files labelled as such |
| GET | `/analytics/overview` | Counts from recorded tasks |
| GET | `/logs` | Execution log |
| GET | `/health` | Database dialect and Redis status |
| GET | `/system/status` | Authenticated configuration status |

KPI definitions are organisation memory at `kpi.definitions`. The operational measure override is `mis.primary_metric`. The reporting-manager address is `organisation.reporting_manager_email`.
