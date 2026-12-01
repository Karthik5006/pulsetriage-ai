"""End-to-end unit and HTTP API integration tests for PulseTriage AI."""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
import urllib.request

from pulsetriage.config import Settings
from pulsetriage.engine import PulseTriageEngine
from pulsetriage.pii import redact_pii
from pulsetriage.policies import evaluate_guardrails
from pulsetriage.server import create_server


class PiiRedactionTests(unittest.TestCase):
    def test_masks_sensitive_pii_and_preserves_order_ids(self) -> None:
        raw = (
            "Order INV-88412 for elena@acme.io, phone +1-415-555-0194, "
            "card 4532-0151-1283-0366, key sk_live_98a7bc65de43fg21hi09, IP 198.51.100.42."
        )
        res = redact_pii(raw)
        self.assertIn("INV-88412", res.masked_text)
        self.assertIn("[EMAIL_1]", res.masked_text)
        self.assertIn("[PHONE_1]", res.masked_text)
        self.assertIn("[CREDIT_CARD_1]", res.masked_text)
        self.assertIn("[API_KEY_1]", res.masked_text)
        self.assertIn("[IPV4_1]", res.masked_text)
        self.assertNotIn("elena@acme.io", res.masked_text)
        self.assertNotIn("4532-0151-1283-0366", res.masked_text)
        self.assertEqual(res.total_redactions, 5)


class GuardrailPolicyTests(unittest.TestCase):
    def test_refund_above_limit_requires_human_approval(self) -> None:
        verdict = evaluate_guardrails(
            {
                "category": "refund",
                "priority": "P1",
                "recommended_action": "issue_refund",
                "refund_amount_usd": 240.0,
                "confidence": 0.92,
                "churn_risk": 0.5,
                "risk_flags": [],
            },
            auto_refund_limit_usd=50.0,
        )
        self.assertEqual(verdict.decision, "require_approval")
        self.assertEqual(verdict.assigned_queue, "billing-approvals")
        self.assertIn("REFUND_EXCEEDS_AUTO_LIMIT_$50", verdict.triggered_rules)

    def test_small_refund_with_high_confidence_auto_executes(self) -> None:
        verdict = evaluate_guardrails(
            {
                "category": "refund",
                "priority": "P2",
                "recommended_action": "issue_refund",
                "refund_amount_usd": 29.0,
                "confidence": 0.90,
                "churn_risk": 0.2,
                "risk_flags": [],
            },
            auto_refund_limit_usd=50.0,
        )
        self.assertEqual(verdict.decision, "auto_execute")
        self.assertIn("REFUND_WITHIN_AUTO_LIMIT", verdict.triggered_rules)

    def test_security_incident_escalates_immediately(self) -> None:
        verdict = evaluate_guardrails(
            {
                "category": "security",
                "priority": "P0",
                "recommended_action": "escalate_incident",
                "refund_amount_usd": 0.0,
                "confidence": 0.95,
                "churn_risk": 0.9,
                "risk_flags": ["security_incident", "data_leak"],
            }
        )
        self.assertEqual(verdict.decision, "escalate_immediately")
        self.assertEqual(verdict.assigned_queue, "security-oncall")
        self.assertEqual(verdict.sla_minutes, 15)


class HttpApiIntegrationTests(unittest.TestCase):
    def test_full_triage_approval_metrics_and_csv_workflow(self) -> None:
        with TemporaryDirectory() as tmp:
            settings = Settings(host="127.0.0.1", port=0, db_path=Path(tmp) / "test.db")
            server = create_server(settings, engine=PulseTriageEngine(settings))
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                # 1. Health check
                with urllib.request.urlopen(f"{base}/healthz") as resp:
                    health = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(health["status"], "ok")
                self.assertEqual(health["mode"], "demo-local")

                # 2. Triage a high-value VIP refund with PII
                req = urllib.request.Request(
                    f"{base}/api/tickets/triage",
                    data=json.dumps({
                        "customer_name": "Elena Rostova",
                        "customer_tier": "enterprise",
                        "channel": "email",
                        "subject": "Double charged $240 on INV-88412",
                        "body": "Please refund $240 to 4532-0151-1283-0366 or email elena@acme.io.",
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req) as resp:
                    self.assertEqual(resp.status, 201)
                    ticket = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(ticket["status"], "pending_approval")
                self.assertIn("[EMAIL_1]", ticket["masked_body"])
                self.assertIn("[CREDIT_CARD_1]", ticket["masked_body"])

                # 3. Approve the ticket
                approve_req = urllib.request.Request(
                    f"{base}/api/tickets/{ticket['ticket_id']}/approve",
                    data=json.dumps({"reviewer_note": "Verified duplicate charge in Stripe"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(approve_req) as resp:
                    approved = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(approved["status"], "approved")
                self.assertEqual(len(approved["audit_events"]), 2)

                # 4. Seed demo & check metrics + CSV export
                seed_req = urllib.request.Request(f"{base}/api/demo/seed", data=b"{}", method="POST")
                with urllib.request.urlopen(seed_req) as resp:
                    seeded = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(seeded["count"], 5)

                with urllib.request.urlopen(f"{base}/api/metrics") as resp:
                    metrics = json.loads(resp.read().decode("utf-8"))["metrics"]
                self.assertEqual(metrics["total_tickets"], 6)
                self.assertGreater(metrics["total_pii_redactions"], 0)

                with urllib.request.urlopen(f"{base}/api/export.csv") as resp:
                    csv_text = resp.read().decode("utf-8")
                self.assertIn("ticket_id,created_at", csv_text)
                self.assertIn(ticket["ticket_id"], csv_text)
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
