import json
import time
import urllib.request
from pathlib import Path
from services.ingest.intake import now_iso, parse_cap

ROOT = Path(__file__).resolve().parent.parent.parent
CACHE_XML = ROOT / "data" / "sachet_sample.xml"

SITES = [
    {"key": "mumbai", "label": "Mumbai", "zone": "MUM", "lat": 19.0728, "lon": 72.8826, "sea_lat": 18.95, "sea_lon": 72.65},
    {"key": "chennai", "label": "Chennai", "zone": "CHN", "lat": 12.9815, "lon": 80.2180, "sea_lat": 12.98, "sea_lon": 80.40},
    {"key": "bay_of_bengal", "label": "Bay of Bengal", "zone": "BOB", "lat": 13.9500, "lon": 84.5000, "sea_lat": 13.95, "sea_lon": 84.50},
]

WMO_LABEL = {
    0: "Clear",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Haze",
    51: "Light drizzle",
    53: "Drizzle",
    55: "Dense drizzle",
    61: "Light rain",
    63: "Moderate rain",
    65: "Heavy rain",
    80: "Rain showers",
    81: "Heavy showers",
    82: "Violent showers",
    95: "Thunderstorm",
    96: "Storm & hail",
    99: "Severe storm",
}

FALLBACK_TELEMETRY = {
    "mumbai": {"temp_c": 29.4, "humidity": 82, "rain_mm": 4.2, "wind_kmh": 24.5, "gust_kmh": 38.0, "condition": "Moderate rain", "wave_m": 1.6, "wave_period_s": 7.8},
    "chennai": {"temp_c": 28.8, "humidity": 86, "rain_mm": 6.8, "wind_kmh": 31.2, "gust_kmh": 46.5, "condition": "Heavy showers", "wave_m": 2.1, "wave_period_s": 8.4},
    "bay_of_bengal": {"temp_c": 27.6, "humidity": 88, "rain_mm": 9.4, "wind_kmh": 42.0, "gust_kmh": 61.0, "condition": "Thunderstorm", "wave_m": 3.4, "wave_period_s": 10.2},
}

SACHET_RSS_URL = "https://sachet.ndma.gov.in/cap_public_website/rss/rss_india.xml"

_CACHE = {"ts": 0.0, "data": None}
CACHE_TTL_SEC = 180.0


def _http_get(url, timeout=4.0):
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "PRAHARI-CrisisControl/1.0 (+https://ndma.gov.in)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _fetch_weather():
    lats = ",".join(str(s["lat"]) for s in SITES)
    lons = ",".join(str(s["lon"]) for s in SITES)
    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={lats}&longitude={lons}"
        "&current=temperature_2m,relative_humidity_2m,precipitation,rain,weather_code,wind_speed_10m,wind_gusts_10m"
        "&timezone=Asia%2FKolkata"
    )
    raw = json.loads(_http_get(url, timeout=4.0))
    return raw if isinstance(raw, list) else [raw]


def _fetch_marine():
    lats = ",".join(str(s["sea_lat"]) for s in SITES)
    lons = ",".join(str(s["sea_lon"]) for s in SITES)
    url = (
        f"https://marine-api.open-meteo.com/v1/marine?latitude={lats}&longitude={lons}"
        "&current=wave_height,wave_period,wind_wave_height"
        "&timezone=Asia%2FKolkata"
    )
    raw = json.loads(_http_get(url, timeout=4.0))
    return raw if isinstance(raw, list) else [raw]


def fetch_cap_alerts(allow_network=True):
    if allow_network:
        try:
            xml_text = _http_get(SACHET_RSS_URL, timeout=4.5)
            items = parse_cap(xml_text)
            if items:
                keywords = ("mumbai", "maharashtra", "chennai", "tamil nadu", "cuddalore", "bay of bengal", "andhra", "odisha", "konkan", "cyclone", "flood", "rain", "wave")
                relevant = [it for it in items if any(k in it["text"].lower() for k in keywords)]
                picked = (relevant or items)[:8]
                return picked, "ndma_sachet_live", True
        except Exception:
            pass
    xml_text = CACHE_XML.read_text(encoding="utf-8") if CACHE_XML.exists() else "<rss><channel/></rss>"
    return parse_cap(xml_text), "ndma_sachet_cached", False


def _risk_level(rain_mm, wind_kmh, wave_m):
    if wave_m >= 3.0 or wind_kmh >= 40 or rain_mm >= 8:
        return "HIGH"
    if wave_m >= 1.8 or wind_kmh >= 25 or rain_mm >= 2:
        return "ELEVATED"
    return "NORMAL"


def get_live_intel(force=False, allow_network=True):
    now = time.time()
    if not force and _CACHE["data"] and (now - _CACHE["ts"] < CACHE_TTL_SEC):
        return _CACHE["data"]

    weather_live = False
    marine_live = False
    wx_rows = []
    mr_rows = []

    if allow_network:
        try:
            wx_rows = _fetch_weather()
            weather_live = len(wx_rows) == len(SITES)
        except Exception:
            wx_rows = []
        try:
            mr_rows = _fetch_marine()
            marine_live = len(mr_rows) == len(SITES)
        except Exception:
            mr_rows = []

    cap_items, cap_src, cap_live = fetch_cap_alerts(allow_network=allow_network)

    sites_out = {}
    for idx, site in enumerate(SITES):
        fb = FALLBACK_TELEMETRY[site["key"]]
        wc = (wx_rows[idx].get("current") or {}) if weather_live and idx < len(wx_rows) else {}
        mc = (mr_rows[idx].get("current") or {}) if marine_live and idx < len(mr_rows) else {}

        temp_c = float(wc.get("temperature_2m", fb["temp_c"]))
        humidity = int(round(wc.get("relative_humidity_2m", fb["humidity"])))
        rain_mm = float(wc.get("rain", wc.get("precipitation", fb["rain_mm"])))
        wind_kmh = float(wc.get("wind_speed_10m", fb["wind_kmh"]))
        gust_kmh = float(wc.get("wind_gusts_10m", fb["gust_kmh"]))
        wcode = wc.get("weather_code")
        condition = WMO_LABEL.get(int(wcode), fb["condition"]) if wcode is not None else fb["condition"]
        wave_m = float(mc.get("wave_height", fb["wave_m"]))
        wave_period_s = float(mc.get("wave_period", fb["wave_period_s"]))

        sites_out[site["key"]] = {
            "key": site["key"],
            "label": site["label"],
            "zone": site["zone"],
            "lat": site["lat"],
            "lon": site["lon"],
            "temp_c": round(temp_c, 1),
            "humidity": humidity,
            "rain_mm": round(rain_mm, 1),
            "wind_kmh": round(wind_kmh, 1),
            "gust_kmh": round(gust_kmh, 1),
            "condition": condition,
            "wave_m": round(wave_m, 2),
            "wave_period_s": round(wave_period_s, 1),
            "risk": _risk_level(rain_mm, wind_kmh, wave_m),
            "source": "open_meteo_live" if (weather_live or marine_live) else "cached_fallback",
        }

    is_live = weather_live or marine_live or cap_live
    payload = {
        "fetched_at": now_iso(),
        "live": is_live,
        "sources": {
            "weather": "open_meteo_live" if weather_live else "cached_fallback",
            "marine": "open_meteo_marine_live" if marine_live else "cached_fallback",
            "alerts": cap_src,
        },
        "sites": sites_out,
        "alerts": [
            {"source": a["source"], "severity": a.get("cap_sev", 5), "text": a["text"][:220], "ts": a.get("ts")}
            for a in cap_items[:6]
        ],
    }
    _CACHE["ts"] = now
    _CACHE["data"] = payload
    return payload
