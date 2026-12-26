import json
import math
import time
import urllib.parse
import urllib.request
from services.ingest.intake import now_iso
from services.ingest.live import WMO_LABEL, fetch_cap_alerts

HELPLINES = [
    {"id": "national", "label": "National Emergency", "number": "112"},
    {"id": "ambulance", "label": "Ambulance", "number": "108"},
    {"id": "fire", "label": "Fire & Rescue", "number": "101"},
    {"id": "police", "label": "Police", "number": "100"},
    {"id": "ndma", "label": "NDMA Helpline", "number": "1078"},
]

EMERGENCY_TYPES = [
    "Flood / Waterlogging",
    "Cyclone / High Wind",
    "Fire / Smoke",
    "Medical Emergency",
    "Earthquake / Collapse",
    "Landslide / Mudslide",
    "Gas Leak / Hazmat",
    "Coastal Surge / Drowning",
    "Other",
]

DANGER_LEVELS = [
    "Yes — immediate danger",
    "Unsure / escalating",
    "No — stable / precautionary",
]

# Real Indian administrative directory (State/UT -> District -> Taluka -> City/ULB)
# Used immediately with zero external dependency and enhanced by live OSM Nominatim search.
INDIA_LOCATIONS = [
    {"state": "Maharashtra", "district": "Palghar", "taluka": "Palghar", "city": "Palghar", "lat": 19.6967, "lon": 72.7699},
    {"state": "Maharashtra", "district": "Palghar", "taluka": "Vasai", "city": "Vasai-Virar", "lat": 19.3919, "lon": 72.8397},
    {"state": "Maharashtra", "district": "Palghar", "taluka": "Dahanu", "city": "Dahanu", "lat": 19.9703, "lon": 72.7347},
    {"state": "Maharashtra", "district": "Mumbai Suburban", "taluka": "Kurla", "city": "Mumbai (Kurla East)", "lat": 19.0728, "lon": 72.8826},
    {"state": "Maharashtra", "district": "Mumbai Suburban", "taluka": "Andheri", "city": "Mumbai (Andheri West)", "lat": 19.1197, "lon": 72.8464},
    {"state": "Maharashtra", "district": "Mumbai City", "taluka": "Dadar / Parel", "city": "Mumbai (Lower Parel)", "lat": 18.9977, "lon": 72.8376},
    {"state": "Maharashtra", "district": "Raigad", "taluka": "Alibaug", "city": "Alibaug", "lat": 18.6414, "lon": 72.8722},
    {"state": "Maharashtra", "district": "Raigad", "taluka": "Panvel", "city": "Panvel (Navi Mumbai)", "lat": 18.9894, "lon": 73.1175},
    {"state": "Maharashtra", "district": "Thane", "taluka": "Thane", "city": "Thane", "lat": 19.2183, "lon": 72.9781},
    {"state": "Maharashtra", "district": "Pune", "taluka": "Pune City", "city": "Pune", "lat": 18.5204, "lon": 73.8567},
    {"state": "Maharashtra", "district": "Pune", "taluka": "Maval", "city": "Sudumbare (NDRF 5th Bn)", "lat": 18.7481, "lon": 73.6880},
    {"state": "Maharashtra", "district": "Ratnagiri", "taluka": "Ratnagiri", "city": "Ratnagiri", "lat": 16.9902, "lon": 73.3120},
    {"state": "Maharashtra", "district": "Nagpur", "taluka": "Nagpur Urban", "city": "Nagpur", "lat": 21.1458, "lon": 79.0882},
    {"state": "Tamil Nadu", "district": "Chennai", "taluka": "Velachery", "city": "Chennai (Velachery)", "lat": 12.9815, "lon": 80.2180},
    {"state": "Tamil Nadu", "district": "Chennai", "taluka": "Tondiarpet", "city": "Chennai (Central)", "lat": 13.0827, "lon": 80.2707},
    {"state": "Tamil Nadu", "district": "Ranipet", "taluka": "Arakkonam", "city": "Arakkonam (NDRF 4th Bn)", "lat": 13.0850, "lon": 79.6700},
    {"state": "Tamil Nadu", "district": "Cuddalore", "taluka": "Cuddalore", "city": "Cuddalore", "lat": 11.7480, "lon": 79.7714},
    {"state": "Tamil Nadu", "district": "Kanchipuram", "taluka": "Kanchipuram", "city": "Kanchipuram", "lat": 12.8342, "lon": 79.7036},
    {"state": "Tamil Nadu", "district": "Madurai", "taluka": "Madurai North", "city": "Madurai", "lat": 9.9252, "lon": 78.1198},
    {"state": "Tamil Nadu", "district": "Coimbatore", "taluka": "Coimbatore North", "city": "Coimbatore", "lat": 11.0168, "lon": 76.9558},
    {"state": "Andhra Pradesh", "district": "Krishna", "taluka": "Machilipatnam", "city": "Machilipatnam", "lat": 16.1875, "lon": 81.1389},
    {"state": "Andhra Pradesh", "district": "Visakhapatnam", "taluka": "Visakhapatnam Urban", "city": "Visakhapatnam", "lat": 17.6868, "lon": 83.2185},
    {"state": "Andhra Pradesh", "district": "NTR", "taluka": "Vijayawada Urban", "city": "Vijayawada", "lat": 16.5062, "lon": 80.6480},
    {"state": "Andhra Pradesh", "district": "Nellore", "taluka": "Nellore", "city": "Nellore", "lat": 14.4426, "lon": 79.9865},
    {"state": "Odisha", "district": "Jagatsinghpur", "taluka": "Paradip", "city": "Paradip", "lat": 20.2648, "lon": 86.6095},
    {"state": "Odisha", "district": "Puri", "taluka": "Puri", "city": "Puri", "lat": 19.8135, "lon": 85.8312},
    {"state": "Odisha", "district": "Khordha", "taluka": "Bhubaneswar", "city": "Bhubaneswar", "lat": 20.2961, "lon": 85.8245},
    {"state": "West Bengal", "district": "Kolkata", "taluka": "Kolkata", "city": "Kolkata", "lat": 22.5726, "lon": 88.3639},
    {"state": "West Bengal", "district": "South 24 Parganas", "taluka": "Canning", "city": "Sundarbans (Canning)", "lat": 22.3100, "lon": 88.6600},
    {"state": "West Bengal", "district": "Purba Medinipur", "taluka": "Ramnagar", "city": "Digha", "lat": 21.6270, "lon": 87.5090},
    {"state": "Assam", "district": "Kamrup Metropolitan", "taluka": "Guwahati", "city": "Guwahati", "lat": 26.1445, "lon": 91.7362},
    {"state": "Assam", "district": "Cachar", "taluka": "Silchar", "city": "Silchar", "lat": 24.8333, "lon": 92.7789},
    {"state": "Kerala", "district": "Ernakulam", "taluka": "Kochi", "city": "Kochi", "lat": 9.9312, "lon": 76.2673},
    {"state": "Kerala", "district": "Wayanad", "taluka": "Vythiri", "city": "Kalpetta", "lat": 11.6103, "lon": 76.0828},
    {"state": "Kerala", "district": "Thiruvananthapuram", "taluka": "Thiruvananthapuram", "city": "Thiruvananthapuram", "lat": 8.5241, "lon": 76.9366},
    {"state": "Gujarat", "district": "Ahmedabad", "taluka": "Ahmedabad City", "city": "Ahmedabad", "lat": 23.0225, "lon": 72.5714},
    {"state": "Gujarat", "district": "Surat", "taluka": "Surat City", "city": "Surat", "lat": 21.1702, "lon": 72.8311},
    {"state": "Gujarat", "district": "Gir Somnath", "taluka": "Veraval", "city": "Veraval", "lat": 20.9077, "lon": 70.3669},
    {"state": "Karnataka", "district": "Bengaluru Urban", "taluka": "Bengaluru North", "city": "Bengaluru", "lat": 12.9716, "lon": 77.5946},
    {"state": "Karnataka", "district": "Dakshina Kannada", "taluka": "Mangaluru", "city": "Mangaluru", "lat": 12.9141, "lon": 74.8560},
    {"state": "Delhi", "district": "New Delhi", "taluka": "Chanakyapuri", "city": "New Delhi", "lat": 28.6139, "lon": 77.2090},
    {"state": "Uttar Pradesh", "district": "Lucknow", "taluka": "Lucknow", "city": "Lucknow", "lat": 26.8467, "lon": 80.9462},
    {"state": "Uttar Pradesh", "district": "Varanasi", "taluka": "Varanasi", "city": "Varanasi", "lat": 25.3176, "lon": 82.9739},
    {"state": "Uttarakhand", "district": "Dehradun", "taluka": "Dehradun", "city": "Dehradun", "lat": 30.3165, "lon": 78.0322},
    {"state": "Uttarakhand", "district": "Chamoli", "taluka": "Joshimath", "city": "Joshimath", "lat": 30.5563, "lon": 79.5653},
    {"state": "Rajasthan", "district": "Jaipur", "taluka": "Jaipur", "city": "Jaipur", "lat": 26.9124, "lon": 75.7873},
    {"state": "Andaman & Nicobar", "district": "South Andaman", "taluka": "Port Blair", "city": "Sri Vijaya Puram (Port Blair)", "lat": 11.6234, "lon": 92.7265},
    {"state": "Bay of Bengal (Offshore)", "district": "Central Bay", "taluka": "East Offshore Sector", "city": "Bay of Bengal Sector", "lat": 13.9500, "lon": 84.5000},
]

_FAC_CACHE = {}
_FAC_TTL_SEC = 300.0
_UA = "PRAHARI-CrisisControl/1.0 (NDMA-demo)"


def _http_get(url, timeout=4.0):
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def _http_post_form(url, data_dict, timeout=5.0):
    body = urllib.parse.urlencode(data_dict).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "User-Agent": _UA,
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def nearest_zone_id(lat, lon, zones):
    best_id = None
    best_d = 1e9
    for zid, z in zones.items():
        if "lat" not in z or "lon" not in z:
            continue
        d = haversine_km(lat, lon, float(z["lat"]), float(z["lon"]))
        if d < best_d:
            best_d = d
            best_id = zid
    return best_id or next(iter(zones))


def get_directory():
    return {
        "helplines": HELPLINES,
        "emergency_types": EMERGENCY_TYPES,
        "danger_levels": DANGER_LEVELS,
        "locations": INDIA_LOCATIONS,
        "source": "india_directory_plus_nominatim",
    }


def search_locations(query, allow_network=True):
    q = (query or "").strip()
    if len(q) < 2:
        return {"query": q, "results": [], "live": False}
    ql = q.lower()
    local = []
    for row in INDIA_LOCATIONS:
        hay = f"{row['city']} {row['taluka']} {row['district']} {row['state']}".lower()
        if ql in hay:
            local.append({
                "label": f"{row['city']}, {row['district']}, {row['state']}",
                **row,
                "source": "directory",
            })

    live_ok = False
    if allow_network and len(local) < 6:
        try:
            params = urllib.parse.urlencode({
                "q": q,
                "countrycodes": "in",
                "format": "jsonv2",
                "addressdetails": 1,
                "limit": 6,
            })
            raw = json.loads(_http_get(f"https://nominatim.openstreetmap.org/search?{params}", timeout=3.5))
            live_ok = True
            seen = {(round(x["lat"], 2), round(x["lon"], 2)) for x in local}
            for item in raw:
                lat, lon = float(item["lat"]), float(item["lon"])
                key = (round(lat, 2), round(lon, 2))
                if key in seen:
                    continue
                seen.add(key)
                addr = item.get("address") or {}
                city = addr.get("city") or addr.get("town") or addr.get("village") or addr.get("suburb") or item.get("name") or q
                dist = addr.get("state_district") or addr.get("county") or addr.get("district") or city
                tal = addr.get("county") or addr.get("suburb") or dist
                st = addr.get("state") or addr.get("region") or "India"
                local.append({
                    "label": item.get("display_name", f"{city}, {dist}, {st}")[:110],
                    "state": st,
                    "district": dist,
                    "taluka": tal,
                    "city": city,
                    "lat": round(lat, 5),
                    "lon": round(lon, 5),
                    "source": "osm_nominatim_live",
                })
        except Exception:
            pass

    return {"query": q, "results": local[:10], "live": live_ok}


def fetch_local_weather(lat, lon, allow_network=True):
    if not allow_network:
        return None, False
    try:
        url = (
            f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
            "&current=temperature_2m,relative_humidity_2m,precipitation,rain,weather_code,wind_speed_10m,wind_gusts_10m"
            "&timezone=Asia%2FKolkata"
        )
        raw = json.loads(_http_get(url, timeout=4.0))
        wc = raw.get("current") or {}
        if not wc:
            return None, False
        wcode = wc.get("weather_code")
        return {
            "temp_c": round(float(wc.get("temperature_2m", 0)), 1),
            "humidity": int(round(wc.get("relative_humidity_2m", 0))),
            "rain_mm": round(float(wc.get("rain", wc.get("precipitation", 0))), 1),
            "wind_kmh": round(float(wc.get("wind_speed_10m", 0)), 1),
            "gust_kmh": round(float(wc.get("wind_gusts_10m", 0)), 1),
            "condition": WMO_LABEL.get(int(wcode), "Observed") if wcode is not None else "Observed",
            "source": "open_meteo_live",
        }, True
    except Exception:
        return None, False


def fetch_nearby_facilities(lat, lon, radius_m=5000, allow_network=True):
    key = (round(lat, 2), round(lon, 2), int(radius_m))
    now = time.time()
    cached = _FAC_CACHE.get(key)
    if cached and (now - cached["ts"] < _FAC_TTL_SEC):
        return cached["items"], cached["live"], cached["source"]

    if not allow_network:
        return [], False, "offline_unavailable"

    q = f"""
[out:json][timeout:6];
(
  node["amenity"~"hospital|fire_station|police|clinic"](around:{radius_m},{lat},{lon});
  way["amenity"~"hospital|fire_station|police|clinic"](around:{radius_m},{lat},{lon});
);
out center 25;
"""
    try:
        raw = json.loads(_http_post_form("https://overpass-api.de/api/interpreter", {"data": q}, timeout=5.5))
        elems = raw.get("elements") or []
        items = []
        seen = set()
        for el in elems:
            tags = el.get("tags") or {}
            name = (tags.get("name") or "").strip()
            amen = (tags.get("amenity") or "facility").strip()
            if not name:
                continue
            plat = el.get("lat") or (el.get("center") or {}).get("lat")
            plon = el.get("lon") or (el.get("center") or {}).get("lon")
            if plat is None or plon is None:
                continue
            dedup = (name.lower(), amen)
            if dedup in seen:
                continue
            seen.add(dedup)
            dist = haversine_km(lat, lon, float(plat), float(plon))
            items.append({
                "name": name,
                "kind": amen.replace("_", " ").title(),
                "phone": tags.get("phone") or tags.get("contact:phone") or "",
                "lat": round(float(plat), 5),
                "lon": round(float(plon), 5),
                "distance_km": round(dist, 2),
                "map_url": f"https://www.openstreetmap.org/?mlat={plat}&mlon={plon}#map=16/{plat}/{plon}",
            })
        items.sort(key=lambda x: x["distance_km"])
        items = items[:10]
        res = {"ts": now, "items": items, "live": True, "source": "osm_overpass_live"}
        _FAC_CACHE[key] = res
        return items, True, "osm_overpass_live"
    except Exception:
        return [], False, "osm_overpass_unavailable"


def match_sachet_alerts(state, district, city, allow_network=True):
    items, src, is_live = fetch_cap_alerts(allow_network=allow_network)
    tokens = [t.lower() for t in (city, district, state) if t and len(t.strip()) >= 3]
    matched = []
    for it in items:
        txt = (it.get("text") or "").lower()
        if any(tok in txt for tok in tokens):
            matched.append({
                "source": it.get("source"),
                "severity": it.get("cap_sev", 5),
                "text": it.get("text", "")[:240],
                "ts": it.get("ts"),
            })
    return matched, len(items), src, is_live


def build_safety_guidance(emergency_type, danger_level, people_affected, description, weather=None):
    et = (emergency_type or "Other").lower()
    desc_l = (description or "").lower()
    immediate_danger = "yes" in (danger_level or "").lower()

    if "flood" in et or "water" in et:
        steps = [
            "Move immediately to higher ground or an upper floor; stay clear of basements and ground-floor rooms.",
            "Switch off the main electrical breaker and LPG gas valve if water is rising inside the premises.",
            "Keep phone battery in low-power mode and share your exact landmark & GPS pin with family or 112.",
            "Boil or use sealed drinking water only; keep elderly and injured persons dry and warm.",
        ]
        avoid = [
            "Do NOT walk, drive, or wade through moving floodwater (even 15–30 cm can knock a person down).",
            "Do NOT touch wet switches, fallen power lines, or submerged appliances.",
            "Do NOT enter underpasses, subways, or bridges with visible overtopping.",
        ]
        kit = ["Charged phone & power bank", "Drinking water & dry rations", "Prescribed medicines & first aid", "Torch/whistle & ID documents in waterproof pouch"]
    elif "fire" in et or "smoke" in et:
        steps = [
            "Alert everyone nearby and evacuate immediately using stairs — never elevators.",
            "Stay low under smoke where air is cooler and cleaner; cover nose/mouth with a wet cloth.",
            "Call Fire & Rescue (101) or 112 once outside at a safe assembly point.",
            "Close doors behind you to slow fire spread if it is safe to do so.",
        ]
        avoid = [
            "Do NOT use lifts or re-enter a burning/smoke-filled building.",
            "Do NOT open hot doors — feel with the back of your hand first.",
            "Do NOT pour water on electrical or oil/kitchen grease fires.",
        ]
        kit = ["Wet cloth for smoke cover", "Torch", "Key IDs & essential medicines only if already at hand"]
    elif "cyclone" in et or "surge" in et or "drowning" in et:
        steps = [
            "Stay indoors in the strongest interior room away from glass windows and coastal embankments.",
            "Charge phones, torches, and backup lights; store clean drinking water before power loss.",
            "Move away from low-lying beaches, ports, and temporary tin-roof structures.",
            "Follow evacuation orders from local SDRF / Coast Guard / NDMA immediately.",
        ]
        avoid = [
            "Do NOT venture out during the calm 'eye' of a cyclone — winds reverse suddenly.",
            "Do NOT shelter under trees, hoardings, or loose electric poles.",
            "Do NOT launch fishing boats or cross flooded coastal roads.",
        ]
        kit = ["Torch & spare batteries", "3 days water & dry food", "Emergency radio", "Medicines & raincoat"]
    elif "medical" in et:
        steps = [
            "Call Ambulance (108) or National Emergency (112) immediately with exact landmark and patient state.",
            "Keep the patient lying flat/comfortable in the recovery position if unconscious but breathing.",
            "Stop active bleeding with firm direct pressure using a clean cloth.",
            "Note symptoms, allergies, time of onset, and keep someone outside to guide the ambulance.",
        ]
        avoid = [
            "Do NOT give food, water, or oral medication to an unconscious or drowsy person.",
            "Do NOT move someone with suspected head, neck, or spine injury unless there is immediate fire/flood danger.",
        ]
        kit = ["Clean dressings/gauze", "List of current medications", "Patient ID & emergency contacts"]
    elif "gas" in et or "hazmat" in et:
        steps = [
            "Evacuate upwind immediately to open air and call 101 / 112 from a safe distance.",
            "Open doors and windows for ventilation ONLY if exiting safely without triggering switches.",
            "Cover mouth/nose with a damp cloth and keep bystanders well back.",
        ]
        avoid = [
            "Do NOT flip electrical switches, light matches, start vehicles, or use phones inside a gas-filled room.",
        ]
        kit = ["Damp cloth", "Emergency contacts", "ID & inhaler/medicines"]
    elif "earthquake" in et or "landslide" in et or "collapse" in et:
        steps = [
            "If shaking: DROP, COVER under sturdy furniture, and HOLD ON until shaking stops.",
            "Once safe, evacuate via stairs to an open area away from cracked walls, slopes, and overhead cables.",
            "If trapped, conserve breath — tap on pipes/walls instead of shouting continuously.",
            "Watch for aftershocks, secondary mudslides, and ruptured gas/water lines.",
        ]
        avoid = [
            "Do NOT use elevators or stand under doorways, balconies, or unstable retaining walls.",
            "Do NOT return to damaged buildings until cleared by structural engineers.",
        ]
        kit = ["Whistle & torch", "Sturdy shoes", "Water & dust mask", "First aid & phone"]
    else:
        steps = [
            "Move to a safe, visible location away from immediate physical hazards.",
            "Contact National Emergency (112) with your exact location, landmark, and number of affected persons.",
            "Keep emergency contacts informed and preserve phone battery.",
        ]
        avoid = [
            "Do NOT attempt risky rescues alone or enter cordoned hazard zones.",
            "Do NOT spread unverified rumours — rely on NDMA SACHET / local authorities.",
        ]
        kit = ["Charged phone", "Water & medicines", "Torch", "ID documents"]

    notes = []
    if immediate_danger:
        notes.append("Immediate danger reported — dial 112 now or trigger the SOS button below to alert the control room.")
    if int(people_affected or 1) >= 10:
        notes.append(f"{int(people_affected)} people reported affected — request coordinated NDRF/SDRF team dispatch via 112 / 1078.")
    if any(k in desc_l for k in ("elderly", "senior", "child", "baby", "pregnant", "disabled", "wheelchair", "asthma", "बुजुर्ग", "बच्च")):
        notes.append("Vulnerable person(s) mentioned — flag priority evacuation & medical support clearly when calling 108/112.")
    if weather and (weather.get("rain_mm", 0) >= 5 or weather.get("wind_kmh", 0) >= 35):
        notes.append(f"Current weather warning: {weather.get('condition')}, rain {weather.get('rain_mm')} mm, wind {weather.get('wind_kmh')} km/h — expect slower road access.")

    return {
        "source": "prahari_safety_rules",
        "disclaimer": "Generated safety checklist (non-verified operational advice). Always prioritize official NDMA / local authority orders and 112.",
        "priority_level": "CRITICAL" if immediate_danger else ("ELEVATED" if "unsure" in (danger_level or "").lower() else "STANDARD"),
        "immediate_steps": steps,
        "avoid": avoid,
        "essentials": kit,
        "notes": notes,
    }


def analyze_emergency(
    state,
    district,
    taluka,
    city,
    emergency_type,
    people_affected,
    danger_level,
    description,
    lat=None,
    lon=None,
    allow_network=True,
):
    if lat is None or lon is None:
        match = next(
            (r for r in INDIA_LOCATIONS if r["city"].lower() == (city or "").lower() and r["state"].lower() == (state or "").lower()),
            None,
        ) or next(
            (r for r in INDIA_LOCATIONS if r["district"].lower() == (district or "").lower()),
            None,
        ) or next(
            (r for r in INDIA_LOCATIONS if r["state"].lower() == (state or "").lower()),
            INDIA_LOCATIONS[0],
        )
        lat, lon = match["lat"], match["lon"]
        if not city:
            city = match["city"]
        if not district:
            district = match["district"]
        if not taluka:
            taluka = match["taluka"]
        if not state:
            state = match["state"]

    lat, lon = float(lat), float(lon)
    weather, wx_live = fetch_local_weather(lat, lon, allow_network=allow_network)
    facilities, fac_live, fac_src = fetch_nearby_facilities(lat, lon, radius_m=5000, allow_network=allow_network)
    matched_alerts, total_alerts, alert_src, alert_live = match_sachet_alerts(state, district, city, allow_network=allow_network)
    guidance = build_safety_guidance(emergency_type, danger_level, people_affected, description, weather=weather)

    return {
        "checked_at": now_iso(),
        "location": {
            "state": state,
            "district": district,
            "taluka": taluka,
            "city": city,
            "lat": round(lat, 5),
            "lon": round(lon, 5),
        },
        "verified_facts": {
            "live": wx_live or fac_live or alert_live,
            "alerts_source": alert_src,
            "alerts_live": alert_live,
            "alerts_total_feed": total_alerts,
            "official_alerts": matched_alerts,
            "weather": weather,
            "facilities_source": fac_src,
            "facilities_live": fac_live,
            "nearby_facilities": facilities,
        },
        "ai_guidance": guidance,
        "helplines": HELPLINES,
    }
