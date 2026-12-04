# Feature Specification: Store Manager Copilot

**Feature Branch**: `001-store-manager-copilot`

**Created**: 2026-12-04

**Status**: Draft (Pending Technical Owner Review)

**Input**: User description: "Build Store Manager Copilot based on docs/reference/AINSERS_Store_Manager_Copilot_Fresher_Assignment.pdf covering all 30 mandatory activities, multi-agent separation (Coordinator, read-only Insights Agent, Execution Agent), human approval before persistence, deterministic calculations, store-level authorization, auditability, idempotency, and mock-only integrations."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Morning Read-Only Store Insights & Follow-Ups (Priority: P1)

A retail supermarket Store Manager opens the chat copilot each morning and asks natural-language questions about sales performance, product rankings, POS basket metrics, stock levels, deliveries, returns, shift staffing, and daily priorities (Activities 01–10). A Coordinator routes read-only requests to an Insights Agent, which retrieves data from simulated POS, ERP/WMS, HR/rostering, and task systems, performs deterministic calculations, and responds with dates, figures, and actionable recommendations without modifying any operational data. The manager can ask follow-up questions referencing prior answers in the same conversation.

**Why this priority**: Read-only morning visibility (Activities 01–10) is the foundational entry point of the copilot; it establishes trust via accurate, deterministic figures and feeds directly into execution requests.

**Independent Test**: Can be tested independently by querying all 10 insight activities (01–10) plus multi-turn follow-ups against the fictional dataset and verifying deterministic calculations, explicit disclosure of any missing data, zero state mutations, and audit log entries.

**Acceptance Scenarios**:

1. **Given** a populated fictional dataset for the manager's authorized store, **When** the manager asks any of Activities 01–10 (e.g., yesterday's sales vs. target, 7-day trend, low-stock items, understaffed shifts), **Then** the Insights Agent returns deterministic figures with dates, comparison criteria, and actionable recommendations without modifying operational business state.
2. **Given** an insight response listing low-stock products or overdue deliveries, **When** the manager asks a follow-up question (e.g., "Which of those has the lowest stock?" or "Break down the worst category"), **Then** the Coordinator resolves the conversational context and returns an accurate follow-up answer.
3. **Given** missing or incomplete source records for a requested metric or date, **When** the manager asks an insight question, **Then** the system explicitly discloses the missing data and MUST NOT fabricate figures.

---

### User Story 2 - Approved Inventory, Stock & Pricing Task Execution (Priority: P2)

From an insight or direct request, the Store Manager asks the copilot to perform store-operations actions affecting inventory, stock counts, discrepancies, disposals, shelf merchandising, price labels, and goods receipts (Activities 11–18, 21). The Coordinator routes the request to an Execution Agent, which collects any missing required fields, validates IDs/quantities/store authorization, presents a complete action preview, and waits for explicit manager approval before calling the mock system tool, persisting the change, and returning a reference ID and status.

**Why this priority**: Core supermarket floor and inventory execution (Activities 11–18, 21) represents the primary operational write workflow, enforcing the preview-approve-persist-verify safety boundary.

**Independent Test**: Can be tested independently by initiating each of Activities 11–18 and 21 through missing-info prompts, preview generation, explicit approval (verifying persisted record + reference ID), explicit rejection (verifying zero operational mutation), and duplicate retry (verifying idempotency).

**Acceptance Scenarios**:

1. **Given** an incomplete execution request (e.g., "Assign replenishment to Ravi" without product or quantity), **When** the Execution Agent processes the request, **Then** it asks for the missing required fields before generating a preview.
2. **Given** a complete, valid execution request for the manager's authorized store, **When** the Execution Agent presents the exact action preview and the manager explicitly approves it, **Then** the mock system tool persists the record, logs the approval and execution in the audit trail, and returns a unique reference ID and status.
3. **Given** an action preview, **When** the manager rejects or cancels it (or does not explicitly approve that exact action), **Then** operational business data remains completely unchanged and the rejection is recorded in the audit log.
4. **Given** an already-approved and executed action, **When** the same request is submitted again or retried, **Then** idempotency protection prevents duplicate side effects and returns the existing outcome/reference ID.

---

### User Story 3 - Promotions, Suppliers, Customer Service, HR & Facility Actions (Priority: P3)

The Store Manager uses the copilot to raise markdown/promotion requests, send mock supplier follow-ups, log customer complaints, request transaction refunds/returns, manage shift coverage/rosters, assign opening/closing checklists, and report equipment maintenance or safety/housekeeping incidents (Activities 19–20, 22–27). Each action follows the same validation, preview, explicit approval, mock persistence, and reference-ID return lifecycle.

**Why this priority**: Extends operational coverage from inventory to commercial, supplier, customer, HR, and facility workflows required for full 30-activity completeness.

**Independent Test**: Can be tested independently by executing Activities 19–20 and 22–27 against simulated HR, POS, supplier messaging, and service-desk mock tools, verifying validation rules (e.g., valid transaction ID for refunds, valid staff ID for roster changes) and mock-only isolation.

**Acceptance Scenarios**:

1. **Given** a customer refund/return approval request (Activity 23) or shift coverage request (Activity 24), **When** the manager supplies an invalid transaction ID, staff ID, or unauthorized store ID, **Then** the system rejects the request with a clear validation/authorization error and mutates no state.
2. **Given** a supplier follow-up (Activity 20) or area manager summary (Activity 28), **When** approved and executed, **Then** the system records a simulated notification in the local mock messaging store and causes zero real external emails or messages.

---

### User Story 4 - Area Manager Reporting & Task Lifecycle Management (Priority: P4)

The Store Manager sends a mock daily performance summary to the area manager, updates or closes existing tasks with completion notes, and reschedules or escalates overdue tasks with mock owner notification (Activities 28–30).

**Why this priority**: Closes the daily management loop by reporting store status and managing existing task lifecycles to completion or escalation.

**Independent Test**: Can be tested independently by creating/seeding tasks, running Activities 28–30 through preview and approval, and retrieving the updated task states and mock notifications to confirm persistence.

**Acceptance Scenarios**:

1. **Given** an existing open or overdue task, **When** the manager approves closing it (Activity 29) or rescheduling/escalating it (Activity 30), **Then** the persisted task status, notes, or due date update accordingly and are verifiable on subsequent retrieval.
2. **Given** a request to close or update a non-existent task ID or a task belonging to another store, **When** validated, **Then** the system fails closed with an explicit error and leaves all records unchanged.

---

### Edge Cases

- **Missing required parameters**: Execution request omits product, quantity, staff member, reason, or due date -> system prompts for missing fields instead of guessing or generating a partial write.
- **Invalid IDs or quantities**: Non-existent SKU/staff/transaction/delivery/task ID, or zero/negative quantity -> validation fails before preview/execution.
- **Unauthorized store access**: Request targets a store outside the manager's authorized store (other than an explicitly validated stock-transfer request from the designated secondary location in Activity 13) -> denied and logged.
- **Rejected or ambiguous approval**: Manager says "no", "cancel", or gives an unrelated conversational reply ("okay, what about deliveries?") -> pending action is NOT executed; operational state remains unchanged.
- **Tool or persistence failure**: Simulated tool raises an error -> failure is logged, surfaced truthfully to the manager, and never reported as successful.
- **Duplicate submission / retry**: Repeated identical approval or double-click -> idempotency key/check prevents duplicate record creation.
- **Missing source data**: Requested date range or product has no records -> explicit disclosure; no fabricated numbers.

## Requirements *(mandatory)*

### Functional Requirements

#### Read-Only Insights (Activities 01–10)
- **FR-001** *(Activity 01)*: Insights Agent MUST retrieve POS daily sales and daily sales targets for yesterday, deterministically compute actual sales, target, and variance (amount and percentage), and explain the result with dates and recommendations.
- **FR-002** *(Activity 02)*: Insights Agent MUST retrieve POS sales for the last seven days, deterministically compute daily totals and 7-day trend, and explain the result with dates and recommendations.
- **FR-003** *(Activity 03)*: Insights Agent MUST rank products and categories from best to worst by sales value or quantity over a specified/default period and explain the result.
- **FR-004** *(Activity 04)*: Insights Agent MUST deterministically calculate transaction count and average basket value (`total sales value / transaction count`, handling zero transactions safely) from POS data.
- **FR-005** *(Activity 05)*: Insights Agent MUST identify products that are out of stock (`available quantity == 0`) or below reorder level (`available quantity < reorder level`) for the authorized store and show available quantities.
- **FR-006** *(Activity 06)*: Insights Agent MUST identify overstocked or slow-moving products using documented criteria and explicitly state the criteria used in the response. `[NEEDS CLARIFICATION: Exact quantitative criteria/thresholds for classifying a product as overstocked or slow-moving]`
- **FR-007** *(Activity 07)*: Insights Agent MUST identify overdue or at-risk deliveries from ERP/WMS expected delivery records, showing expected date and status. `[NEEDS CLARIFICATION: Exact rule/lead-time window defining when an upcoming delivery is classified as "at risk"]`
- **FR-008** *(Activity 08)*: Insights Agent MUST compute product return rates from POS/returns data, compare them against an exception rule, and flag unusually high returns. `[NEEDS CLARIFICATION: Exact threshold or statistical rule defining "unusually high" return rates]`
- **FR-009** *(Activity 09)*: Insights Agent MUST compare planned staff against required shift coverage in HR/rostering data for upcoming shifts and flag understaffed shifts.
- **FR-010** *(Activity 10)*: Insights Agent MUST aggregate open issues and overdue tasks and present a prioritized daily action list using documented priority rules. `[NEEDS CLARIFICATION: Exact prioritization/ranking criteria for "What should I address first today?"]`

#### Task Execution (Activities 11–30)
For every activity FR-011 through FR-030, the Execution Agent MUST: (a) collect any missing required inputs, (b) validate IDs, quantities, and store authorization, (c) present a complete action preview, (d) require explicit manager approval for that exact action, (e) invoke the local mock system tool with idempotency protection, (f) persist the change, and (g) return a reference ID and status (leaving operational data unchanged on rejection or failure).

- **FR-011** *(Activity 11)*: System MUST allow assigning a replenishment task for low-stock products to a valid staff member (inputs: product/SKU(s), quantity or target, staff assignee, optional due date/priority).
- **FR-012** *(Activity 12)*: System MUST allow raising a purchase requisition with valid product, positive quantity, and reason.
- **FR-013** *(Activity 13)*: System MUST allow requesting a stock transfer from the designated secondary store/warehouse to the manager's authorized store (validating source location, product, and quantity without granting arbitrary write access to the secondary location's inventory). `[NEEDS CLARIFICATION: Exact IDs/names of the primary store and designated secondary store/warehouse, and whether transfer requests remain "Requested/Pending" without mutating secondary store stock]`
- **FR-014** *(Activity 14)*: System MUST allow assigning a physical stock-count task for a valid product or category to a valid staff member.
- **FR-015** *(Activity 15)*: System MUST allow raising a stock-mismatch investigation record between physical and system stock (inputs: product, physical count, system count/discrepancy details).
- **FR-016** *(Activity 16)*: System MUST allow requesting disposal of damaged or expired products with valid product, positive quantity, and reason.
- **FR-017** *(Activity 17)*: System MUST allow assigning a shelf-refilling or merchandising task with a valid staff member/owner and due date.
- **FR-018** *(Activity 18)*: System MUST allow requesting correction of an incorrect shelf price label (inputs: valid product, current/incorrect label price or issue, expected/correct price).
- **FR-019** *(Activity 19)*: System MUST allow raising a markdown or promotion request for approval (inputs: product/category, discount/promotion terms, effective dates/reason).
- **FR-020** *(Activity 20)*: System MUST allow sending a mock supplier follow-up for a delayed delivery (inputs: valid delivery/PO reference, message/reason) persisted as a simulated notification.
- **FR-021** *(Activity 21)*: System MUST allow recording a goods-receipt discrepancy against a valid delivery (inputs: delivery ID, product, expected vs. received quantity/issue).
- **FR-022** *(Activity 22)*: System MUST allow creating a customer complaint ticket with valid owner (staff) and priority.
- **FR-023** *(Activity 23)*: System MUST allow raising a refund or return approval request against a valid POS transaction ID (with product/amount/reason).
- **FR-024** *(Activity 24)*: System MUST allow requesting shift coverage or a roster change for a valid staff member (inputs: staff ID, shift/date, requested change).
- **FR-025** *(Activity 25)*: System MUST allow assigning an opening or closing checklist to a valid staff member (inputs: checklist type opening/closing, staff ID, shift/date).
- **FR-026** *(Activity 26)*: System MUST allow raising an equipment maintenance ticket with issue description and store location.
- **FR-027** *(Activity 27)*: System MUST allow logging a safety or housekeeping incident and assigning follow-up to a valid staff member.
- **FR-028** *(Activity 28)*: System MUST allow sending a mock daily performance summary to the area manager (persisted in mock messaging/notifications, derived from deterministic store metrics).
- **FR-029** *(Activity 29)*: System MUST allow updating or closing an existing task with completion notes (validating task ID and allowed state transition).
- **FR-030** *(Activity 30)*: System MUST allow rescheduling or escalating an overdue task and sending a mock notification to its owner (validating task ID, new due date or escalation target).

#### Cross-Cutting Architecture, Safety & Governance Requirements
- **FR-031**: Coordinator MUST route read-only queries to the Insights Agent, state-changing requests to the Execution Agent, and combine results for compound queries without bypassing execution/approval boundaries.
- **FR-032**: Insights Agent MUST remain strictly read-only and MUST NOT have access to mutating operational tools.
- **FR-033**: System MUST maintain conversation context across turns to support follow-up questions and references to prior results, while NEVER treating conversational context alone as approval for a write action.
- **FR-034**: System MUST enforce store-level authorization on all reads and writes, restricting operations to the manager's authorized store (plus explicitly validated transfer requests from the designated secondary location). `[NEEDS CLARIFICATION: Store manager session/identity model — single pre-configured store session vs. explicit store/manager login]`
- **FR-035**: System MUST maintain an append-only audit log capturing agent invocations, validated tool inputs, action previews, approval/rejection decisions, execution attempts/outcomes, duplicate attempts, and returned reference IDs (excluding secrets/credentials).
- **FR-036**: All mutating execution paths MUST be idempotent so duplicate requests or retries for an approved action do not create duplicate records or side effects. `[NEEDS CLARIFICATION: Duplicate detection rule — e.g., unique pending-action ID/idempotency token vs. matching identical action parameters within a time window]`
- **FR-037**: All integrations (POS, ERP/WMS, HR/rostering, task/service desk, supplier/manager messaging) MUST be local simulated mocks using fictional data and persisting changes locally without contacting live external systems.
- **FR-038**: All insight metrics and reference-date calculations MUST be deterministic. `[NEEDS CLARIFICATION: Reference "today/yesterday" date handling — fixed/latest dataset anchor date vs. system wall-clock date]`

### Key Entities *(include if feature involves data)*

- **Store**: Identifier, name, role (`primary` or `designated_secondary`), authorization boundary.
- **Product (SKU)**: Product ID, name, category, unit price, stock by location, reorder level, stock age.
- **POS Transaction**: Transaction ID, store ID, date, product ID, quantity, sales value, return flag/amount.
- **Daily Sales Target**: Store ID, date, target sales value.
- **Purchase Requisition / Purchase Order / Expected Delivery**: Reference ID, store ID, supplier, product(s), quantity, expected date, status, discrepancy notes.
- **Transfer & Disposal Request**: Reference ID, source store/location, destination store, product ID, quantity, reason, status.
- **Staff Member & Shift**: Staff ID, store ID, name, role, scheduled shift, availability, required shift coverage.
- **Task / Ticket**: Task/ticket ID, store ID, type (replenishment, stock-count, merchandising, investigation, complaint, maintenance, safety, checklist), description, owner, priority, due date, status, completion notes.
- **Approval & Pending Action**: Action ID, idempotency key, store ID, actor, action type, validated payload, preview summary, approval status (`pending`, `approved`, `rejected`, `executed`, `failed`), reference ID.
- **Audit Log Entry & Mock Notification**: Timestamp, event ID, store ID, actor/agent, operation, inputs summary, outcome, reference ID.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of the 30 mandatory activities (Activities 01–30) are supported end-to-end via natural-language chat and verified by automated tests.
- **SC-002**: 100% of read-only insight queries (Activities 01–10) produce deterministic, reproducible figures matching direct dataset calculations and cause zero operational data mutations.
- **SC-003**: 100% of operational write actions (Activities 11–30) require an explicit preview and explicit manager approval before persistence; 0% of rejected, unapproved, or failed actions mutate operational business data.
- **SC-004**: 100% of approved and executed actions persist locally and are retrievable in subsequent queries by their returned reference ID.
- **SC-005**: 100% of duplicate execution attempts for the same approved action produce zero duplicate operational records.
- **SC-006**: 100% of unauthorized cross-store operations (outside the authorized primary store and validated secondary-location transfer request) are blocked and recorded in the audit log.
- **SC-007**: Simulated dataset covers at least 14 days of transactions, 15–30 products (SKUs), 1 primary store, 1 designated secondary store/warehouse, and 5–10 staff members with realistic operational exceptions.

## Assumptions

- All operational data is fictional and stored/simulated locally; no real POS, ERP, WMS, HR, email, or payment systems are connected.
- A simple web chat interface is sufficient for manager interaction, action preview/approval, and follow-up conversation.
- Existing Spec Kit templates and skills remain unmodified; governance in `AGENTS.md` and `.specify/memory/constitution.md` takes precedence.

