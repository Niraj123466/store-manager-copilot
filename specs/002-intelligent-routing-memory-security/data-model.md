# Data Model: Intelligent Routing, Hybrid Memory & Security Upgrade

**Feature**: `002-intelligent-routing-memory-security` | **Storage**: Existing SQLite (`conversation_turns`, `audit_logs`, `pending_actions`, `session_owners` — zero DDL changes)

## 1. Existing Tables Reused (Unchanged Schema)

- `conversation_turns(turn_id, session_id, role, content, metadata_json, created_at)`:
  - **User turns (`role = 'user'`)**: `metadata_json` remains `{}` (untrusted raw user text only; never holds trusted structured memory per `CL-15` / `FR-047`).
  - **Assistant turns (`role = 'assistant'`)**: `metadata_json` stores compact, versioned `ValidatedTurnMemory` JSON containing only database-validated entities, date-anchored insight references, and persisted `action_id` references.
- `session_owners(session_id, store_id, actor_id, created_at)`: Enforces `(STORE-001, MGR-001)` ownership prior to any memory read or write (`FR-048`).
- `pending_actions`: Authoritative live state (`pending`, `approved`, `rejected`, `executed`, `failed`, `reference_id`) queried whenever a recalled action is referenced (`FR-047`, `FR-052`).
- `audit_logs`: Receives sanitized `prompt_injection` events (`event_type = 'security_blocked'`, `operation = 'prompt_injection'`) containing metadata only: `session_id`, `detection_source`, `threat_category`, `prompt_length` (`CL-20`).

## 2. Pydantic Models (`backend/src/models/routing.py`)

### Closed Enums
- `IntentType`: `insight`, `execution`, `clarification_needed`, `out_of_scope`, `prompt_injection`
- `ResponseLanguage`: `en`, `hi`, `mr`, `en-hi`, `en-mr` (constrained 5-value enum covering English, Hindi, Marathi, mixed English/Hindi, mixed English/Marathi per `FR-042`)
- `ActivityId`: `ACT-01` through `ACT-30`

### `IntentClassification` (`ConfigDict(extra="forbid")`)
- `schema_version`: Literal `"1.0"`
- `intent_type`: `IntentType`
- `activity_id`: `ActivityId | None` (must be `ACT-01`..`ACT-10` iff `insight`; `ACT-11`..`ACT-30` iff `execution`; `None` otherwise)
- `extracted_params`: Strictly typed per-activity candidate parameter union (`extra="forbid"` on every nested parameter model; bounded string lengths `<= 500` chars; `None` / empty when `activity_id is None`)
- `unresolved_references`: `list[str]` (max 10 items, each `<= 100` chars)
- `missing_fields`: `list[str]` (max 10 items, each `<= 64` chars)
- `clarification_question`: `str | None` (`<= 500` chars)
- `response_language`: `ResponseLanguage`

*Invariant*: Every ID, name, category, quantity, or date inside `extracted_params` is treated strictly as an **untrusted temporary candidate** until verified by `entity_resolver.py` (`FR-047`, `FR-050`, `FR-051`).

## 3. Hybrid Memory Serialization (`ValidatedTurnMemory` inside `metadata_json`)

```json
{
  "schema_version": "1.0",
  "activity": "ACT-05",
  "reference_date": "2026-12-04",
  "reporting_period": {"start": "2026-12-04", "end": "2026-12-04"},
  "validated_entities": [
    {"kind": "product", "id": "SKU-001", "label": "Whole Milk 1L", "provenance": "db_validated", "available_qty": 0},
    {"kind": "staff", "id": "STF-001", "label": "Ravi Kumar", "provenance": "db_validated"}
  ],
  "action_refs": [
    {"action_id": "ACT-123456ABCDEF", "action_type": "create_replenishment_task", "provenance": "persisted_action"}
  ],
  "insight_data": { ... }
}
```

### Bounded Retrieval Rules (`CL-15`, `CL-18`, `FR-046`–`FR-048`)
1. **Inactivity TTL Check**: Inspect timestamp of the latest turn in `session_id`; if inactive `> 24 hours` relative to current request time, skip recalling earlier structured entity records (start fresh structured recall while keeping `conversation_turns` intact).
2. **Recent Window**: Latest `10` turns (`role in ('user', 'assistant')`), each `content` truncated to `500` chars.
3. **Structured Recall**: Scan up to `50` most recent `assistant` turns in the same `session_id` (including turns beyond the 10-turn window), extracting up to `15` most recent `db_validated` / `persisted_action` records (retaining `reference_date` / `reporting_period` for insights, and ignoring malformed `metadata_json` safely per `TS-035`).
4. **Total Context Cap**: Combined serialized recent turns + structured memory summary sent to classifier is capped at `6,000` characters (`NFR-002`).

## 4. `ResolvedEntitySet` (Transient Deterministic Output)

Produced per turn by `entity_resolver.py` (never persisted directly unless validated):
- `status`: `"resolved" | "missing" | "ambiguous" | "invalid"`
- `resolved_params`: Validated `STORE-001` IDs, dates, quantities (`CL-11` / `FR-012`–`FR-030`)
- `clarification_prompt`: Deterministic prompt listing candidate matches on `"ambiguous"` or asking for missing/invalid fields
- `validated_memory_items`: Compact validated entities to persist onto the assistant turn's `ValidatedTurnMemory` if the turn succeeds.

