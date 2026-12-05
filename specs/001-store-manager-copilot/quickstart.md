# Quickstart & Validation Guide: Store Manager Copilot

**Feature**: `001-store-manager-copilot`

## Prerequisites
- Python 3.11+, Node.js 20+, SQLite3
- `GEMINI_API_KEY` set in environment (`.env`, never committed to Git per `NFR-001`)

## Local Run (Planned Commands)
1. **Backend**: `cd backend && .venv/bin/pytest` (runs unit, contract, and 30-activity integration suite using deterministic test router & isolated `:memory:`/`tmp_path` SQLite DBs), then `PYTHONPATH=src .venv/bin/uvicorn api.main:app --host 127.0.0.1 --port 8000`
2. **Frontend**: `cd frontend && npm install && npm run dev`
3. **E2E**: `cd frontend && npm run test:e2e`

## End-to-End Validation Scenarios
0. **Authentication (`DEC-06`)**: Obtain a local bearer token via `POST /api/auth/login` (body `{}`) and pass `Authorization: Bearer <token>` on all protected endpoints (`/api/chat`, `/api/chat/stream`, `/api/actions/*`, `/api/records/*`, `/api/audit`). The React UI performs this bootstrap automatically.
1. **Morning Insights (`FR-001`–`FR-010`)**: Query each of Activities 01–10 with pinned `reference_date`; verify zero action preview is shown, deterministic figures match [data-model.md](data-model.md) calculations, and zero DB writes occur.
2. **Follow-Up Context (`FR-033`, `CL-11`)**: Ask `"Which products are out of stock or below reorder level?"` followed by `"Assign replenishment to Ravi"` (`SKU-001` computes `60 - 0 = 60` from `target_stock_level - available_qty`), or `"Replenish SKU-003"` (`SKU-003` has `target_stock_level=None`, triggering the missing-quantity prompt per `CL-11`).
3. **Preview → Approve → Persist → Retrieve (`FR-011`–`FR-030`, `FR-041`)**: Approve a pending action via `POST /api/actions/{action_id}/approve`; verify `reference_id` is returned and `GET /api/records/{reference_id}` retrieves the persisted record.
4. **Rejection & Failure (`FR-041`)**: Reject a preview via `POST /api/actions/{action_id}/reject` and simulate a tool error; verify business tables remain unchanged and audit log records both.
5. **Idempotency (`CL-07`, `FR-036`)**: Re-submit `POST /api/actions/{action_id}/approve` with the same `action_id`; verify no duplicate record is created and the original `reference_id` is returned.
6. **Store & Auth Boundary (`CL-05`, `CL-06`, `DEC-06`, `FR-034`)**: Attempt an unauthenticated request (`401`), an operation targeting `STORE-999` (`403` + `auth_rejected` audit entry), or a transfer from `STORE-999`; verify rejection and audit log entry.

