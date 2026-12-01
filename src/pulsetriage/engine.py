"""End-to-end PulseTriage AI orchestration: PII scrub -> Structured LLM -> Guardrails -> Audit."""
from __future__ import annotations

import json
import logging
from typing import Any
import urllib.request

from .config import Settings
from .llm_client import run_triage_model
from .pii import redact_pii
from .policies import evaluate_guardrails
from .store import TriageStore

logger = logging.getLogger("pulsetriage")


class PulseTriageEngine:
    def __init__(self, settings: Settings, store: TriageStore | None = None) -> None:
        self.settings = settings
        self.store = store or TriageStore(settings.db_path)

    def triage(
        self,
        *,
        subject: str,
        body: str,
        customer_name: str = "Anonymous",
        customer_tier: str = "standard",
        channel: str = "email",
    ) -> dict[str, Any]:
        subject = subject.strip()
        body = body.strip()
        if not subject or not body:
            raise ValueError("Both subject and body are required")

        redaction = redact_pii(body)
        model_resp = run_triage_model(
            subject=subject,
            masked_body=redaction.masked_text,
            customer_tier=customer_tier,
            channel=channel,
            settings=self.settings,
        )
        verdict = evaluate_guardrails(
            model_resp.parsed,
            auto_refund_limit_usd=self.settings.auto_refund_limit_usd,
            min_auto_confidence=self.settings.min_auto_confidence,
            customer_tier=customer_tier,
        )
        status = {
            "auto_execute": "auto_resolved",
            "require_approval": "pending_approval",
            "escalate_immediately": "escalated",
        }[verdict.decision]

        saved = self.store.save_ticket(
            {
                "channel": channel.strip() or "email",
                "customer_name": customer_name.strip() or "Anonymous",
                "customer_tier": customer_tier.strip() or "standard",
                "subject": subject,
                "raw_body": body,
                "masked_body": redaction.masked_text,
                "redaction_counts": redaction.counts,
                "ai_output": model_resp.parsed,
                "policy_decision": verdict.decision,
                "status": status,
                "assigned_queue": verdict.assigned_queue,
                "sla_minutes": verdict.sla_minutes,
                "triggered_rules": verdict.triggered_rules,
                "provider": model_resp.provider,
                "model": model_resp.model,
                "prompt_tokens": model_resp.prompt_tokens,
                "completion_tokens": model_resp.completion_tokens,
                "estimated_cost_usd": model_resp.estimated_cost_usd,
                "latency_ms": model_resp.latency_ms,
                "final_reply": model_resp.parsed.get("draft_reply"),
            }
        )
        if self.settings.webhook_url and verdict.decision == "escalate_immediately":
            self._dispatch_webhook(saved)
        return saved

    def approve(self, ticket_id: str, *, reviewer_note: str = "", final_reply: str | None = None) -> dict[str, Any]:
        return self.store.resolve_ticket(
            ticket_id,
            new_status="approved",
            reviewer_note=reviewer_note,
            final_reply=final_reply,
        )

    def reject(self, ticket_id: str, *, reviewer_note: str = "") -> dict[str, Any]:
        return self.store.resolve_ticket(
            ticket_id,
            new_status="rejected",
            reviewer_note=reviewer_note,
        )

    def _dispatch_webhook(self, ticket: dict[str, Any]) -> None:
        if not self.settings.webhook_url:
            return
        payload = {
            "event": "pulsetriage.escalation",
            "ticket_id": ticket["ticket_id"],
            "priority": ticket["ai_output"].get("priority"),
            "queue": ticket["assigned_queue"],
            "sla_minutes": ticket["sla_minutes"],
            "summary": ticket["ai_output"].get("summary"),
            "rules": ticket["triggered_rules"],
        }
        req = urllib.request.Request(
            self.settings.webhook_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5.0):
                pass
        except Exception:
            logger.warning("Webhook notification failed for %s", ticket["ticket_id"], exc_info=True)
