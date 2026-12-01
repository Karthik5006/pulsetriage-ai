"""Deterministic business-policy guardrails evaluated on top of AI triage output.

AI models classify intent, extract structured fields, and draft responses,
but hard financial, security, legal, and SLA routing rules are always enforced
deterministically in Python so an LLM hallucination can never trigger an
unauthorized refund or miss a P0 security escalation.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PolicyVerdict:
    decision: str  # "auto_execute" | "require_approval" | "escalate_immediately"
    sla_minutes: int
    assigned_queue: str
    triggered_rules: tuple[str, ...]


def evaluate_guardrails(
    ai_output: dict[str, Any],
    *,
    auto_refund_limit_usd: float = 50.0,
    min_auto_confidence: float = 0.78,
    customer_tier: str = "standard",
) -> PolicyVerdict:
    category = str(ai_output.get("category", "general")).lower()
    priority = str(ai_output.get("priority", "P2")).upper()
    action = str(ai_output.get("recommended_action", "send_reply")).lower()
    confidence = float(ai_output.get("confidence", 0.0))
    refund_amount = float(ai_output.get("refund_amount_usd") or 0.0)
    churn_risk = float(ai_output.get("churn_risk", 0.0))
    flags = {str(f).lower() for f in (ai_output.get("risk_flags") or [])}

    triggered: list[str] = []
    decision = "auto_execute"
    queue = _default_queue(category)
    sla = {"P0": 15, "P1": 60, "P2": 240, "P3": 1440}.get(priority, 240)

    # Hard Rule 1: Security breaches, data leaks, or P0 outages always escalate immediately.
    if category == "security" or "security_incident" in flags or "data_leak" in flags:
        triggered.append("SECURITY_IMMEDIATE_ESCALATION")
        decision = "escalate_immediately"
        queue = "security-oncall"
        sla = min(sla, 15)

    if priority == "P0" or category == "outage":
        triggered.append("P0_INCIDENT_PAGING")
        decision = "escalate_immediately"
        queue = "sre-oncall" if queue != "security-oncall" else queue
        sla = min(sla, 15)

    # Hard Rule 2: Legal / chargeback / compliance threats require human approval.
    if "legal_threat" in flags or "chargeback_threat" in flags:
        triggered.append("LEGAL_OR_CHARGEBACK_HOLD")
        if decision != "escalate_immediately":
            decision = "require_approval"
        queue = "trust-and-legal"
        sla = min(sla, 60)

    # Hard Rule 3: Financial refund cap.
    if action == "issue_refund" or refund_amount > 0:
        if refund_amount > auto_refund_limit_usd:
            triggered.append(f"REFUND_EXCEEDS_AUTO_LIMIT_${auto_refund_limit_usd:.0f}")
            if decision != "escalate_immediately":
                decision = "require_approval"
            queue = "billing-approvals"
        else:
            triggered.append("REFUND_WITHIN_AUTO_LIMIT")

    # Hard Rule 4: Destructive account actions never auto-execute.
    if action in {"cancel_account", "delete_data", "grant_admin_access"}:
        triggered.append("DESTRUCTIVE_ACTION_APPROVAL_REQUIRED")
        if decision != "escalate_immediately":
            decision = "require_approval"

    # Hard Rule 5: Enterprise VIP churn risk protection.
    if customer_tier.lower() in {"enterprise", "vip"} and churn_risk >= 0.70:
        triggered.append("VIP_CHURN_RETENTION_REVIEW")
        if decision == "auto_execute":
            decision = "require_approval"
        sla = min(sla, 30)

    # Hard Rule 6: Confidence floor.
    if confidence < min_auto_confidence:
        triggered.append(f"LOW_CONFIDENCE_BELOW_{min_auto_confidence:.2f}")
        if decision == "auto_execute":
            decision = "require_approval"

    if not triggered:
        triggered.append("AUTO_POLICY_PASSED")

    return PolicyVerdict(
        decision=decision,
        sla_minutes=sla,
        assigned_queue=queue,
        triggered_rules=tuple(triggered),
    )


def _default_queue(category: str) -> str:
    return {
        "billing": "billing-ops",
        "refund": "billing-ops",
        "outage": "sre-oncall",
        "security": "security-oncall",
        "bug": "engineering-tier2",
        "account": "customer-success",
        "feature_request": "product-feedback",
    }.get(category, "support-tier1")
