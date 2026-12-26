import json
import math
import os
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from services.ingest.intake import now_iso, parse_cap

ROOT = Path(__file__).resolve().parent.parent.parent
LGD_PATH = ROOT / "data" / "india_lgd.json"
CACHE_XML = ROOT / "data" / "sachet_sample.xml"
SACHET_RSS_URL = "https://sachet.ndma.gov.in/cap_public_website/rss/rss_india.xml"
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

PRIMARY_HELPLINES = [
    {"id": "national", "label": "National Emergency", "number": "112", "desc": "All-in-one Police, Fire & Ambulance"},
    {"id": "ambulance", "label": "Ambulance", "number": "108", "desc": "Medical emergency & trauma transport"},
    {"id": "fire", "label": "Fire & Rescue", "number": "101", "desc": "Fire, collapse & rescue operations"},
    {"id": "police", "label": "Police", "number": "100", "desc": "Immediate threat & law enforcement"},
    {"id": "ndma", "label": "NDMA Helpline", "number": "1078", "desc": "National disaster response desk"},
]

EXTRA_HELPLINES = [
    {"id": "sdma", "label": "State Disaster (SDMA)", "number": "1070", "desc": "State control room"},
    {"id": "ddma", "label": "District Disaster (DDMA)", "number": "1077", "desc": "District collectorate desk"},
    {"id": "coastguard", "label": "Coast Guard (ICG)", "number": "1554", "desc": "Marine & coastal distress"},
    {"id": "women", "label": "Women Helpline", "number": "1091", "desc": "24x7 women safety desk"},
    {"id": "child", "label": "Childline", "number": "1098", "desc": "Children in distress"},
    {"id": "gas", "label": "LPG / Gas Leak", "number": "1906", "desc": "24x7 gas emergency"},
    {"id": "railway", "label": "Railway Helpline", "number": "139", "desc": "Rail emergency & assistance"},
]

EMERGENCY_TYPES = [
    "Flood / Waterlogging",
    "Cyclone / Storm Surge",
    "Earthquake",
    "Fire / Explosion",
    "Medical Emergency",
    "Landslide / Mudslide",
    "Heatwave / Extreme Heat",
    "Gas Leak / Chemical Hazard",
    "Power Outage / Downed Lines",
    "Building Collapse",
    "Missing / Trapped Person",
    "Road Accident",
    "Coastal / Marine Distress",
]

DANGER_LEVELS = [
    {"value": "immediate", "label": "Yes — immediate life-threatening danger"},
    {"value": "unsure", "label": "Unsure / escalating"},
    {"value": "safe", "label": "No — safe for now"},
]

WMO_LABEL = {
    0: "Clear", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Haze", 51: "Light drizzle", 53: "Drizzle", 55: "Dense drizzle",
    61: "Light rain", 63: "Moderate rain", 65: "Heavy rain",
    80: "Rain showers", 81: "Heavy showers", 82: "Violent showers",
    95: "Thunderstorm", 96: "Storm & hail", 99: "Severe storm",
}

_LGD_CACHE = None
_WX_CACHE: Dict[str, Tuple[float, dict]] = {}
_FAC_CACHE: Dict[str, Tuple[float, dict]] = {}
_CAP_CACHE = {"ts": 0.0, "items": None, "live": False, "source": "ndma_sachet_cached"}

GUIDANCE_PLAYBOOKS = {
    "Flood / Waterlogging": {
        "immediate": [
            "Switch off the main electrical breaker immediately if water nears floor outlets or appliances.",
            "Move people (especially elderly, children, and medically vulnerable) plus essential medicines to an upper floor or higher ground.",
            "Avoid walking, wading, or driving through moving or knee-deep water — 15 cm of fast water can knock an adult down.",
            "Save phone battery: dim screen, enable low-power mode, and send a single SMS/WhatsApp with GPS location.",
        ],
        "stabilize": [
            "Store clean drinking water in sealed containers; boil or purify before drinking if tap water looks murky.",
            "Stay clear of open drains, manholes, submerged stairs, and fallen power poles.",
            "Keep important IDs, prescriptions, cash, and chargers in a waterproof pouch or ziplock bag.",
            "Monitor official NDMA SACHET, IMD, and municipal corporation advisories — do not trust forwarded rumors.",
        ],
        "dos": [
            "Move vertically to higher floor/terrace if water rises rapidly and signal rescue teams with a torch or bright cloth.",
            "Keep emergency helpline numbers (112 / 108 / 1078) accessible offline.",
            "Disconnect gas cylinders and move them away from rising water if safe to do so.",
        ],
        "donts": [
            "Do NOT touch wet switches, appliances, or electric meters.",
            "Do NOT drive cars or two-wheelers across flooded underpasses or bridges.",
            "Do NOT return to flooded ground-floor rooms until officials declare water and wiring safe.",
        ],
        "gobag": ["Bottled water (3L/person)", "Torch + spare batteries", "Power bank", "First-aid & regular medicines", "Waterproof pouch with IDs", "Whistle", "Dry ready-to-eat food", "ORS packets"],
    },
    "Cyclone / Storm Surge": {
        "immediate": [
            "Move away from glass windows, coastal roads, tin roofs, and tall trees into the strongest interior room on the ground floor.",
            "Secure or bring indoors loose outdoor items (cylinders, buckets, planters, sheets).",
            "Keep phones, power banks, and emergency lanterns charged before grid outage.",
        ],
        "stabilize": [
            "Do NOT go outside during the calm 'eye' of the cyclone — violent winds reverse sharply minutes later.",
            "Follow evacuation orders from DDMA/SDRF/Coast Guard immediately if in a storm-surge zone.",
            "Unplug electronics to protect against lightning and surge damage.",
        ],
        "dos": [
            "Board/shutter windows and stay near load-bearing interior walls.",
            "Keep drinking water stored for at least 72 hours.",
            "Stay tuned to official IMD & SACHET cyclone bulletins.",
        ],
        "donts": [
            "Do NOT venture into the sea, beaches, or harbor areas.",
            "Do NOT stand under hoardings, weak roofs, or coconut/banyan trees.",
            "Do NOT walk over fallen wires after the storm passes.",
        ],
        "gobag": ["Battery radio", "Torch & candles", "72h drinking water", "Dry rations", "Medicines", "IDs in plastic pouch", "Whistle", "Raincoat"],
    },
    "Earthquake": {
        "immediate": [
            "DROP to your hands and knees, COVER your head and neck under a sturdy table, and HOLD ON until shaking stops.",
            "Stay indoors until shaking ends — do NOT run into stairwells or elevators during active tremors.",
            "If outdoors, move quickly to an open space away from buildings, trees, streetlights, and overhead cables.",
        ],
        "stabilize": [
            "Expect aftershocks; evacuate carefully via stairs if walls show major cracks or the building tilts.",
            "Check for gas smells, sparking wires, or water-line ruptures; shut off main valves if safe.",
            "Keep shoes on to avoid broken glass injuries.",
        ],
        "dos": [
            "Send brief SMS instead of making long voice calls so networks remain clear for 112.",
            "Assist neighbors who have mobility challenges once shaking fully stops.",
            "Turn on radio/SACHET updates for tsunami risk if near the coast.",
        ],
        "donts": [
            "Do NOT use lifts/elevators after a tremor.",
            "Do NOT light matches or lighters if you suspect a gas leak.",
            "Do NOT stand in doorways of unreinforced masonry buildings.",
        ],
        "gobag": ["Sturdy shoes", "Whistle (to signal if trapped)", "Dust mask", "Torch", "First-aid kit", "Water & energy bars", "Copies of IDs"],
    },
    "Fire / Explosion": {
        "immediate": [
            "Raise the alarm and evacuate immediately via the nearest safe stairwell — NEVER use elevators.",
            "Stay LOW beneath smoke (crawl if visibility drops); cover nose and mouth with a damp cloth.",
            "Close doors behind you to slow fire spread, but do NOT lock them.",
        ],
        "stabilize": [
            "Call Fire & Rescue (101) or National Emergency (112) from a safe distance outside the building.",
            "If clothes catch fire: STOP, DROP, and ROLL to smother flames.",
            "Check headcount at the assembly point and inform fire officers immediately if anyone is missing or trapped.",
        ],
        "dos": [
            "Feel closed doors with the back of your hand before opening — if hot, use an alternate exit.",
            "Keep access lanes clear for fire engines and ambulances.",
            "Cool minor burns with clean running water for 10–20 minutes (no ice or toothpaste).",
        ],
        "donts": [
            "Do NOT throw water on electrical or oil/grease fires (use Class B/C/ABC extinguisher or smother with lid/blanket).",
            "Do NOT re-enter a burning structure for belongings.",
            "Do NOT break sealed windows unless you are trapped and signaling rescue.",
        ],
        "gobag": ["Damp cloth / smoke mask", "Emergency phone", "Torch", "Keys & basic ID", "Prescribed inhalers/meds"],
    },
    "Medical Emergency": {
        "immediate": [
            "Call Ambulance (108) or 112 immediately and share the exact landmark and floor number.",
            "Check scene safety, responsiveness, and breathing — keep the patient calm and still.",
            "For severe bleeding, apply firm direct pressure with a clean cloth; do NOT remove soaked cloths, add more on top.",
        ],
        "stabilize": [
            "Gather the patient's ID, current medications, known allergies, and recent medical reports for paramedics.",
            "Clear hallways, gates, and lifts; station someone outside to guide the ambulance directly to you.",
            "If unconscious but breathing normally, place in the recovery position; if not breathing, start hands-only CPR (100–120/min) if trained or guided by 108 dispatcher.",
        ],
        "dos": [
            "Note the exact time symptoms started (critical for stroke/heart attack treatment).",
            "Loosen tight clothing and keep the person warm or shaded as needed.",
            "Keep emergency contact numbers and blood group ready.",
        ],
        "donts": [
            "Do NOT give food, water, or oral medicines to an unconscious, choking, or vomiting person.",
            "Do NOT move someone with suspected head, neck, or spine injury unless in immediate danger.",
            "Do NOT apply tourniquets improperly or unverified home remedies.",
        ],
        "gobag": ["Health card / ID", "List of current meds & allergies", "First-aid bandages", "Gloves", "Thermometer", "ORS & clean water"],
    },
    "Gas Leak / Chemical Hazard": {
        "immediate": [
            "Do NOT operate light switches, fans, phones inside the gas cloud, matches, or appliances — even a tiny spark can ignite gas.",
            "Turn off the LPG cylinder regulator valve immediately ONLY if safe and right beside you.",
            "Open doors and windows for ventilation and evacuate everyone upwind to fresh open air.",
        ],
        "stabilize": [
            "Once outside and well clear of the building, call 1906 (LPG), 101 (Fire), or 112.",
            "For chemical exposure to eyes or skin, rinse continuously with clean running water for 15+ minutes.",
            "Keep neighbors and pedestrians away from the downwind plume.",
        ],
        "dos": [
            "Stay upwind and on higher ground if fumes are heavy.",
            "Seek immediate medical attention if anyone experiences dizziness, coughing, or burning eyes.",
        ],
        "donts": [
            "Do NOT light stoves, smoke, or start vehicles nearby.",
            "Do NOT re-enter until fire/gas authorities certify the area safe.",
        ],
        "gobag": ["Mask / wet cloth", "Clean water for rinsing", "Phone (use outdoors)", "IDs & medicines"],
    },
    "Landslide / Mudslide": {
        "immediate": [
            "Evacuate uphill or sideways away from the path of debris — do NOT try to outrun a fast slide downhill.",
            "Listen for unusual rumbling, cracking trees, or sudden muddy surges in nearby streams.",
            "Alert neighbors immediately and move to stable flat ground away from steep slopes and culverts.",
        ],
        "stabilize": [
            "Report blocked roads, cracks in retaining walls, or stranded people to 112 / DDMA (1077).",
            "Stay alert for secondary slides, especially while heavy rain continues.",
        ],
        "dos": [
            "Follow District Collectorate evacuation shelters and designated detour routes.",
            "Stay clear of riverbanks below landslide zones (flash-flood surge risk).",
        ],
        "donts": [
            "Do NOT cross fresh debris fields or undermined highway edges.",
            "Do NOT return near cracked slopes until geotechnical inspection clears them.",
        ],
        "gobag": ["Torch", "Whistle", "Rain gear", "Water & dry food", "First-aid", "Power bank", "IDs"],
    },
    "Heatwave / Extreme Heat": {
        "immediate": [
            "Move immediately to shade or an air-conditioned/cooled indoor space; remove excess clothing.",
            "Actively cool the body with damp cloths on neck, armpits, and wrists plus steady fanning.",
            "If conscious, sip ORS or cool water slowly; call 108/112 immediately for confusion, fainting, or hot dry skin (heat stroke).",
        ],
        "stabilize": [
            "Avoid outdoor exertion between 11:00 and 16:00; keep curtains drawn and ventilate after sunset.",
            "Check on elderly residents, outdoor workers, infants, and pets.",
        ],
        "dos": [
            "Drink plenty of water & ORS even before feeling thirsty.",
            "Wear light-colored, loose cotton clothing and head cover outdoors.",
        ],
        "donts": [
            "Do NOT leave children, elderly, or pets inside parked vehicles.",
            "Do NOT drink alcohol, excessive caffeine, or sugary drinks during peak heat.",
        ],
        "gobag": ["ORS sachets", "Water bottle", "Wet cooling towel", "Hat/umbrella", "Light cotton clothes"],
    },
    "Power Outage / Downed Lines": {
        "immediate": [
            "Stay at least 10 meters (30 ft) away from downed power lines, sparking transformers, or wet poles.",
            "Treat every fallen wire as LIVE and lethal — keep children and pets away.",
            "Switch off sensitive appliances and AC units to prevent surge damage when power returns.",
        ],
        "stabilize": [
            "Report downed lines immediately to 112 and the local electricity utility helpline.",
            "If someone relies on home medical devices (oxygen concentrator, nebulizer), notify emergency services for priority backup/hospital transfer.",
        ],
        "dos": [
            "Use battery torches/LED lanterns instead of open flames.",
            "Keep refrigerator doors closed to preserve food and insulin.",
        ],
        "donts": [
            "Do NOT try to move fallen wires with wooden sticks or plastic pipes.",
            "Do NOT run petrol/diesel generators indoors (deadly carbon monoxide risk).",
        ],
        "gobag": ["LED lantern", "Power bank", "Spare batteries", "Ice pack for meds", "Emergency numbers list"],
    },
    "Building Collapse": {
        "immediate": [
            "Move well clear of the structure — dust clouds, falling glass, and secondary collapses are common.",
            "If trapped under debris: cover your mouth with cloth, stay calm, conserve oxygen, and tap rhythmically on pipes/walls instead of shouting continuously.",
            "Call 112 / 101 immediately with exact building name, floor estimate, and number of people possibly inside.",
        ],
        "stabilize": [
            "Use your phone flashlight briefly to signal rescuers and send one SMS/SOS with GPS coordinates.",
            "Keep crowds and vehicles back so NDRF/Fire rescue teams have staging space.",
        ],
        "dos": [
            "Assist uninjured bystanders to clear the perimeter quickly.",
            "Note any gas leaks or live electrical cables near the rubble for responders.",
        ],
        "donts": [
            "Do NOT climb onto unstable rubble without rescue equipment and training.",
            "Do NOT light matches or flick light switches inside a damaged structure.",
        ],
        "gobag": ["Whistle", "Dust mask", "Torch", "Phone power bank", "Water bottle", "First-aid kit"],
    },
    "Missing / Trapped Person": {
        "immediate": [
            "Call 112 immediately and share last known exact location, time last seen, clothing, age, and medical needs.",
            "If you are the trapped person, stay put if safe, conserve phone battery, and broadcast your GPS/SOS packet.",
            "Preserve any landmarks or messages received from the missing person.",
        ],
        "stabilize": [
            "Coordinate search updates through one family contact and local police/NDRF control desk.",
            "Check nearby hospitals, relief shelters, and municipal control rooms.",
        ],
        "dos": [
            "Share a recent clear photo and distinctive identifiers with police/responders only.",
            "Keep the primary phone line open for incoming responder callbacks.",
        ],
        "donts": [
            "Do NOT post private home addresses or unverified rumors publicly on social media.",
            "Do NOT enter hazardous flood/rubble/forest terrain alone.",
        ],
        "gobag": ["Recent photo/ID details", "Charged phone + power bank", "Torch", "Water", "Whistle"],
    },
    "Road Accident": {
        "immediate": [
            "Stop safely, turn on hazard lights, and set warning triangle/markers if traffic is approaching.",
            "Call 108 (Ambulance) and 112 immediately with highway milestone, GPS, and number of injured.",
            "Do NOT pull injured victims out unless there is active fire or imminent danger of another collision.",
        ],
        "stabilize": [
            "Control visible severe bleeding using firm pressure with a clean cloth.",
            "Keep injured occupants warm, calm, and still; switch off involved vehicle ignitions if safe.",
        ],
        "dos": [
            "Keep a lane clear for emergency ambulance arrival.",
            "Note vehicle numbers and scene photos only after victims are safe.",
        ],
        "donts": [
            "Do NOT crowd around the injured blocking airflow.",
            "Do NOT move someone with suspected neck/back injury unnecessarily.",
        ],
        "gobag": ["First-aid kit", "Warning triangle", "Torch", "High-vis vest", "Fire extinguisher (car)"],
    },
    "Coastal / Marine Distress": {
        "immediate": [
            "Call Coast Guard (1554) and National Emergency (112) immediately with exact GPS coordinates, vessel name/color, and souls on board.",
            "Put on life jackets immediately and stay together if entering water is unavoidable.",
            "Keep your VHF/phone dry inside a sealed pouch and conserve battery for rescue positioning.",
        ],
        "stabilize": [
            "Move away from breaking surf zones, rocky jetties, and rip currents (swim parallel to shore if caught in a rip).",
            "Use whistle, mirror, flare, or torch flashes when rescue craft/aircraft are visible.",
        ],
        "dos": [
            "Share float plan/departure point and expected return time with authorities.",
            "Follow ICG/Marine Police instructions without delay.",
        ],
        "donts": [
            "Do NOT swim against a strong rip current.",
            "Do NOT launch small boats during active IMD cyclone/high-wave warnings.",
        ],
        "gobag": ["Life jacket", "Whistle", "Waterproof phone pouch", "Drinking water", "Torch/signal flare"],
    },
}


def _http_get(url: str, timeout: float = 5.0, headers: Optional[dict] = None) -> str:
    hdrs = {"User-Agent": "PRAHARI-EmergencyGuide/1.0 (+https://ndma.gov.in)"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _http_post_form(url: str, form_data: dict, timeout: float = 8.0) -> str:
    encoded = urllib.parse.urlencode(form_data).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=encoded,
        headers={
            "User-Agent": "PRAHARI-EmergencyGuide/1.0 (+https://ndma.gov.in)",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return r * (2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1 - a))))


def load_lgd() -> dict:
    global _LGD_CACHE
    if _LGD_CACHE is None:
        if LGD_PATH.exists():
            _LGD_CACHE = json.loads(LGD_PATH.read_text(encoding="utf-8"))
        else:
            _LGD_CACHE = {"meta": {"source": "empty", "states_count": 0}, "states": {}}
    return _LGD_CACHE


def get_lgd_catalog() -> dict:
    lgd = load_lgd()
    return {
        "meta": lgd.get("meta", {}),
        "states": lgd.get("states", {}),
        "primary_helplines": PRIMARY_HELPLINES,
        "extra_helplines": EXTRA_HELPLINES,
        "emergency_types": EMERGENCY_TYPES,
        "danger_levels": DANGER_LEVELS,
    }


def resolve_lgd_coords(state: str = "", district: str = "", taluka: str = "", city: str = "") -> Tuple[Optional[float], Optional[float]]:
    states = load_lgd().get("states", {})
    st = states.get(state)
    if not st:
        return None, None
    ds = (st.get("districts") or {}).get(district)
    if not ds:
        return float(st["lat"]), float(st["lon"])
    tk = (ds.get("talukas") or {}).get(taluka)
    if tk and "lat" in tk and "lon" in tk:
        return float(tk["lat"]), float(tk["lon"])
    return float(ds["lat"]), float(ds["lon"])


def search_locations(query: str, allow_network: bool = True, limit: int = 10) -> dict:
    q = (query or "").strip()
    if not q:
        return {"query": q, "results": [], "source": "local_lgd"}
    ql = q.lower()
    results = []
    seen = set()

    # 1. Instant local LGD match
    for state, sv in load_lgd().get("states", {}).items():
        if ql in state.lower():
            key = (state, "", "", "")
            if key not in seen:
                seen.add(key)
                results.append({
                    "label": state,
                    "state": state, "district": "", "taluka": "", "city": "",
                    "lat": sv["lat"], "lon": sv["lon"], "source": "lgd_local",
                })
        for dist, dv in (sv.get("districts") or {}).items():
            if ql in dist.lower():
                key = (state, dist, "", "")
                if key not in seen:
                    seen.add(key)
                    results.append({
                        "label": f"{dist} District, {state}",
                        "state": state, "district": dist, "taluka": "", "city": dist,
                        "lat": dv["lat"], "lon": dv["lon"], "source": "lgd_local",
                    })
            for tal, tv in (dv.get("talukas") or {}).items():
                if ql in tal.lower():
                    cities = tv.get("cities") or [tal]
                    key = (state, dist, tal, cities[0])
                    if key not in seen:
                        seen.add(key)
                        results.append({
                            "label": f"{tal} ({dist}), {state}",
                            "state": state, "district": dist, "taluka": tal, "city": cities[0],
                            "lat": tv["lat"], "lon": tv["lon"], "source": "lgd_local",
                        })
                for city in tv.get("cities") or []:
                    if ql in city.lower():
                        key = (state, dist, tal, city)
                        if key not in seen:
                            seen.add(key)
                            results.append({
                                "label": f"{city}, {tal}, {dist}, {state}",
                                "state": state, "district": dist, "taluka": tal, "city": city,
                                "lat": tv["lat"], "lon": tv["lon"], "source": "lgd_local",
                            })

    # 2. Live OpenStreetMap Nominatim augmentation for any town/district in India
    nom_live = False
    if allow_network and len(q) >= 3 and len(results) < limit:
        try:
            url = (
                "https://nominatim.openstreetmap.org/search?format=json&addressdetails=1&countrycodes=in"
                f"&limit=6&q={urllib.parse.quote(q)}"
            )
            raw = json.loads(_http_get(url, timeout=4.0))
            nom_live = True
            for item in raw if isinstance(raw, list) else []:
                addr = item.get("address") or {}
                st_name = addr.get("state") or ""
                dist_name = addr.get("state_district") or addr.get("county") or ""
                dist_clean = re.sub(r"\s+district$", "", dist_name, flags=re.I).strip()
                tal_name = addr.get("suburb") or addr.get("municipality") or addr.get("town") or dist_clean
                city_name = addr.get("city") or addr.get("town") or addr.get("village") or addr.get("suburb") or tal_name
                lat = float(item["lat"])
                lon = float(item["lon"])
                lbl = item.get("display_name", "").split(",")
                short_lbl = ", ".join(p.strip() for p in lbl[:3] if p.strip())
                key = (st_name, dist_clean, tal_name, city_name)
                if key not in seen and short_lbl:
                    seen.add(key)
                    results.append({
                        "label": short_lbl,
                        "state": st_name, "district": dist_clean, "taluka": tal_name, "city": city_name,
                        "lat": round(lat, 5), "lon": round(lon, 5), "source": "nominatim_live",
                    })
        except Exception:
            pass

    return {
        "query": q,
        "results": results[:limit],
        "source": "lgd+nominatim_live" if nom_live else "lgd_local",
    }


def reverse_geocode(lat: float, lon: float, allow_network: bool = True) -> dict:
    # Try live Nominatim first
    if allow_network:
        try:
            url = (
                "https://nominatim.openstreetmap.org/reverse?format=json&addressdetails=1"
                f"&lat={lat:.6f}&lon={lon:.6f}"
            )
            data = json.loads(_http_get(url, timeout=4.5))
            addr = data.get("address") or {}
            state = addr.get("state") or ""
            district = re.sub(r"\s+district$", "", addr.get("state_district") or addr.get("county") or "", flags=re.I).strip()
            taluka = addr.get("suburb") or addr.get("municipality") or addr.get("town") or district
            city = addr.get("city") or addr.get("town") or addr.get("village") or addr.get("neighbourhood") or taluka
            return {
                "lat": round(lat, 5), "lon": round(lon, 5),
                "state": state, "district": district, "taluka": taluka, "city": city,
                "display_name": data.get("display_name", ""),
                "source": "nominatim_live",
            }
        except Exception:
            pass

    # Nearest bundled LGD fallback
    best = None
    for state, sv in load_lgd().get("states", {}).items():
        for dist, dv in (sv.get("districts") or {}).items():
            for tal, tv in (dv.get("talukas") or {}).items():
                d = haversine_km(lat, lon, float(tv["lat"]), float(tv["lon"]))
                cities = tv.get("cities") or [tal]
                if best is None or d < best[0]:
                    best = (d, state, dist, tal, cities[0])
    if best:
        d, st, ds, tk, ct = best
        return {
            "lat": round(lat, 5), "lon": round(lon, 5),
            "state": st, "district": ds, "taluka": tk, "city": ct,
            "display_name": f"Nearest LGD match: {ct}, {tk}, {ds}, {st} (~{round(d, 1)} km)",
            "source": "lgd_nearest_fallback",
        }
    return {
        "lat": round(lat, 5), "lon": round(lon, 5),
        "state": "", "district": "", "taluka": "", "city": "",
        "display_name": f"{lat:.4f}, {lon:.4f}",
        "source": "coords_only",
    }


def fetch_area_weather(lat: float, lon: float, allow_network: bool = True) -> dict:
    key = f"{lat:.2f},{lon:.2f}"
    now = time.time()
    cached = _WX_CACHE.get(key)
    if cached and now - cached[0] < 180:
        return cached[1]
    if allow_network:
        try:
            url = (
                f"https://api.open-meteo.com/v1/forecast?latitude={lat:.4f}&longitude={lon:.4f}"
                "&current=temperature_2m,relative_humidity_2m,precipitation,rain,weather_code,wind_speed_10m,wind_gusts_10m"
                "&timezone=Asia%2FKolkata"
            )
            raw = json.loads(_http_get(url, timeout=4.5))
            wc = raw.get("current") or {}
            wcode = wc.get("weather_code")
            rain = float(wc.get("rain", wc.get("precipitation", 0.0)) or 0.0)
            wind = float(wc.get("wind_speed_10m", 0.0) or 0.0)
            gust = float(wc.get("wind_gusts_10m", 0.0) or 0.0)
            temp = float(wc.get("temperature_2m", 0.0) or 0.0)
            hum = int(round(wc.get("relative_humidity_2m", 0) or 0))
            risk = "HIGH" if (rain >= 8 or wind >= 40 or temp >= 42) else ("ELEVATED" if (rain >= 2 or wind >= 25 or temp >= 38) else "NORMAL")
            out = {
                "available": True,
                "live": True,
                "source": "open_meteo_live",
                "temp_c": round(temp, 1),
                "humidity": hum,
                "rain_mm": round(rain, 1),
                "wind_kmh": round(wind, 1),
                "gust_kmh": round(gust, 1),
                "condition": WMO_LABEL.get(int(wcode), "Observed") if wcode is not None else "Observed",
                "risk": risk,
                "observed_at": wc.get("time") or now_iso(),
            }
            _WX_CACHE[key] = (now, out)
            return out
        except Exception:
            pass
    return {"available": False, "live": False, "source": "unavailable_offline", "risk": "UNKNOWN"}


def fetch_area_sachet_alerts(state: str = "", district: str = "", city: str = "", allow_network: bool = True) -> dict:
    now = time.time()
    items = _CAP_CACHE["items"]
    is_live = _CAP_CACHE["live"]
    src = _CAP_CACHE["source"]

    if items is None or (now - _CAP_CACHE["ts"] >= 180):
        fetched = False
        if allow_network:
            try:
                xml_text = _http_get(SACHET_RSS_URL, timeout=5.0)
                parsed = parse_cap(xml_text)
                if parsed:
                    items = parsed
                    is_live = True
                    src = "ndma_sachet_live"
                    fetched = True
            except Exception:
                pass
        if not fetched:
            xml_text = CACHE_XML.read_text(encoding="utf-8") if CACHE_XML.exists() else "<rss><channel/></rss>"
            items = parse_cap(xml_text)
            is_live = False
            src = "ndma_sachet_cached"
        _CAP_CACHE.update({"ts": now, "items": items, "live": is_live, "source": src})

    tokens = [t.lower().strip() for t in (city, district, state) if t and len(t.strip()) >= 3]
    area_matches = []
    national_alerts = []
    for it in items or []:
        txt = it.get("text", "")
        tl = txt.lower()
        row = {
            "source": it.get("source", "NDMA SACHET"),
            "severity": int(it.get("cap_sev", 5)),
            "text": txt[:260],
            "ts": it.get("ts") or now_iso(),
        }
        if tokens and any(tok in tl for tok in tokens):
            area_matches.append({**row, "match": "area"})
        else:
            national_alerts.append({**row, "match": "national"})

    return {
        "live": is_live,
        "source": src,
        "checked_at": now_iso(),
        "total_feed_items": len(items or []),
        "area_matches": area_matches[:6],
        "other_active": national_alerts[:4],
    }


def _classify_osm_element(tags: dict) -> Optional[str]:
    am = (tags.get("amenity") or "").lower()
    em = (tags.get("emergency") or "").lower()
    if am in ("hospital", "clinic", "doctors") or em == "hospital":
        return "hospital"
    if am == "fire_station" or em == "fire_station":
        return "fire_station"
    if am == "police":
        return "police"
    if am in ("shelter", "community_centre", "social_facility") or em in ("assembly_point", "shelter"):
        return "shelter"
    return None


def fetch_osm_facilities(lat: float, lon: float, radius_m: int = 8000, allow_network: bool = True) -> dict:
    key = f"{lat:.2f},{lon:.2f},{radius_m}"
    now = time.time()
    cached = _FAC_CACHE.get(key)
    if cached and now - cached[0] < 300:
        return cached[1]

    if not allow_network:
        return {"available": False, "live": False, "source": "unavailable_offline", "radius_km": radius_m / 1000, "facilities": [], "counts": {}}

    q = (
        f'[out:json][timeout:10];'
        f'('
        f'nwr(around:{radius_m},{lat:.5f},{lon:.5f})["amenity"~"^(hospital|clinic|fire_station|police|shelter|community_centre)$"];'
        f'nwr(around:{radius_m},{lat:.5f},{lon:.5f})["emergency"~"^(assembly_point|fire_station)$"];'
        f');'
        f'out center tags 80;'
    )

    for url in OVERPASS_URLS:
        try:
            raw_txt = _http_post_form(url, {"data": q}, timeout=8.5)
            data = json.loads(raw_txt)
            elems = data.get("elements") or []
            items = []
            seen = set()
            for el in elems:
                tags = el.get("tags") or {}
                cat = _classify_osm_element(tags)
                if not cat:
                    continue
                name = (tags.get("name") or tags.get("name:en") or "").strip()
                if not name:
                    name = f"Unnamed {cat.replace('_', ' ').title()}"
                clat = el.get("lat") if el.get("lat") is not None else (el.get("center") or {}).get("lat")
                clon = el.get("lon") if el.get("lon") is not None else (el.get("center") or {}).get("lon")
                if clat is None or clon is None:
                    continue
                dedup_k = (cat, name.lower())
                if dedup_k in seen:
                    continue
                seen.add(dedup_k)
                dist = haversine_km(lat, lon, float(clat), float(clon))
                phone = tags.get("phone") or tags.get("contact:phone") or tags.get("emergency:phone") or ""
                addr_parts = [tags.get("addr:street"), tags.get("addr:suburb"), tags.get("addr:city")]
                addr = ", ".join(p for p in addr_parts if p)
                items.append({
                    "id": f"osm-{el.get('type', 'n')}-{el.get('id', '')}",
                    "name": name,
                    "category": cat,
                    "distance_km": round(dist, 2),
                    "lat": round(float(clat), 5),
                    "lon": round(float(clon), 5),
                    "phone": phone,
                    "address": addr,
                    "osm_url": f"https://www.openstreetmap.org/?mlat={clat:.5f}&mlon={clon:.5f}#map=16/{clat:.5f}/{clon:.5f}",
                    "directions_url": f"https://www.google.com/maps/dir/?api=1&destination={clat:.5f},{clon:.5f}",
                })
            items.sort(key=lambda x: x["distance_km"])
            # Keep balanced nearest mix
            picked = []
            counts = {"hospital": 0, "fire_station": 0, "police": 0, "shelter": 0}
            for cat in ("hospital", "fire_station", "police", "shelter"):
                c_items = [x for x in items if x["category"] == cat][:5]
                picked.extend(c_items)
                counts[cat] = sum(1 for x in items if x["category"] == cat)
            picked.sort(key=lambda x: x["distance_km"])
            out = {
                "available": True,
                "live": True,
                "source": "osm_overpass_live",
                "radius_km": round(radius_m / 1000, 1),
                "total_found": len(items),
                "counts": counts,
                "facilities": picked[:16],
            }
            _FAC_CACHE[key] = (now, out)
            return out
        except Exception:
            continue

    return {
        "available": False,
        "live": False,
        "source": "overpass_unreachable",
        "radius_km": round(radius_m / 1000, 1),
        "total_found": 0,
        "counts": {},
        "facilities": [],
    }


def match_nearest_prahari_zone(lat: float, lon: float, zones: dict, depots: dict) -> dict:
    nearest_z = None
    for zid, z in zones.items():
        if z.get("lat") is None or z.get("lon") is None:
            continue
        d = haversine_km(lat, lon, float(z["lat"]), float(z["lon"]))
        if nearest_z is None or d < nearest_z["distance_km"]:
            nearest_z = {
                "id": zid,
                "name": z["name"],
                "severity": z["severity"],
                "distance_km": round(d, 1),
                "within_ops_range": d <= 250,
            }
    nearest_d = None
    for did, dep in depots.items():
        if dep.get("lat") is None or dep.get("lon") is None:
            continue
        d = haversine_km(lat, lon, float(dep["lat"]), float(dep["lon"]))
        if nearest_d is None or d < nearest_d["distance_km"]:
            nearest_d = {
                "id": did,
                "name": dep["name"],
                "distance_km": round(d, 1),
                "stock": dep.get("stock", {}),
            }
    return {"zone": nearest_z, "depot": nearest_d}


def build_safety_guidance(
    emergency_type: str,
    people_affected: int,
    danger_level: str,
    description: str,
    location_label: str,
    lat: Optional[float],
    lon: Optional[float],
    weather: dict,
    alerts: dict,
    facilities: dict,
) -> dict:
    pb = GUIDANCE_PLAYBOOKS.get(emergency_type, GUIDANCE_PLAYBOOKS["Flood / Waterlogging"])
    desc_lo = (description or "").lower()

    # Deterministic urgency scoring (transparent & auditable)
    score = 40
    reasons = []
    if danger_level == "immediate":
        score += 40
        reasons.append("Immediate physical danger reported")
    elif danger_level == "unsure":
        score += 20
        reasons.append("Situation reported as unsure or escalating")

    if emergency_type in ("Fire / Explosion", "Building Collapse", "Gas Leak / Chemical Hazard", "Medical Emergency", "Coastal / Marine Distress"):
        score += 18
        reasons.append(f"High-acuity hazard type: {emergency_type}")
    elif emergency_type in ("Flood / Waterlogging", "Cyclone / Storm Surge", "Earthquake", "Landslide / Mudslide", "Missing / Trapped Person"):
        score += 12

    if people_affected >= 10:
        score += 15
        reasons.append(f"Large group affected ({people_affected} people)")
    elif people_affected >= 4:
        score += 8
        reasons.append(f"Multiple people affected ({people_affected})")

    vuln_words = ("elderly", "senior", "child", "baby", "infant", "pregnant", "disabled", "wheelchair", "oxygen", "trapped", "stranded", "bleeding", "unconscious", "breathing", "insulin")
    matched_vuln = [w for w in vuln_words if w in desc_lo]
    if matched_vuln:
        score += 15
        reasons.append(f"Vulnerability/critical keyword detected: {', '.join(matched_vuln[:3])}")

    if alerts.get("area_matches"):
        score += 10
        reasons.append(f"{len(alerts['area_matches'])} active NDMA SACHET alert(s) match your area")

    if weather.get("available") and weather.get("risk") == "HIGH":
        score += 8
        reasons.append(f"Severe live weather ({weather.get('condition')}, rain {weather.get('rain_mm')} mm, wind {weather.get('wind_kmh')} km/h)")

    score = min(100, score)
    if score >= 75:
        urgency = "CRITICAL"
    elif score >= 55:
        urgency = "HIGH"
    elif score >= 35:
        urgency = "ELEVATED"
    else:
        urgency = "MODERATE"

    immediate = list(pb["immediate"])
    stabilize = list(pb["stabilize"])

    # Context-aware dynamic advice from user description & live feeds
    if any(w in desc_lo for w in ("elderly", "senior", "wheelchair", "disabled")):
        immediate.insert(0, "Priority vulnerability: keep elderly/mobility-impaired persons seated safely away from hazards and mention assisted-evacuation need when calling 112/108.")
    if any(w in desc_lo for w in ("baby", "infant", "child", "pregnant")):
        immediate.insert(0, "Keep infants/children/pregnant members hydrated, warm, and with prescribed medicines first; request priority rescue triage.")
    if any(w in desc_lo for w in ("trapped", "stranded", "roof", "terrace", "chhat")):
        immediate.insert(0, "Signal rescue teams clearly: keep bright clothing/torch visible, conserve battery, and tap/whistle if visibility is poor.")
    if weather.get("available") and float(weather.get("rain_mm", 0)) >= 4:
        stabilize.insert(0, f"Live weather note: {weather.get('rain_mm')} mm rain currently observed ({weather.get('condition')}). Plan for reduced road visibility and rising water levels.")
    if weather.get("available") and float(weather.get("wind_kmh", 0)) >= 30:
        stabilize.insert(0, f"Live wind note: {weather.get('wind_kmh')} km/h winds (gusts {weather.get('gust_kmh')} km/h). Avoid trees, tin sheds, and loose hoardings.")

    nearest_hosp = next((f for f in facilities.get("facilities", []) if f["category"] == "hospital"), None)
    coord_txt = f"{lat:.5f}, {lon:.5f}" if (lat is not None and lon is not None) else "GPS pending"
    danger_txt = {"immediate": "YES — IMMEDIATE DANGER", "unsure": "UNSURE / ESCALATING", "safe": "NO — currently safe"}.get(danger_level, danger_level)

    dispatch_script = (
        f"Emergency report ({urgency}): {emergency_type} at {location_label}. "
        f"GPS: {coord_txt}. "
        f"People affected: {people_affected}. "
        f"Immediate physical danger: {danger_txt}. "
        f"Details: {description.strip() or 'Assistance required.'}"
    )
    if nearest_hosp:
        dispatch_script += f" Nearest mapped hospital: {nearest_hosp['name']} ({nearest_hosp['distance_km']} km)."

    ai_source = "prahari_safety_rules"
    ai_note = "Generated by PRAHARI deterministic safety rules engine (offline-capable)."

    # Optional Cloud LLM refinement when explicitly enabled
    key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if key and os.getenv("LLM_MODE", "rules") == "cloud":
        try:
            prompt = (
                "Return ONE JSON object with keys extra_steps (list of 2 concise strings) and reassurance (1 short sentence). "
                "Base ONLY on the emergency description. Never invent phone numbers or facility names.\n"
                f"Type: {emergency_type} | People: {people_affected} | Danger: {danger_level} | Area: {location_label}\n"
                f"Description: {description[:350]}"
            )
            body = json.dumps({
                "model": "claude-sonnet-4-20250514",
                "max_tokens": 220,
                "messages": [{"role": "user", "content": prompt}],
            }).encode()
            req = urllib.request.Request(
                "https://api.anthropic.com/v1/messages",
                data=body,
                headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=5) as r:
                txt = json.loads(r.read().decode())["content"][0]["text"]
                m = re.search(r"\{.*\}", txt, re.S)
                if m:
                    obj = json.loads(m.group(0))
                    extras = [str(s)[:220] for s in obj.get("extra_steps", [])[:2] if s]
                    if extras:
                        immediate.extend(extras)
                        ai_source = "claude_live"
                        ai_note = "Enhanced with live cloud AI guidance on top of PRAHARI safety rules."
        except Exception:
            pass

    return {
        "urgency": urgency,
        "risk_score": score,
        "urgency_reasons": reasons,
        "ai_source": ai_source,
        "ai_note": ai_note,
        "disclaimer": "AI/rules-generated safety guidance is advisory only. Always verify with official NDMA/IMD/DDMA instructions and call 112 in immediate danger.",
        "immediate_steps": immediate,
        "stabilize_steps": stabilize,
        "dos": pb["dos"],
        "donts": pb["donts"],
        "gobag": pb["gobag"],
        "dispatch_script": dispatch_script,
    }


def analyze_emergency(
    state: str,
    district: str,
    taluka: str,
    city: str,
    emergency_type: str,
    people_affected: int,
    danger_level: str,
    description: str,
    zones: dict,
    depots: dict,
    lat: Optional[float] = None,
    lon: Optional[float] = None,
    allow_network: bool = True,
) -> dict:
    # Resolve coordinates cleanly
    coord_source = "gps_provided"
    if lat is None or lon is None:
        lat, lon = resolve_lgd_coords(state, district, taluka, city)
        coord_source = "lgd_coordinates"
        if (lat is None or lon is None) and allow_network:
            sr = search_locations(", ".join(p for p in (city, taluka, district, state) if p), allow_network=True, limit=1)
            if sr["results"]:
                lat = sr["results"][0]["lat"]
                lon = sr["results"][0]["lon"]
                coord_source = "nominatim_live"
    if lat is None or lon is None:
        lat, lon = 19.0728, 72.8826
        coord_source = "default_fallback"

    parts = [p for p in (city, taluka, district, state) if p and p.strip()]
    # De-duplicate consecutive identical parts (e.g. Palghar, Palghar, Palghar)
    dedup_parts = []
    for p in parts:
        if not dedup_parts or dedup_parts[-1].lower() != p.lower():
            dedup_parts.append(p)
    location_label = ", ".join(dedup_parts) or f"{lat:.4f}, {lon:.4f}"

    # Gather verified live context
    alerts = fetch_area_sachet_alerts(state, district, city, allow_network=allow_network)
    weather = fetch_area_weather(lat, lon, allow_network=allow_network)
    facilities = fetch_osm_facilities(lat, lon, radius_m=8000, allow_network=allow_network)
    prahari_link = match_nearest_prahari_zone(lat, lon, zones, depots)

    # State-specific helpline card
    st_info = load_lgd().get("states", {}).get(state, {})
    sdma_num = st_info.get("sdma_helpline", "1070")

    # Separate verified facts vs AI guidance
    verified_facts = {
        "location": {
            "label": location_label,
            "state": state, "district": district, "taluka": taluka, "city": city,
            "lat": round(lat, 5), "lon": round(lon, 5),
            "coord_source": coord_source,
            "sdma_helpline": sdma_num,
        },
        "sachet_alerts": alerts,
        "weather": weather,
        "osm_facilities": facilities,
        "prahari_ops": prahari_link,
    }

    guidance = build_safety_guidance(
        emergency_type=emergency_type,
        people_affected=max(1, int(people_affected or 1)),
        danger_level=danger_level or "unsure",
        description=description or "",
        location_label=location_label,
        lat=lat,
        lon=lon,
        weather=weather,
        alerts=alerts,
        facilities=facilities,
    )

    # Recommended primary dial number based on emergency type
    rec_num = "112"
    if emergency_type == "Medical Emergency":
        rec_num = "108"
    elif emergency_type == "Fire / Explosion":
        rec_num = "101"
    elif emergency_type == "Coastal / Marine Distress":
        rec_num = "1554"
    elif emergency_type == "Gas Leak / Chemical Hazard":
        rec_num = "1906"

    return {
        "generated_at": now_iso(),
        "live_sources_active": bool(alerts.get("live") or weather.get("live") or facilities.get("live")),
        "recommended_call": {"number": rec_num, "backup": "112"},
        "helplines": PRIMARY_HELPLINES,
        "extra_helplines": EXTRA_HELPLINES,
        "verified_facts": verified_facts,
        "ai_guidance": guidance,
    }
