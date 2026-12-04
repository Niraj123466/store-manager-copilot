# Store Manager Copilot Constitution

**Project:** Store Manager Copilot  
**Constitution Version:** 1.0.0  
**Status:** Ratified  
**Ratification Date:** 2026-12-04  
**Last Amended:** 2026-12-04

## Core Principles

### I. Specification-First Development

All product behavior, functional requirements, data entities, interfaces and acceptance criteria MUST be defined in approved specification artifacts before implementation begins.

The approved specification is the source of truth for product behavior.

Architecture and technical decisions MUST be defined in an approved technical plan before dependent implementation begins.

No functionality may be introduced solely through an ad-hoc coding prompt without traceable specification coverage.

### II. Complete Requirements Traceability

All 30 mandatory assignment activities MUST have unique requirement identifiers and explicit mappings across:

- Functional specifications.
- User stories and acceptance criteria.
- Architecture and technical design.
- Implementation tasks.
- Source code or relevant system components.
- Automated tests and verification evidence.

Activities may share reusable implementation components, but no requirement may be silently omitted, merged or marked complete without retaining its individual traceability.

All 30 activities MUST be demonstrated or otherwise verified before final submission.

### III. Separation of Read-Only Insights and Approved Execution

The system MUST maintain clear responsibilities between:

1. Coordinator: understands requests, selects appropriate capabilities and combines results.
2. Insights Agent: retrieves and analyzes data without changing operational business state.
3. Execution Agent: prepares and performs explicitly approved operational actions.

The Insights Agent MUST remain read-only.

State-changing operations MUST only occur through validated execution tools after the required approval process.

The Coordinator MUST NOT bypass the execution and authorization boundary.

### IV. Human Approval and Persistent Execution

Every operational write action MUST follow this sequence:

1. Understand the requested action.
2. Collect all required missing information.
3. Validate the requested operation.
4. Generate a complete action preview.
5. Obtain explicit manager approval.
6. Invoke the appropriate mock system tool.
7. Persist the successful change.
8. Return a reference ID and execution status.

Approval MUST apply to the exact pending action being executed. Material changes to the action after approval MUST require renewed approval.

Pending action proposals MAY be persisted with a pending status, but MUST NOT change operational business data.

Rejected actions MUST leave operational business data unchanged. Approval and rejection records may still be written to the audit log.

Failed execution MUST NOT be represented as successful execution.

### V. Data Integrity and Store-Level Authorization

All operational reads and writes MUST respect the manager's authorized store boundary.

Normal operations MUST be restricted to the manager's designated store.

Explicitly permitted cross-location workflows, such as requesting a stock transfer from the designated second store or warehouse, MUST be validated separately.

A transfer request MUST NOT grant arbitrary authority to modify another location's inventory.

All operations MUST validate:

- Record identifiers.
- Product and staff references.
- Quantities and relevant business constraints.
- Store ownership and authorization.
- Required foreign-key relationships.
- Operational state transitions.

Changes MUST be persisted consistently, with protection against partial or duplicate business operations.

### VI. Deterministic Calculations and Truthful Information

All authoritative business calculations MUST be deterministic and reproducible.

Identical source data and calculation rules MUST produce identical results.

The system MUST use reliable data retrieval and calculation logic for metrics such as:

- Sales totals and sales variance.
- Sales trends and rankings.
- Transaction counts and average basket value.
- Inventory status and reorder comparisons.
- Return rates.
- Delivery status and overdue classification.
- Staffing coverage.
- Operational priority calculations.

The language model MUST NOT be treated as the source of truth for numerical business metrics.

The system MUST NOT invent missing sales data, quantities, product information, delivery statuses, employee availability or other operational facts.

Missing information MUST be disclosed explicitly.

Facts, calculated results, recommendations and assumptions MUST remain distinguishable.

Any configurable business thresholds or prioritization rules MUST be documented and approved before implementation.

### VII. Auditability and Idempotency

The system MUST maintain an inspectable, append-only audit trail for relevant agent and operational events.

The audit trail MUST cover:

- Coordinator and agent invocations.
- Tool calls and their validated inputs.
- Action previews.
- Approval and rejection decisions.
- Execution attempts and outcomes.
- Duplicate execution attempts.
- Returned reference IDs and status changes.

Audit records SHOULD identify the timestamp, action ID, store, actor, operation and outcome where applicable.

Sensitive credentials and secrets MUST NOT be recorded.

All mutating execution paths MUST be idempotent. Repeated execution attempts for the same approved action MUST NOT produce duplicate side effects.

### VIII. Testing and Verification

Automated testing MUST be treated as a mandatory part of implementation, not an optional finishing activity.

Every functional requirement MUST have associated verification coverage.

Tests MUST cover the 30 mandatory activities and their important validation and failure scenarios.

Required scenarios include:

- Successful insight retrieval and calculation.
- Successful operational execution.
- Missing information.
- Missing or invalid source data.
- Rejected approval.
- Tool or API failure.
- Duplicate requests.
- Invalid identifiers and quantities.
- Unauthorized store operations.
- Conversation follow-ups.
- Persistence and subsequent retrieval.
- Appropriate error handling.

A requirement MUST NOT be marked complete without supporting verification evidence.

Test results MUST distinguish passed, failed and skipped tests.

### IX. Maintainability and Security

The implementation MUST favor clear modular boundaries, understandable business logic and minimal unnecessary complexity.

Speculative abstractions and unnecessary dependencies SHOULD be avoided.

The design MUST provide clear separation between:

- User interface.
- Agent orchestration.
- Business logic.
- Data access.
- Mock integrations.
- Validation and authorization.
- Persistence and auditing.

All external inputs MUST be validated.

Secrets MUST NOT be hardcoded in source code.

The application MUST follow least-privilege access principles and avoid unnecessary exposure of operational data.

### X. Mock-Only Integrations and Simulation

All integrations for this assignment MUST be simulated.

The system MUST use fictional datasets and local mock APIs or callable tools that behave like operational systems.

Mock operations MUST persist changes so that records can be retrieved and verified later.

The application MUST NOT connect to live POS, ERP, WMS, HR, supplier or customer systems.

It MUST NOT initiate real supplier communications, customer notifications, refunds, financial transactions or other external operational side effects.

The simulation MUST demonstrate realistic behavior while remaining isolated from live business systems.

### XI. Structured Tool Contracts and Conversation Context

All agent-to-tool interactions MUST use structured, validated input and output contracts.

Tool interfaces MUST define required parameters, data types, validation rules, success responses and error responses.

Agent communication MUST preserve clear responsibility boundaries and avoid uncontrolled direct database mutations.

The system MUST maintain sufficient conversation context to support follow-up questions and references to previous results.

Conversational context MUST NOT be treated as proof of authorization.

Every state-changing action MUST independently satisfy its required validation and explicit runtime approval process.

## Additional Constraints

### No Unapproved Technology or Scope

Technology choices, dependencies, integrations and business rules MUST be approved before being adopted.

No technology decision is established by this constitution.

### Fail-Safe Execution

Authorization failures, validation failures, ambiguous action states and execution errors MUST prevent unauthorized or unintended business-data mutations.

Where possible, persistence operations SHOULD be atomic.

Recovery and retry mechanisms MUST preserve idempotency.

### Observability

Relevant agent operations, tool invocations, errors and state-changing outcomes MUST produce structured diagnostic information.

Observability MUST NOT expose sensitive credentials or unnecessary confidential data.

### Fictional Data

The assignment dataset MUST consist of fictional store, product, transaction, delivery and employee information.

No real customer or employee personal information is required.

## Development Workflow and Quality Gates

The following development stages require explicit Technical Owner approval before proceeding:

1. Project governance.
2. Functional specification.
3. Requirement clarification.
4. Technical architecture and technology selection.
5. Technical planning and data modelling.
6. Requirements quality review.
7. Implementation task breakdown.
8. Specification and plan consistency analysis.
9. Implementation batches.
10. Implementation convergence and final verification.

All implementation MUST follow approved specifications, architecture and tasks.

Each implementation batch MUST be independently reviewable and verified.

Generated checklists MUST receive Technical Owner review and sign-off before implementation proceeds.

All modifications to approved specifications and architecture MUST be reviewed and approved before dependent code changes.

## Governance

### Authority

The Technical Owner has final authority over project scope, requirements, architecture, technical decisions and acceptance of deliverables.

This constitution governs engineering principles. `AGENTS.md` separately defines operational instructions for AI engineering assistants.

### Approval Boundaries

Technical Owner approval of development work MUST NOT be confused with runtime operational approval by the store manager.

The application MUST independently enforce the operational approval lifecycle defined in Principle IV.

### Constitution Supremacy

This constitution is the project's engineering governance baseline.

If an installed Spec Kit skill or generated instruction conflicts with these principles, the conflict MUST be surfaced and resolved through the approved development workflow rather than silently ignored.

### Amendments

All amendments require explicit Technical Owner approval.

Semantic versioning MUST be followed:

- MAJOR: Incompatible changes to established principles.
- MINOR: New principles or substantial expansion of existing principles.
- PATCH: Clarifications and non-substantive corrections.

The version and Last Amended date MUST be updated after an approved amendment.

### Compliance

Specifications, technical plans, task breakdowns, implementation batches and convergence reviews MUST be assessed against all applicable constitutional principles.

Any unresolved critical violation MUST block the affected implementation work until it is resolved.

---

**Version**: 1.0.0 | **Ratified**: 2026-12-04 | **Last Amended**: 2026-12-04