# Quickstart & Validation Guide: Store Manager Copilot

**Feature**: `001-store-manager-copilot`

## Prerequisites
- Python 3.11+, Node.js 20+, SQLite3
- `GEMINI_API_KEY` set in environment (`.env`, never committed to Git per `NFR-001`)

## Local Run (Planned Commands)
1. **Backend**: `cd backend && pytest` (runs unit, contract, and 30-activity integration suite using deterministic test router & SQLite temp DBs), then `uvicorn src.api.main:app --reload`
2. **Frontend**: `cd frontend && npm install && npm run dev`
3. **E2E**: `npx playwright test`

## End-to-End Validation Scenarios
1. **Morning Insights (`FR-001`–`FR-010`)**: Query each of Activities 01–10 with pinned `reference_date`; verify zero action preview is shown, deterministic figures match [data-model.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/specs/001-store-manager-copilot/data-model.md) calculations, and zero DB writes occur.
2. **Follow-Up Context (`FR-033`)**: Ask `"Which products are low on stock?"` followed by `"Assign replenishment for SKU-001 to Ravi"` — verify context resolution and missing-quantity prompt (`CL-11`) before preview.
3. **Preview → Approve → Persist → Retrieve (`FR-011`–`FR-030`, `FR-041`)**: Approve a pending action via `POST /api/actions/{action_id}/approve`; verify `reference_id` is returned and `GET /api/records/{reference_id}` retrieves the persisted record.
4. **Rejection & Failure (`FR-041`)**: Reject a preview via `POST /api/actions/{action_id}/reject` and simulate a tool error; verify business tables remain unchanged and audit log records both.
5. **Idempotency (`CL-07`, `FR-036`)**: Re-submit `POST /api/actions/{action_id}/approve` with the same `action_id`; verify no duplicate record is created and the original `reference_id` is returned.
6. **Store Boundary (`CL-05`, `CL-06`, `FR-034`)**: Attempt an operation targeting `STORE-999` or a transfer from `STORE-999`; verify rejection and audit log entry.

