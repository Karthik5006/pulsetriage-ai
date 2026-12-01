"""Structured LLM provider (OpenAI-compatible JSON Schema) with zero-key local Demo Mode."""
from __future__ import annotations

from dataclasses import dataclass
import json
import re
from time import perf_counter
from typing import Any
import urllib.error
import urllib.request

from .config import Settings

TRIAGE_JSON_SCHEMA: dict[str, Any] = {
    "name": "ticket_triage_result",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "category": {
                "type": "string",
                "enum": ["billing", "refund", "outage", "security", "bug", "account", "feature_request", "general"],
            },
            "priority": {"type": "string", "enum": ["P0", "P1", "P2", "P3"]},
            "sentiment": {"type": "string", "enum": ["positive", "neutral", "frustrated", "angry"]},
            "churn_risk": {"type": "number"},
            "confidence": {"type": "number"},
            "refund_amount_usd": {"type": "number"},
            "recommended_action": {
                "type": "string",
                "enum": [
                    "send_reply",
                    "issue_refund",
                    "escalate_incident",
                    "cancel_account",
                    "create_bug_ticket",
                    "log_feature_request",
                ],
            },
            "risk_flags": {"type": "array", "items": {"type": "string"}},
            "summary": {"type": "string"},
            "extracted_entities": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "order_id": {"type": ["string", "null"]},
                    "product_area": {"type": "string"},
                    "error_code": {"type": ["string", "null"]},
                },
                "required": ["order_id", "product_area", "error_code"],
            },
            "draft_reply": {"type": "string"},
        },
        "required": [
            "category",
            "priority",
            "sentiment",
            "churn_risk",
            "confidence",
            "refund_amount_usd",
            "recommended_action",
            "risk_flags",
            "summary",
            "extracted_entities",
            "draft_reply",
        ],
    },
}

_SYSTEM_PROMPT = (
    "You are PulseTriage AI, an enterprise customer operations and incident triage model. "
    "Analyze the redacted inbound ticket and return a strict JSON object matching the schema. "
    "Never invent order IDs or amounts not present in the message. Keep draft_reply concise, "
    "empathetic, and action-oriented. Include risk_flags from: legal_threat, chargeback_threat, "
    "security_incident, data_leak, executive_escalation, repeated_failure when applicable."
)


@dataclass(frozen=True)
class ModelResponse:
    parsed: dict[str, Any]
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    estimated_cost_usd: float
    latency_ms: float


def run_triage_model(
    *,
    subject: str,
    masked_body: str,
    customer_tier: str,
    channel: str,
    settings: Settings,
) -> ModelResponse:
    """Call OpenAI-compatible structured outputs if configured, else run local demo engine."""
    if settings.openai_api_key:
        return _call_openai_structured(
            subject=subject,
            masked_body=masked_body,
            customer_tier=customer_tier,
            channel=channel,
            settings=settings,
        )
    return _demo_local_inference(
        subject=subject,
        masked_body=masked_body,
        customer_tier=customer_tier,
    )


def _call_openai_structured(
    *,
    subject: str,
    masked_body: str,
    customer_tier: str,
    channel: str,
    settings: Settings,
) -> ModelResponse:
    started = perf_counter()
    url = f"{settings.openai_base_url}/chat/completions"
    user_content = (
        f"Channel: {channel}\n"
        f"Customer Tier: {customer_tier}\n"
        f"Subject: {subject}\n\n"
        f"Message:\n{masked_body}"
    )
    payload = {
        "model": settings.openai_model,
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": TRIAGE_JSON_SCHEMA,
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {settings.openai_api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=settings.request_timeout_seconds) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"LLM API error ({exc.code}): {detail}") from exc

    content = raw["choices"][0]["message"]["content"]
    parsed = json.loads(content)
    usage = raw.get("usage") or {}
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    # Approximate gpt-4o-mini blended rate ($0.15 / 1M input, $0.60 / 1M output).
    cost = round((prompt_tokens * 0.15 + completion_tokens * 0.60) / 1_000_000, 6)
    return ModelResponse(
        parsed=parsed,
        provider="openai-compatible",
        model=settings.openai_model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        estimated_cost_usd=cost,
        latency_ms=round((perf_counter() - started) * 1000, 2),
    )


def _demo_local_inference(*, subject: str, masked_body: str, customer_tier: str) -> ModelResponse:
    """Fast, realistic local structured inference so Upwork clients can demo with zero API keys."""
    started = perf_counter()
    combined = f"{subject} {masked_body}".lower()

    amount_match = re.search(r"\$\s*(\d+(?:,\d{3})*(?:\.\d{1,2})?)", f"{subject} {masked_body}")
    refund_amount = float(amount_match.group(1).replace(",", "")) if amount_match else 0.0

    order_match = re.search(r"\b(?:INV|ORD|TXN)[-#]?\d{3,10}\b", f"{subject} {masked_body}", re.IGNORECASE)
    order_id = order_match.group(0).upper() if order_match else None

    err_match = re.search(r"\b(?:HTTP\s*5\d{2}|ERR[_-][A-Z0-9_]+|502|503|504|401|403)\b", f"{subject} {masked_body}")
    error_code = err_match.group(0) if err_match else None

    risk_flags: list[str] = []
    if any(w in combined for w in ("lawyer", "legal", "gdpr", "attorney", "sue")):
        risk_flags.append("legal_threat")
    if any(w in combined for w in ("chargeback", "dispute with bank", "dispute the charge")):
        risk_flags.append("chargeback_threat")
    if any(w in combined for w in ("breach", "unauthorized access", "leaked", "exposed", "vulnerability", "cve")):
        risk_flags.append("security_incident")
    if any(w in combined for w in ("other customer", "data leak", "wrong tenant", "pii exposed")):
        risk_flags.append("data_leak")

    # Classify category, priority, action, sentiment, confidence.
    if "security_incident" in risk_flags or "data_leak" in risk_flags:
        category, priority, action = "security", "P0", "escalate_incident"
        sentiment, churn_risk, confidence = "angry", 0.92, 0.94
        product_area = "authentication-and-security"
        summary = "Potential security or unauthorized data exposure reported; immediate security on-call response required."
        draft = (
            "Thank you for alerting us immediately. We have escalated your report to our Security On-Call team "
            "as a P0 incident and begun an investigation. A security engineer will follow up within 15 minutes."
        )
    elif any(w in combined for w in ("outage", "production down", "all users", "502", "503", "504", "cannot log in")):
        category, priority, action = "outage", "P0", "escalate_incident"
        sentiment, churn_risk, confidence = "angry", 0.85, 0.91
        product_area = "core-api-gateway"
        summary = f"Production availability incident reported ({error_code or 'service disruption'})."
        draft = (
            "We are actively investigating the service disruption affecting your workspace. Our SRE on-call team "
            "has been paged and will share a live root-cause update within 15 minutes."
        )
    elif any(w in combined for w in ("refund", "overcharged", "double charged", "charged twice")):
        category = "refund"
        priority = "P1" if refund_amount > 50 or customer_tier.lower() in {"enterprise", "vip"} else "P2"
        action = "issue_refund"
        sentiment = "angry" if risk_flags or refund_amount > 100 else "frustrated"
        churn_risk = 0.78 if refund_amount > 100 or risk_flags else 0.42
        confidence = 0.89 if refund_amount > 0 else 0.72
        product_area = "billing-and-payments"
        ref_txt = f" for {order_id}" if order_id else ""
        amt_txt = f" (${refund_amount:.2f})" if refund_amount else ""
        summary = f"Customer requests a billing refund{amt_txt}{ref_txt}."
        draft = (
            f"I'm sorry about the billing issue{ref_txt}. I've queued your refund request{amt_txt} "
            "and will send confirmation as soon as it is finalized on our side."
        )
    elif any(w in combined for w in ("cancel", "close my account", "delete my account")):
        category, priority, action = "account", "P1", "cancel_account"
        sentiment, churn_risk, confidence = "frustrated", 0.95, 0.88
        product_area = "account-lifecycle"
        summary = "Customer requested account cancellation; retention/approval check required."
        draft = (
            "We've received your cancellation request and routed it to our account team to confirm next steps "
            "and make sure any data exports you need are preserved."
        )
    elif any(w in combined for w in ("feature", "roadmap", "would love", "suggestion", "integration")):
        category, priority, action = "feature_request", "P3", "log_feature_request"
        sentiment, churn_risk, confidence = "positive", 0.08, 0.90
        product_area = "product-integrations"
        summary = "Customer submitted a product enhancement or integration request."
        draft = (
            "Thanks for sharing this suggestion! I've logged it with our product team along with your use case "
            "so we can notify you as soon as it lands on the roadmap."
        )
    elif any(w in combined for w in ("bug", "crash", "broken", "error", "fails", "doesn't work")):
        category, priority, action = "bug", "P2", "create_bug_ticket"
        sentiment, churn_risk, confidence = "frustrated", 0.38, 0.83
        product_area = "web-application"
        summary = f"Reproducible product defect reported ({error_code or 'UI/API error'})."
        draft = (
            "Thanks for reporting this issue. I've created an engineering ticket with the details you shared "
            "and will update you as soon as a fix is deployed."
        )
    else:
        category, priority, action = "billing" if "invoice" in combined else "general", "P2", "send_reply"
        sentiment, churn_risk, confidence = "neutral", 0.15, 0.84
        product_area = "general-support"
        summary = "General customer inquiry suitable for standard support response."
        draft = (
            "Thanks for reaching out! I've reviewed your message and included the next steps below. "
            "Let me know if you need anything else."
        )

    parsed = {
        "category": category,
        "priority": priority,
        "sentiment": sentiment,
        "churn_risk": round(churn_risk, 2),
        "confidence": round(confidence, 2),
        "refund_amount_usd": round(refund_amount, 2),
        "recommended_action": action,
        "risk_flags": risk_flags,
        "summary": summary,
        "extracted_entities": {
            "order_id": order_id,
            "product_area": product_area,
            "error_code": error_code,
        },
        "draft_reply": draft,
    }
    prompt_tokens = max(80, len(combined.split()) * 2 + 110)
    completion_tokens = 145
    return ModelResponse(
        parsed=parsed,
        provider="demo-local",
        model="pulsetriage-demo-v1",
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        estimated_cost_usd=0.0,
        latency_ms=round((perf_counter() - started) * 1000, 2),
    )
