"""Deterministic STORE-001 entity resolution & context-grounded action lookup (DEC-10, FR-049..052)."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from agents.memory import HybridMemoryContext

_ANAPHORIC_PRODUCT_MARKERS = (
    "that product",
    "that item",
    "same product",
    "same item",
    "the product",
    "that sku",
)
_LOWEST_STOCK_MARKERS = ("lowest stock", "lowest-stock")
_ANAPHORIC_STAFF_MARKERS = ("him", "her", "that staff", "same staff", "same person", "that employee")
_ANAPHORIC_CATEGORY_MARKERS = ("that category", "same category")
_ANAPHORIC_DELIVERY_MARKERS = ("that delivery", "same delivery")
_ANAPHORIC_TASK_MARKERS = ("that task", "same task")


@dataclass(frozen=True)
class ResolvedEntitySet:
    """Outcome of deterministic STORE-001 verification prior to routing or previewing."""

    status: str  # "resolved" | "missing" | "ambiguous" | "invalid"
    resolved_params: dict[str, Any] = field(default_factory=dict)
    clarification_prompt: str | None = None
    validated_memory_items: list[dict[str, Any]] = field(default_factory=list)


def _extract_id(pattern: str, text: str) -> str | None:
    m = re.search(pattern, text, re.IGNORECASE)
    return m.group(0).upper() if m else None


class DeterministicEntityResolver:
    """Resolves candidate references strictly against STORE-001 SQLite tables and live statuses."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        store_id: str,
        actor_id: str,
        reference_date_iso: str,
    ) -> None:
        self._conn = conn
        self._store_id = store_id
        self._actor_id = actor_id
        self._ref_iso = reference_date_iso

    def resolve_product(
        self,
        *,
        product_ref: str | None = None,
        message: str = "",
        last_meta: dict[str, Any] | None = None,
        memory_ctx: HybridMemoryContext | None = None,
        require_inventory_row: bool = False,
    ) -> ResolvedEntitySet:
        """Resolve a product deterministically with unified CL-16 ACT-05 semantics."""
        low_msg = message.lower()
        explicit_sku = _extract_id(r"\bSKU-\d+\b", product_ref or "") or _extract_id(r"\bSKU-\d+\b", message)
        if explicit_sku:
            return self._verify_product_id(explicit_sku, require_inventory_row=require_inventory_row)

        # 1. Explicit candidate name/phrase from classifier or user message
        candidate = (product_ref or "").strip()
        if candidate and not any(tok in candidate.lower() for tok in _ANAPHORIC_PRODUCT_MARKERS + _LOWEST_STOCK_MARKERS):
            matched = self._match_products_by_name(candidate)
            if matched is not None:
                return matched
            # Try stripping common qualifier words like "product" or "the ... product"
            cleaned = re.sub(r"\b(the|product|item|sku)\b", " ", candidate, flags=re.IGNORECASE)
            cleaned = " ".join(cleaned.split())
            if cleaned and cleaned.lower() != candidate.lower():
                matched_clean = self._match_products_by_name(cleaned)
                if matched_clean is not None:
                    return matched_clean
            return ResolvedEntitySet(
                status="missing",
                clarification_prompt=f"I could not find an active product matching '{candidate}' in {self._store_id}. Please specify the exact product name or SKU (e.g., SKU-001).",
            )

        # 2. Scan active product names directly in message text
        if message:
            matched_in_msg = self._match_products_in_message(message)
            if matched_in_msg is not None:
                return matched_in_msg

        # 3. ACT-05 / ACT-05-followup rules (CL-16)
        meta = last_meta or {}
        if meta.get("activity") == "ACT-05-followup":
            item = meta.get("insight_data", {}).get("follow_up_item")
            if isinstance(item, dict) and isinstance(item.get("product_id"), str):
                return self._verify_product_id(item["product_id"], require_inventory_row=require_inventory_row)

        if meta.get("activity") == "ACT-05":
            prev = meta.get("insight_data", {})
            items = list(prev.get("out_of_stock", [])) + list(prev.get("below_reorder_level", []))
            if items:
                return self._resolve_act05_items(
                    items=items,
                    explicit_lowest=any(tok in low_msg for tok in _LOWEST_STOCK_MARKERS),
                    require_inventory_row=require_inventory_row,
                )

        # 4. Hybrid memory recall across earlier validated turns (including >10 turns back)
        if memory_ctx is not None:
            product_recs = [r for r in memory_ctx.validated_records if r.kind == "product"]
            if product_recs:
                explicit_lowest = any(tok in low_msg for tok in _LOWEST_STOCK_MARKERS)
                latest_act05_turn = max(
                    (r.source_turn_id for r in product_recs if r.activity == "ACT-05"),
                    default=-1,
                )
                focused_recs = [
                    r
                    for r in product_recs
                    if r.extra.get("focus") == "single" or r.activity == "ACT-05-followup"
                ]
                latest_focus_turn = max((r.source_turn_id for r in focused_recs), default=-1)

                if explicit_lowest and latest_act05_turn != -1:
                    act05_items = [
                        {
                            "product_id": r.ref_id,
                            "name": r.label,
                            "available_qty": r.extra.get("available_qty", 0),
                        }
                        for r in product_recs
                        if r.activity in ("ACT-05", "ACT-05-followup", "execution")
                        and r.source_turn_id >= latest_act05_turn
                    ]
                    if act05_items:
                        return self._resolve_act05_items(
                            items=act05_items,
                            explicit_lowest=True,
                            require_inventory_row=require_inventory_row,
                        )

                if latest_focus_turn >= latest_act05_turn and latest_focus_turn != -1:
                    newest_focused = [r for r in focused_recs if r.source_turn_id == latest_focus_turn]
                    if len(newest_focused) == 1:
                        return self._verify_product_id(
                            newest_focused[0].ref_id,
                            require_inventory_row=require_inventory_row,
                        )
                    opts = ", ".join(f"{r.label} ({r.ref_id})" for r in newest_focused[:5])
                    return ResolvedEntitySet(
                        status="ambiguous",
                        clarification_prompt=f"Multiple products were discussed ({opts}). Which product SKU should I use?",
                    )

                if latest_act05_turn != -1:
                    act05_turn_items = [
                        {
                            "product_id": r.ref_id,
                            "name": r.label,
                            "available_qty": r.extra.get("available_qty", 0),
                        }
                        for r in product_recs
                        if r.activity == "ACT-05" and r.source_turn_id == latest_act05_turn
                    ]
                    if act05_turn_items:
                        return self._resolve_act05_items(
                            items=act05_turn_items,
                            explicit_lowest=False,
                            require_inventory_row=require_inventory_row,
                        )

                if len(product_recs) == 1:
                    return self._verify_product_id(
                        product_recs[0].ref_id,
                        require_inventory_row=require_inventory_row,
                    )
                opts = ", ".join(f"{r.label} ({r.ref_id})" for r in product_recs[:5])
                return ResolvedEntitySet(
                    status="ambiguous",
                    clarification_prompt=f"Multiple products were discussed earlier ({opts}). Which product SKU should I use?",
                )

        return ResolvedEntitySet(
            status="missing",
            clarification_prompt="Which product SKU or product name is this request for?",
        )

    def _verify_product_id(self, product_id: str, *, require_inventory_row: bool) -> ResolvedEntitySet:
        row = self._conn.execute(
            """SELECT p.product_id, p.name, p.category, p.is_active,
                      ib.available_qty, ib.target_stock_level
               FROM products p
               LEFT JOIN inventory_balances ib
                 ON ib.product_id = p.product_id AND ib.store_id = ?
               WHERE p.product_id = ?""",
            (self._store_id, product_id),
        ).fetchone()
        if row is None:
            return ResolvedEntitySet(
                status="invalid",
                clarification_prompt=f"Product {product_id} was not found in {self._store_id}. Please provide a valid SKU.",
            )
        if int(row["is_active"]) != 1:
            return ResolvedEntitySet(
                status="invalid",
                clarification_prompt=f"Product {row['name']} ({product_id}) is currently inactive. Please choose an active product.",
            )
        if require_inventory_row and row["available_qty"] is None:
            return ResolvedEntitySet(
                status="invalid",
                clarification_prompt=f"Product {product_id} was not found in {self._store_id} inventory.",
            )
        entity = {
            "kind": "product",
            "id": row["product_id"],
            "label": row["name"],
            "category": row["category"],
            "provenance": "db_validated",
        }
        return ResolvedEntitySet(
            status="resolved",
            resolved_params={
                "product_id": row["product_id"],
                "product_name": row["name"],
                "category": row["category"],
                "available_qty": row["available_qty"],
                "target_stock_level": row["target_stock_level"],
            },
            validated_memory_items=[entity],
        )

    def _match_products_by_name(self, query: str) -> ResolvedEntitySet | None:
        q_low = query.lower().strip()
        rows = self._conn.execute(
            """SELECT p.product_id, p.name, p.category, ib.available_qty
               FROM products p
               JOIN inventory_balances ib ON ib.product_id = p.product_id AND ib.store_id = ?
               WHERE p.is_active = 1
               ORDER BY p.product_id ASC""",
            (self._store_id,),
        ).fetchall()
        exact = [r for r in rows if r["name"].lower() == q_low]
        if len(exact) == 1:
            return self._verify_product_id(exact[0]["product_id"], require_inventory_row=False)

        partial = [
            r
            for r in rows
            if q_low in r["name"].lower() or re.search(rf"\b{re.escape(q_low)}\b", r["name"].lower())
        ]
        if len(partial) == 1:
            return self._verify_product_id(partial[0]["product_id"], require_inventory_row=False)
        if len(partial) > 1:
            opts = ", ".join(f"{r['name']} ({r['product_id']})" for r in partial[:5])
            return ResolvedEntitySet(
                status="ambiguous",
                clarification_prompt=f"Multiple products match '{query}': {opts}. Please specify which product SKU you mean.",
            )
        return None

    def _match_products_in_message(self, message: str) -> ResolvedEntitySet | None:
        low = message.lower()
        rows = self._conn.execute(
            """SELECT p.product_id, p.name
               FROM products p
               JOIN inventory_balances ib ON ib.product_id = p.product_id AND ib.store_id = ?
               WHERE p.is_active = 1
               ORDER BY p.product_id ASC""",
            (self._store_id,),
        ).fetchall()
        hits = [r for r in rows if r["name"].lower() in low]
        if not hits:
            base_hits = []
            for r in rows:
                base = re.sub(r"\s+\d+(?:\.\d+)?(?:l|ml|g|kg|ct|pk|bags)\b$", "", r["name"].lower()).strip()
                if base and len(base) >= 3 and re.search(rf"\b{re.escape(base)}\b", low):
                    base_hits.append(r)
            hits = base_hits
        if len(hits) == 1:
            return self._verify_product_id(hits[0]["product_id"], require_inventory_row=False)
        if len(hits) > 1:
            opts = ", ".join(f"{r['name']} ({r['product_id']})" for r in hits[:5])
            return ResolvedEntitySet(
                status="ambiguous",
                clarification_prompt=f"Multiple products were mentioned ({opts}). Please select one product SKU.",
            )
        return None

    def _resolve_act05_items(
        self,
        *,
        items: list[dict[str, Any]],
        explicit_lowest: bool,
        require_inventory_row: bool,
    ) -> ResolvedEntitySet:
        """Enforce CL-16 five-rule ACT-05 follow-up & tie-breaking semantics."""
        pids = [str(it["product_id"]) for it in items if isinstance(it, dict) and isinstance(it.get("product_id"), str)]
        if not pids:
            return ResolvedEntitySet(status="missing", clarification_prompt="Which product SKU should I use?")

        live_rows = []
        for pid in dict.fromkeys(pids):
            row = self._conn.execute(
                """SELECT p.product_id, p.name, ib.available_qty, ib.reorder_level
                   FROM products p
                   JOIN inventory_balances ib ON ib.product_id = p.product_id AND ib.store_id = ?
                   WHERE p.product_id = ? AND p.is_active = 1""",
                (self._store_id, pid),
            ).fetchone()
            if row is not None and int(row["available_qty"]) < int(row["reorder_level"]):
                live_rows.append(row)

        if not live_rows:
            return ResolvedEntitySet(
                status="invalid",
                clarification_prompt="None of the previously listed low-stock products remain valid/low-stock in the database. Please specify the product SKU.",
            )

        if len(live_rows) == 1:
            return self._verify_product_id(live_rows[0]["product_id"], require_inventory_row=require_inventory_row)

        if not explicit_lowest:
            opts = ", ".join(f"{r['name']} ({r['product_id']}, qty {r['available_qty']})" for r in live_rows[:5])
            return ResolvedEntitySet(
                status="ambiguous",
                clarification_prompt=f"Multiple low-stock products exist ({opts}). Please specify which product SKU you mean.",
            )

        min_qty = min(int(r["available_qty"]) for r in live_rows)
        tied = [r for r in live_rows if int(r["available_qty"]) == min_qty]
        if len(tied) > 1:
            opts = ", ".join(f"{r['name']} ({r['product_id']}, qty {r['available_qty']})" for r in tied[:5])
            return ResolvedEntitySet(
                status="ambiguous",
                clarification_prompt=f"Multiple products are tied for lowest stock at {min_qty} units ({opts}). Which product SKU should I use?",
            )

        return self._verify_product_id(tied[0]["product_id"], require_inventory_row=require_inventory_row)

    def resolve_staff(
        self,
        *,
        staff_ref: str | None = None,
        message: str = "",
        memory_ctx: HybridMemoryContext | None = None,
    ) -> ResolvedEntitySet:
        explicit_id = _extract_id(r"\bSTF-\d+\b", staff_ref or "") or _extract_id(r"\bSTF-\d+\b", message)
        if explicit_id:
            row = self._conn.execute(
                "SELECT staff_id, name, role FROM staff_members WHERE store_id = ? AND staff_id = ?",
                (self._store_id, explicit_id),
            ).fetchone()
            if row is None:
                return ResolvedEntitySet(
                    status="invalid",
                    clarification_prompt=f"Staff member {explicit_id} was not found in {self._store_id}.",
                )
            return ResolvedEntitySet(
                status="resolved",
                resolved_params={"staff_id": row["staff_id"], "staff_name": row["name"]},
                validated_memory_items=[
                    {"kind": "staff", "id": row["staff_id"], "label": row["name"], "provenance": "db_validated"}
                ],
            )

        rows = self._conn.execute(
            "SELECT staff_id, name, role FROM staff_members WHERE store_id = ? ORDER BY staff_id ASC",
            (self._store_id,),
        ).fetchall()

        candidate = (staff_ref or "").strip()
        low_msg = message.lower()
        if candidate and not any(tok in candidate.lower() for tok in _ANAPHORIC_STAFF_MARKERS):
            return self._match_staff_rows(rows, candidate)

        # Check explicit staff mentions in message
        if message:
            hits = []
            for r in rows:
                first = r["name"].split()[0].lower()
                if r["name"].lower() in low_msg or re.search(rf"\b{re.escape(first)}\b", low_msg):
                    hits.append(r)
            if len(hits) == 1:
                r = hits[0]
                return ResolvedEntitySet(
                    status="resolved",
                    resolved_params={"staff_id": r["staff_id"], "staff_name": r["name"]},
                    validated_memory_items=[
                        {"kind": "staff", "id": r["staff_id"], "label": r["name"], "provenance": "db_validated"}
                    ],
                )
            if len(hits) > 1:
                opts = ", ".join(f"{r['name']} ({r['staff_id']})" for r in hits)
                return ResolvedEntitySet(
                    status="ambiguous",
                    clarification_prompt=f"Multiple staff members match ({opts}). Which employee should I assign?",
                )

        if memory_ctx is not None:
            staff_recs = [r for r in memory_ctx.validated_records if r.kind == "staff"]
            if len(staff_recs) == 1:
                return self.resolve_staff(staff_ref=staff_recs[0].ref_id)
            if len(staff_recs) > 1:
                opts = ", ".join(f"{r.label} ({r.ref_id})" for r in staff_recs[:5])
                return ResolvedEntitySet(
                    status="ambiguous",
                    clarification_prompt=f"Multiple staff members were mentioned earlier ({opts}). Which employee should I use?",
                )

        return ResolvedEntitySet(
            status="missing",
            clarification_prompt="Which staff member (name or STF-xxx) should this be assigned to?",
        )

    def _match_staff_rows(self, rows: list[sqlite3.Row], query: str) -> ResolvedEntitySet:
        q_low = query.lower().strip()
        exact = [r for r in rows if r["name"].lower() == q_low]
        if len(exact) == 1:
            r = exact[0]
            return ResolvedEntitySet(
                status="resolved",
                resolved_params={"staff_id": r["staff_id"], "staff_name": r["name"]},
                validated_memory_items=[
                    {"kind": "staff", "id": r["staff_id"], "label": r["name"], "provenance": "db_validated"}
                ],
            )
        matches = [
            r
            for r in rows
            if q_low in r["name"].lower() or r["name"].split()[0].lower() == q_low
        ]
        if len(matches) == 1:
            r = matches[0]
            return ResolvedEntitySet(
                status="resolved",
                resolved_params={"staff_id": r["staff_id"], "staff_name": r["name"]},
                validated_memory_items=[
                    {"kind": "staff", "id": r["staff_id"], "label": r["name"], "provenance": "db_validated"}
                ],
            )
        if len(matches) > 1:
            opts = ", ".join(f"{r['name']} ({r['staff_id']})" for r in matches)
            return ResolvedEntitySet(
                status="ambiguous",
                clarification_prompt=f"Multiple staff members match '{query}': {opts}. Please specify who you mean.",
            )
        return ResolvedEntitySet(
            status="invalid",
            clarification_prompt=f"Staff member '{query}' was not found in {self._store_id}.",
        )

    def resolve_category(
        self,
        *,
        category_ref: str | None = None,
        message: str = "",
        memory_ctx: HybridMemoryContext | None = None,
    ) -> ResolvedEntitySet:
        rows = self._conn.execute(
            "SELECT DISTINCT category FROM products WHERE is_active = 1 ORDER BY category ASC"
        ).fetchall()
        categories = [str(r["category"]) for r in rows]
        candidate = (category_ref or "").strip()
        if candidate and not any(tok in candidate.lower() for tok in _ANAPHORIC_CATEGORY_MARKERS):
            exact = [c for c in categories if c.lower() == candidate.lower()]
            hits = exact or [c for c in categories if candidate.lower() in c.lower()]
            if len(hits) == 1:
                return ResolvedEntitySet(
                    status="resolved",
                    resolved_params={"category": hits[0]},
                    validated_memory_items=[
                        {"kind": "category", "id": hits[0], "label": hits[0], "provenance": "db_validated"}
                    ],
                )
            if len(hits) > 1:
                return ResolvedEntitySet(
                    status="ambiguous",
                    clarification_prompt=f"Multiple categories match '{candidate}': {', '.join(hits)}. Please select one.",
                )
            return ResolvedEntitySet(
                status="invalid",
                clarification_prompt=f"Category '{candidate}' was not found in {self._store_id}.",
            )

        if memory_ctx is not None:
            cat_recs = [r for r in memory_ctx.validated_records if r.kind == "category"]
            if len(cat_recs) == 1:
                return self.resolve_category(category_ref=cat_recs[0].ref_id)
            if len(cat_recs) > 1:
                opts = ", ".join(r.ref_id for r in cat_recs[:5])
                return ResolvedEntitySet(
                    status="ambiguous",
                    clarification_prompt=f"Multiple categories were discussed earlier ({opts}). Which category should I use?",
                )

        return ResolvedEntitySet(
            status="missing",
            clarification_prompt="Which product category should I use?",
        )

    def resolve_delivery(
        self,
        *,
        delivery_ref: str | None = None,
        message: str = "",
        memory_ctx: HybridMemoryContext | None = None,
    ) -> ResolvedEntitySet:
        explicit_id = _extract_id(r"\bDEL-\d+\b", delivery_ref or "") or _extract_id(r"\bDEL-\d+\b", message)
        if explicit_id:
            row = self._conn.execute(
                "SELECT delivery_id, supplier_name, product_id, expected_qty FROM expected_deliveries WHERE delivery_id = ? AND store_id = ?",
                (explicit_id, self._store_id),
            ).fetchone()
            if row is None:
                return ResolvedEntitySet(
                    status="invalid",
                    clarification_prompt=f"Delivery {explicit_id} was not found in {self._store_id}.",
                )
            return ResolvedEntitySet(
                status="resolved",
                resolved_params={
                    "delivery_id": row["delivery_id"],
                    "supplier_name": row["supplier_name"],
                    "product_id": row["product_id"],
                    "expected_qty": int(row["expected_qty"]),
                },
                validated_memory_items=[
                    {
                        "kind": "delivery",
                        "id": row["delivery_id"],
                        "label": f"{row['delivery_id']} ({row['supplier_name']})",
                        "provenance": "db_validated",
                    }
                ],
            )

        if memory_ctx is not None and (any(t in message.lower() for t in _ANAPHORIC_DELIVERY_MARKERS) or delivery_ref):
            del_recs = [r for r in memory_ctx.validated_records if r.kind == "delivery"]
            if len(del_recs) == 1:
                return self.resolve_delivery(delivery_ref=del_recs[0].ref_id)
            if len(del_recs) > 1:
                opts = ", ".join(r.ref_id for r in del_recs[:5])
                return ResolvedEntitySet(
                    status="ambiguous",
                    clarification_prompt=f"Multiple deliveries were referenced earlier ({opts}). Which delivery ID should I use?",
                )

        return ResolvedEntitySet(
            status="missing",
            clarification_prompt="Which delivery ID (DEL-xxx) is this request for?",
        )

    def resolve_task(
        self,
        *,
        task_ref: str | None = None,
        message: str = "",
        memory_ctx: HybridMemoryContext | None = None,
    ) -> ResolvedEntitySet:
        explicit_id = _extract_id(r"\bTSK-\d+\b", task_ref or "") or _extract_id(r"\bTSK-\d+\b", message)
        if explicit_id:
            row = self._conn.execute(
                "SELECT task_id, title, status FROM tasks_and_tickets WHERE task_id = ? AND store_id = ?",
                (explicit_id, self._store_id),
            ).fetchone()
            if row is None:
                return ResolvedEntitySet(
                    status="invalid",
                    clarification_prompt=f"Task {explicit_id} was not found in {self._store_id}.",
                )
            return ResolvedEntitySet(
                status="resolved",
                resolved_params={"task_id": row["task_id"], "title": row["title"], "task_status": row["status"]},
                validated_memory_items=[
                    {"kind": "task", "id": row["task_id"], "label": row["title"], "provenance": "db_validated"}
                ],
            )

        if memory_ctx is not None and (any(t in message.lower() for t in _ANAPHORIC_TASK_MARKERS) or task_ref):
            task_recs = [r for r in memory_ctx.validated_records if r.kind == "task"]
            if len(task_recs) == 1:
                return self.resolve_task(task_ref=task_recs[0].ref_id)
            if len(task_recs) > 1:
                opts = ", ".join(r.ref_id for r in task_recs[:5])
                return ResolvedEntitySet(
                    status="ambiguous",
                    clarification_prompt=f"Multiple tasks were referenced earlier ({opts}). Which task ID (TSK-xxx) should I update?",
                )

        return ResolvedEntitySet(
            status="missing",
            clarification_prompt="Which task ID (TSK-xxx) should I update?",
        )

    def resolve_transaction(self, *, transaction_ref: str | None = None, message: str = "") -> ResolvedEntitySet:
        explicit_id = _extract_id(r"\bTX-\d+\b", transaction_ref or "") or _extract_id(r"\bTX-\d+\b", message)
        if not explicit_id:
            return ResolvedEntitySet(
                status="missing",
                clarification_prompt="Which POS transaction ID (TX-xxx) is this refund/return for?",
            )
        row = self._conn.execute(
            "SELECT transaction_id FROM pos_transactions WHERE transaction_id = ? AND store_id = ?",
            (explicit_id, self._store_id),
        ).fetchone()
        if row is None:
            return ResolvedEntitySet(
                status="invalid",
                clarification_prompt=f"Transaction {explicit_id} was not found in {self._store_id}.",
            )
        return ResolvedEntitySet(
            status="resolved",
            resolved_params={"transaction_id": row["transaction_id"]},
        )

    def resolve_action_reference(
        self,
        *,
        action_ref: str | None = None,
        message: str = "",
        memory_ctx: HybridMemoryContext | None = None,
    ) -> ResolvedEntitySet:
        """Resolve an action strictly from authenticated session context + live DB ownership/status (FR-052)."""
        explicit_id = _extract_id(r"\bACT-[A-F0-9]{6,}\b", action_ref or "") or _extract_id(
            r"\bACT-[A-F0-9]{6,}\b", message
        )
        target_id = explicit_id
        if target_id is None and memory_ctx is not None:
            action_recs = [r for r in memory_ctx.validated_records if r.kind == "action"]
            if len(action_recs) == 1:
                target_id = action_recs[0].ref_id
            elif len(action_recs) > 1:
                opts = ", ".join(r.ref_id for r in action_recs[:5])
                return ResolvedEntitySet(
                    status="ambiguous",
                    clarification_prompt=f"Multiple actions were created in this session ({opts}). Which action ID are you referring to?",
                )

        if target_id is None:
            return ResolvedEntitySet(
                status="missing",
                clarification_prompt="No single pending action is referenced in this conversation. Please specify the action ID (e.g., ACT-...) or use the Approve/Reject buttons on the preview card.",
            )

        row = self._conn.execute(
            """SELECT action_id, action_type, status, reference_id, preview_summary
               FROM pending_actions
               WHERE action_id = ? AND store_id = ? AND actor_id = ?""",
            (target_id, self._store_id, self._actor_id),
        ).fetchone()
        if row is None:
            return ResolvedEntitySet(
                status="invalid",
                clarification_prompt=f"Action {target_id} was not found for your store/actor.",
            )
        return ResolvedEntitySet(
            status="resolved",
            resolved_params={
                "action_id": row["action_id"],
                "action_type": row["action_type"],
                "status": row["status"],
                "reference_id": row["reference_id"],
                "preview_summary": row["preview_summary"],
            },
        )

    def resolve_date_expression(self, expr: str | None) -> str | None:
        if not expr:
            return None
        iso_match = re.search(r"\b\d{4}-\d{2}-\d{2}\b", expr)
        if iso_match:
            try:
                return date.fromisoformat(iso_match.group(0)).isoformat()
            except ValueError:
                return None
        ref = date.fromisoformat(self._ref_iso)
        low = expr.lower()
        if "tomorrow" in low:
            return (ref + timedelta(days=1)).isoformat()
        if "day before" in low:
            return (ref - timedelta(days=2)).isoformat()
        if "yesterday" in low:
            return (ref - timedelta(days=1)).isoformat()
        if "today" in low:
            return ref.isoformat()
        return None

