# Research & Technology Decisions: Intelligent Routing, Hybrid Memory & Security Upgrade

**Feature**: `002-intelligent-routing-memory-security` | **Date**: 2026-12-07  
**Status**: Approved (`DEC-08`–`DEC-11`; preserves `DEC-01`–`DEC-07`, `PLAN-01`–`PLAN-02`)

## Baseline Verification Summary (2026-12-07)

- `google-genai` installed version: `3.7.0`
- Verified `types.GenerateContentConfig` fields include: `http_options`, `system_instruction`, `temperature`, `max_output_tokens`, `response_mime_type`, `response_schema`, `response_json_schema`, `tools`, `tool_config`, `automatic_function_calling`.
- Verified `T038` (`google-genai 3.7.0`): `types.HttpOptions.timeout` is `Optional[int]` in **milliseconds** (so a `3.0s` per-attempt timeout MUST be passed as `timeout=3000`), and `HttpOptions.retry_options` accepts `HttpRetryOptions` for controlling SDK-level retries.
- Existing baseline check: `ruff check backend/src backend/tests` passed cleanly; `pytest backend/tests` passed `72/72` in `1.03s`.

## `DEC-08`: Hybrid Structured Intent Classification & Deterministic Fallback

- **Decision**: Extend `LLMClient` (`backend/src/agents/llm_client.py`) with a read-only `classify_intent(...)` contract using `google-genai` `3.7.0` structured JSON output (`response_mime_type="application/json"`, `response_schema`/`response_json_schema`, `system_instruction`, zero `tools` and `automatic_function_calling` disabled) and strict Pydantic v2 validation (`extra="forbid"` top-level and nested per-activity models). Enforce a `5.0s` total classification budget (`3.0s` per-attempt timeout, `0` retries on timeout/config/malformed/schema errors, max `1` retry on transient HTTP 429/5xx when `>= 1.5s` remains per `CL-17`). On any unavailability or failure, fall back safely to `_detect_insight_activity()` + `parse_execution_intent()`.
- **Rationale**: Keeps `DEC-02` explicit Python orchestration intact without introducing external frameworks, guarantees zero-network deterministic CI via `DeterministicFallbackLLMClient` / mocks (`NFR-005`), and separates offline mocked pipeline verification from opt-in live Gemini evaluation (`NFR-006`).
- **Alternatives Considered**: LangGraph/CrewAI state graphs; fine-tuned local classifier; regex-only multilingual dictionaries.

## `DEC-09`: Two-Layer Hybrid Conversational Memory Using `conversation_turns.metadata_json`

- **Decision**: Reuse existing `conversation_turns` and `metadata_json` without adding new tables or SQLite migrations (`DEC-03`, `DEC-07`). Implement a two-layer memory module (`backend/src/agents/memory.py`) enforcing: (1) recent 10-turn window (`<= 500` chars/turn), (2) up to 15 DB-validated structured entity records from up to 50 earlier assistant turns (`CL-15`), (3) 24-hour session inactivity TTL relative to turn timestamps, (4) `6,000`-char total serialized context cap (`CL-18`), and (5) strict provenance rules (user turns and temporary LLM candidates never stored as trusted structured memory; historical insights retain their `reference_date`/reporting period).
- **Rationale**: Zero schema migration, preserves `session_owners` (`DEC-06`) isolation, and tolerates malformed historical JSON gracefully (`TS-035`).
- **Alternatives Considered**: Adding a dedicated `session_entity_memory` table; external Redis/vector store.

## `DEC-10`: Dedicated Deterministic Entity-Resolution & Context-Grounded Action Lookup

- **Decision**: Centralize candidate grounding in `backend/src/agents/entity_resolver.py` used identically by both Gemini classification and deterministic fallback paths. Resolves products, categories, staff, deliveries, tasks, and reporting dates against `STORE-001` tables, enforces the unified 5-rule `ACT-05` follow-up/tie-breaking policy (`CL-16`), preserves `CL-11` (`ACT-11`) vs. `FR-012` (`ACT-12`) quantity rules, and resolves action references strictly from authenticated conversation context + live `pending_actions` ownership/status checks (never guessing a globally unique DB pending action outside session context per `FR-052`).
- **Rationale**: Prevents LLM hallucinated IDs, eliminates inconsistent follow-up behavior between online and offline modes, and avoids sending raw DB tables into LLM prompts (`NFR-004`).
- **Alternatives Considered**: Injecting full store catalog into prompts; duplicating resolution logic across parsers.

## `DEC-11`: Defense-in-Depth Prompt-Injection Guard & Template-Constrained Numeric Placeholder Guard

- **Decision**: Implement `backend/src/agents/security_guard.py` + numeric placeholder protection in `InsightsAgent`:
  1. Strict `system_instruction` vs. delimited untrusted user/history blocks; zero classifier tools/DB access.
  2. Deterministic pre/post-classification security enforcement so LLM injection detection is supplementary only (`FR-053`); `prompt_injection` / `out_of_scope` never enter `nl_action_parser.py` and always return `pending_action: None`.
  3. Metadata-only security audit logging in `audit_logs` (session reference, detection source, threat category, prompt character length; zero raw prompt text and zero digests per `CL-20`).
  4. Python retains full control over computed insight facts, comparison direction, trends, rankings, and conclusions; Gemini translates/phrases only constrained approved templates/labels (`FR-056`) with deterministic placeholder extraction, exact placeholder/numeric verification (rejecting missing, duplicated, altered, unexpected placeholders, or injected numbers), deterministic reinsertion, and original deterministic summary fallback.
- **Rationale**: Ensures security and numeric integrity hold even under adversarial prompts or malformed classifier JSON (`TS-047`), while honestly noting that numeric checks do not verify translated prose semantics.
- **Alternatives Considered**: Relying solely on classifier intent detection; unverified free-form LLM insight translation; storing prompt hashes in audit logs.

