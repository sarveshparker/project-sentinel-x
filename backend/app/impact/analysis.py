"""Impact analysis on the real dependency map: upstream / downstream, blast radius, likely origin, recovery order.

Pure functions over (topology, live health) so they are easy to test and the results are reproducible.
"""
from __future__ import annotations

from collections import deque
from typing import Any

from app.impact.topology import CRITICALITY_WEIGHT, EDGES, NODE_BY_ID, NODES, Edge

UNHEALTHY = ("down", "degraded")


def _providers(node: str) -> list[Edge]:
    return [e for e in EDGES if e.source == node and e.kind == "depends_on"]


def _consumers(node: str) -> list[Edge]:
    return [e for e in EDGES if e.target == node and e.kind == "depends_on"]


def upstream(node: str) -> list[dict[str, Any]]:
    """Everything `node` relies on, transitively, with the weakest link strength on the path."""
    return _walk(node, _providers, lambda e: e.target)


def downstream(node: str) -> list[dict[str, Any]]:
    """Everything that relies on `node`, transitively."""
    return _walk(node, _consumers, lambda e: e.source)


def _walk(start: str, step, other) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    queue = deque([(start, 0, "hard")])
    while queue:
        cur, depth, strength = queue.popleft()
        for e in step(cur):
            nxt = other(e)
            if nxt == start:
                continue
            path_strength = "hard" if strength == "hard" and e.strength == "hard" else "soft"
            prev = seen.get(nxt)
            # keep the strongest (hard beats soft) and then shortest path to each node
            if prev is None or (prev["strength"] == "soft" and path_strength == "hard"):
                seen[nxt] = {"id": nxt, "depth": depth + 1, "strength": path_strength, "via": cur}
                queue.append((nxt, depth + 1, path_strength))
    return sorted(seen.values(), key=lambda r: (r["depth"], r["id"]))


def blast_radius(node: str, health: dict[str, str]) -> dict[str, Any]:
    """What is affected if `node` fails. hard path → affected, soft path → at risk. Customer/business impact summarised."""
    rows = downstream(node)
    affected = [r for r in rows if r["strength"] == "hard"]
    at_risk = [r for r in rows if r["strength"] == "soft"]
    hit = [NODE_BY_ID[r["id"]] for r in rows]
    customer = any(n.customer_facing for n in hit) or NODE_BY_ID[node].customer_facing
    still_healthy = sorted(
        n.id for n in NODES
        if n.id != node and n.id not in {r["id"] for r in rows} and health.get(n.id) == "healthy"
    )
    return {
        "node": node,
        "affected": affected,
        "at_risk": at_risk,
        "customer_facing": customer,
        "business_impact": [NODE_BY_ID[node].business] + [NODE_BY_ID[r["id"]].business for r in affected],
        "unaffected_healthy": still_healthy,
        "score": impact_score(node),
    }


def impact_score(node: str) -> int:
    """Reproducible: own criticality + criticality of everything downstream (hard ×2, soft ×1), +5 if customer-facing."""
    n = NODE_BY_ID[node]
    score = CRITICALITY_WEIGHT[n.criticality] * 2
    for r in downstream(node):
        w = CRITICALITY_WEIGHT[NODE_BY_ID[r["id"]].criticality]
        score += w * (2 if r["strength"] == "hard" else 1)
    if n.customer_facing:
        score += 5
    return score


def analyse(health: dict[str, str]) -> dict[str, Any]:
    """Classify unhealthy nodes into likely origins and symptoms, and rank what to recover first.

    A node is a *likely origin* when it is unhealthy and none of the things it hard-depends on are unhealthy;
    otherwise its state is probably explained by an unhealthy provider (*symptom*).
    """
    bad = {k for k, v in health.items() if v in UNHEALTHY}
    origins, symptoms = [], []
    for nid in sorted(bad):
        causes = [u["id"] for u in upstream(nid) if u["id"] in bad and u["strength"] == "hard"]
        (symptoms if causes else origins).append({"id": nid, "status": health[nid], "explained_by": causes})
    priority = sorted(
        ({**o, **blast_radius(o["id"], health)} for o in origins),
        key=lambda r: (-r["score"], r["id"]),
    )
    for i, p in enumerate(priority, 1):
        n = NODE_BY_ID[p["id"]]
        p["rank"] = i
        p["recommendation"] = (
            f"Investigate {n.label} first: it is {p['status']} and nothing it depends on is unhealthy. "
            f"{len(p['affected'])} component(s) affected, {len(p['at_risk'])} at risk"
            + ("; customer-facing." if p["customer_facing"] else ".")
        )
    unknown = sorted(k for k, v in health.items() if v == "unknown")
    if not bad:
        summary = "All observed components are healthy." + (f" No data for: {', '.join(unknown)}." if unknown else "")
    else:
        lead = priority[0] if priority else None
        summary = (
            f"{len(bad)} unhealthy component(s). "
            + (f"Most likely origin: {NODE_BY_ID[lead['id']].label} ({lead['status']}), affecting "
               f"{', '.join(NODE_BY_ID[a['id']].label for a in lead['affected']) or 'no other component'}."
               if lead else "Every unhealthy component depends on another unhealthy one (a cycle); investigate all.")
        )
    return {"origins": priority, "symptoms": symptoms, "unknown": unknown, "summary": summary}
