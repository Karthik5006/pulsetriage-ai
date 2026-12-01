"""SQLite persistence and operational analytics for PulseTriage AI."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any
import uuid


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class TriageStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tickets (
                    ticket_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    customer_name TEXT NOT NULL,
                    customer_tier TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    raw_body TEXT NOT NULL,
                    masked_body TEXT NOT NULL,
                    redaction_counts_json TEXT NOT NULL,
                    ai_output_json TEXT NOT NULL,
                    policy_decision TEXT NOT NULL,
                    status TEXT NOT NULL,
                    assigned_queue TEXT NOT NULL,
                    sla_minutes INTEGER NOT NULL,
                    triggered_rules_json TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    prompt_tokens INTEGER NOT NULL,
                    completion_tokens INTEGER NOT NULL,
                    estimated_cost_usd REAL NOT NULL,
                    latency_ms REAL NOT NULL,
                    reviewer_note TEXT,
                    final_reply TEXT
                );
                CREATE TABLE IF NOT EXISTS audit_log (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticket_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    detail_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_tickets_created ON tickets(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status);
                """
            )

    def save_ticket(self, record: dict[str, Any]) -> dict[str, Any]:
        ticket_id = record.get("ticket_id") or f"TKT-{uuid.uuid4().hex[:8].upper()}"
        now = _utc_now()
        row = {
            **record,
            "ticket_id": ticket_id,
            "created_at": now,
            "updated_at": now,
        }
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tickets (
                    ticket_id, created_at, updated_at, channel, customer_name, customer_tier,
                    subject, raw_body, masked_body, redaction_counts_json, ai_output_json,
                    policy_decision, status, assigned_queue, sla_minutes, triggered_rules_json,
                    provider, model, prompt_tokens, completion_tokens, estimated_cost_usd,
                    latency_ms, reviewer_note, final_reply
                ) VALUES (
                    :ticket_id, :created_at, :updated_at, :channel, :customer_name, :customer_tier,
                    :subject, :raw_body, :masked_body, :redaction_counts_json, :ai_output_json,
                    :policy_decision, :status, :assigned_queue, :sla_minutes, :triggered_rules_json,
                    :provider, :model, :prompt_tokens, :completion_tokens, :estimated_cost_usd,
                    :latency_ms, :reviewer_note, :final_reply
                )
                """,
                {
                    "ticket_id": ticket_id,
                    "created_at": now,
                    "updated_at": now,
                    "channel": row["channel"],
                    "customer_name": row["customer_name"],
                    "customer_tier": row["customer_tier"],
                    "subject": row["subject"],
                    "raw_body": row["raw_body"],
                    "masked_body": row["masked_body"],
                    "redaction_counts_json": json.dumps(row["redaction_counts"]),
                    "ai_output_json": json.dumps(row["ai_output"]),
                    "policy_decision": row["policy_decision"],
                    "status": row["status"],
                    "assigned_queue": row["assigned_queue"],
                    "sla_minutes": int(row["sla_minutes"]),
                    "triggered_rules_json": json.dumps(list(row["triggered_rules"])),
                    "provider": row["provider"],
                    "model": row["model"],
                    "prompt_tokens": int(row["prompt_tokens"]),
                    "completion_tokens": int(row["completion_tokens"]),
                    "estimated_cost_usd": float(row["estimated_cost_usd"]),
                    "latency_ms": float(row["latency_ms"]),
                    "reviewer_note": row.get("reviewer_note"),
                    "final_reply": row.get("final_reply"),
                },
            )
            conn.execute(
                "INSERT INTO audit_log (ticket_id, created_at, event_type, detail_json) VALUES (?, ?, ?, ?)",
                (
                    ticket_id,
                    now,
                    "triaged",
                    json.dumps({
                        "decision": row["policy_decision"],
                        "queue": row["assigned_queue"],
                        "rules": list(row["triggered_rules"]),
                    }),
                ),
            )
        return self.get_ticket(ticket_id) or row

    def get_ticket(self, ticket_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
            if row is None:
                return None
            events = conn.execute(
                "SELECT event_type, created_at, detail_json FROM audit_log WHERE ticket_id = ? ORDER BY event_id ASC",
                (ticket_id,),
            ).fetchall()
        return self._hydrate(row, events)

    def list_tickets(self, *, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self._lock, self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM tickets WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tickets ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._hydrate(row, []) for row in rows]

    def resolve_ticket(
        self,
        ticket_id: str,
        *,
        new_status: str,
        reviewer_note: str = "",
        final_reply: str | None = None,
    ) -> dict[str, Any]:
        now = _utc_now()
        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT ticket_id, final_reply FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
            if existing is None:
                raise KeyError(f"Unknown ticket_id: {ticket_id}")
            reply_to_save = final_reply if final_reply is not None else existing["final_reply"]
            conn.execute(
                """
                UPDATE tickets
                SET status = ?, updated_at = ?, reviewer_note = ?, final_reply = ?
                WHERE ticket_id = ?
                """,
                (new_status, now, reviewer_note.strip() or None, reply_to_save, ticket_id),
            )
            conn.execute(
                "INSERT INTO audit_log (ticket_id, created_at, event_type, detail_json) VALUES (?, ?, ?, ?)",
                (ticket_id, now, f"human_{new_status}", json.dumps({"note": reviewer_note.strip()})),
            )
        updated = self.get_ticket(ticket_id)
        assert updated is not None
        return updated

    def metrics(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM tickets").fetchall()
        total = len(rows)
        if total == 0:
            return {
                "total_tickets": 0,
                "auto_executed": 0,
                "auto_rate_pct": 0.0,
                "pending_review": 0,
                "escalated": 0,
                "approved": 0,
                "rejected": 0,
                "total_pii_redactions": 0,
                "avg_latency_ms": 0.0,
                "total_cost_usd": 0.0,
                "estimated_minutes_saved": 0.0,
                "by_category": {},
                "by_priority": {},
            }

        by_category: dict[str, int] = {}
        by_priority: dict[str, int] = {}
        status_counts: dict[str, int] = {}
        total_pii = 0
        total_latency = 0.0
        total_cost = 0.0
        auto_executed = 0

        for row in rows:
            st = str(row["status"])
            status_counts[st] = status_counts.get(st, 0) + 1
            if row["policy_decision"] == "auto_execute":
                auto_executed += 1
            ai = json.loads(row["ai_output_json"])
            cat = str(ai.get("category", "general"))
            pri = str(ai.get("priority", "P2"))
            by_category[cat] = by_category.get(cat, 0) + 1
            by_priority[pri] = by_priority.get(pri, 0) + 1
            redactions = json.loads(row["redaction_counts_json"])
            total_pii += sum(int(v) for v in redactions.values())
            total_latency += float(row["latency_ms"])
            total_cost += float(row["estimated_cost_usd"])

        # Conservative estimate: ~4.5 min saved per auto-triaged ticket, ~2 min per human-assisted draft.
        minutes_saved = round(auto_executed * 4.5 + (total - auto_executed) * 2.0, 1)
        return {
            "total_tickets": total,
            "auto_executed": auto_executed,
            "auto_rate_pct": round((auto_executed / total) * 100.0, 1),
            "pending_review": status_counts.get("pending_approval", 0),
            "escalated": status_counts.get("escalated", 0),
            "approved": status_counts.get("approved", 0),
            "rejected": status_counts.get("rejected", 0),
            "total_pii_redactions": total_pii,
            "avg_latency_ms": round(total_latency / total, 2),
            "total_cost_usd": round(total_cost, 6),
            "estimated_minutes_saved": minutes_saved,
            "by_category": by_category,
            "by_priority": by_priority,
        }

    @staticmethod
    def _hydrate(row: sqlite3.Row, events: list[sqlite3.Row]) -> dict[str, Any]:
        return {
            "ticket_id": row["ticket_id"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "channel": row["channel"],
            "customer_name": row["customer_name"],
            "customer_tier": row["customer_tier"],
            "subject": row["subject"],
            "raw_body": row["raw_body"],
            "masked_body": row["masked_body"],
            "redaction_counts": json.loads(row["redaction_counts_json"]),
            "ai_output": json.loads(row["ai_output_json"]),
            "policy_decision": row["policy_decision"],
            "status": row["status"],
            "assigned_queue": row["assigned_queue"],
            "sla_minutes": row["sla_minutes"],
            "triggered_rules": json.loads(row["triggered_rules_json"]),
            "provider": row["provider"],
            "model": row["model"],
            "prompt_tokens": row["prompt_tokens"],
            "completion_tokens": row["completion_tokens"],
            "estimated_cost_usd": row["estimated_cost_usd"],
            "latency_ms": row["latency_ms"],
            "reviewer_note": row["reviewer_note"],
            "final_reply": row["final_reply"],
            "audit_events": [
                {
                    "event_type": ev["event_type"],
                    "created_at": ev["created_at"],
                    "detail": json.loads(ev["detail_json"]),
                }
                for ev in events
            ],
        }
