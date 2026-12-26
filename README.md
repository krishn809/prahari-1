<p align="center">
  <img src="./web/logo.jpg" alt="PRAHARI — Crisis Intelligence & Master Strategy" width="420">
</p>

# PRAHARI: Crisis Intelligence & Master Strategy Engine

> **Sense → Decide → Approve → Act → Re-plan.** An adaptive decision engine that rations scarce resources and orchestrates autonomous robots during extreme crises, with a human in command.

**Track:** AI & Autonomous Systems · **Demo scenario:** `india_coastal_ops` (India — Mumbai, Chennai, Bay of Bengal) · **Status:** working prototype (local + Vercel ready)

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
- [x] Live **NDMA SACHET** CAP RSS fetch (`sachet.ndma.gov.in`) with automatic cached fallback (`data/sachet_sample.xml`)
- [x] Live **Open-Meteo** weather & marine telemetry (`services/ingest/live.py`) for **Mumbai**, **Chennai**, and the **Bay of Bengal** (temp, humidity, rain, wind, gusts, wave height & period; 180s cache + offline fallback)
- [x] Raw text report intake in English, Hinglish, and Hindi (Devanagari) + sensor `key=value` parsing (agency-style IDs like `NDRF-FR-101`, `INCOIS-TG-04`, `BMC-WL-02`)
- [x] SHA-1 deduplication, source reliability scoring, rumor & prompt-injection flagging
- [x] Human rumor control: filter incidents (`All` / `Verified` / `Unverified` / `Flagged`) with one-click **Verify** / **Dismiss**
- [x] Real interactive **Leaflet.js** operations map covering **India, Mumbai, Chennai, and Bay of Bengal** with OpenStreetMap **Street** (dark-mode theme-matched) & Esri **Satellite** toggle, region quick-jump buttons, live weather/wave HUD pills, cursor `lat/lon` readout, animated shipment flows, geofence boundary, and automatic **SVG offline fallback**
- [x] Real Indian depots (`MUM-DEP`, `CHN-DEP`, `VSK-DEP`), zones (`MUM`, `ALB`, `CHN`, `CUD`, `MCL`, `BOB`), and corridors/bridges/sea lanes (`NH48-M`, `ATAL-BR`, `ADYR-BR`, `GODA-BR`, `SEA-CB`, etc.) — click any corridor or bridge to cut/reopen it live and view the **plan diff**
- [x] Multi-depot, multi-resource fairness-aware rationing with editable policy weights (`λ`, resource weights, per-zone severities) and presets (`Efficiency λ=0`, `Balanced λ=50`, `Equity λ=150`)
- [x] Independent safety & policy verifier (stock limits, blocked routes, integer quantities, shortfall warnings)
- [x] Commander approve / reject workflow (`NDMA-IC-01`) with reason and SQLite audit log + JSON export
- [x] **What-If** preview mode: simulate cutting bridges/roads without mutating live state, inspect `Δ worst` and `Δ fill`, then apply or discard
- [x] 5 simulated robots using Indian agency callsigns (2 survey UAVs `GARUDA-1`/`GARUDA-2`, 2 ground units `VAJRA-1`/`VAJRA-2`, 1 rescue boat `SAGAR-1`) emitting live projected `lat/lon` coordinates, with task auction, kill/revive re-auction drill, battery return, link-loss hold, human-commanded rescue dispatch, and E-STOP
- [x] Benchmark dashboard comparing **PRAHARI vs Greedy vs FCFS** across `15` / `30` / `50` seeded scenarios (worst-zone shortfall % + weighted unmet demand)
- [x] Clean control-room UI with official logo, animated orbital preloader, Light/Dark themes, Golden Orange / Lavender Purple / Sprinkle Green button hierarchy, specular sheen & click ripple micro-interactions
- [x] Offline-resilient (Leaflet falls back automatically to the built-in SVG map when CDN tiles are unavailable) + **Vercel** serverless deployment config with automatic HTTP polling fallback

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
        A[Live / cached CAP XML alerts]
        B[English & Hindi reports]
        C[Open-Meteo weather / marine + sensors]
    end
    subgraph Intelligence
        D[intake.py & live.py: fetch, parse, dedup]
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

**Fleet:** `GARUDA-1`, `GARUDA-2` (survey UAVs), `VAJRA-1`, `VAJRA-2` (ground delivery), `SAGAR-1` (delivery + rescue boat). Each unit reports projected real-world `lat`/`lon` coordinates over the India operations bounding box.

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
| Live Feeds | Open-Meteo Forecast & Marine APIs + NDMA SACHET RSS (stdlib `urllib.request`, 180s cache + offline fallback) |
| Realtime | WebSocket `/stream` locally; automatic 1.8s HTTP polling fallback on Vercel |
| Frontend | HTML, CSS, vanilla JS + Leaflet.js (OSM Street & Esri Satellite) with automatic SVG offline fallback (Light/Dark themes) |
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
| `GET` | `/live/intel?refresh=0` | Live weather, marine waves & NDMA SACHET alerts for Mumbai, Chennai & Bay of Bengal (180s cache, cached fallback offline) |
| `POST` | `/live/ingest` | Fetch live NDMA SACHET alerts (or cached fallback), ingest with dedup, and re-plan |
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
│   ├── india_coastal.json      # India ops graph (Mumbai, Chennai, Bay of Bengal: 6 zones, 3 depots, 16 corridors/sea lanes, real lat/lon)
│   ├── reports_seed.json       # Seeded English, Hinglish, Hindi, sensor, duplicate & injection reports (agency codes)
│   └── sachet_sample.xml       # Cached NDMA SACHET-style CAP RSS sample (India fallback)
├── services/
│   ├── ingest/
│   │   ├── intake.py           # CAP XML, sensor parser, SHA-1 dedup, trust weights
│   │   └── live.py             # Live Open-Meteo weather/marine & NDMA SACHET RSS fetcher (cached fallback)
│   ├── intel/extract.py        # Rules + optional cloud LLM extractor (real zone aliases & lat/lon), demand estimator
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
│   ├── index.html              # Control-room UI, Leaflet map bar & logo preloader
│   ├── style.css               # Dark/Light themes, Leaflet map integration, button animations, preloader styles
│   ├── app.js                  # Live Leaflet map (with SVG fallback), live weather HUD, tabs, What-If, WS/polling sync, toasts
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

1. Explore the live map using **India / Mumbai / Chennai / Bay of Bengal**, toggle **Street / Sat** imagery, and click **Live Sync** to pull current Open-Meteo weather and sea-wave telemetry (`MUM`, `CHN`, `BoB`).
2. Click **Load CAP Wave** to ingest the cached NDMA alert plus English, Hindi, Hinglish, and sensor reports (drops 1 duplicate, flags 1 prompt-injection rumor) and generate `PLN-001`.
3. Inspect the **Incidents** tab — filter by `Unverified` / `Flagged`, then **Verify** or **Dismiss** reports.
4. Click any corridor or bridge (e.g., `ATAL-BR`, `ADYR-BR`, or `NH48-M`) to cut/reopen it live and inspect the **Plan Diff** — or toggle **What-If: ON** to preview cuts before applying.
5. Click a zone on the map (`MUM`, `CHN`, `BOB`, etc.) to open the inspector and click **Dispatch Rescue Boat** (`SAGAR-1`, human-commanded).
6. Click **Approve Plan** to dispatch deliveries, then click **Kill** on a unit (`GARUDA-1`, `VAJRA-1`, etc.) to watch its task re-auction automatically.
7. Switch **Rules (Offline)** / **Link LOST**, test **E-STOP**, adjust **Policy** sliders (`λ`, weights, zone severities), and run **Bench** (`30` seeds).

---

## 12. Verification & Benchmark Results

All numbers below are from automated runs on the `india_coastal_ops` scenario in this repo:

- **Test suite:** `7/7` passing (`python -m unittest discover -s tests -v`), covering the README sample problem, stock/route/integer invariants, tampered-plan safety gate detection, Hindi/English extraction, dedup & prompt-injection defense, fleet kill/re-auction & E-STOP with `lat`/`lon` telemetry, RBAC approval, `/live/intel`, and live API endpoints including `/whatif`, `/verify`, `/dismiss`, `/fleet/rescue`, and `/export`.
- **30-seed benchmark (`scipy.optimize.milp` HiGHS, `λ=50`, mean fill rate `51.2%`):**

| Method | Worst-Zone Shortfall % | Weighted Unmet Demand | Mean Solve Time |
|---|---:|---:|---:|
| **PRAHARI** | **62.1% (±7.8%)** | 25,162.0 (±3,409.7) | 153.31 ms |
| Greedy | 100.0% (±0.0%) | 21,669.1 (±3,361.8) | 0.09 ms |
| FCFS | 100.0% (±0.0%) | 26,735.1 (±4,473.0) | 0.07 ms |

*Interpretation:* under severe scarcity (`~51%` supply coverage), Greedy minimizes pure weighted unmet demand by completely starving low-severity zones (`100%` shortfall). PRAHARI's fairness penalty (`λ=50`) reduces worst-zone shortfall by **37.9 percentage points** so no zone is left at zero. Adjusting `λ` toward `0` shifts plans back toward pure severity-first efficiency.

- **Vercel lean mode (`VERCEL=1`):** uses the pure-Python `fair_py_heuristic` fallback solver when SciPy/OR-Tools are not installed.

---

## 13. Safety, Security & Ethics

- **Human authority** over supply approvals and rescue dispatches, with every override recorded in the audit log.
- **Untrusted input:** the extractor has no tool access and strips prompt-injection phrases before returning schema-checked data; flagged rumors do not inflate zone demand.
- **Fairness transparency:** zone-level shortfalls and policy weights are always visible and editable.
- **Privacy & simulated/live data:** operational demand, stock, and scenario reports are simulated (clearly labeled `SYNTHETIC` in the UI), while weather and marine wave readings are fetched live from Open-Meteo with cached fallback.
- **Prototype disclaimer:** this is a decision-support prototype validated in simulation only, not certified emergency-response software.

---
