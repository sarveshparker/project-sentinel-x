"""Central configuration. Every secret comes from the environment — never hardcode keys."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
# Local development: load the repo-root .env (Render/Vercel inject real env vars instead).
load_dotenv(BACKEND_DIR.parent / ".env", override=False)
load_dotenv(BACKEND_DIR / ".env", override=False)


def normalize_database_url(url: str) -> str:
    """DB-001: accept the URL forms hosting providers hand out. postgres:// and postgresql:// (no driver) are
    mapped to SQLAlchemy's psycopg 3 driver; empty means the local SQLite file; anything else (sqlite:///…, postgresql+psycopg://…) is unchanged."""
    url = url.strip() or f"sqlite:///{BACKEND_DIR / 'sentinel.db'}"
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def _list(name: str, default: str) -> list[str]:
    return [v.strip() for v in os.getenv(name, default).split(",") if v.strip()]


def _opt_float(name: str) -> float | None:
    """A positive number from the environment, or None when unset, empty or invalid."""
    try:
        v = float(os.getenv(name, "").strip())
    except ValueError:
        return None
    return v if v > 0 and v == v and v != float("inf") else None


@dataclass
class Settings:
    environment: str = os.getenv("ENVIRONMENT", "development")
    # Unset or empty → local SQLite file (the default for development and tests). A postgres:// URL (e.g. from a
    # managed database) switches the control plane to PostgreSQL so incident history survives restarts.
    database_url: str = normalize_database_url(os.getenv("DATABASE_URL") or "")
    cors_origins: list[str] = field(
        default_factory=lambda: _list("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
    )
    cors_origin_regex: str | None = os.getenv("CORS_ORIGIN_REGEX") or None
    # Header that carries the real client IP, set (and overwritten) by the edge proxy. On Render, Cloudflare sits in
    # front and sets CF-Connecting-IP; Render's own proxy only appends to X-Forwarded-For (forgeable, extra hops).
    # Elsewhere unset: a client could send this header itself when no such proxy strips it.
    client_ip_header: str = os.getenv("CLIENT_IP_HEADER", "cf-connecting-ip" if os.getenv("RENDER") else "").lower()

    # --- secrets (all optional at boot; features fail CLOSED when missing)
    operator_api_key: str = os.getenv("OPERATOR_API_KEY", "")
    agent_token: str = os.getenv("AGENT_TOKEN", "")
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    # Model chain: tried in order; the first one that answers with valid JSON wins.
    # If every model fails, the deterministic rule engine takes over (labelled "rule-based").
    gemini_models: list[str] = field(
        default_factory=lambda: _list("GEMINI_MODELS", "gemini-flash-latest,gemini-2.5-flash,gemini-2.5-flash-lite")
    )
    ai_timeout_s: float = float(os.getenv("AI_TIMEOUT_S", "25"))
    # Copilot (FIXORA phase 4): Claude via the Anthropic API. Unset key → deterministic answers from the same evidence.
    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "")
    copilot_model: str = os.getenv("COPILOT_MODEL", "claude-opus-5-5")
    copilot_timeout_s: float = float(os.getenv("COPILOT_TIMEOUT_S", "60"))
    # Cost guard: at most this many Claude-backed answers per UTC day (in memory, per process); then deterministic.
    copilot_daily_llm_limit: int = int(os.getenv("COPILOT_DAILY_LLM_LIMIT", "100"))

    # Optimize (FIXORA phase 10). All optional: without them Sentinel shows no money figures and no control-plane
    # allocation, rather than guessing. Prices are what YOU pay; Sentinel never looks them up.
    control_plane_memory_mb: float | None = _opt_float("CONTROL_PLANE_MEMORY_MB")
    optimize_price_gb_month: float | None = _opt_float("OPTIMIZE_PRICE_PER_GB_MONTH")
    optimize_currency: str = (os.getenv("OPTIMIZE_CURRENCY") or "USD").strip()[:8]

    # --- the single service Sentinel is authorised to recover
    demo_service: str = os.getenv("DEMO_SERVICE", "shopfront-api")
    demo_container: str = "sentinel-demo-app"  # fixed identity; deliberately not configurable

    # --- runtime timings
    agent_offline_after_s: float = 15.0
    job_dispatch_timeout_s: float = float(os.getenv("JOB_DISPATCH_TIMEOUT_S", "60"))
    job_execution_timeout_s: float = float(os.getenv("JOB_EXECUTION_TIMEOUT_S", "45"))
    approval_ttl_s: float = 600.0
    sample_retention_minutes: int = 120
    # SEC-007: largest accepted request body. A normal agent push is a few KB; the schema's worst case (200 log
    # lines x 2000 chars, JSON-escaped) stays under 1 MiB, so real telemetry is never rejected.
    max_body_bytes: int = int(os.getenv("MAX_BODY_BYTES", str(1024 * 1024)))

    @property
    def gemini_model(self) -> str:
        return self.gemini_models[0] if self.gemini_models else "none"


settings = Settings()

# Default anomaly thresholds (editable at runtime from the Settings page; persisted in SQLite).
DEFAULT_THRESHOLDS: dict[str, float] = {
    "cpu_percent": 85.0,
    "memory_percent": 75.0,
    "latency_p95_ms": 800.0,
    "error_rate": 0.10,
    "consecutive_samples": 3,
    "zscore": 4.0,
    "verify_samples": 5,
    "verify_timeout_s": 90,
}
