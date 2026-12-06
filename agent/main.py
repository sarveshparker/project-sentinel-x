"""
Sentinel Recovery Agent — runs on the presenter's laptop, next to the demo environment.

  * Collects telemetry for the demo application:
      - resource usage (Docker stats API, or psutil in process mode)
      - synthetic user traffic + latency/error measurements (probes)
      - health checks, container/process state, application logs
      - Prometheus queries (when Prometheus is running)
  * PUSHES telemetry to the Sentinel control plane every 2 s (outbound HTTPS only)
  * PULLS approved jobs and executes them — but only if they pass the LOCAL allowlist:
      restart_container | rollback_config | inject_failure | deploy_version | rollback_deployment
    on the fixed container sentinel-demo-app (deploys only to the two releases built into the demo app: v1, v2)
  * Never opens a listening port. Never runs shell commands. Never accepts a container name from the network.

Run from the repo root:   python agent/main.py
"""
from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import httpx
import psutil
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# ------------------------------------------------------------------ configuration
API_URL = os.getenv("SENTINEL_API_URL", "http://127.0.0.1:8000").rstrip("/")
AGENT_TOKEN = os.getenv("AGENT_TOKEN", "")
CHAOS_TOKEN = os.getenv("CHAOS_TOKEN", "")
EXECUTOR = os.getenv("EXECUTOR", "auto")  # auto | docker | process
DEMO_APP_URL = os.getenv("DEMO_APP_URL", "http://127.0.0.1:8001").rstrip("/")
PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "").rstrip("/")
# Process executor only: where the demo app keeps its runtime config and staged release (a second local stack needs
# its own). Local environment only; nothing from the network can change it.
DEMO_DATA_DIR = os.getenv("DEMO_DATA_DIR", str(ROOT / "demo-app" / "data"))
# SEC-002: a fixed default, not the machine's hostname (agent ids are shown in the dashboard and audit log).
AGENT_ID = os.getenv("AGENT_ID", "demo-agent")[:80]
SERVICE = "shopfront-api"
INTERVAL_S = 2.0
TRAFFIC_RPS = float(os.getenv("TRAFFIC_RPS", "6"))
MEMORY_BUDGET_MB = 512

# ---- hard safety limits (deliberately NOT configurable from the network or env)
DEMO_CONTAINER = "sentinel-demo-app"
ALLOWED_ACTIONS = frozenset({"restart_container", "rollback_config", "inject_failure", "deploy_version",
                             "rollback_deployment"})
ALLOWED_VERSIONS = frozenset({"v1", "v2"})  # the releases built into demo-app/main.py; nothing else can be deployed
ALLOWED_SCENARIOS = frozenset({"cpu_hog", "memory_leak", "gradual_leak", "latency_spike", "error_storm", "crash", "bad_config"})
MAX_JOB_SECONDS = 40

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s agent: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("agent")


def utc_iso(ts: float | None = None) -> str:
    return datetime.fromtimestamp(ts or time.time(), timezone.utc).isoformat(timespec="milliseconds")


# ================================================================== executors
class DockerExecutor:
    name = "docker"

    def __init__(self) -> None:
        import docker

        self.client = self._connect(docker)
        self.prev: tuple[int, int] | None = None
        self.last_log_ts = time.time() - 60
        self.restarts = 0
        self._container()  # fail fast if missing / not managed

    @staticmethod
    def _connect(docker):
        try:
            c = docker.from_env(timeout=10)
            c.ping()
            return c
        except Exception:
            sock = Path.home() / ".docker/run/docker.sock"  # Docker Desktop default on newer macOS
            c = docker.DockerClient(base_url=f"unix://{sock}", timeout=10)
            c.ping()
            return c

    def _container(self):
        c = self.client.containers.get(DEMO_CONTAINER)
        if c.labels.get("sentinel.managed") != "true":
            raise PermissionError(f"{DEMO_CONTAINER} is missing label sentinel.managed=true — refusing to manage it")
        return c

    def ensure_running(self) -> None:
        pass  # docker compose owns the lifecycle; Sentinel only restarts on approval

    def stats(self) -> dict:
        c = self._container()
        state = c.attrs["State"]
        out = {"container_status": state.get("Status"), "restart_count": self.restarts}
        started = state.get("StartedAt", "")[:26].rstrip("Z")
        if state.get("Running") and started:
            st = datetime.fromisoformat(started).replace(tzinfo=timezone.utc)
            out["uptime_s"] = round(time.time() - st.timestamp(), 1)
            out["pid"] = state.get("Pid")
        if not state.get("Running"):
            self.prev = None
            return out
        s = c.stats(stream=False, one_shot=True)
        cpu = s["cpu_stats"]
        total, system = cpu["cpu_usage"]["total_usage"], cpu.get("system_cpu_usage", 0)
        if self.prev and system > self.prev[1]:
            online = cpu.get("online_cpus") or 1
            raw = (total - self.prev[0]) / (system - self.prev[1]) * online * 100
            limit = (c.attrs["HostConfig"].get("NanoCpus") or online * 1e9) / 1e9
            out["cpu_percent"] = round(min(raw / limit, 100.0), 1)
        self.prev = (total, system)
        mem = s.get("memory_stats", {})
        if mem.get("usage"):
            used = mem["usage"] - mem.get("stats", {}).get("inactive_file", 0)
            out["memory_mb"] = round(used / 1048576, 1)
            out["memory_percent"] = round(used / 1048576 / MEMORY_BUDGET_MB * 100, 1)
        return out

    def logs(self) -> list[dict]:
        c = self._container()
        raw = c.logs(since=int(self.last_log_ts), timestamps=True, stdout=True, stderr=True).decode(errors="replace")
        out = []
        for line in raw.splitlines():
            ts, _, msg = line.partition(" ")
            try:
                t = datetime.fromisoformat(ts[:26].rstrip("Z")).replace(tzinfo=timezone.utc).timestamp()
            except ValueError:
                continue
            if t > self.last_log_ts and msg.strip():
                out.append({"ts": utc_iso(t), "line": msg[:2000]})
                self.last_log_ts = t
        return out[-200:]

    def restart(self) -> str:
        c = self._container()
        before = c.attrs["State"].get("StartedAt")
        c.restart(timeout=5)
        c.reload()
        self.restarts += 1
        self.prev = None
        return f"container {DEMO_CONTAINER} restarted (status={c.status}, previous start {before[:19]})"


def _macos_footprint_mb(pid: int) -> float | None:
    """Physical footprint (what Activity Monitor shows) via proc_pid_rusage. RSS alone under-reports on macOS:
    compressed and swapped pages are not resident, so a real leak can look like 50 MB while it holds 500 MB.
    Native call through ctypes: no shell, no extra dependency. Returns None anywhere else."""
    if sys.platform != "darwin":
        return None
    import ctypes
    import ctypes.util

    class RUsageInfoV2(ctypes.Structure):
        _fields_ = [("ri_uuid", ctypes.c_uint8 * 16)] + [(n, ctypes.c_uint64) for n in (
            "ri_user_time", "ri_system_time", "ri_pkg_idle_wkups", "ri_interrupt_wkups", "ri_pageins",
            "ri_wired_size", "ri_resident_size", "ri_phys_footprint", "ri_proc_start_abstime", "ri_proc_exit_abstime",
            "ri_child_user_time", "ri_child_system_time", "ri_child_pkg_idle_wkups", "ri_child_interrupt_wkups",
            "ri_child_pageins", "ri_child_elapsed_abstime", "ri_diskio_bytesread", "ri_diskio_byteswritten")]

    try:
        lib = ctypes.CDLL(ctypes.util.find_library("proc") or "/usr/lib/libproc.dylib")
        info = RUsageInfoV2()
        if lib.proc_pid_rusage(int(pid), 2, ctypes.byref(info)) != 0:  # 2 = RUSAGE_INFO_V2
            return None
        return info.ri_phys_footprint / 1048576
    except (OSError, AttributeError, ValueError):
        return None


class ProcessExecutor:
    """Fallback when Docker is unavailable: supervises the demo app as a local child process.
    Restart is real (new PID, in-memory faults cleared); labelled executor=process everywhere."""

    name = "process"

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.ps: psutil.Process | None = None
        self.lines: deque = deque(maxlen=1000)
        self.cursor = 0
        self.restarts = 0
        self.lock = threading.Lock()
        self.started_at = 0.0
        self.mem_source = "psutil (rss)"
        self._start()

    def _start(self) -> None:
        env = {**os.environ, "CHAOS_TOKEN": CHAOS_TOKEN, "SERVICE_NAME": SERVICE,
               "DATA_DIR": DEMO_DATA_DIR, "MEMORY_BUDGET_MB": str(MEMORY_BUDGET_MB),
               "PYTHONUNBUFFERED": "1"}
        port = DEMO_APP_URL.rsplit(":", 1)[-1]
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", port, "--log-level", "warning"],
            cwd=ROOT / "demo-app", env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
        )
        self.ps = psutil.Process(self.proc.pid)
        self.ps.cpu_percent(None)
        self.started_at = time.time()
        threading.Thread(target=self._pump, args=(self.proc,), daemon=True).start()
        log.info("process executor: demo app started (pid %s)", self.proc.pid)

    def _pump(self, proc: subprocess.Popen) -> None:
        for line in proc.stdout:  # type: ignore[union-attr]
            with self.lock:
                self.lines.append({"ts": utc_iso(), "line": line.rstrip()[:2000]})
                self.cursor += 1

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def ensure_running(self) -> None:
        pass  # a crashed process stays down until Sentinel restarts it (that's the point)

    def stats(self) -> dict:
        if not self.running():
            return {"container_status": f"exited ({self.proc.returncode})", "restart_count": self.restarts}
        try:
            footprint = _macos_footprint_mb(self.proc.pid)
            self.mem_source = "psutil + phys_footprint" if footprint is not None else "psutil (rss)"
            mem = footprint if footprint is not None else self.ps.memory_info().rss / 1048576
            return {"container_status": "running", "restart_count": self.restarts, "pid": self.proc.pid,
                    "cpu_percent": round(min(self.ps.cpu_percent(None), 100.0), 1),
                    "memory_mb": round(mem, 1), "memory_percent": round(mem / MEMORY_BUDGET_MB * 100, 1),
                    "uptime_s": round(time.time() - self.started_at, 1)}
        except psutil.Error:
            return {"container_status": "unknown", "restart_count": self.restarts}

    def logs(self) -> list[dict]:
        with self.lock:
            items = list(self.lines)
            new = items[len(items) - min(self.cursor, len(items)):]
            self.cursor = 0
        return new[-200:]

    def restart(self) -> str:
        old = self.proc.pid if self.proc else None
        if self.running():
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(5)
        self._start()
        self.restarts += 1
        return f"demo app process restarted (pid {old} → {self.proc.pid})"

    def shutdown(self) -> None:
        if self.running():
            self.proc.terminate()


def make_executor():
    if EXECUTOR in ("auto", "docker"):
        try:
            ex = DockerExecutor()
            log.info("executor: DOCKER — managing container %s", DEMO_CONTAINER)
            return ex
        except Exception as exc:
            if EXECUTOR == "docker":
                raise SystemExit(f"Docker executor requested but unavailable: {exc}")
            log.warning("Docker unavailable (%s) — falling back to PROCESS executor", str(exc).splitlines()[0][:150])
    return ProcessExecutor()


# ================================================================== probes
class Probes:
    """Synthetic user traffic + health checks. Measures what a user would experience."""

    def __init__(self) -> None:
        self.http = httpx.Client(timeout=3.0)
        self.results: deque = deque(maxlen=2000)  # (ts, latency_ms, ok)
        self.version: str | None = None  # release reported by the app's own /health (None when unreachable)
        self.stop = threading.Event()
        self.pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="traffic")
        threading.Thread(target=self._traffic, daemon=True, name="traffic").start()

    def _one(self, i: int) -> None:
        path = "/api/orders" if i % 3 else "/api/catalog"
        t0 = time.perf_counter()
        try:
            r = self.http.get(DEMO_APP_URL + path)
            ok = r.status_code < 500
        except httpx.HTTPError:
            ok = False
        self.results.append((time.time(), (time.perf_counter() - t0) * 1000, ok))

    def _traffic(self) -> None:
        i = 0
        while not self.stop.is_set():
            self.pool.submit(self._one, i)
            i += 1
            time.sleep(1 / TRAFFIC_RPS)

    def window(self, seconds: float = 10) -> dict:
        cutoff = time.time() - seconds
        rs = [r for r in list(self.results) if r[0] >= cutoff]
        if not rs:
            return {}
        lat = sorted(r[1] for r in rs)
        pct = lambda p: round(lat[min(len(lat) - 1, int(p * len(lat)))], 1)  # noqa: E731
        return {"latency_p50_ms": pct(0.5), "latency_p95_ms": pct(0.95),
                "error_rate": round(sum(1 for r in rs if not r[2]) / len(rs), 4),
                "request_rate": round(len(rs) / seconds, 2),
                "availability": round(sum(1 for r in rs if r[2]) / len(rs), 4)}

    def health(self) -> tuple[str, list[str], float | None]:
        t0 = time.perf_counter()
        try:
            r = self.http.get(DEMO_APP_URL + "/health", timeout=2.5)
            ms = (time.perf_counter() - t0) * 1000
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            v = body.get("version")
            self.version = v if v in ALLOWED_VERSIONS else None
            if r.status_code == 200:
                return "healthy", [], ms
            return "degraded", body.get("problems") or [f"HTTP {r.status_code}"], ms
        except httpx.HTTPError as exc:
            self.version = None
            return "down", [f"health endpoint unreachable ({type(exc).__name__})"], None


    def components(self) -> list[dict]:
        """Per-part health reported by the demo app (for impact analysis). Empty if unavailable; never invented."""
        try:
            r = self.http.get(DEMO_APP_URL + "/components", timeout=1.5)
            r.raise_for_status()
            return [c for c in r.json().get("components", []) if isinstance(c, dict)][:20]
        except (httpx.HTTPError, ValueError):
            return []


def query_prometheus(http: httpx.Client) -> tuple[str, dict]:
    if not PROMETHEUS_URL:
        return "not_configured", {}
    q = {
        "prom_target_up": 'max(up{job="shopfront-api"})',
        "prom_p95_ms": "histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket[30s])) by (le)) * 1000",
        "prom_error_rate": 'sum(rate(http_requests_total{status=~"5.."}[30s])) / clamp_min(sum(rate(http_requests_total[30s])), 1e-9)',
        "prom_request_rate": "sum(rate(http_requests_total[30s]))",
    }
    out = {}
    try:
        for key, expr in q.items():
            r = http.get(f"{PROMETHEUS_URL}/api/v1/query", params={"query": expr}, timeout=1.5)
            res = r.json()["data"]["result"]
            v = float(res[0]["value"][1]) if res else None
            out[key] = None if v is None or v != v else round(v, 4)  # NaN → None
        return "up", out
    except Exception:
        return "down", {}


# ================================================================== jobs
class JobRunner:
    def __init__(self, executor, probes: Probes) -> None:
        self.ex = executor
        self.probes = probes
        self.busy = threading.Lock()

    def validate(self, job: dict) -> str | None:
        if job.get("action") not in ALLOWED_ACTIONS:
            return f"action '{job.get('action')}' refused by local allowlist"
        if job.get("target") != DEMO_CONTAINER:
            return f"target '{job.get('target')}' refused: only {DEMO_CONTAINER} may be managed"
        if job["action"] == "inject_failure" and job.get("params", {}).get("scenario") not in ALLOWED_SCENARIOS:
            return "unknown failure scenario refused"
        if job["action"] in ("deploy_version", "rollback_deployment") and \
                (job.get("params") or {}).get("version") not in ALLOWED_VERSIONS:
            return f"version refused: only {', '.join(sorted(ALLOWED_VERSIONS))} can be deployed"
        return None

    def _wait_ready(self, seconds: float = 20) -> bool:
        end = time.time() + seconds
        while time.time() < end:
            try:
                httpx.get(DEMO_APP_URL + "/health", timeout=1.5)
                return True
            except httpx.HTTPError:
                time.sleep(0.5)
        return False

    def execute(self, job: dict) -> tuple[str, str | None, str | None]:
        action = job["action"]
        if action == "inject_failure":
            r = httpx.post(DEMO_APP_URL + "/admin/faults", json={"scenario": job["params"]["scenario"]},
                           headers={"X-Chaos-Token": CHAOS_TOKEN}, timeout=5)
            r.raise_for_status()
            return "succeeded", f"injected {job['params']['scenario']}", None
        if action in ("deploy_version", "rollback_deployment"):
            return self._deploy(job["params"]["version"], "rolled back to" if action == "rollback_deployment" else "deployed")
        notes = []
        if action == "rollback_config":
            r = httpx.post(DEMO_APP_URL + "/admin/rollback", headers={"X-Chaos-Token": CHAOS_TOKEN}, timeout=5)
            r.raise_for_status()
            notes.append(f"runtime config rolled back ({r.json()})")
        notes.append(self.ex.restart())
        ready = self._wait_ready()
        notes.append("service answering health checks" if ready else "service NOT answering after 20s")
        return ("succeeded" if ready else "failed"), "; ".join(notes), None if ready else "service did not come back"

    def _deploy(self, version: str, verb: str) -> tuple[str, str | None, str | None]:
        """Stage the release, restart, then confirm from the app itself which release is running. Never assumes."""
        r = httpx.post(DEMO_APP_URL + "/admin/release", json={"version": version},
                       headers={"X-Chaos-Token": CHAOS_TOKEN}, timeout=5)
        r.raise_for_status()
        notes = [f"release {version} staged (was running {r.json().get('running')})", self.ex.restart()]
        if not self._wait_ready():
            return "failed", "; ".join(notes), "service did not come back after the restart"
        try:
            running = httpx.get(DEMO_APP_URL + "/version", timeout=3).json().get("version")
        except (httpx.HTTPError, ValueError) as exc:
            return "failed", "; ".join(notes), f"could not read the running version ({type(exc).__name__})"
        if running != version:
            return "failed", "; ".join(notes), f"app reports {running}, expected {version}"
        notes.append(f"{verb} {version}: the app reports version {running}")
        return "succeeded", "; ".join(notes), None

    def run(self, job: dict, report) -> None:
        with self.busy:
            reason = self.validate(job)
            if reason:
                log.warning("REFUSED job #%s: %s", job.get("id"), reason)
                report(job["id"], "failed", None, reason)
                return
            log.info("executing job #%s: %s on %s %s", job["id"], job["action"], job["target"], job.get("params") or "")
            result: list = []

            def work():
                try:
                    result.append(self.execute(job))
                except Exception as exc:
                    result.append(("failed", None, f"{type(exc).__name__}: {exc}"[:500]))

            t = threading.Thread(target=work, daemon=True)
            t.start()
            t.join(MAX_JOB_SECONDS)
            status, out, err = result[0] if result else ("failed", None, f"timed out after {MAX_JOB_SECONDS}s")
            log.info("job #%s → %s %s", job["id"], status, out or err)
            report(job["id"], status, out, err)


# ================================================================== main loop
def main() -> None:
    if not AGENT_TOKEN:
        raise SystemExit("AGENT_TOKEN is not set (see .env.example)")
    ex = make_executor()
    probes = Probes()
    runner = JobRunner(ex, probes)
    api = httpx.Client(base_url=API_URL, headers={"Authorization": f"Bearer {AGENT_TOKEN}"}, timeout=10)
    prom_http = httpx.Client()
    pending_logs: list[dict] = []
    log.info("agent %s → control plane %s (prometheus: %s)", AGENT_ID, API_URL, PROMETHEUS_URL or "off")

    def report(job_id, status, output, error):
        for _ in range(5):
            try:
                api.post(f"/api/agent/jobs/{job_id}/result", params={"agent_id": AGENT_ID},
                         json={"status": status, "output": output, "error": error}).raise_for_status()
                return
            except httpx.HTTPError as exc:
                log.warning("could not report job #%s result: %s", job_id, exc)
                time.sleep(2)

    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    time.sleep(1.5)
    while not stop.is_set():
        t0 = time.time()
        try:
            res = ex.stats()
        except Exception as exc:
            res = {"container_status": f"error: {type(exc).__name__}"}
            log.warning("stats failed: %s", exc)
        try:
            pending_logs = (pending_logs + ex.logs())[-200:]
        except Exception as exc:
            log.warning("log collection failed: %s", exc)
        health, detail, hms = probes.health()
        if res.get("container_status") not in (None, "running"):
            health, detail = "down", [f"container/process status: {res.get('container_status')}"] + detail[:1]
        prom_status, prom = query_prometheus(prom_http)
        traffic = probes.window()
        if health == "down":
            traffic = {**traffic, "error_rate": 1.0, "availability": 0.0}
        sample = {
            "service": SERVICE, **res, **traffic, "health": health, "health_detail": detail,
            "health_latency_ms": round(hms, 1) if hms else None, "prometheus": prom,
            "version": probes.version if health != "down" else None,
            "sources": {"resources": f"{ex.name} stats" if ex.name == "docker" else ex.mem_source,
                        "traffic": "synthetic probes", "prometheus": prom_status},
            "logs": pending_logs,
            "components": probes.components() if health != "down" else [],
        }
        try:
            api.post("/api/agent/telemetry", json={"agent_id": AGENT_ID, "executor": ex.name,
                                                   "prometheus_status": prom_status, "services": [sample]}).raise_for_status()
            pending_logs = []
            if not runner.busy.locked():
                jobs = api.post("/api/agent/jobs/claim", params={"agent_id": AGENT_ID}).json().get("jobs", [])
                for job in jobs:
                    threading.Thread(target=runner.run, args=(job, report), daemon=True).start()
        except httpx.HTTPStatusError as exc:
            log.error("control plane rejected request: %s %s", exc.response.status_code, exc.response.text[:200])
        except httpx.HTTPError as exc:
            log.warning("control plane unreachable (%s); retrying", type(exc).__name__)
        stop.wait(max(0.2, INTERVAL_S - (time.time() - t0)))
    log.info("agent stopping")
    probes.stop.set()
    if isinstance(ex, ProcessExecutor):
        ex.shutdown()


if __name__ == "__main__":
    main()
