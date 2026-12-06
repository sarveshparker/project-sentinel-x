"""Copilot orchestration: pick the engine, collect evidence, check the answer, store the conversation."""
from __future__ import annotations

import logging
import re
import secrets
import threading
import time
from datetime import date, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import settings
from app.copilot import deterministic
from app.copilot.claude import CopilotLLMError
from app.copilot.claude import answer as claude_answer
from app.copilot.tools import ToolInputError, run_tool
from app.database import unit_of_work
from app.database.models import CopilotConversation, CopilotMessage, Incident
from app.incidents.service import iso, now

log = logging.getLogger("sentinel.copilot")

HISTORY_TURNS = 3  # previous question/answer pairs sent to Claude for context
RETENTION_DAYS = 7
CITE_RE = re.compile(r"\[(C\d{1,3})\]")
# An answer must never claim the Copilot changed something: it has no tool that can.
ACTION_CLAIM_RE = re.compile(
    r"\bI(?:'ve| have| just)?\s+(?:restarted|rolled back|reverted|approved|rejected|executed|deployed|fixed|"
    r"recovered|applied|triggered|injected|changed|updated|scaled)\b", re.I)

SUGGESTIONS = [
    "What is happening right now?",
    "Which incident should we handle first, and why?",
    "Why did the latest incident happen?",
    "What breaks if the payments provider goes down?",
    "Is any service trending towards a problem?",
    "What has fixed incidents like these before?",
    "Are we wasting any resources?",
    "Show recent errors in the logs",
    "Which recovery actions ran recently, and did they work?",
]


# ---------------------------------------------------------------- daily AI budget (cost guard)
class _Budget:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.day: date | None = None
        self.used = 0

    def _roll(self) -> None:
        today = now().date()
        if self.day != today:
            self.day, self.used = today, 0

    def take(self) -> bool:
        with self._lock:
            self._roll()
            if self.used >= settings.copilot_daily_llm_limit:
                return False
            self.used += 1
            return True

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            self._roll()
            return {"used": self.used, "limit": settings.copilot_daily_llm_limit}

    def reset(self) -> None:
        with self._lock:
            self.day, self.used = None, 0


budget = _Budget()


def status() -> dict[str, Any]:
    return {
        "llm_configured": bool(settings.anthropic_api_key),
        "provider": "anthropic",
        "model": settings.copilot_model,
        "daily_budget": budget.snapshot(),
        "read_only": True,
        "suggestions": SUGGESTIONS,
    }


# ---------------------------------------------------------------- evidence for the deterministic engine
def _collect(db: Session, question: str) -> tuple[list[dict], list[dict], list[str]]:
    items, calls, errors = [], [], []
    def latest_id(severity: str | None) -> int | None:
        q = select(Incident.id).order_by(Incident.detected_at.desc(), Incident.id.desc()).limit(1)
        return db.scalar(q.where(Incident.severity == severity) if severity else q)

    for name, args in deterministic.plan(question, latest_id):
        call = {"name": name, "args": args, "ok": False}
        calls.append(call)
        try:
            found = run_tool(db, name, args)
        except ToolInputError as e:
            call["error"] = str(e)
            errors.append(str(e))
            continue
        call["ok"] = True
        for f in found:
            items.append({"ref": f"C{len(items) + 1}", "kind": f.kind, "label": f.label, "link": f.link,
                          "data": f.data, "tool": name})
    return items, calls, errors


# ---------------------------------------------------------------- answer checks
def guardrails(text: str, items: list[dict]) -> tuple[str, dict[str, Any]]:
    """Ground the answer in the evidence: drop citations to refs that do not exist, flag uncited answers, and
    neutralise any claim that the Copilot performed an action."""
    valid = {i["ref"] for i in items}
    cited = sorted(set(CITE_RE.findall(text)), key=lambda r: int(r[1:]))
    unknown = [r for r in cited if r not in valid]
    if unknown:
        text = CITE_RE.sub(lambda m: m.group(0) if m.group(1) in valid else "", text)
    used = [r for r in cited if r in valid]
    action_claim = bool(ACTION_CLAIM_RE.search(text))
    if action_claim:
        text += ("\n\nNote from CODE HIRA: the Copilot has read-only access and did not change anything. "
                 "Recovery actions only run after an operator approves them in the Recovery Centre.")
    checks = {
        "citations_valid": used,
        "citations_removed": unknown,
        "uncited": bool(items) and not used,
        "action_claim_flagged": action_claim,
        "evidence_items": len(items),
    }
    return text, checks


# ---------------------------------------------------------------- conversations
def _conversation(db: Session, conversation_id: str | None) -> CopilotConversation:
    conv = db.get(CopilotConversation, conversation_id) if conversation_id else None
    if not conv:
        conv = CopilotConversation(id=secrets.token_hex(16))
        db.add(conv)
        db.flush()
    return conv


def _history(db: Session, conversation_id: str | None) -> list[dict[str, str]]:
    if not conversation_id:
        return []
    rows = db.scalars(select(CopilotMessage).where(CopilotMessage.conversation_id == conversation_id)
                      .order_by(CopilotMessage.id.desc()).limit(HISTORY_TURNS * 2)).all()
    out = [{"role": m.role, "content": CITE_RE.sub("", m.content).strip()} for m in reversed(rows)]
    while out and out[0]["role"] != "user":  # the API expects the conversation to start with a user turn
        out.pop(0)
    return out


def serialize_message(m: CopilotMessage) -> dict[str, Any]:
    return {"id": m.id, "role": m.role, "content": m.content, "engine": m.engine, "fallback_reason": m.fallback_reason,
            "citations": m.citations, "tools": m.tools, "guardrails": m.guardrails,
            "latency_ms": round(m.latency_ms, 1), "created_at": iso(m.created_at)}


def conversation(db: Session, conversation_id: str) -> dict[str, Any] | None:
    conv = db.get(CopilotConversation, conversation_id)
    if not conv:
        return None
    return {"id": conv.id, "created_at": iso(conv.created_at), "messages": [serialize_message(m) for m in conv.messages]}


def _prune(db: Session) -> None:
    old = select(CopilotConversation.id).where(CopilotConversation.updated_at < now() - timedelta(days=RETENTION_DAYS))
    ids = list(db.scalars(old))
    if ids:
        db.execute(delete(CopilotMessage).where(CopilotMessage.conversation_id.in_(ids)))
        db.execute(delete(CopilotConversation).where(CopilotConversation.id.in_(ids)))


# ---------------------------------------------------------------- ask
def ask(read_db: Session, question: str, conversation_id: str | None) -> dict[str, Any]:
    t0 = time.perf_counter()
    question = question.strip()
    history = _history(read_db, conversation_id)
    engine, fallback_reason = "deterministic", None
    items: list[dict] = []
    calls: list[dict] = []
    text = ""

    if not settings.anthropic_api_key:
        fallback_reason = "ANTHROPIC_API_KEY is not configured"
    elif not budget.take():
        fallback_reason = f"daily AI budget of {settings.copilot_daily_llm_limit} answers reached"
    else:
        try:
            res = claude_answer(read_db, question, history)
            engine, text, items, calls = f"claude:{res.model}", res.text, res.items, res.tool_calls
        except CopilotLLMError as e:
            fallback_reason = str(e)
            log.warning("copilot: Claude unavailable, answering deterministically: %s", e)
        except Exception as e:  # never let an unexpected SDK/parse error break the page
            fallback_reason = f"unexpected error ({type(e).__name__})"
            log.exception("copilot: Claude call failed")

    if engine == "deterministic":
        items, calls, errors = _collect(read_db, question)
        text = deterministic.compose(question, items, errors)

    text, checks = guardrails(text, items)
    cited = set(checks["citations_valid"])
    citations = [{"ref": i["ref"], "kind": i["kind"], "label": i["label"], "link": i["link"],
                  "cited": i["ref"] in cited} for i in items]
    tools = [{"name": c["name"], "args": c["args"], "ok": c["ok"], **({"error": c["error"]} if "error" in c else {})}
             for c in calls]
    latency_ms = (time.perf_counter() - t0) * 1000

    with unit_of_work() as db:
        conv = _conversation(db, conversation_id)
        conv.updated_at = now()
        db.add(CopilotMessage(conversation_id=conv.id, role="user", content=question))
        msg = CopilotMessage(conversation_id=conv.id, role="assistant", content=text, engine=engine,
                             fallback_reason=fallback_reason, citations=citations, tools=tools, guardrails=checks,
                             latency_ms=latency_ms)
        db.add(msg)
        _prune(db)
        db.flush()
        return {"conversation_id": conv.id, "message": serialize_message(msg)}
