# 5-minute presentation

**Setup, 5 min before:** Docker + agent running, Vercel dashboard open and warmed up (Render cold start), operator
signed in, SentinelArena Command Centre on screen, healthy for > 60 s. A backup screen recording is ready on the desktop.

## 0:00–0:40 · Problem
- "At 2 a.m. your API slows down. Monitoring sends an alert, and then a human does everything else:
  digs through dashboards and logs, guesses the cause, decides what to do, runs it, and watches to see if it worked."
- Detection is solved. **Investigation, recovery and verification** are still manual, slow and error-prone.

## 0:40–1:20 · Solution
- "Sentinel X is an autonomous AI Site Reliability Engineer."
- One line on screen: **DETECT → INVESTIGATE → DIAGNOSE → RECOMMEND → APPROVE → EXECUTE → VERIFY → RECORD**
- "The AI reasons, a human approves, a locked-down agent acts, and Sentinel proves the fix worked."

## 1:20–3:40 · Live demo
1. *Healthy* (10 s): "All systems operational" on the Command Centre, then the real charts, container status and logs on **Live Monitoring**.
2. *Inject* (15 s): **Failure Injection Lab** → **Inject CPU load** → Confirm. "A runaway batch job, the kind of thing that really happens."
3. *Detect* (15 s): CPU hits 100%, p95 goes from ~11 ms to 500+ ms, and an incident opens in ~6 s. "Three consecutive samples, so it's not noise."
4. *Investigate* (40 s): open the incident. Read the root cause. Point at **cited evidence**: a real metric and a real
   log line. Show the **AI output evaluation**: grounding 100%, action allowlisted, agrees with the rule engine.
5. *Approve* (10 s): **Recovery Centre** → Approve recovery → **Confirm & execute**. "The AI can't run anything. I approve, and the server checks my key."
6. *Execute and verify* (30 s): the lifecycle stepper moves to Execute, then Verify. Five healthy samples later: **Recovered**.
   Show before/after: CPU 100% → 3%, p95 ~500 ms → 11 ms, **new PID**. "We didn't just turn the dashboard green."
7. *Record* (10 s): Incident History shows the timeline and the audit log.

## 3:40–4:20 · Innovation
- **Evidence-based AI**: every claim cites an evidence ID, and invented citations are stripped automatically.
- **Controlled autonomy**: allowlist, fixed target, single-use approvals, and an agent that only dials out.
- **Verified self-healing**: success means measured health, not "the command ran".
- **Learns from failure**: if a restart doesn't fix it (bad config), Sentinel notices, re-investigates with
  that failed attempt as evidence, and escalates to config rollback.

## 4:20–5:00 · Impact
- Turns 30–60 minutes of manual triage into under a minute, with a human still in control.
- Every incident leaves a full, auditable record that feeds future investigations.
- Close: **"Detect. Understand. Recover. Verify."**

---

## Likely judge questions

**What if the AI is wrong?** It can't act on its own. Guardrails remove invented evidence and compare it with a
deterministic rule engine. A human approves, and verification catches a wrong fix (as the bad-config demo shows).

**Why not fully autonomous?** You can be, per action. The policy table has `requires_approval`. We kept restarts
human-approved because the brief asks for safeguards on disruptive actions.

**How is Docker access secured?** Only the local agent has the socket. It opens no port, only calls out, checks
its own allowlist, and only touches a container labelled `sentinel.managed=true` with a fixed name. The cloud
backend has no Docker access at all.

**How do you detect anomalies?** Static thresholds with a consecutive-sample confirmation, plus a z-score against a
learned healthy baseline. The memory-leak scenario is caught by the statistical detector before the threshold.

**What if Gemini is down?** The model chain tries the next model. If all fail, the rule engine diagnoses, labelled as
`rule-based` with the reason shown.

**How is the AI output evaluated?** Schema validation, grounding score, allowlist check, a repeat-failure guard, and
agreement with an independent rule engine. Confidence is adjusted, and the verdict (trusted / needs review) is shown.

**Cloud cost and scale?** $0 on free tiers. Gemini Flash costs about $0.001 per investigation. To scale: Postgres,
multiple agents keyed by id, and a worker queue for investigations.

**Is the failure fake?** It is injected on purpose, as a real CPU-burning thread in a real process. Detection uses
real measurements, and recovery is a real container restart (new PID, fresh uptime).
