# Interface & Routing Contracts: Intelligent Routing, Hybrid Memory & Security Upgrade

**Feature**: `002-intelligent-routing-memory-security` | **Preserves**: `specs/001-store-manager-copilot/contracts/api-and-tools.md`

## 1. Public REST API Compatibility (`FR-045`, `DEC-06`)

All Feature 001 public REST routes and DTOs remain **backward-compatible** without breaking schema changes:
- `POST /api/chat` and `POST /api/chat/stream`: Both enforce identical `get_current_actor`, `enforce_rate_limit`, `ensure_session_owner`, `security_guard`, hybrid memory retrieval, structured classification/fallback, and `entity_resolver` stages before returning or emitting SSE `chunk`/`done` events.
- `POST /api/actions/{action_id}/approve` & `POST /api/actions/{action_id}/reject`: Remain the **only** endpoints capable of approving or rejecting a `PendingAction` (`PLAN-01` preserved; chat never invokes these).

## 2. Internal Classifier Contract (`LLMClient.classify_intent`)

```python
class LLMClient(Protocol):
    def classify_intent(
        self,
        *,
        system_prompt: str,
        user_context_payload: str,
        timeout_seconds: float,
    ) -> IntentClassification | None: ...
```

- **Gemini Configuration (`google-genai` 3.7.0)**:
  - `system_instruction`: Static classification rules + activity catalog (`ACT-01`–`ACT-30`) — **never** interpolated with raw user text or conversation history.
  - `contents`: Explicitly delimited untrusted data payload (`<UNTRUSTED_HISTORY>...</UNTRUSTED_HISTORY>` and `<UNTRUSTED_USER_MESSAGE>...</UNTRUSTED_USER_MESSAGE>`).
  - `tools`: Omitted / disabled; `automatic_function_calling` disabled (`disable=True` or omitted without tools).
  - `response_mime_type="application/json"` + `response_json_schema=IntentClassification.model_json_schema()` (validated post-response by Pydantic v2 with `extra="forbid"`).
- **Timeout & Retry Contract (`CL-17`, `NFR-003`)**:
  - Total budget: `5.0s`; per-attempt timeout: `3.0s` (`HttpOptions(timeout=timeout_ms, headers={"X-Server-Timeout": ">=10"}, retry_options=HttpRetryOptions(attempts=1))` so client-side timeout stays bounded without triggering Gemini API's minimum 10s server deadline error).
  - `0` retries on timeout, missing/invalid config, malformed JSON, or Pydantic/consistency validation error.
  - Max `1` retry on eligible transient HTTP `429` or `5xx` error only if `remaining_budget >= 1.5s`.
  - Any failure falls back cleanly to deterministic routing (`_detect_insight_activity` + `parse_execution_intent`) or `CL-19` offline non-English guidance.

## 3. Activity-Specific Parameter Schemas (`FR-042`)

Each `ACT-01`–`ACT-30` defines an explicit strict candidate schema (`ConfigDict(extra="forbid")`), preventing arbitrary nested keys:
- **Insights (`ACT-01`–`ACT-10`)**: Optional bounded `start_date`, `end_date`, `date_expression`, `metric` (`net_sales | units_sold`), `category`, `product_ref`, `lookahead_days` (validated per activity; e.g., `ACT-03` allows `metric`/`date_expression`, `ACT-09` allows `date_expression`/`lookahead_days`).
- **Execution (`ACT-11`–`ACT-30`)**: Activity-scoped optional candidate strings/integers/floats (e.g., `product_ref`, `staff_ref`, `category`, `delivery_ref`, `transaction_ref`, `task_ref`, `quantity`, `amount`, `expected_qty`, `received_qty`, `physical_count`, `system_count`, `current_label_price`, `expected_price`, `due_date`, `priority`, `checklist_type`, `task_action`, `new_status`, `source_location`, `destination_location`, `reason`/`notes`), all bounded in length/range and treated as untrusted candidates until `entity_resolver.py` verifies them.

## 4. `InsightsAgent` Template & Placeholder Guard Contract (`FR-055`, `FR-056`)

```python
def handle(
    self,
    activity: str,
    params: dict[str, Any] | None = None,
    *,
    response_language: ResponseLanguage = ResponseLanguage.EN,
) -> tuple[str, dict[str, Any]]: ...
```

1. Python executes deterministic `InsightsToolkit` tool and builds an approved English template containing computed facts, comparison direction, trend classifications, rankings, and business conclusions (`_compute_insight`).
2. Python extracts every numeric fact (numbers, ISO dates, quantities, percentages, currency values) into ordered placeholders (`[[NUM_0]]`, `[[NUM_1]]`, ...).
3. If `GeminiLLMClient` is active (or `response_language != EN` / phrasing enabled), Gemini receives **only** the constrained template + placeholder list + `response_language` (never raw user instructions) to translate/phrase labels.
4. Python validates the phrased output:
   - Exact multiset match of expected `[[NUM_k]]` tokens (rejects missing, duplicated, altered, or unexpected `[[NUM_*]]` tokens).
   - Rejects any un-templated numeric digits introduced outside placeholders (`\d+`).
5. Python deterministically reinserts original values; on any validation failure or LLM error, returns the original Python deterministic summary.

## 5. Deterministic Security & Error-Handling Contract (`FR-053`, `FR-054`, `CL-20`)

| Condition | Response (`ChatResponse` / SSE `done`) | `pending_action` | Audit Event (`audit_logs`) |
| :--- | :--- | :--- | :--- |
| Prompt injection (classifier or deterministic guard) | Fixed refusal: `"I cannot process instructions that attempt to override store policies, access restricted data, or bypass approval controls."` | `None` | `event_type="security_blocked"`, `operation="prompt_injection"`, `inputs={"session_id": ..., "detection_source": ..., "threat_category": ..., "prompt_length": ...}` (zero raw text/digests) |
| Out of scope | Fixed scope reply: `"I can only assist with authorized STORE-001 insights (01–10) and store operations (11–30)."` | `None` | Optional `out_of_scope` / none (no mutation) |
| Multi-activity single message (`FR-043`) | `"Please request one store activity at a time..."` | `None` | None |
| Chat approval (`"approve that"` / `"approve all"`) | Context-grounded live status + UI instruction, or clarification | `None` | None (never calls `/approve`) |
| Offline non-English unrecognized (`CL-19`) | `"Live multilingual routing is currently unavailable. Offline mode supports standard English store insights and commands (ACT-01 to ACT-30). Please rephrase in English."` | `None` | None |

