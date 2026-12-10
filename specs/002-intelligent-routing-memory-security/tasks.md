---
description: "Dependency-ordered implementation task list for Feature 002: Intelligent Routing, Hybrid Memory & Security Upgrade"
---

# Tasks: Intelligent Routing, Hybrid Memory & Security Upgrade

**Input**: Design documents from `specs/002-intelligent-routing-memory-security/`  
**Prerequisites**: [plan.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/specs/002-intelligent-routing-memory-security/plan.md), [spec.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/specs/002-intelligent-routing-memory-security/spec.md), [research.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/specs/002-intelligent-routing-memory-security/research.md), [data-model.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/specs/002-intelligent-routing-memory-security/data-model.md), [api-and-tools.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/specs/002-intelligent-routing-memory-security/contracts/api-and-tools.md), [quickstart.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/specs/002-intelligent-routing-memory-security/quickstart.md)

**Tests**: Mandatory per [constitution.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/.specify/memory/constitution.md) Principle VIII, [AGENTS.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/AGENTS.md) §8, and `spec.md` (`TS-001`–`TS-048`).

**Task Numbering**: Continues sequentially from Feature 001 (`T001`–`T037`) starting at `T038`.

## Format: `[ID] [P?] [Story?] Description with file path`

---

## Phase 1: Setup & SDK Verification (Batch 1)

**Goal**: Verify `google-genai` `3.7.0` `HttpOptions` timeout units and add bounded classification/memory configuration defaults without introducing secrets or external dependencies.

- [X] T038 Verify `google.genai.types.HttpOptions` `timeout` units (`ms` vs. `s`) via read-only Python introspection in `backend/.venv/bin/python` and record finding in `specs/002-intelligent-routing-memory-security/research.md` (`DEC-08`)
- [X] T039 [P] Add non-secret runtime defaults for classification latency budget (`5.0s` total / `3.0s` attempt per `CL-17`), hybrid memory bounds (`10` recent turns, `50` lookback, `15` validated records, `24h` TTL, `500` chars/turn, `6000` context chars per `CL-15`/`CL-18`) in `backend/src/config.py` (`NFR-002`, `NFR-003`)

**Checkpoint**: Bounded runtime constants ready; zero secrets added.

---

## Phase 2: Foundational — Structured Classification Contract & Provider Adapter (Batch 2)

**Goal**: Define the closed, versioned Pydantic v2 classification contract (`FR-042`) and extend `LLMClient` (`llm_client.py`) with `classify_intent(...)`, timeout/retry budget enforcement (`CL-17`), and offline test doubles (`NFR-005`).

**Independent Test**: Run `backend/tests/unit/test_intent_classification.py` offline covering all 5 intents, strict extra-field rejection, constrained `response_language`, contradictory intent/activity rejection, timeout/429/5xx retry limits, and malformed JSON handling (`TS-031`–`TS-034`, `TS-027`–`TS-030`).

### Tests (Mandatory)

- [X] T040 [P] Write unit and contract tests for `IntentClassification` schema validation (top-level & nested `extra="forbid"`, activity-specific param schemas `ACT-01`–`ACT-30`, constrained `ResponseLanguage` enum, unknown `ACT-99`, contradictory `intent_type`/`activity_id`, oversized params) and `GeminiLLMClient.classify_intent` timeout/429/5xx/malformed-JSON fallback behavior in `backend/tests/unit/test_intent_classification.py` (`FR-042`, `FR-044`, `NFR-002`, `NFR-003`, `TS-027`–`TS-034`)

### Implementation

- [X] T041 Implement closed `IntentType`, `ResponseLanguage`, `ActivityId`, per-activity candidate param models (`extra="forbid"`), and `IntentClassification` (`data-model.md` §2: `IntentClassification.schema_version`, `IntentClassification.intent_type`, `IntentClassification.activity_id`, `IntentClassification.extracted_params`, `IntentClassification.unresolved_references`, `IntentClassification.missing_fields`, `IntentClassification.clarification_question`, `IntentClassification.response_language`) in `backend/src/models/routing.py` (`FR-042`, `NFR-002`)
- [X] T042 Extend `LLMClient`, `DeterministicFallbackLLMClient`, and `GeminiLLMClient` with `classify_intent(...)` using `google-genai` `3.7.0` `system_instruction`, `response_mime_type="application/json"`, `response_schema`, zero `tools` / `automatic_function_calling` disabled, `5.0s` total / `3.0s` per-attempt timeout, and `CL-17` retry discipline in `backend/src/agents/llm_client.py` (`DEC-08`, `FR-042`, `FR-044`, `FR-053`, `NFR-003`)
- [X] T043 Update `backend/tests/unit/test_foundation.py` (if needed) to verify `DeterministicFallbackLLMClient.classify_intent()` returns `None` cleanly without network calls (`NFR-005`)

**Checkpoint**: Structured classifier contract and provider fallback independently tested offline.

---

## Phase 3: User Story 2 — Hybrid Conversation Memory & Deterministic Entity Resolution (`[US2]`) (Batches 3–4)

**Goal**: Implement two-layer hybrid memory (`conversation_turns.metadata_json` reuse with `24h` TTL, `50`-turn/`15`-record/`6000`-char bounds, strict provenance separation) and deterministic `STORE-001` entity resolution with unified `ACT-05` 5-rule ambiguity handling (`CL-16`) and context-grounded live action lookup (`FR-052`).

**Independent Test**: Multi-turn sessions across >= 3 and > 10 unrelated turns resolve validated SKUs, categories, staff, deliveries, tasks, date-anchored insights, and live action statuses; cross-session/cross-actor access returns `403`; ambiguous product/staff/action/`ACT-05` references trigger clarification with `pending_action: None` (`TS-008`–`TS-020`, `TS-035`–`TS-039`, `TS-042`, `TS-046`).

### Tests for User Story 2 (Mandatory)

- [X] T044 [P] [US2] Write unit tests for two-layer hybrid memory retrieval, `24h` inactivity TTL expiry, `500`-char/turn & `6,000`-char total truncation, malformed `metadata_json` resilience (`TS-035`), candidate non-persistence, and reporting-date retention (`TS-046`) in `backend/tests/unit/test_hybrid_memory.py` (`FR-046`, `FR-047`, `NFR-002`, `CL-15`, `CL-18`)
- [X] T045 [P] [US2] Write unit tests for `entity_resolver.py` covering exact/zero/multi-match products & staff (`TS-015`–`TS-016`), `ACT-05` 5-rule ambiguity & tie-breaking (`TS-017`), `ACT-11` (`CL-11`) vs. `ACT-12` (`FR-012`) missing quantity (`TS-018`), invalid SKU/staff/store rejection (`TS-036`–`TS-039`), and context-grounded live action lookup prohibiting global single-pending-action inference (`TS-019`–`TS-020`, `TS-042`) in `backend/tests/unit/test_entity_resolver.py` (`FR-049`–`FR-052`, `CL-16`)

### Implementation for User Story 2

- [X] T046 [US2] Implement `HybridMemoryStore` (`_get_recent_turns`, bounded validated structured recall, `24h` inactivity TTL, serialized context formatting with `ValidatedTurnMemory` provenance per `data-model.md` §1 & §3: `ValidatedTurnMemory.schema_version`, `ValidatedTurnMemory.activity`, `ValidatedTurnMemory.reference_date`, `ValidatedTurnMemory.reporting_period`, `ValidatedTurnMemory.validated_entities`, `ValidatedTurnMemory.action_refs`) in `backend/src/agents/memory.py` (`FR-046`, `FR-047`, `NFR-002`, `CL-15`, `CL-18`)
- [X] T047 [US2] Implement `DeterministicEntityResolver` and `ResolvedEntitySet` (`data-model.md` §4: `ResolvedEntitySet.status`, `ResolvedEntitySet.resolved_params`, `ResolvedEntitySet.clarification_prompt`, `ResolvedEntitySet.validated_memory_items`) covering products, categories, staff, deliveries, tasks, `reference_date` periods, unified `ACT-05` 5-rule ambiguity/tie-breaking (`CL-16`), and context-grounded live `pending_actions` lookup (`FR-052`) in `backend/src/agents/entity_resolver.py` (`FR-049`–`FR-052`)
- [X] T048 [US2] Refine `backend/src/agents/nl_action_parser.py` to delegate `ACT-05` follow-ups and entity resolution to `entity_resolver.py` so deterministic fallback enforces identical `CL-16` ambiguity and tie-breaking semantics without breaking `ACT-11` (`CL-11`) or `ACT-12` (`FR-012`) rules; reconcile Feature 001 `test_pdf_example_insights_to_action_followup_to_ravi` in `backend/tests/integration/test_chat_execution_routing.py` per approved `C1` Option 1 (use explicit 3-turn `"Which of those has the lowest stock?"` -> `"Assign replenishment to Ravi"` flow and add explicit multi-item clarification assertion) (`FR-049`, `FR-051`, `SC-008`)
- [X] T049 [US2] Write integration tests for multi-turn memory across >= 3 unrelated turns, `403` cross-session/cross-actor memory isolation (`TS-008`–`TS-014`), and multi-match/ambiguous action follow-ups (`TS-015`–`TS-020`, `TS-042`) in `backend/tests/integration/test_hybrid_memory_and_resolution.py` (`FR-046`–`FR-052`)

**Checkpoint**: Hybrid memory and deterministic entity resolution verified independently (`US2` complete).

---

## Phase 4: User Story 1 & User Story 3 — Security Guard, Coordinator Integration & Multilingual Numeric Integrity (`[US1]`, `[US3]`) (Batches 5–7)

**Goal**: Implement `security_guard.py` (`CL-20` metadata-only audit, delimiter framing, fixed refusals/scope, no chat approvals), `InsightsAgent` template/placeholder numeric protection (`FR-056`), and unified `Coordinator` routing across `handle_message()` and `handle_message_stream()` (`FR-045`) with `FR-043` compound-query handling and `CL-19` offline non-English guidance.

**Independent Test**: Mocked routing, fallback, streaming parity, prompt-injection, malformed-JSON bypass, and placeholder-failure tests pass offline (`TS-001`–`TS-007`, `TS-021`–`TS-034`, `TS-040`–`TS-045`, `TS-047`).

### Tests for User Stories 1 & 3 (Mandatory)

- [X] T050 [P] [US3] Write unit tests for `security_guard.py` (untrusted history/input delimiter framing, deterministic pre/post-classification guards, fixed refusal & scope replies, zero chat-triggered `/approve` or `/reject`, and metadata-only `audit_logs` omitting raw text and digests per `CL-20`) in `backend/tests/unit/test_security_guard.py` (`FR-052`–`FR-054`, `NFR-004`)
- [X] T051 [P] [US1] Write unit tests for `InsightsAgent` numeric placeholder extraction, exact verification, deterministic reinsertion, rejection of all 5 failure modes (missing, duplicated, altered/malformed placeholders, unexpected extra placeholder, unexpected injected numeric literals), and verified deterministic summary fallback (`TS-040`, `TS-045`) in `backend/tests/unit/test_placeholder_guard.py` (`FR-055`, `FR-056`)
- [X] T052 [P] [US1] [US3] Write integration tests covering intent routing & fallback (`TS-001`–`TS-007`, `TS-027`–`TS-034`), compound-query single-activity enforcement (`TS-043`), synchronous vs. streaming parity (`TS-044`), prompt-injection/OOS/approval bypass/malformed-JSON fallback safety (`TS-021`–`TS-026`, `TS-047`), and `PLAN-01` concurrent/terminal idempotency (`TS-041`) in `backend/tests/integration/test_hybrid_routing_and_security.py` (`FR-042`–`FR-045`, `FR-052`–`FR-057`)

### Implementation for User Stories 1 & 3

- [X] T053 [US3] Implement `security_guard.py` (delimited prompt builder, deterministic security pre/post-checks, fixed refusal/out-of-scope responses, metadata-only `AuditRepository` event emitter per `CL-20` and `contracts/api-and-tools.md` §5) in `backend/src/agents/security_guard.py` (`FR-053`, `FR-054`, `NFR-004`)
- [X] T054 [US1] Extend `InsightsAgent` (`handle()` and `handle_stream()`) to accept validated `ResponseLanguage`, phrase constrained templates/labels only while Python retains facts/comparison direction/trends/rankings/conclusions, protect/verify/reinsert numeric placeholders, and fall back to verified deterministic summaries (`contracts/api-and-tools.md` §4) in `backend/src/agents/insights_agent.py` (`FR-055`, `FR-056`)
- [X] T055 [US1] [US3] Integrate hybrid memory, `security_guard`, `classify_intent` + deterministic fallback (`CL-17`, `CL-19`), `FR-043` compound-query clarification, `entity_resolver`, and unified `handle_message()` / `handle_message_stream()` pre-routing pipeline (`FR-045`) in `backend/src/agents/coordinator.py`, preserving optional `llm_client: LLMClient | None = None` on `Coordinator.__init__` and safe fallback when injected test doubles lack `classify_intent` (`FR-042`–`FR-057`)
- [X] T056 [US1] [US3] Update `ExecutionAgent.handle_request()` (or add validated dispatch helper) to consume resolved `ACT-11`–`ACT-30` payloads cleanly from `Coordinator` while preserving deterministic fallback parsing, `PendingAction` preview/approve/reject lifecycle, and `audit_logs` in `backend/src/agents/execution_agent.py` (`FR-044`, `FR-050`–`FR-052`)

**Checkpoint**: Unified routing, hybrid memory, security guards, streaming parity, and numeric placeholder protection working offline (`US1` + `US3` complete).

---

## Phase 5: User Story 4 — Versioned Routing Evaluation Harness (`[US4]`) (Batch 8)

**Goal**: Create the fixed, versioned routing evaluation dataset and separate offline mocked pipeline evaluation from opt-in live Gemini evaluation (`NFR-005`, `NFR-006`, `TS-048`).

**Independent Test**: Offline evaluation runs reproducibly with zero Gemini credentials (`SC-009a`); live evaluation runs only via explicit opt-in flag (`SC-009b`).

- [X] T057 [P] [US4] Author fixed, versioned evaluation dataset covering all 30 activities (`ACT-01`–`ACT-30`), paraphrases, typos, retail shorthand, English/Hindi/Marathi/mixed queries, multi-turn memory, ambiguity, and prompt injections in `backend/tests/eval/routing_eval_dataset.json` (`NFR-006`, `TS-048`)
- [X] T058 [US4] Implement offline mocked evaluation test suite (`SC-009a`) and separate opt-in live Gemini evaluation runner (`SC-009b`, measuring per-activity accuracy, insight/execution confusion, entity resolution, latency, and token metrics without leaking secrets) in `backend/tests/eval/test_routing_eval.py` and `backend/tests/eval/run_live_eval.py` (`NFR-005`, `NFR-006`, `TS-048`)

**Checkpoint**: Evaluation dataset and separated offline/live runners verified (`US4` complete).

---

## Phase 6: Full Regression, ADRs & Documentation Convergence (Batches 9–10)

**Goal**: Verify 100% regression pass across all 30 activities, Feature 001 invariants, Feature 002 `TS-001`–`TS-048`, frontend build & Playwright E2E, synchronize documentation (`DEC-08`–`DEC-11`, README, AI usage, interview notes), and run `/speckit-converge`.

- [X] T059 Run full backend regression (`ruff check`, `pytest backend/tests`), frontend build (`npm run build`), and Playwright E2E suite (`frontend/tests/e2e/web_ui.spec.ts`) against isolated test databases (`SC-008`, `DEC-05`)
- [X] T060 [P] Record `DEC-08`–`DEC-11` in `docs/decisions/README.md` and update `docs/interview/architecture-and-qa.md` with Feature 002 explanations, trade-offs, and failure modes (`AGENTS.md` §7, §12)
- [X] T061 [P] Update `README.md` (including `C1` Option 1 explicit 3-turn `ACT-05` -> `"Which of those has the lowest stock?"` -> `"Assign replenishment to Ravi"` walkthrough) and `docs/ai-usage.md` (documenting hybrid routing, structured schema, hybrid memory, prompt-injection defenses, reduced offline multilingual capabilities, and evaluation methodology)
- [X] T062 Execute `/speckit-converge` to verify zero drift between `specs/002-intelligent-routing-memory-security/*` and verified implementation/test outputs before final Technical Owner sign-off

---

## Dependencies & Execution Order

- **Phase 1 (Setup)** → **Phase 2 (Foundational Classifier Contract)** [BLOCKS Coordinator integration]
- **Phase 3 (`US2`: Hybrid Memory & Entity Resolution)** can proceed immediately after Phase 1/2 (`entity_resolver.py` & `memory.py` are pure modules tested independently)
- **Phase 4 (`US1` + `US3`: Security Guard, Placeholder Guard & Coordinator Integration)** depends on Phases 2 and 3
- **Phase 5 (`US4`: Evaluation Harness)** depends on Phase 4
- **Phase 6 (Full Regression & Documentation Convergence)** runs after Phase 5

### Parallel Opportunities

- Within Phase 2: `T040` (unit tests) can be drafted alongside `T041` (`models/routing.py`).
- Within Phase 3: `T044` (`test_hybrid_memory.py`) and `T045` (`test_entity_resolver.py`) are independent parallel files; `T046` (`memory.py`) and `T047` (`entity_resolver.py`) have clean interface boundaries.
- Within Phase 4: `T050` (`test_security_guard.py`), `T051` (`test_placeholder_guard.py`), and `T053`/`T054` (`security_guard.py` / `insights_agent.py`) can be implemented in parallel before `T055` (`coordinator.py`).
- Within Phase 6: `T060` (`docs/decisions/`, `docs/interview/`) and `T061` (`README.md`, `docs/ai-usage.md`) run in parallel after `T059` passes.

### Suggested MVP Scope

- **MVP Increment**: Phases 1–4 (`T038`–`T056`), delivering end-to-end hybrid structured routing, safe deterministic fallback, 2-layer hybrid memory, deterministic `STORE-001` entity resolution, prompt-injection defenses, streaming parity, and numeric placeholder integrity—all verified offline via `pytest`.

---

## Phase 7: Convergence

- [X] T063 [US2] Enforce identical `has_act05_memory` read-only follow-up resolution (`"Which of those has the lowest stock?"` -> `ACT-05-followup` or tie clarification) across both Gemini-classified and deterministic fallback paths in `backend/src/agents/coordinator.py`, and add a mocked-Gemini parity test in `backend/tests/integration/test_hybrid_memory_and_resolution.py` per `FR-049` (`partial`)

