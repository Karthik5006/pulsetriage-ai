# PulseTriage AI

**PII-Safe, Guardrailed AI Support & Incident Triage Engine** (Not RAG)

PulseTriage AI turns messy inbound support emails, Slack alerts, and webhooks into **strictly structured JSON decisions**, **deterministic policy enforcement**, **human-in-the-loop approvals**, and **auditable SLA routing** — with zero external runtime dependencies.

---

## Why Clients Use This Pattern

Most LLM prototypes fail in production because they either leak customer PII to third-party APIs or let an LLM hallucinate high-risk actions (unauthorized refunds, missed security incidents, or accidental cancellations). PulseTriage AI separates **AI judgment** from **deterministic business control**:

```text
Inbound Ticket / Webhook (Email, Slack, Zendesk, Intercom, API)
   │
   ▼
1. PII & Secret Scrubber (pii.py)
   └─ Masks emails, phone numbers, Luhn-validated credit cards, SSNs, IPv4s, & API keys BEFORE the LLM sees text
   │
   ▼
2. Structured AI Classifier & Drafter (llm_client.py)
   └─ OpenAI-compatible JSON Schema Structured Outputs (or zero-key Demo Mode)
   └─ Extracts category, P0–P3 priority, sentiment, churn risk, refund $, entities, & draft reply
   │
   ▼
3. Deterministic Policy Guardrails (policies.py)
   ├─ Security / Data Leak / P0 Outage   ──► Immediate On-Call Escalation + Webhook (15m SLA)
   ├─ Refund > $50 / Legal / Destructive ──► Human-in-the-Loop Approval Queue
   ├─ Enterprise VIP Churn Risk >= 70%   ──► Retention Review Hold (30m SLA)
   └─ Low-Risk & High Confidence         ──► Auto-Resolved with Draft Reply
   │
   ▼
4. SQLite Audit Trail + Live Ops Dashboard + CSV Export (store.py / server.py)
```

---

## Quick Start (Zero Dependencies, 10 Seconds)

Requires **Python 3.11+**. No `pip install` or API key is needed to run the interactive demo:

```bash
python3 run.py
```

Open **http://127.0.0.1:8000** in your browser. It preloads 5 realistic tickets (VIP overcharge with PII + chargeback threat, auto-approved $29 refund, P0 HTTP 503 outage, leaked API key security report, and a feature request).

### Enable Live OpenAI / OpenAI-Compatible Structured Outputs

Copy `.env.example` to `.env` and add your API key (works with OpenAI, Azure OpenAI, OpenRouter, Ollama, or vLLM):

```bash
cp .env.example .env
# Edit .env and set OPENAI_API_KEY=sk-...
python3 run.py
```

### Run with Docker

```bash
docker compose up --build
```

---

## REST API & Webhook Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/` | Live SaaS dashboard & interactive triage playground |
| `POST` | `/api/tickets/triage` | Triage a single inbound ticket (JSON) |
| `POST` | `/api/tickets/batch` | Batch-triage an array of tickets |
| `POST` | `/api/tickets/{id}/approve` | Approve a pending ticket & log reviewer note |
| `POST` | `/api/tickets/{id}/reject` | Reject a pending ticket & log reviewer note |
| `GET` | `/api/tickets?status=pending_approval` | List tickets filtered by workflow status |
| `GET` | `/api/metrics` | Real-time KPIs (auto-resolve %, PII masked, latency, cost, minutes saved) |
| `GET` | `/api/export.csv` | Download full compliance & triage audit trail as CSV |
| `GET` | `/healthz` | Readiness probe |

### Example Webhook Call

```bash
curl -X POST http://127.0.0.1:8000/api/tickets/triage \
  -H "Content-Type: application/json" \
  -d '{
    "customer_name": "Elena Rostova",
    "customer_tier": "enterprise",
    "channel": "email",
    "subject": "Double charged $240 on INV-88412",
    "body": "Please refund card 4532-0151-1283-0366 or email elena@acme.io."
  }'
```

---

## CLI Usage

```bash
# Triage a single ticket from the terminal
PYTHONPATH=src python3 -m pulsetriage.cli triage \
  --subject "API returning 503 for all users" \
  --body "Production checkout has been down since 09:00 UTC." \
  --tier enterprise

# Print operational metrics
PYTHONPATH=src python3 -m pulsetriage.cli metrics
```

---

## Running Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

---

## Project Structure

```text
pulsetriage-ai/
├── run.py                          # One-command launcher
├── pyproject.toml                  # Standard Python package metadata
├── Dockerfile                      # Production container image
├── docker-compose.yml              # Local container stack
├── .env.example                    # Environment & guardrail settings
├── src/pulsetriage/
│   ├── config.py                   # Env-driven settings & guardrail thresholds
│   ├── pii.py                      # Pre-LLM PII & secret scrubber (with Luhn check)
│   ├── llm_client.py               # OpenAI Structured Outputs + zero-key Demo Mode
│   ├── policies.py                 # Deterministic financial, legal, security & SLA rules
│   ├── store.py                    # SQLite persistence, audit log & KPI analytics
│   ├── engine.py                   # End-to-end triage orchestrator + P0 webhooks
│   ├── server.py                   # Threaded HTTP server, REST API & CSV export
│   ├── cli.py                      # CLI commands (serve, triage, seed-demo, metrics)
│   ├── samples.py                  # Built-in realistic demo tickets
│   └── static/index.html           # Interactive ops dashboard & approval UI
└── tests/
    └── test_pulsetriage.py         # Unit & live HTTP API integration tests
```
