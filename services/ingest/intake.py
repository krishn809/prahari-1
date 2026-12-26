import hashlib
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

TRUST = {"cap": 0.92, "sensor": 0.88, "field": 0.78, "citizen": 0.56, "social": 0.30}


def norm(s):
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def sig(s):
    a = re.sub(r"[^\w\u0900-\u097f ]+", "", norm(s))
    return hashlib.sha1(a.encode("utf-8")).hexdigest()[:12]


def parse_cap(xml_s):
    root = ET.fromstring(xml_s)
    out = []
    for it in root.findall(".//item"):
        t = it.findtext("title") or ""
        d = it.findtext("description") or ""
        gid = it.findtext("guid") or sig(t + d)
        sev = (it.findtext("severity") or "").lower()
        out.append({
            "source": f"cap:{gid}",
            "kind": "cap",
            "text": f"{t}. {d}".strip(),
            "cap_sev": 9 if "extreme" in sev else (7 if "severe" in sev else 5),
            "ts": it.findtext("pubDate") or now_iso(),
        })
    return out


def parse_sensor(s):
    out = {}
    for k, v in re.findall(r"(\w+)=([^\s,;]+)", s or ""):
        out[k.lower()] = v
    return out


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ingest(items, seen):
    kept, dups = [], 0
    for it in items:
        s = it.get("text", "")
        h = sig(s)
        if h in seen:
            dups += 1
            continue
        seen.add(h)
        k = it.get("kind", "citizen")
        kept.append({
            "hash": h,
            "source": it.get("source") or f"{k}:{h[:6]}",
            "kind": k,
            "text": s.strip(),
            "trust": TRUST.get(k, 0.4),
            "cap_sev": it.get("cap_sev"),
            "ts": it.get("ts") or now_iso(),
        })
    return kept, dups
