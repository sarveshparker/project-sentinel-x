"""Database schema (SQLAlchemy 2.x; SQLite by default, PostgreSQL when DATABASE_URL points to one). One table per thing the judges may ask to see."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Incident(Base):
    __tablename__ = "incidents"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    service: Mapped[str] = mapped_column(String(80), index=True)
    severity: Mapped[str] = mapped_column(String(20))  # low|medium|high|critical
    # open → investigating → awaiting_approval → recovering → verifying → recovered
    #                                       ↘ rejected            ↘ recovery_failed → (re-investigated) awaiting_approval
    # open/awaiting_approval/rejected → auto_resolved (metrics normal again without action)
    status: Mapped[str] = mapped_column(String(30), index=True, default="open")
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    root_cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    root_cause_category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    signals: Mapped[list] = mapped_column(JSON, default=list)
    recovery_status: Mapped[str] = mapped_column(String(30), default="not_started")
    recovery_duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    investigation_runs: Mapped[int] = mapped_column(Integer, default=0)

    evidence: Mapped[list["Evidence"]] = relationship(back_populates="incident", cascade="all, delete-orphan")
    diagnoses: Mapped[list["Diagnosis"]] = relationship(back_populates="incident", cascade="all, delete-orphan")

    @property
    def code(self) -> str:
        return f"INC-{self.id:04d}"


class Evidence(Base):
    __tablename__ = "evidence"
    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id"), index=True)
    run: Mapped[int] = mapped_column(Integer, default=1)
    ref: Mapped[str] = mapped_column(String(10))  # E1, E2 … cited by the AI
    kind: Mapped[str] = mapped_column(String(20))  # metric|signal|health|log|prometheus|history|attempt
    label: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    incident: Mapped[Incident] = relationship(back_populates="evidence")


class Diagnosis(Base):
    __tablename__ = "diagnoses"
    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id"), index=True)
    run: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    engine: Mapped[str] = mapped_column(String(80))  # "gemini:<model>" or "rule-based"
    fallback_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[float] = mapped_column(Float, default=0)
    payload: Mapped[dict] = mapped_column(JSON)  # validated Diagnosis JSON
    evaluation: Mapped[dict] = mapped_column(JSON, default=dict)  # guardrail results
    incident: Mapped[Incident] = relationship(back_populates="diagnoses")


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id"), index=True)
    diagnosis_id: Mapped[int | None] = mapped_column(ForeignKey("diagnoses.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(40))
    decision: Mapped[str] = mapped_column(String(20))  # approved|rejected
    operator: Mapped[str] = mapped_column(String(80))
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consumed: Mapped[bool] = mapped_column(Boolean, default=False)


class RecoveryOperation(Base):
    __tablename__ = "recovery_operations"
    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int | None] = mapped_column(ForeignKey("incidents.id"), nullable=True, index=True)
    approval_id: Mapped[int | None] = mapped_column(ForeignKey("approvals.id"), nullable=True)
    # restart_container|rollback_config|rollback_deployment (incident) · inject_failure|deploy_version (demo control)
    action: Mapped[str] = mapped_column(String(40))
    target: Mapped[str] = mapped_column(String(80))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|dispatched|succeeded|failed|timed_out
    requested_by: Mapped[str] = mapped_column(String(80))
    queued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    output: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    before_metrics: Mapped[dict] = mapped_column(JSON, default=dict)


class Verification(Base):
    __tablename__ = "verifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id"), index=True)
    operation_id: Mapped[int] = mapped_column(ForeignKey("recovery_operations.id"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="running")  # running|passed|failed
    healthy_streak: Mapped[int] = mapped_column(Integer, default=0)
    samples_seen: Mapped[int] = mapped_column(Integer, default=0)
    checks: Mapped[list] = mapped_column(JSON, default=list)
    before: Mapped[dict] = mapped_column(JSON, default=dict)
    after: Mapped[dict] = mapped_column(JSON, default=dict)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class Deployment(Base):
    """A release change of the monitored service (FIXORA phase 5): an operator deploy (a demo control) or an
    approved rollback for an incident. Whether it happened comes from its RecoveryOperation (run by the agent, which
    confirms the running version); whether it was good comes from the regression check or the incident verification."""

    __tablename__ = "deployments"
    id: Mapped[int] = mapped_column(primary_key=True)
    service: Mapped[str] = mapped_column(String(80), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # deploy|rollback
    version: Mapped[str] = mapped_column(String(20))
    previous_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    operation_id: Mapped[int] = mapped_column(ForeignKey("recovery_operations.id"), index=True)
    incident_id: Mapped[int | None] = mapped_column(ForeignKey("incidents.id"), nullable=True, index=True)
    requested_by: Mapped[str] = mapped_column(String(80))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    deployed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # deploy: waiting|clean|regressed|inconclusive|not_deployed · rollback: see serialize (from its verification)
    check_status: Mapped[str] = mapped_column(String(20), default="waiting")
    comparison: Mapped[dict] = mapped_column(JSON, default=dict)


class IncidentMetricArchive(Base):
    """An incident's metric window, copied from metric_samples before retention deletes it (FIXORA phase 7), so the
    incident can still be replayed later. Points are bucketed (worst value per bucket); nothing is interpolated."""

    __tablename__ = "incident_metric_archives"
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id"), primary_key=True)
    archived_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    bucket_s: Mapped[int] = mapped_column(Integer)
    samples: Mapped[int] = mapped_column(Integer)  # raw samples that went into the points
    points: Mapped[list] = mapped_column(JSON, default=list)


class MetricRollup(Base):
    """One completed minute of a service's samples (FIXORA phase 8): min/avg/max/p95 per metric, kept 7 days so trends
    can look further back than raw-sample retention. Minutes without samples have no row; nothing is interpolated."""

    __tablename__ = "metric_rollups"
    __table_args__ = (UniqueConstraint("service", "minute", name="uq_rollup_service_minute"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    service: Mapped[str] = mapped_column(String(80), index=True)
    minute: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)  # start of the minute (UTC)
    samples: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict] = mapped_column(JSON)  # {metric: {"min", "avg", "max", "p95"}}


class TimelineEvent(Base):
    __tablename__ = "timeline_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int | None] = mapped_column(ForeignKey("incidents.id"), nullable=True, index=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    kind: Mapped[str] = mapped_column(String(40))
    actor: Mapped[str] = mapped_column(String(40))  # system|ai|operator|agent
    message: Mapped[str] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class AuditLog(Base):
    """Security-relevant actions: approvals, rejections, job dispatch, auth failures."""

    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    actor: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(60))
    target: Mapped[str] = mapped_column(String(120))
    outcome: Mapped[str] = mapped_column(String(20))  # allowed|denied|succeeded|failed
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)


class MetricSample(Base):
    __tablename__ = "metric_samples"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    service: Mapped[str] = mapped_column(String(80), index=True)
    data: Mapped[dict] = mapped_column(JSON)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)


class CopilotConversation(Base):
    """A Copilot chat (FIXORA phase 4). The id is a random 128-bit token held by the browser that started it."""

    __tablename__ = "copilot_conversations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    messages: Mapped[list["CopilotMessage"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", order_by="CopilotMessage.id")


class CopilotMessage(Base):
    __tablename__ = "copilot_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("copilot_conversations.id"), index=True)
    role: Mapped[str] = mapped_column(String(10))  # user|assistant
    content: Mapped[str] = mapped_column(Text)
    engine: Mapped[str | None] = mapped_column(String(80), nullable=True)  # "claude:<model>" or "deterministic"
    fallback_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    citations: Mapped[list] = mapped_column(JSON, default=list)
    tools: Mapped[list] = mapped_column(JSON, default=list)
    guardrails: Mapped[dict] = mapped_column(JSON, default=dict)
    latency_ms: Mapped[float] = mapped_column(Float, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    conversation: Mapped[CopilotConversation] = relationship(back_populates="messages")
