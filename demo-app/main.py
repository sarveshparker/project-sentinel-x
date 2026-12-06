"""
ShopFront Orders API — the application that PROJECT SENTINEL X monitors.

This is a deliberately small but realistic FastAPI service:
  * business endpoints  : /api/catalog, /api/orders (do real CPU work per request)
  * health endpoint     : /health  (honest self-check via an internal watchdog)
  * metrics endpoint    : /metrics (Prometheus format)
  * stats endpoint      : /stats   (JSON request/error statistics)

CONTROLLED FAILURE INJECTION (demo only)
  POST /admin/faults  {"scenario": "..."}   — requires header X-Chaos-Token
  POST /admin/rollback                       — removes a persisted bad config
  POST /admin/release   {"version": "v1"|"v2"} — stages a release; it runs after the next restart (a deploy)

RELEASES (FIXORA phase 5): the code below contains two real releases. v1 is the stable build. v2 adds a promotions
lookup to checkout that is slow and fails on some orders: a realistic bad deploy. Which release runs is chosen at
startup from DATA_DIR/release.json (written by POST /admin/release), so deploying or rolling back means staging a
version and restarting the process/container, exactly like a real deployment.

Scenarios are written to look like real production failures in the logs
(a runaway batch job, a leaking cache, a saturated DB connection pool, an upstream outage, a crash,
a bad config push).
All fault state lives IN MEMORY except `bad_config`, which is persisted to the data
directory on purpose: a restart does NOT fix it, so the recovery engine must detect the
failed recovery and escalate to the `rollback_config` action.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import random
import sys
import threading
import time
from collections import deque
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel

SERVICE_NAME = os.getenv("SERVICE_NAME", "shopfront-api")
CHAOS_TOKEN = os.getenv("CHAOS_TOKEN", "")
DATA_DIR = Path(os.getenv("DATA_DIR", Path(__file__).parent / "data"))
CONFIG_FILE = DATA_DIR / "runtime-config.json"
RELEASE_FILE = DATA_DIR / "release.json"
RELEASES = {
    "v1": {"build": "2026.12.1", "notes": "stable checkout"},
    "v2": {"build": "2026.12.2", "notes": "adds promotions lookup to checkout"},
}
MEMORY_BUDGET_MB = int(os.getenv("MEMORY_BUDGET_MB", "512"))
SLO_P95_MS = float(os.getenv("SLO_P95_MS", "200"))
STARTED_AT = time.time()

logging.basicConfig(
    level=logging.INFO,
    stream=sys.stdout,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
log = logging.getLogger(SERVICE_NAME)
for noisy in ("uvicorn.access",):
    logging.getLogger(noisy).setLevel(logging.WARNING)

# ---------------------------------------------------------------- metrics
REQUESTS = Counter("http_requests_total", "HTTP requests", ["path", "status"])
LATENCY = Histogram(
    "http_request_duration_seconds",
    "Request latency",
    ["path"],
    buckets=(0.025, 0.05, 0.1, 0.25, 0.5, 0.75, 1.0, 1.5, 2.5, 5.0, 10.0),
)
SCHED_LAG = Gauge("app_scheduler_lag_seconds", "Internal watchdog scheduler lag")
CACHE_BYTES = Gauge("app_session_cache_bytes", "Bytes held by the session cache")
UP_SINCE = Gauge("app_start_time_seconds", "Process start time")
UP_SINCE.set(STARTED_AT)


class State:
    """All runtime (in-memory) state. A process/container restart resets it."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.batch_threads: list[threading.Thread] = []
        self.batch_stop = threading.Event()
        self.cache: list[bytearray] = []
        self.upstream_failure_rate = 0.0
        self.db_pool_stuck = False  # latency_spike: leaked DB connections, every order waits for one
        self.recent: deque[tuple[float, float, int, str]] = deque(maxlen=400)  # (ts, seconds, status, path)
        # Impact analysis: real outcomes of each call to the payments provider and each wait for an order-DB connection
        self.payments: deque[tuple[float, bool, str]] = deque(maxlen=300)  # (ts, ok, reason)
        self.db_waits: deque[tuple[float, float]] = deque(maxlen=300)  # (ts, wait seconds)
        self.lag = 0.0
        self.total = 0
        self.errors = 0


state = State()


def load_runtime_config() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text())
    except FileNotFoundError:
        return {"payments_provider_url": "https://payments.internal/v1", "valid": True}
    except Exception as exc:  # corrupt file is itself a config fault
        return {"valid": False, "error": str(exc)}


def load_release() -> str:
    """The release this process runs. Missing file → v1 (the stable default); a corrupt file is logged, not guessed."""
    try:
        v = json.loads(RELEASE_FILE.read_text()).get("version")
    except FileNotFoundError:
        return "v1"
    except Exception as exc:
        log.error("release: cannot read %s (%s); starting the stable release v1", RELEASE_FILE, exc)
        return "v1"
    if v not in RELEASES:
        log.error("release: unknown version %r in %s; starting the stable release v1", v, RELEASE_FILE)
        return "v1"
    return v


APP_VERSION = load_release()
log.info("release: %s %s (build %s, %s) starting", SERVICE_NAME, APP_VERSION, RELEASES[APP_VERSION]["build"],
         RELEASES[APP_VERSION]["notes"])

runtime_config = load_runtime_config()
if not runtime_config.get("valid", True):
    log.error(
        "config: invalid PAYMENTS_PROVIDER_URL=%r loaded from %s — payment calls will fail",
        runtime_config.get("payments_provider_url"),
        CONFIG_FILE,
    )


_last_warn: dict[str, float] = {}


def warn_every(key: str, seconds: float, msg: str, *args) -> None:
    """Rate-limited warning, like real services do to avoid log floods."""
    now = time.time()
    if now - _last_warn.get(key, 0) >= seconds:
        _last_warn[key] = now
        log.warning(msg, *args)


# ---------------------------------------------------------------- watchdog
def watchdog() -> None:
    """Measures how late a 100 ms sleep wakes up — a real signal of CPU/GIL starvation."""
    while True:
        t0 = time.perf_counter()
        time.sleep(0.1)
        lag = max(0.0, time.perf_counter() - t0 - 0.1)
        state.lag = 0.7 * state.lag + 0.3 * lag
        SCHED_LAG.set(state.lag)
        if state.lag > 0.015:
            warn_every("lag", 6, "watchdog: scheduler lag %.0f ms — worker threads are starved of CPU", state.lag * 1000)


threading.Thread(target=watchdog, daemon=True, name="watchdog").start()


def rss_mb() -> float:
    try:
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # macOS reports bytes, Linux reports KiB
        return usage / (1024 * 1024) if sys.platform == "darwin" else usage / 1024
    except Exception:
        return 0.0


def cache_mb() -> float:
    return sum(len(b) for b in state.cache) / (1024 * 1024)


# ---------------------------------------------------------------- app
app = FastAPI(title=f"{SERVICE_NAME} (monitored demo application)")


@app.middleware("http")
async def record(request: Request, call_next):
    t0 = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        dt = time.perf_counter() - t0
        path = request.url.path
        if path.startswith("/api/"):
            REQUESTS.labels(path, str(status)).inc()
            LATENCY.labels(path).observe(dt)
            with state.lock:
                state.recent.append((time.time(), dt, status, path))
                state.total += 1
                if status >= 500:
                    state.errors += 1
            if dt > 0.25:
                warn_every("slow", 3, "slow request %s took %.0f ms (SLO p95 %.0f ms)", path, dt * 1000, SLO_P95_MS)


def price_order(seed: int) -> str:
    """~10-15 ms of real CPU work (hashing) so CPU starvation shows up as latency."""
    digest = str(seed).encode()
    for _ in range(12000):
        digest = hashlib.sha256(digest).digest()
    return digest.hex()[:12]


@app.get("/api/catalog")
def catalog():
    return {"items": [{"sku": f"SKU-{i:03d}", "price": 10 + i} for i in range(20)]}


def apply_promotions(seed: int) -> None:
    """Release v2 only: looks up promotions for every order. The lookup is uncached (slow) and the new discount code
    does not handle orders without a promotion, so roughly a third of orders fail with a 500."""
    time.sleep(random.uniform(0.25, 0.45))
    if seed % 10 < 3:
        log.error("checkout: TypeError in apply_promotions(): 'NoneType' object is not subscriptable "
                  "(release %s, build %s)", APP_VERSION, RELEASES[APP_VERSION]["build"])
        raise HTTPException(500, "internal error")


@app.post("/api/orders")
@app.get("/api/orders")
def create_order():
    if APP_VERSION == "v2":
        apply_promotions(random.randint(0, 10**9))
    if not runtime_config.get("valid", True) and random.random() < 0.6:
        state.payments.append((time.time(), False, "invalid provider URL in runtime config"))
        log.error("payments: cannot reach provider at %r (invalid URL from runtime config)",
                  runtime_config.get("payments_provider_url"))
        raise HTTPException(502, "payment provider unreachable")
    if state.upstream_failure_rate and random.random() < state.upstream_failure_rate:
        state.payments.append((time.time(), False, "upstream timeout"))
        log.error("payments: upstream timeout after 2000 ms calling payments.internal/v1/charge")
        raise HTTPException(500, "upstream payment timeout")
    state.payments.append((time.time(), True, ""))
    wait = 0.0
    if state.db_pool_stuck:
        wait = random.uniform(0.6, 1.1)
        warn_every("pool", 4, "db: connection pool exhausted (10/10 in use, 0 idle); waited %.0f ms for a connection",
                   wait * 1000)
        time.sleep(wait)  # blocks this worker only: latency rises, CPU stays low
    state.db_waits.append((time.time(), wait))
    ref = price_order(random.randint(0, 10**9))
    return {"order_id": ref, "status": "confirmed"}


@app.get("/health")
def health():
    """Honest readiness check. Returns 503 when the service cannot serve traffic well."""
    now = time.time()
    with state.lock:
        window = [r for r in state.recent if now - r[0] < 15]
    err_ratio = (sum(1 for r in window if r[2] >= 500) / len(window)) if window else 0.0
    lat = sorted(r[1] for r in window)
    p95_ms = lat[int(0.95 * (len(lat) - 1))] * 1000 if len(lat) >= 10 else 0.0
    mem_pct = cache_mb() / MEMORY_BUDGET_MB * 100
    problems = []
    if p95_ms > SLO_P95_MS:
        problems.append(f"request latency p95 {p95_ms:.0f} ms exceeds SLO {SLO_P95_MS:.0f} ms")
    if state.lag > 0.25:
        problems.append(f"scheduler lag {state.lag * 1000:.0f} ms")
    if mem_pct > 70:
        problems.append(f"session cache at {mem_pct:.0f}% of memory budget")
    if err_ratio > 0.25:
        problems.append(f"{err_ratio:.0%} of recent requests failed")
    if not runtime_config.get("valid", True):
        problems.append("runtime config invalid")
    body = {
        "service": SERVICE_NAME,
        "status": "degraded" if problems else "ok",
        "problems": problems,
        "uptime_s": round(now - STARTED_AT, 1),
        "pid": os.getpid(),
        "version": APP_VERSION,
    }
    return JSONResponse(body, status_code=503 if problems else 200)


@app.get("/version")
def version():
    """The release this process is actually running (read at startup), and what is staged for the next start."""
    try:
        staged = json.loads(RELEASE_FILE.read_text()).get("version")
    except Exception:
        staged = None
    return {"service": SERVICE_NAME, "version": APP_VERSION, "build": RELEASES[APP_VERSION]["build"],
            "staged": staged or "v1", "started_at": STARTED_AT, "pid": os.getpid()}


@app.get("/stats")
def stats():
    now = time.time()
    with state.lock:
        window = [r for r in state.recent if now - r[0] < 30]
        total, errors = state.total, state.errors
    lat = sorted(r[1] for r in window)
    p95 = lat[int(0.95 * (len(lat) - 1))] * 1000 if lat else 0.0
    return {
        "requests_total": total,
        "errors_total": errors,
        "window_requests": len(window),
        "window_error_rate": (sum(1 for r in window if r[2] >= 500) / len(window)) if window else 0.0,
        "window_p95_ms": round(p95, 1),
        "scheduler_lag_ms": round(state.lag * 1000, 1),
        "session_cache_mb": round(cache_mb(), 1),
        "rss_mb": round(rss_mb(), 1),
        "uptime_s": round(now - STARTED_AT, 1),
        "version": APP_VERSION,
    }


def _status(value: float, degraded_at: float, down_at: float) -> str:
    return "down" if value >= down_at else "degraded" if value >= degraded_at else "healthy"


def _worst(*states: str) -> str:
    order = ("down", "degraded", "healthy", "unknown")
    return min(states, key=order.index)


@app.get("/components")
def components():
    """Health of this service's internal parts, measured from the last 30 s of real traffic and internal state.
    Used by Sentinel's impact analysis. A part with no recent traffic is reported as "unknown", never guessed."""
    now = time.time()
    with state.lock:
        reqs = [r for r in state.recent if now - r[0] < 30]
        pays = [p for p in state.payments if now - p[0] < 30]
        waits = [w[1] for w in state.db_waits if now - w[0] < 30]
    out = []
    for name, path, label in (("catalog", "/api/catalog", "GET /api/catalog"), ("checkout", "/api/orders", "/api/orders")):
        rs = [r for r in reqs if r[3] == path]
        if not rs:
            out.append({"name": name, "status": "unknown", "detail": f"no {label} requests in the last 30 s"})
            continue
        lat = sorted(r[1] for r in rs)
        p95 = lat[int(0.95 * (len(lat) - 1))] * 1000
        err = sum(1 for r in rs if r[2] >= 500) / len(rs)
        st = _worst(_status(err, 0.05, 0.5), _status(p95, SLO_P95_MS, SLO_P95_MS * 4))
        out.append({"name": name, "status": st, "detail": f"{len(rs)} requests, p95 {p95:.0f} ms, {err:.0%} errors",
                    "metrics": {"requests": len(rs), "p95_ms": round(p95, 1), "error_rate": round(err, 4)}})
    if pays:
        fail = [p for p in pays if not p[1]]
        ratio = len(fail) / len(pays)
        reason = fail[-1][2] if fail else ""
        out.append({"name": "payments-provider", "status": _status(ratio, 0.05, 0.5),
                    "detail": f"{len(pays)} payment calls, {ratio:.0%} failed" + (f" (latest: {reason})" if reason else ""),
                    "metrics": {"calls": len(pays), "failure_rate": round(ratio, 4)}})
    else:
        out.append({"name": "payments-provider", "status": "unknown", "detail": "no payment calls in the last 30 s"})
    if waits:
        w = sorted(waits)
        p95w = w[int(0.95 * (len(w) - 1))] * 1000
        out.append({"name": "orders-db", "status": _status(p95w, 250, 2000),
                    "detail": f"p95 wait for a connection {p95w:.0f} ms over {len(w)} orders",
                    "metrics": {"p95_wait_ms": round(p95w, 1), "orders": len(w)}})
    else:
        out.append({"name": "orders-db", "status": "unknown", "detail": "no orders in the last 30 s"})
    pct = cache_mb() / MEMORY_BUDGET_MB * 100
    out.append({"name": "session-cache", "status": _status(pct, 70, 95),
                "detail": f"{cache_mb():.0f} MB, {pct:.0f}% of the {MEMORY_BUDGET_MB:.0f} MB budget",
                "metrics": {"cache_mb": round(cache_mb(), 1), "budget_percent": round(pct, 1)}})
    lag = state.lag * 1000
    out.append({"name": "worker-pool", "status": _status(lag, 100, 500),
                "detail": f"scheduler lag {lag:.0f} ms", "metrics": {"scheduler_lag_ms": round(lag, 1)}})
    return {"service": SERVICE_NAME, "components": out}


@app.get("/metrics")
def metrics():
    CACHE_BYTES.set(cache_mb() * 1024 * 1024)
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)


# ---------------------------------------------------------------- controlled failure injection
SCENARIOS = ("cpu_hog", "memory_leak", "gradual_leak", "latency_spike", "error_storm", "crash", "bad_config")


class FaultRequest(BaseModel):
    scenario: str


def require_chaos_token(token: str | None) -> None:
    if not CHAOS_TOKEN:
        raise HTTPException(503, "failure injection disabled: CHAOS_TOKEN not configured")
    if not token or not hmac.compare_digest(token, CHAOS_TOKEN):
        raise HTTPException(401, "invalid chaos token")


def _runaway_batch(stop: threading.Event, worker: int) -> None:
    x, n, t_log = 0, 0, time.time()
    while not stop.is_set():
        x = (x * 31 + 7) % 1_000_003  # pure-Python busy loop: holds the GIL and burns CPU
        n += 1
        if worker == 0 and time.time() - t_log > 8:
            t_log = time.time()
            log.info("report-generator: recompute batch still running (%d workers, %.1fM rows processed, no rate limit)",
                     len(state.batch_threads), n * len(state.batch_threads) / 1e6)


def _leak_cache() -> None:
    while cache_mb() < MEMORY_BUDGET_MB * 0.85:
        # 8 MiB of random bytes: a repeated pattern would be shrunk by macOS memory compression, and the leak
        # would then be invisible to RSS-based monitoring (process executor) while the app reports it as full.
        state.cache.append(bytearray(os.urandom(8 * 1024 * 1024)))
        CACHE_BYTES.set(cache_mb() * 1024 * 1024)
        if len(state.cache) % 4 == 0:
            log.info("cache: session cache grew to %.0f MB (no eviction policy configured)", cache_mb())
        time.sleep(0.5)
    log.warning("cache: session cache at %.0f MB — approaching memory budget %d MB", cache_mb(), MEMORY_BUDGET_MB)


def _slow_leak() -> None:
    """gradual_leak: about 2 MiB every 6 s (~20 MiB/min, ~4 % of the budget per minute), so memory drifts upwards for
    about a quarter of an hour before it crosses the alert threshold. Used to demonstrate trend-based early warning."""
    while cache_mb() < MEMORY_BUDGET_MB * 0.85:
        state.cache.append(bytearray(os.urandom(2 * 1024 * 1024)))  # random bytes: not shrunk by memory compression
        CACHE_BYTES.set(cache_mb() * 1024 * 1024)
        if len(state.cache) % 10 == 0:
            log.info("cache: session cache at %.0f MB and growing slowly (entries never expire)", cache_mb())
        time.sleep(6)
    log.warning("cache: session cache at %.0f MB — approaching memory budget %d MB", cache_mb(), MEMORY_BUDGET_MB)


@app.post("/admin/faults")
def inject_fault(req: FaultRequest, x_chaos_token: str | None = Header(default=None)):
    require_chaos_token(x_chaos_token)
    if req.scenario not in SCENARIOS:
        raise HTTPException(422, f"unknown scenario; allowed: {', '.join(SCENARIOS)}")
    s = req.scenario
    if s == "cpu_hog":
        log.info("report-generator: starting nightly recompute batch (4 workers, no rate limit)")
        for i in range(4):
            t = threading.Thread(target=_runaway_batch, args=(state.batch_stop, i), daemon=True, name=f"batch-{i}")
            t.start()
            state.batch_threads.append(t)
    elif s == "memory_leak":
        log.info("cache: enabling per-session response cache (eviction policy: none)")
        threading.Thread(target=_leak_cache, daemon=True, name="cache-filler").start()
    elif s == "gradual_leak":
        log.info("cache: session entries no longer expire (TTL setting ignored after config change)")
        threading.Thread(target=_slow_leak, daemon=True, name="cache-slow-filler").start()
    elif s == "latency_spike":
        log.info("db: reconciliation job opened 10 long-lived transactions (connections not returned to pool)")
        state.db_pool_stuck = True
    elif s == "error_storm":
        log.warning("payments: upstream latency rising on payments.internal")
        state.upstream_failure_rate = 0.55
    elif s == "crash":
        def die():
            time.sleep(1.5)
            log.critical("worker: unhandled MemoryError in order-reconciler; process exiting")
            os._exit(1)
        threading.Thread(target=die, daemon=True).start()
    elif s == "bad_config":
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps({"payments_provider_url": "htps:/payments.internal", "valid": False}))
        runtime_config.clear()
        runtime_config.update(load_runtime_config())
        log.info("config: runtime config reloaded from %s (rev 42)", CONFIG_FILE)
        log.error("config: invalid PAYMENTS_PROVIDER_URL=%r — payment calls will fail", "htps:/payments.internal")
    return {"injected": s, "pid": os.getpid()}


class ReleaseRequest(BaseModel):
    version: str


@app.post("/admin/release")
def stage_release(req: ReleaseRequest, x_chaos_token: str | None = Header(default=None)):
    """Stages a release for the next start (used by the agent's deploy_version / rollback_deployment actions)."""
    require_chaos_token(x_chaos_token)
    if req.version not in RELEASES:
        raise HTTPException(422, f"unknown version; allowed: {', '.join(RELEASES)}")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = RELEASE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"version": req.version, "staged_at": time.time()}))
    tmp.replace(RELEASE_FILE)  # atomic: a crash never leaves a half-written release file
    log.info("release: %s staged (running %s); takes effect on restart", req.version, APP_VERSION)
    return {"staged": req.version, "running": APP_VERSION}


@app.post("/admin/rollback")
def rollback(x_chaos_token: str | None = Header(default=None)):
    """Restores the last known-good runtime config (used by the rollback_config recovery action)."""
    require_chaos_token(x_chaos_token)
    existed = CONFIG_FILE.exists()
    if existed:
        CONFIG_FILE.unlink()
    runtime_config.clear()
    runtime_config.update(load_runtime_config())
    log.info("config: rolled back to last known-good runtime config")
    return {"rolled_back": existed}


log.info("%s starting (pid=%s, memory budget %d MB)", SERVICE_NAME, os.getpid(), MEMORY_BUDGET_MB)
