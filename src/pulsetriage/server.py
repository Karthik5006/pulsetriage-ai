"""Threaded HTTP server & REST API for PulseTriage AI (zero external dependencies)."""
from __future__ import annotations

import csv
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import logging
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .config import Settings
from .engine import PulseTriageEngine
from .samples import SAMPLE_TICKETS

logger = logging.getLogger("pulsetriage.server")
STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_server(settings: Settings, engine: PulseTriageEngine | None = None) -> ThreadingHTTPServer:
    triage_engine = engine or PulseTriageEngine(settings)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            logger.info("%s - %s", self.address_string(), fmt % args)

        def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(payload, indent=2).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, body: bytes, content_type: str, status: int = HTTPStatus.OK, filename: str | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if filename:
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or "0")
            if length > 1_000_000:
                raise ValueError("Request body exceeds 1MB limit")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object")
            return data

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)

            if path == "/healthz":
                self._send_json({"status": "ok", "mode": settings.mode, "model": settings.openai_model if settings.openai_api_key else "pulsetriage-demo-v1"})
                return

            if path in {"/", "/index.html"}:
                html = (STATIC_DIR / "index.html").read_bytes()
                self._send_bytes(html, "text/html; charset=utf-8")
                return

            if path == "/api/samples":
                self._send_json({"samples": SAMPLE_TICKETS})
                return

            if path == "/api/metrics":
                self._send_json({
                    "mode": settings.mode,
                    "model": settings.openai_model if settings.openai_api_key else "pulsetriage-demo-v1",
                    "auto_refund_limit_usd": settings.auto_refund_limit_usd,
                    "min_auto_confidence": settings.min_auto_confidence,
                    "metrics": triage_engine.store.metrics(),
                })
                return

            if path == "/api/tickets":
                status_filter = (query.get("status") or [None])[0]
                limit = int((query.get("limit") or ["100"])[0])
                self._send_json({"tickets": triage_engine.store.list_tickets(status=status_filter, limit=limit)})
                return

            if path == "/api/export.csv":
                tickets = triage_engine.store.list_tickets(limit=500)
                buf = io.StringIO()
                writer = csv.writer(buf)
                writer.writerow([
                    "ticket_id", "created_at", "customer_name", "customer_tier", "channel",
                    "subject", "category", "priority", "sentiment", "churn_risk", "confidence",
                    "refund_amount_usd", "recommended_action", "policy_decision", "status",
                    "assigned_queue", "sla_minutes", "triggered_rules", "pii_redactions",
                    "provider", "model", "estimated_cost_usd", "latency_ms",
                ])
                for t in tickets:
                    ai = t["ai_output"]
                    writer.writerow([
                        t["ticket_id"], t["created_at"], t["customer_name"], t["customer_tier"], t["channel"],
                        t["subject"], ai.get("category"), ai.get("priority"), ai.get("sentiment"),
                        ai.get("churn_risk"), ai.get("confidence"), ai.get("refund_amount_usd"),
                        ai.get("recommended_action"), t["policy_decision"], t["status"],
                        t["assigned_queue"], t["sla_minutes"], ";".join(t["triggered_rules"]),
                        sum(t["redaction_counts"].values()), t["provider"], t["model"],
                        t["estimated_cost_usd"], t["latency_ms"],
                    ])
                self._send_bytes(buf.getvalue().encode("utf-8"), "text/csv; charset=utf-8", filename="pulsetriage-audit.csv")
                return

            if path.startswith("/api/tickets/"):
                ticket_id = path.split("/api/tickets/", 1)[1].strip("/")
                ticket = triage_engine.store.get_ticket(ticket_id)
                if ticket is None:
                    self._send_json({"error": "Ticket not found"}, status=HTTPStatus.NOT_FOUND)
                else:
                    self._send_json(ticket)
                return

            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            try:
                if path == "/api/tickets/triage":
                    body = self._read_json()
                    ticket = triage_engine.triage(
                        subject=str(body.get("subject") or ""),
                        body=str(body.get("body") or ""),
                        customer_name=str(body.get("customer_name") or "Anonymous"),
                        customer_tier=str(body.get("customer_tier") or "standard"),
                        channel=str(body.get("channel") or "email"),
                    )
                    self._send_json(ticket, status=HTTPStatus.CREATED)
                    return

                if path == "/api/tickets/batch":
                    body = self._read_json()
                    items = body.get("tickets")
                    if not isinstance(items, list) or not items:
                        raise ValueError("Provide a non-empty 'tickets' list")
                    results = [
                        triage_engine.triage(
                            subject=str(item.get("subject") or ""),
                            body=str(item.get("body") or ""),
                            customer_name=str(item.get("customer_name") or "Anonymous"),
                            customer_tier=str(item.get("customer_tier") or "standard"),
                            channel=str(item.get("channel") or "email"),
                        )
                        for item in items
                    ]
                    self._send_json({"count": len(results), "tickets": results}, status=HTTPStatus.CREATED)
                    return

                if path == "/api/demo/seed":
                    results = [
                        triage_engine.triage(
                            subject=item["subject"],
                            body=item["body"],
                            customer_name=item["customer_name"],
                            customer_tier=item["customer_tier"],
                            channel=item["channel"],
                        )
                        for item in SAMPLE_TICKETS
                    ]
                    self._send_json({"count": len(results), "tickets": results}, status=HTTPStatus.CREATED)
                    return

                if path.startswith("/api/tickets/") and path.endswith("/approve"):
                    ticket_id = path[len("/api/tickets/") : -len("/approve")].strip("/")
                    body = self._read_json()
                    updated = triage_engine.approve(
                        ticket_id,
                        reviewer_note=str(body.get("reviewer_note") or ""),
                        final_reply=body.get("final_reply"),
                    )
                    self._send_json(updated)
                    return

                if path.startswith("/api/tickets/") and path.endswith("/reject"):
                    ticket_id = path[len("/api/tickets/") : -len("/reject")].strip("/")
                    body = self._read_json()
                    updated = triage_engine.reject(
                        ticket_id,
                        reviewer_note=str(body.get("reviewer_note") or ""),
                    )
                    self._send_json(updated)
                    return

                self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
            except KeyError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.NOT_FOUND)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                logger.exception("Unhandled error on %s", path)
                self._send_json({"error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)

    server = ThreadingHTTPServer((settings.host, settings.port), Handler)
    server.engine = triage_engine  # type: ignore[attr-defined]
    return server
