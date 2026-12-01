"""Built-in realistic sample tickets for instant one-click client demos."""
from __future__ import annotations

SAMPLE_TICKETS: list[dict[str, str]] = [
    {
        "label": "VIP Overcharge Refund ($240 + PII)",
        "customer_name": "Elena Rostova (Acme Cloud)",
        "customer_tier": "enterprise",
        "channel": "email",
        "subject": "Double charged $240 on INV-88412 — need immediate refund",
        "body": (
            "Hi team, our accounting system flagged a duplicate $240.00 charge on invoice INV-88412. "
            "Please refund card 4532-0151-1283-0366 or reach me at elena.rostova@acmecloud.io / "
            "+1-415-555-0194. If this isn't fixed today our finance lead will file a chargeback."
        ),
    },
    {
        "label": "Small Auto-Approved Refund ($29)",
        "customer_name": "Marcus Chen",
        "customer_tier": "standard",
        "channel": "chat",
        "subject": "Refund request $29 for accidental renewal ORD-44109",
        "body": (
            "Hello! I accidentally renewed my starter plan for $29 on ORD-44109 ten minutes ago. "
            "Could you please issue a refund? Thanks!"
        ),
    },
    {
        "label": "P0 Production Outage (HTTP 503)",
        "customer_name": "Priya Nair (FinStack)",
        "customer_tier": "enterprise",
        "channel": "slack",
        "subject": "URGENT: Production API returning HTTP 503 for all users",
        "body": (
            "Our production checkout integration is completely down since 09:14 UTC. Every call to "
            "/v2/settlements returns HTTP 503 from 198.51.100.42. All users are blocked!"
        ),
    },
    {
        "label": "Security / Data Leak Report",
        "customer_name": "David Morales",
        "customer_tier": "enterprise",
        "channel": "email",
        "subject": "Possible unauthorized access / leaked API key",
        "body": (
            "We noticed another tenant's export in our webhook logs and suspect a data leak. "
            "Also our staging key sk_live_98a7bc65de43fg21hi09 was printed in an error trace. Please investigate."
        ),
    },
    {
        "label": "Positive Feature Request",
        "customer_name": "Hannah Lindqvist",
        "customer_tier": "standard",
        "channel": "web",
        "subject": "Feature suggestion: Linear & Jira two-way sync",
        "body": (
            "We love the product! Would love a native Linear integration on the roadmap so our engineering "
            "team can link customer bugs directly to sprints."
        ),
    },
]
