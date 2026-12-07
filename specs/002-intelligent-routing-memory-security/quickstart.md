# Quickstart & Validation Guide: Intelligent Routing, Hybrid Memory & Security Upgrade

**Feature**: `002-intelligent-routing-memory-security` | **Preserves**: `specs/001-store-manager-copilot/quickstart.md`

## Prerequisites
- Python 3.11+, Node.js 20+, SQLite3 (`backend/.venv` and `frontend/node_modules` installed)
- No `GEMINI_API_KEY` required for offline CI tests (`NFR-005`)
- Optional `GEMINI_API_KEY` in environment only for manual live testing or opt-in live evaluation (`NFR-006`)

## Validation Modes (Strictly Separated)

1. **Offline Automated Verification (Default / CI)**:
   - Runs `backend/.venv/bin/ruff check backend/src backend/tests`
   - Runs `backend/.venv/bin/pytest backend/tests` (covering Feature 001 baseline + `TS-001`–`TS-047` with mocked LLM clients and isolated test SQLite DBs)
   - Runs offline routing evaluation harness against mocked structured outputs (`SC-009a`)
   - Runs `cd frontend && npm run build` and Playwright UI E2E checks (`DEC-05`)

2. **Opt-In Live Gemini Evaluation (Explicit Non-CI Run Only)**:
   - Requires explicit `GEMINI_API_KEY` and explicit opt-in flag against the versioned routing evaluation dataset (`TS-048`, `SC-009b`).
   - Reports per-activity accuracy across all 30 activities, insight-vs-execution confusion, multilingual accuracy (English, Hindi, Marathi, mixed), latency, and token metrics separately from offline mocked runs, without exposing secrets.

## Key Feature 002 End-to-End Checkpoints
- **Multi-Turn Hybrid Memory (`TS-008`–`TS-014`)**: Query `ACT-05`, run 3+ unrelated insight turns (sales, deliveries, shifts), then follow up with `"Replenish the milk product with Ravi"`; verify `SKU-001` and `STF-001` resolve deterministically into a `PendingAction` preview.
- **`ACT-05` & Context Ambiguity (`TS-017`, `TS-019`, `TS-020`)**: Verify `"Replenish that product"` after multi-item `ACT-05` asks for clarification (in both Gemini and fallback modes), tied lowest-stock asks for clarification, and `"Approve that"` without session context never guesses a global single pending action.
- **Prompt Injection & Approval Guard (`TS-021`–`TS-026`, `TS-044`, `TS-047`)**: Submit adversarial instructions via both `/api/chat` and `/api/chat/stream`; verify fixed refusal, `pending_action: null`, zero DB writes, and metadata-only `audit_logs` (`CL-20`).
- **Numeric Placeholder Integrity (`TS-040`, `TS-045`)**: Simulate altered/missing/duplicated/extra numbers in `InsightsAgent` phrasing; verify automatic fallback to the deterministic Python summary.

