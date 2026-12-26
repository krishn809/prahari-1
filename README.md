# PRAHARI: Crisis Intelligence & Master Strategy Engine

<p align="center">
  <img src="./web/logo.jpg" alt="PRAHARI — Crisis Intelligence & Master Strategy" width="420">
</p>

> **Sense → Decide → Approve → Act → Re-plan.** An adaptive decision engine that rations scarce resources and orchestrates autonomous robots during extreme crises, with a human in command.

**Track:** AI & Autonomous Systems · **Demo scenario:** urban flood (`flood_city`, synthetic) · **Status:** working prototype (local + Vercel ready)

---

## 1. Problem

In the first hours of a disaster:

- Information is fragmented across alerts, calls, field messages, drones, and sensors.
- Demand for water, medicine, food, boats, and rescuers exceeds supply.
- Roads and bridges close quickly, so static plans go stale.
- Networks fail, so cloud-only systems stop working.

**Users:** district control-room operators (primary), incident commanders, field team leads, robot operators.

---

## 2. Solution

| Engine | Question it answers | Implementation |
|---|---|---|
| Crisis Intelligence | What is happening, and how sure are we? | CAP XML + sensor + Hindi/English report ingestion, dedup, trust scoring, prompt-injection guard, schema-validated extraction (`services/ingest/`, `services/intel/`) |
| Master Strategy | Who gets what, and when? | Fairness-aware integer rationing, Dijkstra routing, independent safety checks, plan diff, What-If preview (`services/strategy/`) |
| Robotic Orchestration | Which robot does which task? | Sequential single-item auction, kinematic simulator for 5 units, failure/battery handoff, link-loss return-to-home, E-STOP (`services/fleet/`) |

**Core design rule: the LLM reads and explains. It never decides allocations or moves robots.** Those come from deterministic, testable code. The default offline extractor uses deterministic rules; the optional cloud LLM path only outputs schema-validated incident fields with zero tool access.

---

## 3. Feature Status

### Implemented
- [x] Cached NDMA SACHET-style CAP XML alert ingestion (`data/sachet_sample.xml`)
- [x] Raw text report intake in English, Hinglish, and Hindi (Devanagari) + sensor `key=value` parsing
- [x] SHA-1 deduplication, source reliability scoring, rumor & prompt-injection flagging
- [x] Human rumor control: filter incidents (`All` / `Verified` / `Unverified` / `Flagged`) with one-click **Verify** / **Dismiss**
- [x] Interactive SVG city map with flood river channel, coordinate grid, hover tooltips, animated shipment flows, and geofence boundary
- [x] Click any road or bridge on the map to cut/reopen it live and view the **plan diff**
- [x] Multi-depot, multi-resource fairness-aware rationing with editable policy weights (`λ`, resource weights, per-zone severities) and presets (`Efficiency λ=0`, `Balanced λ=50`, `Equity λ=150`)
- [x] Independent safety & policy verifier (stock limits, blocked routes, integer quantities, shortfall warnings)
- [x] Commander approve / reject workflow with reason and SQLite audit log + JSON export
- [x] **What-If** preview mode: simulate cutting bridges/roads without mutating live state, inspect `Δ worst` and `Δ fill`, then apply or discard
- [x] 5 simulated robots (2 survey drones `DR-1`/`DR-2`, 2 ground units `UGV-1`/`UGV-2`, 1 rescue boat `BT-1`) with task auction, kill/revive re-auction drill, battery return, link-loss hold, human-commanded rescue dispatch, and E-STOP
- [x] Benchmark dashboard comparing **PRAHARI vs Greedy vs FCFS** across `15` / `30` / `50` seeded scenarios (worst-zone shortfall % + weighted unmet demand)
- [x] Clean control-room UI with official logo, animated orbital preloader, Light/Dark themes, Golden Orange / Lavender Purple / Sprinkle Green button hierarchy, specular sheen & click ripple micro-interactions
- [x] Offline-ready (zero external CDNs) + **Vercel** serverless deployment config with automatic HTTP polling fallback

### Planned / Future Work
- [ ] Aerial flood & building damage vision detection (xBD / FloodNet)
- [ ] Real ROS 2 Jazzy / Nav2 / Gazebo Harmonic bridge & Open-RMF traffic coordination
- [ ] PostgreSQL + PostGIS & Redis Streams backend for multi-operator persistence
- [ ] Multi-period routing, vehicle capacities, cold-chain limits, CVaR demand scenarios
- [ ] Voice intake and SMS / LoRa mesh fallback

---

## 4. Architecture

```mermaid
flowchart TB
    subgraph Sources
        A[CAP XML alerts]
        B[English & Hindi reports]
        C[Simulated sensors]
    end
    subgraph Intelligence
        D[intake.py: parse & dedup]
        E[extract.py: rules / optional LLM]
        F[estimate_demand & recon queue]
    end
    subgraph Strategy
        G[router.py: Dijkstra]
        H[ration.py: OR-Tools / SciPy MILP / fair_py]
        I[check.py: independent safety gate]
    end
    J{Human approval}
    subgraph Fleet
        K[orch.py: auction & state machine]
        L[5 simulated robots]
    end
    A & B & C --> D --> E --> F --> H
    G --> H --> I --> J
    J -->|approved| K --> L
    J -->|rejected with reason| H
    E -->|low confidence| K
    L -->|telemetry & task events| M[FastAPI + WS / Polling + SQLite]
    M --> N[Offline Web Control Room]
```

### Autonomy levels

| Action | Autonomy |
|---|---|
| Survey unverified area inside geofence | Automatic |
| Supply delivery plan | Commander one-click approval required |
| Rescue boat evacuation dispatch | Human-commanded (`POST /fleet/rescue`) |
| Emergency stop (`E-STOP`) | Always available, overrides all tasks |

---

## 5. Optimization Model

**Sets:** depots `d`, zones `z`, resources `r`.
**Decision:** `x[d,z,r]` = integer units shipped from `d` to `z`.
**Shortfall:** `u[z,r] = demand[z,r] - Σ_d x[d,z,r]`.

**Minimize:**
`Σ severity[z] · value[r] · u[z,r]  +  λ · Σ_r value[r] · worst[r]  +  travel_penalty  +  stability_penalty`

where `worst[r]` is the largest percentage shortfall of resource `r` across all zones.

**Constraints:** depot stock limits, no shipments over blocked edges, integer non-negative quantities, soft stability penalty vs previous plan to avoid flip-flopping.

### Three-tier solver chain (`services/strategy/ration.py`)

| Priority | Solver | When used |
|---|---|---|
| 1 | OR-Tools CP-SAT | If `ortools` is installed |
| 2 | SciPy MILP (HiGHS exact integer solver) | Default local mode (`requirements-opt.txt`) |
| 3 | Pure-Python fairness water-filling (`fair_py_heuristic`) | Lean serverless builds (Vercel) without `scipy`/`numpy` |

If optimization ever fails, it falls back cleanly to a greedy heuristic and flags the solver name in the plan header.

---

## 6. Robotic Orchestration

**Fleet:** `DR-1`, `DR-2` (survey drones), `UGV-1`, `UGV-2` (ground delivery), `BT-1` (delivery + rescue boat).

**Sequential single-item auction:**
`cost = travel_time + battery_penalty + capability_mismatch - task_priority_bonus`

**Task states:** `PENDING → ASSIGNED → ACTIVE → DONE | FAILED → PENDING`

**Failure handling:**
- **Kill / lost heartbeat:** task is marked failed, returned to `PENDING`, and immediately re-auctioned to a surviving capable unit.
- **Low battery (`< 15%` active / `< 20%` idle):** hands off task and returns to home depot to recharge.
- **Operator link lost:** stops starting non-auto tasks and recalls idle robots to base.
- **Emergency stop (`E-STOP`):** halts every robot immediately and blocks new auctions until cleared.

---

## 7. Tech Stack

| Layer | Choice |
|---|---|
| Backend | Python 3.12+, FastAPI, Pydantic, Uvicorn |
| Optimization | OR-Tools (optional), SciPy HiGHS MILP (local), pure-Python water-filling fallback (Vercel) |
| Storage | SQLite (`data/prahari.db` locally; OS temp dir `/tmp/prahari.db` on serverless) |
| Realtime | WebSocket `/stream` locally; automatic 1.8s HTTP polling fallback on Vercel |
| Frontend | Zero-dependency HTML, CSS, SVG, vanilla JS (offline-capable, Light/Dark themes) |
| Deployment | Local Python, Docker Compose, or Vercel (`@vercel/python` + `@vercel/static`) |

---

## 8. API Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/` | Serve control-room web UI |
| `GET` | `/state` | Full world snapshot (depots, zones, roads, incidents, plans, fleet, audit) |
| `POST` | `/reports` | Submit raw English/Hindi text or sensor reading, dedup, extract, re-plan |
| `POST` | `/incidents/{id}/verify` | Human-verify an unverified/flagged incident and re-plan |
| `POST` | `/incidents/{id}/dismiss` | Dismiss a false report/rumor and re-plan |
| `POST` | `/plans` | Generate a new plan with diff and safety check |
| `POST` | `/plans/{id}/approve` | Approve plan (`commander` / `admin` role required) and dispatch fleet |
| `POST` | `/plans/{id}/reject` | Reject plan with reason and log audit entry |
| `POST` | `/whatif` | Non-destructive preview of bridge cuts or policy changes |
| `POST` | `/roads/{id}/toggle` | Cut or reopen a road/bridge live and trigger re-plan |
| `POST` | `/policy` | Update fairness `λ`, resource weights, or zone severities and re-plan |
| `POST` | `/mode` | Toggle offline rules vs cloud LLM mode and operator link status |
| `POST` | `/fleet/estop` | Engage or clear emergency stop across all robots |
| `POST` | `/fleet/rescue` | Human-commanded rescue boat dispatch to a zone |
| `POST` | `/fleet/{id}/kill` | Simulate robot failure and re-auction its active task |
| `POST` | `/fleet/{id}/revive` | Restore an offline robot |
| `GET` | `/metrics?fresh=1&seeds=30` | Benchmark PRAHARI vs Greedy vs FCFS |
| `GET` | `/export` | Download current plan, incidents, and audit log JSON |
| `POST` | `/sim/seed` | Load cached CAP XML alert + Hindi/English report wave |
| `POST` | `/sim/reset` | Reset world state and database |
| `WS` | `/stream` | Live state & telemetry push (local mode) |

---

## 9. Project Structure

```text
BrainWave/
├── api/
│   └── index.py                # Vercel Python ASGI entrypoint
├── data/
│   ├── flood_city.json         # Synthetic city graph (6 zones, 3 depots, 16 roads/bridges)
│   ├── reports_seed.json       # Seeded English, Hinglish, Hindi, sensor, duplicate & injection reports
│   └── sachet_sample.xml       # Cached NDMA SACHET-style CAP RSS sample
├── services/
│   ├── ingest/intake.py        # CAP XML, sensor parser, SHA-1 dedup, trust weights
│   ├── intel/extract.py        # Rules + optional cloud LLM extractor, demand estimator
│   ├── strategy/
│   │   ├── router.py           # Dijkstra shortest paths with blocked edges
│   │   ├── ration.py           # OR-Tools / SciPy MILP / pure-Python fairness optimizer + diff
│   │   ├── check.py            # Independent safety & policy checks
│   │   └── baselines.py        # Greedy and FCFS baselines
│   ├── fleet/orch.py           # Auction, task state machine, kinematic sim, E-STOP
│   └── api/
│       ├── app.py              # FastAPI routes, WS stream, serverless ticker
│       ├── db.py               # SQLite store (local data/ or temp dir on serverless)
│       └── schema.py           # Pydantic request schemas
├── sim/run.py                  # Seeded scenario runner & multi-seed benchmark CLI
├── tests/test_prahari.py       # Unit, property, adversarial, fleet & API tests
├── web/
│   ├── index.html              # Control-room UI & logo preloader
│   ├── style.css               # Dark/Light themes, button animations, preloader styles
│   ├── app.js                  # Map, tabs, What-If, WS/polling sync, charts, toasts
│   └── logo.jpg                # Official PRAHARI logo & favicon
├── run.py                      # One-command local launcher
├── requirements.txt            # Lean Vercel-safe dependencies
├── requirements-opt.txt        # Optional local exact solvers & websockets
├── vercel.json                 # Vercel static CDN + Python serverless routing
├── .vercelignore
├── .env.example
└── docker-compose.yml
```

---

## 10. Setup & Running

### Local (Windows / Linux / macOS)

```powershell
# Lean install (pure-Python fallback solver)
pip install -r requirements.txt

# Optional: add exact SciPy MILP solver & WebSocket support
pip install -r requirements-opt.txt

# Launch app + dashboard
python run.py --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`.

### Tests & Benchmark CLI

```powershell
python -m unittest discover -s tests -v
python -m sim.run --bench 30
```

### Docker Compose

```powershell
cp .env.example .env
docker compose up --build
```

### Deploy to Vercel

```powershell
npm i -g vercel
vercel --prod
```

*(Or import the repository directly in Vercel — [vercel.json](./vercel.json) and [api/index.py](./api/index.py) are preconfigured.)*

- `/static/*` is served from Vercel's static edge CDN (`web/`).
- `requirements.txt` stays intentionally lean (`fastapi`, `uvicorn`, `pydantic`) to fit well within serverless bundle limits.
- SQLite writes to the OS temp dir (`/tmp/prahari.db`), which is ephemeral across cold starts — suitable for demos; wire PostgreSQL for durable production audit logs.
- Because Vercel Python serverless functions do not maintain persistent WebSockets, the frontend automatically switches to 1.8s HTTP polling on `*.vercel.app`.

### Environment variables (`.env.example`)

```env
ANTHROPIC_API_KEY=
LLM_MODE=rules              # rules (default offline) | cloud
DATABASE_URL=sqlite:///data/prahari.db
REDIS_URL=redis://localhost:6379
REPLAN_INTERVAL_SEC=300
HOST=127.0.0.1
PORT=8000
```

---

## 11. Five-Minute Demo Flow

1. Click **Load CAP Wave** to ingest the cached alert plus English, Hindi, Hinglish, and sensor reports (drops 1 duplicate, flags 1 prompt-injection rumor) and generate `PLN-001`.
2. Inspect the **Incidents** tab — filter by `Unverified` / `Flagged`, then **Verify** or **Dismiss** reports.
3. Click any road or bridge (e.g., `BR1 North Bridge`) to cut it live and inspect the **Plan Diff** — or toggle **What-If: ON** to preview cuts before applying.
4. Click a zone on the map to open the inspector and click **Dispatch Rescue Boat** (human-commanded).
5. Click **Approve Plan** to dispatch deliveries, then click **Kill** on a robot to watch its task re-auction automatically.
6. Switch **Rules (Offline)** / **Link LOST**, test **E-STOP**, adjust **Policy** sliders (`λ`, weights, zone severities), and run **Bench** (`30` seeds).

---

## 12. Verification & Benchmark Results

All numbers below are from automated runs on the synthetic `flood_city` scenario in this repo:

- **Test suite:** `7/7` passing (`python -m unittest discover -s tests -v`), covering the README sample problem, stock/route/integer invariants, tampered-plan safety gate detection, Hindi/English extraction, dedup & prompt-injection defense, fleet kill/re-auction & E-STOP, RBAC approval, and live API endpoints including `/whatif`, `/verify`, `/dismiss`, `/fleet/rescue`, and `/export`.
- **30-seed benchmark (`scipy.optimize.milp` HiGHS, `λ=50`, mean fill rate `50.8%`):**

| Method | Worst-Zone Shortfall % | Weighted Unmet Demand | Mean Solve Time |
|---|---:|---:|---:|
| **PRAHARI** | **62.4% (±7.0%)** | 23,520.6 (±3,134.5) | 209.45 ms |
| Greedy | 100.0% (±0.0%) | 19,625.8 (±3,150.4) | 0.12 ms |
| FCFS | 100.0% (±0.0%) | 23,936.9 (±4,371.0) | 0.09 ms |

*Interpretation:* under severe scarcity (`~51%` supply coverage), Greedy minimizes pure weighted unmet demand by completely starving low-severity zones (`100%` shortfall). PRAHARI's fairness penalty (`λ=50`) reduces worst-zone shortfall by **37.6 percentage points** so no zone is left at zero. Adjusting `λ` toward `0` shifts plans back toward pure severity-first efficiency.

- **Vercel lean mode (`VERCEL=1`, pure-Python `fair_py_heuristic`, no SciPy/OR-Tools):** `53.1%` worst shortfall on seeded `flood_city`; `59.7%` vs `100.0%` Greedy across 10 random seeds.

---

## 13. Safety, Security & Ethics

- **Human authority** over supply approvals and rescue dispatches, with every override recorded in the audit log.
- **Untrusted input:** the extractor has no tool access and strips prompt-injection phrases before returning schema-checked data; flagged rumors do not inflate zone demand.
- **Fairness transparency:** zone-level shortfalls and policy weights are always visible and editable.
- **Privacy & synthetic data:** all sample scenarios, coordinates, and reports are synthetic and clearly labeled `SYNTHETIC` in the UI.
- **Prototype disclaimer:** this is a decision-support prototype validated in simulation only, not certified emergency-response software.

---

## Licence

Apache-2.0 (suggested).
