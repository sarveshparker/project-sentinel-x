"""The dependency map of everything CODE HIRA runs or watches.

Every edge here is a real runtime relationship, and `evidence` names the code that creates it, so the graph can be
checked against the source. Nothing decorative: if a component does not call another, there is no edge.

Edge kinds:
  depends_on (hard) — the consumer cannot do its job when the provider is down.
  depends_on (soft) — the consumer degrades (slower, partial) but keeps working.
  monitors          — observability only; a failure costs visibility, not service. Ignored for blast radius.
"""
from __future__ import annotations

from dataclasses import dataclass

# Weights used for impact ranking (also shown in the UI, so the ranking is explainable).
CRITICALITY_WEIGHT = {"critical": 4, "high": 3, "medium": 2, "low": 1}


@dataclass(frozen=True)
class Node:
    id: str
    label: str
    kind: str  # service | component | external | platform | database | observability
    criticality: str  # critical | high | medium | low
    customer_facing: bool
    business: str  # what stops working for the business when this is down
    parent: str | None = None  # the service a component belongs to


@dataclass(frozen=True)
class Edge:
    source: str  # the consumer
    target: str  # the provider it relies on
    kind: str  # depends_on | monitors
    strength: str  # hard | soft | none
    evidence: str


DEMO = "shopfront-api"

NODES: tuple[Node, ...] = (
    Node(DEMO, "shopfront-api", "service", "critical", True,
         "Online storefront: customers browse products and place orders"),
    Node("catalog", "Catalog endpoint", "component", "high", True,
         "Customers cannot browse products", parent=DEMO),
    Node("checkout", "Checkout endpoint", "component", "critical", True,
         "Orders cannot be placed: direct revenue loss", parent=DEMO),
    Node("payments-provider", "Payments provider", "external", "critical", True,
         "Card payments fail, so checkout fails", parent=DEMO),
    Node("orders-db", "Order DB connection pool", "database", "high", True,
         "Orders wait for a connection: slow or timed-out checkout", parent=DEMO),
    Node("session-cache", "Session cache", "component", "medium", True,
         "Memory pressure on the whole storefront process", parent=DEMO),
    Node("worker-pool", "Worker pool (CPU)", "component", "high", True,
         "Every request is starved of CPU: storefront-wide latency", parent=DEMO),
    Node("sentinel-control-plane", "CODE HIRA control plane", "platform", "high", False,
         "No detection, AI diagnosis or approvals"),
    Node("sentinel-database", "CODE HIRA database", "database", "high", False,
         "Incidents, approvals and audit cannot be recorded"),
    Node("sentinel-recovery-agent", "Recovery agent", "platform", "high", False,
         "No telemetry from the demo service and no recovery can be executed"),
    Node("prometheus", "Prometheus", "observability", "low", False,
         "Loss of the second metrics source (direct probes continue)"),
)

EDGES: tuple[Edge, ...] = (
    Edge(DEMO, "catalog", "depends_on", "hard", "demo-app/main.py: GET /api/catalog is half of the storefront API"),
    Edge(DEMO, "checkout", "depends_on", "hard", "demo-app/main.py: /api/orders is the order path"),
    Edge(DEMO, "session-cache", "depends_on", "soft", "demo-app/main.py: session cache lives in the same process memory"),
    Edge("checkout", "payments-provider", "depends_on", "hard",
         "demo-app/main.py create_order(): charges the payments provider before confirming"),
    Edge("checkout", "orders-db", "depends_on", "hard",
         "demo-app/main.py create_order(): waits for an order-DB connection"),
    Edge("checkout", "worker-pool", "depends_on", "hard", "demo-app/main.py price_order(): CPU-bound pricing per order"),
    Edge("catalog", "worker-pool", "depends_on", "soft", "demo-app/main.py: same process; CPU starvation slows every request"),
    Edge("sentinel-control-plane", "sentinel-database", "depends_on", "hard",
         "backend/app/database: every incident, approval and audit row"),
    Edge("sentinel-control-plane", "sentinel-recovery-agent", "depends_on", "soft",
         "backend/app/monitoring/ingest.py: telemetry only arrives from the agent"),
    Edge("sentinel-recovery-agent", "sentinel-control-plane", "depends_on", "hard",
         "agent/main.py: pushes telemetry and claims approved jobs over HTTPS"),
    Edge("sentinel-recovery-agent", DEMO, "monitors", "none", "agent/main.py: synthetic probes, health checks, stats"),
    Edge("prometheus", DEMO, "monitors", "none", "monitoring/prometheus.yml: scrapes /metrics"),
)

NODE_BY_ID = {n.id: n for n in NODES}
