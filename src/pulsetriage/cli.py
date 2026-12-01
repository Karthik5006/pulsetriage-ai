"""Command-line interface for PulseTriage AI."""
from __future__ import annotations

import argparse
import json
import logging
import sys

from .config import Settings
from .engine import PulseTriageEngine
from .samples import SAMPLE_TICKETS
from .server import create_server


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stderr)
    parser = argparse.ArgumentParser(description="PulseTriage AI — Guardrailed Support & Incident Triage Engine")
    sub = parser.add_subparsers(dest="command")

    serve_cmd = sub.add_parser("serve", help="Run the web dashboard and REST API server")
    serve_cmd.add_argument("--host", default=None)
    serve_cmd.add_argument("--port", type=int, default=None)
    serve_cmd.add_argument("--seed-demo", action="store_true", help="Preload 5 sample tickets if the database is empty")

    triage_cmd = sub.add_parser("triage", help="Triage a single ticket from the CLI")
    triage_cmd.add_argument("--subject", required=True)
    triage_cmd.add_argument("--body", required=True)
    triage_cmd.add_argument("--customer", default="CLI User")
    triage_cmd.add_argument("--tier", default="standard", choices=["standard", "vip", "enterprise"])
    triage_cmd.add_argument("--channel", default="email")

    sub.add_parser("seed-demo", help="Seed 5 realistic demo tickets into SQLite")
    sub.add_parser("metrics", help="Print operational KPIs as JSON")

    args = parser.parse_args(argv)
    settings = Settings.from_env()
    command = args.command or "serve"

    if command == "triage":
        engine = PulseTriageEngine(settings)
        result = engine.triage(
            subject=args.subject,
            body=args.body,
            customer_name=args.customer,
            customer_tier=args.tier,
            channel=args.channel,
        )
        print(json.dumps(result, indent=2))
        return 0

    if command == "seed-demo":
        engine = PulseTriageEngine(settings)
        created = [
            engine.triage(
                subject=item["subject"],
                body=item["body"],
                customer_name=item["customer_name"],
                customer_tier=item["customer_tier"],
                channel=item["channel"],
            )["ticket_id"]
            for item in SAMPLE_TICKETS
        ]
        print(json.dumps({"seeded": created}, indent=2))
        return 0

    if command == "metrics":
        engine = PulseTriageEngine(settings)
        print(json.dumps(engine.store.metrics(), indent=2))
        return 0

    host = getattr(args, "host", None) or settings.host
    port = getattr(args, "port", None) or settings.port
    effective = Settings(
        host=host,
        port=port,
        db_path=settings.db_path,
        openai_api_key=settings.openai_api_key,
        openai_base_url=settings.openai_base_url,
        openai_model=settings.openai_model,
        request_timeout_seconds=settings.request_timeout_seconds,
        auto_refund_limit_usd=settings.auto_refund_limit_usd,
        min_auto_confidence=settings.min_auto_confidence,
        webhook_url=settings.webhook_url,
    )
    engine = PulseTriageEngine(effective)
    if getattr(args, "seed_demo", False) and engine.store.metrics()["total_tickets"] == 0:
        for item in SAMPLE_TICKETS:
            engine.triage(
                subject=item["subject"],
                body=item["body"],
                customer_name=item["customer_name"],
                customer_tier=item["customer_tier"],
                channel=item["channel"],
            )
    server = create_server(effective, engine=engine)
    print(f"PulseTriage AI running at http://{host}:{port}  (mode={effective.mode})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down PulseTriage AI...")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
