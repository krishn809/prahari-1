const $ = id => document.getElementById(id);
const NS = "http://www.w3.org/2000/svg";
const RC = {water: "#38bdf8", medkit: "#fb7185", food: "#f59e0b"};

let cur = null, ws = null, pollT = null, wsFails = 0;
let incF = "all", selZ = null, wiOn = false, wiBlk = new Set(), wiRes = null;
let sevDirty = false;
let lmap = null, lLayers = {}, lBase = "street", lStreet = null, lSat = null, lSatLbl = null;
let lBotMarkers = {}, lHasFit = false, liveIntel = null, curRegion = "india";

const DEFAULT_REGIONS = {
  india: {label: "India", lat: 15.8, lon: 79.0, zoom: 5},
  mumbai: {label: "Mumbai", lat: 18.92, lon: 73.12, zoom: 9},
  chennai: {label: "Chennai", lat: 12.60, lon: 79.95, zoom: 8},
  bay_of_bengal: {label: "Bay of Bengal", lat: 15.20, lon: 83.80, zoom: 6}
};

function esc(v) {
  return String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function xyToLatLon(x, y, bbox) {
  const b = bbox || {w: 1000, h: 620, lat0: 9.5, lon0: 71.0, dlat: 11.5, dlon: 16.5};
  return [
    (b.lat0 + b.dlat) - (Number(y) / b.h) * b.dlat,
    b.lon0 + (Number(x) / b.w) * b.dlon
  ];
}

function nodeLatLon(node, bbox) {
  if (node && node.lat != null && node.lon != null) return [Number(node.lat), Number(node.lon)];
  return xyToLatLon(node.x, node.y, bbox);
}

function renderLiveHud() {
  const hud = $("mapHud");
  if (!hud) return;
  if (!liveIntel || !liveIntel.sites) { hud.classList.add("hidden"); return; }
  hud.classList.remove("hidden");
  const keys = ["mumbai", "chennai", "bay_of_bengal"];
  hud.innerHTML = keys.map(k => {
    const s = liveIntel.sites[k];
    if (!s) return "";
    const rCls = s.risk === "HIGH" ? "risk-high" : (s.risk === "ELEVATED" ? "risk-elevated" : "risk-normal");
    const short = k === "bay_of_bengal" ? "BoB" : (k === "mumbai" ? "MUM" : "CHN");
    return `<span class="hud-pill" title="${esc(s.label)}: ${esc(s.condition)} · Rain ${s.rain_mm}mm · Wind ${s.wind_kmh}km/h · Wave ${s.wave_m}m"><b>${short}</b> ${s.temp_c}°C · ${s.wind_kmh}km/h · ${s.wave_m}m <span class="${rCls}">${esc(s.risk)}</span></span>`;
  }).join("");
  const btn = $("btnLiveSync");
  const txt = $("liveBadgeTxt");
  if (btn && txt) {
    btn.classList.toggle("is-live", !!liveIntel.live);
    txt.textContent = liveIntel.live ? "Live" : "Cached";
  }
}

async function fetchLiveIntel(force = false) {
  try {
    const data = await fetch(`/live/intel${force ? "?refresh=1" : ""}`).then(r => r.ok ? r.json() : null);
    if (!data) return;
    liveIntel = data;
    renderLiveHud();
    if (cur && lmap) drawLiveMap(cur);
    if (force) {
      toast(
        data.live
          ? "Live weather, marine waves & NDMA alerts synced"
          : "Offline — showing cached India coastal telemetry",
        data.live ? "ok" : "warn"
      );
    }
  } catch {
    if (force) toast("Live feed unreachable — using cached data", "warn");
  }
}

function initLiveMap() {
  const elMap = $("liveMap");
  const svgMap = $("map");
  if (!elMap || typeof window.L === "undefined") {
    if (elMap) elMap.classList.add("hidden");
    if (svgMap) svgMap.classList.remove("hidden");
    return false;
  }
  elMap.classList.remove("hidden");
  elMap.classList.add("bm-street");
  if (svgMap) svgMap.classList.add("hidden");
  const coordsEl = $("mapCoords");
  if (coordsEl) coordsEl.classList.remove("hidden");

  lmap = L.map("liveMap", {
    center: [15.8, 79.0],
    zoom: 5,
    minZoom: 4,
    maxZoom: 18,
    zoomControl: true
  });

  lStreet = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: "&copy; OpenStreetMap"
  }).addTo(lmap);

  lSat = L.tileLayer(
    "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    {maxZoom: 18, attribution: "Tiles &copy; Esri"}
  );
  lSatLbl = L.tileLayer(
    "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}",
    {maxZoom: 18}
  );

  lLayers.geo = L.layerGroup().addTo(lmap);
  lLayers.wx = L.layerGroup().addTo(lmap);
  lLayers.roads = L.layerGroup().addTo(lmap);
  lLayers.flows = L.layerGroup().addTo(lmap);
  lLayers.depots = L.layerGroup().addTo(lmap);
  lLayers.zones = L.layerGroup().addTo(lmap);
  lLayers.bots = L.layerGroup().addTo(lmap);

  lmap.on("mousemove", e => {
    if (!coordsEl) return;
    const ns = e.latlng.lat >= 0 ? "N" : "S";
    const ew = e.latlng.lng >= 0 ? "E" : "W";
    coordsEl.textContent = `${Math.abs(e.latlng.lat).toFixed(4)}° ${ns}, ${Math.abs(e.latlng.lng).toFixed(4)}° ${ew}`;
  });
  return true;
}

function setBasemap(mode) {
  if (!lmap || lBase === mode) return;
  lBase = mode;
  const box = $("liveMap");
  if (mode === "sat") {
    if (lmap.hasLayer(lStreet)) lmap.removeLayer(lStreet);
    lSat.addTo(lmap);
    lSatLbl.addTo(lmap);
    box.classList.remove("bm-street");
  } else {
    if (lmap.hasLayer(lSat)) lmap.removeLayer(lSat);
    if (lmap.hasLayer(lSatLbl)) lmap.removeLayer(lSatLbl);
    lStreet.addTo(lmap);
    box.classList.add("bm-street");
  }
  $("btnBmStreet")?.classList.toggle("active", mode === "street");
  $("btnBmSat")?.classList.toggle("active", mode === "sat");
}

function setRegionView(regKey) {
  curRegion = regKey;
  document.querySelectorAll(".mreg").forEach(b => b.classList.toggle("active", b.dataset.reg === regKey));
  if (!lmap) return;
  const regs = (cur && cur.regions && Object.keys(cur.regions).length) ? cur.regions : DEFAULT_REGIONS;
  const r = regs[regKey] || DEFAULT_REGIONS.india;
  lmap.flyTo([r.lat, r.lon], r.zoom, {duration: 0.7});
}

function botSvgHtml(kind, color, borderCol) {
  if (kind === "drone") {
    return `<svg class="prahari-bot-shape" viewBox="0 0 20 20"><polygon points="10,2 2,17 18,17" fill="${color}" stroke="${borderCol}" stroke-width="1.8"/></svg>`;
  }
  if (kind === "boat") {
    return `<svg class="prahari-bot-shape" viewBox="0 0 20 20"><polygon points="10,2 18,10 10,18 2,10" fill="${color}" stroke="${borderCol}" stroke-width="1.8"/></svg>`;
  }
  return `<svg class="prahari-bot-shape" viewBox="0 0 20 20"><rect x="3" y="3" width="14" height="14" rx="3" fill="${color}" stroke="${borderCol}" stroke-width="1.8"/></svg>`;
}

function drawRoadBar(st) {
  const blk = new Set(st.blocked);
  for (const e of st.roads) {
    const isB = blk.has(e.id);
    const isW = wiBlk.has(e.id);
    const ch = el("button", {class: "chip" + (isB ? " blk" : (isW ? " wi" : ""))}, `${isB ? "Open" : "Cut"} ${e.id} · ${e.label}`);
    ch.onclick = () => onRoadClick(e.id, isB);
    rbar.appendChild(ch);
  }
}

function drawLiveMap(st) {
  if (!lmap) return;
  const bbox = st.bbox;
  const isLight = document.documentElement.getAttribute("data-theme") === "light";
  const surCol = themeVar("--sur") || "#141a27";
  const nodes = {};
  for (const [k, v] of Object.entries(st.depots)) nodes[k] = v;
  for (const [k, v] of Object.entries(st.zones)) nodes[k] = v;

  lLayers.geo.clearLayers();
  lLayers.wx.clearLayers();
  lLayers.roads.clearLayers();
  lLayers.flows.clearLayers();
  lLayers.depots.clearLayers();
  lLayers.zones.clearLayers();

  // Geofence rectangle
  if (st.geofence) {
    const g = st.geofence;
    const nw = xyToLatLon(g.x, g.y, bbox);
    const se = xyToLatLon(g.x + g.w, g.y + g.h, bbox);
    L.rectangle([nw, se], {
      color: isLight ? "#94a3b8" : "#334155",
      weight: 1.3,
      dashArray: "6 6",
      fill: false,
      interactive: false
    }).addTo(lLayers.geo);
  }

  // Live Weather / Sea risk rings for Mumbai, Chennai, Bay of Bengal
  if (liveIntel && liveIntel.sites) {
    for (const s of Object.values(liveIntel.sites)) {
      const col = s.risk === "HIGH" ? "#f43f5e" : (s.risk === "ELEVATED" ? "#f59e0b" : "#14b8a6");
      const rad = s.key === "bay_of_bengal" ? 180000 : 70000;
      L.circle([s.lat, s.lon], {
        radius: rad,
        color: col,
        weight: 1.2,
        dashArray: "4 6",
        opacity: 0.55,
        fillColor: col,
        fillOpacity: s.risk === "HIGH" ? 0.14 : 0.08
      }).bindTooltip(
        `<b>${esc(s.label)} · ${esc(s.risk)}</b><br>${esc(s.condition)} · ${s.temp_c}°C<br>Rain: ${s.rain_mm} mm · Wind: ${s.wind_kmh} km/h<br>Wave: ${s.wave_m} m (${s.wave_period_s}s)`,
        {className: "prahari-tip", sticky: true}
      ).addTo(lLayers.wx);
    }
  }

  // Corridors / Bridges / Sea Lanes
  const blk = new Set(st.blocked);
  const allPts = [];
  for (const e of st.roads) {
    const a = nodes[e.a], b = nodes[e.b];
    if (!a || !b) continue;
    const pa = nodeLatLon(a, bbox), pb = nodeLatLon(b, bbox);
    const isB = blk.has(e.id);
    const isW = wiBlk.has(e.id);
    const isSea = e.id.startsWith("SEA-");
    const col = isB ? "#f43f5e" : (isW ? "#f59e0b" : (isSea ? "#38bdf8" : (e.bridge ? "#94a3b8" : (isLight ? "#64748b" : "#475569"))));
    const line = L.polyline([pa, pb], {
      color: col,
      weight: (isB || isW) ? 4 : (e.bridge ? 3.5 : 2.3),
      opacity: (isB || isW) ? 0.95 : (isSea ? 0.72 : 0.8),
      dashArray: (isB || isW) ? "7 5" : (isSea ? "4 6" : null)
    }).addTo(lLayers.roads);

    line.on("click", () => onRoadClick(e.id, isB));
    line.bindTooltip(
      `<b>${esc(e.id)} · ${esc(e.label)}</b><br>${esc(e.a)} ↔ ${esc(e.b)} · ${e.t} min<br>${isB ? "BLOCKED (click to open)" : (isW ? "WHAT-IF CUT" : "Open (click to cut)")}`,
      {className: "prahari-tip", sticky: true}
    );

    if (e.bridge || isB || isW) {
      const mid = [(pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2];
      L.tooltip({permanent: true, direction: "center", className: "prahari-road-lbl", interactive: false})
        .setLatLng(mid)
        .setContent(`${isB ? "✕ " : (isW ? "? " : "")}${esc(e.label)}`)
        .addTo(lLayers.roads);
    }
  }

  // Animated Shipment Flows
  const p = (wiOn && wiRes) ? wiRes : (st.pending_plan || st.active_plan);
  if (p && p.shipments) {
    const seen = {};
    for (const s of p.shipments) {
      const a = nodes[s.depot], b = nodes[s.zone];
      if (!a || !b) continue;
      const pa = nodeLatLon(a, bbox), pb = nodeLatLon(b, bbox);
      const k = s.depot + ">" + s.zone;
      const off = ((seen[k] || 0) - 1) * 0.14;
      seen[k] = (seen[k] || 0) + 1;
      L.polyline([[pa[0] + off, pa[1]], [pb[0] + off, pb[1]]], {
        color: RC[s.resource] || "#38bdf8",
        weight: Math.max(2, Math.min(4.5, s.qty / 140)),
        opacity: st.pending_plan || wiRes ? 0.78 : 0.92,
        className: "flow",
        interactive: false
      }).addTo(lLayers.flows);
    }
  }

  // Depots
  for (const [k, d] of Object.entries(st.depots)) {
    const ll = nodeLatLon(d, bbox);
    allPts.push(ll);
    const shortTag = k.replace("-DEP", "");
    const icon = L.divIcon({
      className: "",
      html: `<div class="prahari-depot-pin">${esc(shortTag)}</div>`,
      iconSize: [28, 28],
      iconAnchor: [14, 14]
    });
    L.marker(ll, {icon, zIndexOffset: 300})
      .bindTooltip(
        `<b>${esc(k)} · ${esc(d.name)}</b><br>Water: ${d.stock.water}<br>Medkit: ${d.stock.medkit}<br>Food: ${d.stock.food}`,
        {className: "prahari-tip"}
      )
      .addTo(lLayers.depots);
  }

  // Zones
  const bz = p ? p.stats.by_zone : {};
  for (const [k, z] of Object.entries(st.zones)) {
    const ll = nodeLatLon(z, bbox);
    allPts.push(ll);
    const col = sevCol(z.est_sev);
    const sh = bz[k] ? bz[k].pct_short : 0;
    const isSel = selZ === k;
    const shCol = sh > 45 ? "#f43f5e" : (sh > 25 ? "#d97706" : "#10b981");
    const shortHtml = p ? `<div class="prahari-pin-short" style="color:${shCol}">${sh}% short</div>` : "";
    const icon = L.divIcon({
      className: "",
      html: `<div class="prahari-zone-wrap">
        <div class="prahari-pin-lbl">${esc(z.name)}</div>
        <div class="prahari-zone-pin ${isSel ? "sel" : ""}" style="border-color:${col}">${esc(k)}</div>
        ${shortHtml}
      </div>`,
      iconSize: [120, 56],
      iconAnchor: [60, 28]
    });
    const mk = L.marker(ll, {icon, zIndexOffset: isSel ? 900 : 500}).addTo(lLayers.zones);
    mk.on("click", () => { selZ = (selZ === k ? null : k); drawZoneBar(cur); drawMap(cur); });
    mk.bindTooltip(
      `<b>${esc(k)} · ${esc(z.name)}</b><br>Severity: ${z.est_sev}/10 · Pop: ${z.pop}<br>Demand: ${z.est_demand.water}w / ${z.est_demand.medkit}m / ${z.est_demand.food}f` + (p ? `<br>Shortfall: ${sh}%` : ""),
      {className: "prahari-tip"}
    );
  }

  // Persistent smooth-moving Fleet markers
  const liveIds = new Set();
  for (const r of st.fleet.robots) {
    liveIds.add(r.id);
    const ll = (r.lat != null && r.lon != null) ? [Number(r.lat), Number(r.lon)] : xyToLatLon(r.x, r.y, bbox);
    const c = !r.alive ? "#f43f5e" : (r.status === "ESTOP" ? "#f59e0b" : (r.kind === "drone" ? "#38bdf8" : (r.kind === "boat" ? "#14b8a6" : "#84cc16")));
    const html = `<div class="prahari-bot-wrap">
      <div class="prahari-bot-lbl">${esc(r.id)}</div>
      ${botSvgHtml(r.kind, c, surCol)}
    </div>`;
    const tipHtml = `<b>${esc(r.id)}</b> (${esc(r.kind)})<br>Status: ${esc(r.status)}<br>Battery: ${r.bat}%<br>Task: ${esc(r.task_id || "idle")}`;
    const icon = L.divIcon({className: "", html, iconSize: [64, 34], iconAnchor: [32, 22]});
    if (lBotMarkers[r.id]) {
      lBotMarkers[r.id].setLatLng(ll).setIcon(icon).setTooltipContent(tipHtml);
    } else {
      lBotMarkers[r.id] = L.marker(ll, {icon, zIndexOffset: 750})
        .bindTooltip(tipHtml, {className: "prahari-tip"})
        .addTo(lLayers.bots);
    }
  }
  for (const id of Object.keys(lBotMarkers)) {
    if (!liveIds.has(id)) {
      lLayers.bots.removeLayer(lBotMarkers[id]);
      delete lBotMarkers[id];
    }
  }

  if (!lHasFit && allPts.length) {
    lmap.fitBounds(L.latLngBounds(allPts), {padding: [42, 42], maxZoom: 6});
    lHasFit = true;
  }
}

function el(tag, attrs, txt) {
  const n = document.createElement(tag);
  if (attrs) for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (txt != null) n.textContent = txt;
  return n;
}

function sel(tag, attrs, txt) {
  const n = document.createElementNS(NS, tag);
  if (attrs) for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (txt != null) n.textContent = txt;
  return n;
}

function runPreloader() {
  const pl = $("preloader"), sh = $("shell");
  if (!pl) { sh.classList.add("ready"); return; }
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
    pl.classList.add("done"); sh.classList.add("ready"); return;
  }
  setTimeout(() => {
    pl.classList.add("reveal");
    sh.classList.add("ready");
  }, 1450);
  setTimeout(() => pl.classList.add("done"), 2300);
}

function setTheme(t) {
  document.documentElement.setAttribute("data-theme", t);
  localStorage.setItem("prahari_theme", t);
  $("btnTheme").textContent = t === "light" ? "Dark" : "Light";
  if (cur) drawMap(cur);
}
setTheme(localStorage.getItem("prahari_theme") || "dark");
$("btnTheme").onclick = () => {
  setTheme(document.documentElement.getAttribute("data-theme") === "light" ? "dark" : "light");
};

document.addEventListener("pointerdown", e => {
  const b = e.target.closest("button");
  if (!b || b.disabled) return;
  const rc = b.getBoundingClientRect();
  const sz = Math.max(rc.width, rc.height);
  const sp = el("span", {class: "rpl"});
  sp.style.width = sp.style.height = sz + "px";
  sp.style.left = (e.clientX - rc.left - sz / 2) + "px";
  sp.style.top = (e.clientY - rc.top - sz / 2) + "px";
  b.appendChild(sp);
  setTimeout(() => sp.remove(), 500);
});

function toast(msg, kind = "") {
  const t = el("div", {class: "toast " + kind}, msg);
  $("toasts").appendChild(t);
  setTimeout(() => t.remove(), 3200);
}

async function api(path, method = "GET", body = null) {
  const opt = {method, headers: {"Content-Type": "application/json"}};
  if (body) opt.body = JSON.stringify(body);
  const r = await fetch(path, opt);
  if (!r.ok) {
    let e = "";
    try { e = (await r.json()).detail || r.statusText; } catch { e = r.statusText; }
    toast(`${path}: ${e}`, "bad");
    throw new Error(e);
  }
  return r.json();
}

function themeVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function sevCol(s) {
  if (s >= 8) return "#f43f5e";
  if (s >= 6) return "#f59e0b";
  return "#14b8a6";
}

function showTip(e, html) {
  const tip = $("tip");
  tip.innerHTML = html;
  tip.classList.remove("hidden");
  const rc = $("map").getBoundingClientRect();
  let x = e.clientX - rc.left + 12, y = e.clientY - rc.top + 12;
  if (x + 210 > rc.width) x -= 220;
  if (y + 80 > rc.height) y -= 75;
  tip.style.left = x + "px";
  tip.style.top = y + "px";
}

function hideTip() { $("tip").classList.add("hidden"); }

async function runWhatIf() {
  if (!wiOn || !wiBlk.size) { wiRes = null; drawWiBar(); return; }
  wiRes = await api("/whatif", "POST", {block: [...wiBlk]});
  drawWiBar();
  if (cur) drawMap(cur);
}

function drawWiBar() {
  const bar = $("wiBar");
  if (!wiOn) { bar.classList.add("hidden"); return; }
  bar.classList.remove("hidden");
  bar.innerHTML = "";
  if (!wiBlk.size) {
    bar.appendChild(el("span", null, "What-If preview active — click any open road/bridge to simulate cutting it."));
    return;
  }
  const dw = wiRes ? wiRes.delta_worst : 0;
  const df = wiRes ? wiRes.delta_fill : 0;
  const info = el("span", null,
    `Simulating cuts: ${[...wiBlk].join(", ")}` +
    (wiRes ? ` · Worst ${dw >= 0 ? "+" : ""}${dw}% · Fill ${df >= 0 ? "+" : ""}${df}% · ${wiRes.diff.total} route change(s)` : "")
  );
  const acts = el("div", {style: "display:flex;gap:5px"});
  const ap = el("button", {class: "mini pri"}, "Apply to Live");
  ap.onclick = async () => {
    for (const id of [...wiBlk]) await api(`/roads/${id}/toggle`, "POST");
    wiBlk.clear(); wiRes = null; wiOn = false;
    $("btnWhatIfMode").textContent = "What-If: OFF";
    drawWiBar();
    toast("Simulated cuts applied to live plan", "warn");
  };
  const dc = el("button", {class: "mini ghost"}, "Discard");
  dc.onclick = () => { wiBlk.clear(); wiRes = null; drawWiBar(); if (cur) drawMap(cur); };
  acts.append(ap, dc);
  bar.append(info, acts);
}

async function onRoadClick(id, isBlk) {
  if (wiOn) {
    if (isBlk) { toast(`${id} is already blocked live`, "warn"); return; }
    if (wiBlk.has(id)) wiBlk.delete(id); else wiBlk.add(id);
    await runWhatIf();
    return;
  }
  const r = await api(`/roads/${id}/toggle`, "POST");
  toast(`${id} ${r.blocked ? "blocked" : "reopened"} · ${r.plan_id} (${r.diff.total} changes)`, r.blocked ? "warn" : "ok");
  refreshState();
}

function drawZoneBar(st) {
  const zb = $("zoneBar");
  if (!selZ || !st.zones[selZ]) { zb.classList.add("hidden"); return; }
  const z = st.zones[selZ];
  const p = st.pending_plan || st.active_plan;
  const bz = p && p.stats.by_zone[selZ];
  zb.classList.remove("hidden");
  zb.innerHTML = "";
  const left = el("div");
  left.append(
    el("b", null, `${selZ} · ${z.name}`),
    el("span", {class: "zmeta"}, `Severity ${z.est_sev} · Pop ${z.pop} · Demand ${z.est_demand.water}w/${z.est_demand.medkit}m/${z.est_demand.food}f` + (bz ? ` · Short ${bz.pct_short}%` : ""))
  );
  const right = el("div", {style: "display:flex;gap:5px"});
  const rsc = el("button", {class: "mini ok"}, "Dispatch Rescue Boat");
  rsc.onclick = async () => {
    const t = await api("/fleet/rescue", "POST", {zone: selZ, note: `Commander rescue dispatch to ${z.name}`});
    toast(`Rescue ${t.id} assigned to ${t.bot_id || "queue"} (${selZ})`, "ok");
    refreshState();
  };
  const cls = el("button", {class: "mini ghost"}, "Close");
  cls.onclick = () => { selZ = null; drawZoneBar(cur); drawMap(cur); };
  right.append(rsc, cls);
  zb.append(left, right);
}

function drawMap(st) {
  drawRoadBar(st);
  if (lmap) {
    drawLiveMap(st);
    return;
  }
  drawMapSvg(st);
}

function drawMapSvg(st) {
  const svg = $("map");
  svg.innerHTML = "";
  const isLight = document.documentElement.getAttribute("data-theme") === "light";
  const gridCol = themeVar("--grid") || "#131d28";
  const surCol = themeVar("--sur") || "#141c25";
  const txtCol = themeVar("--txt") || "#e8eef5";
  const mutCol = themeVar("--mut") || "#8fa2b7";

  for (let x = 100; x < 1000; x += 100) {
    svg.appendChild(sel("line", {x1: x, y1: 0, x2: x, y2: 620, stroke: gridCol, "stroke-width": 1}));
  }
  for (let y = 100; y < 620; y += 100) {
    svg.appendChild(sel("line", {x1: 0, y1: y, x2: 1000, y2: y, stroke: gridCol, "stroke-width": 1}));
  }

  svg.appendChild(sel("path", {
    d: "M 490 -10 C 560 90, 560 170, 520 260 C 480 350, 620 430, 580 630",
    fill: "none", stroke: isLight ? "rgba(2,132,199,0.16)" : "rgba(20,184,166,0.14)", "stroke-width": 52, "stroke-linecap": "round"
  }));
  svg.appendChild(sel("path", {
    d: "M 490 -10 C 560 90, 560 170, 520 260 C 480 350, 620 430, 580 630",
    fill: "none", stroke: isLight ? "rgba(2,132,199,0.34)" : "rgba(56,189,248,0.28)", "stroke-width": 2, "stroke-dasharray": "10 10"
  }));

  const nodes = {};
  for (const [k, v] of Object.entries(st.depots)) nodes[k] = v;
  for (const [k, v] of Object.entries(st.zones)) nodes[k] = v;

  const g = st.geofence;
  svg.appendChild(sel("rect", {
    x: g.x, y: g.y, width: g.w, height: g.h, rx: 14,
    fill: "none", stroke: isLight ? "#b8c7d8" : "#253445", "stroke-dasharray": "6 6", "stroke-width": 1.3
  }));

  const blk = new Set(st.blocked);
  for (const e of st.roads) {
    const a = nodes[e.a], b = nodes[e.b];
    if (!a || !b) continue;
    const isB = blk.has(e.id);
    const isW = wiBlk.has(e.id);
    const stroke = isB ? "#f43f5e" : (isW ? "#f59e0b" : (e.bridge ? (isLight ? "#64748b" : "#64748b") : (isLight ? "#94a3b8" : "#2f3f54")));
    const ln = sel("line", {
      x1: a.x, y1: a.y, x2: b.x, y2: b.y,
      stroke, "stroke-width": (isB || isW) ? 4 : (e.bridge ? 3.5 : 2.5),
      "stroke-dasharray": (isB || isW) ? "7 5" : "",
      style: "cursor:pointer"
    });
    const hit = sel("line", {x1: a.x, y1: a.y, x2: b.x, y2: b.y, stroke: "transparent", "stroke-width": 14, style: "cursor:pointer"});
    hit.addEventListener("click", () => onRoadClick(e.id, isB));
    hit.addEventListener("mousemove", ev => showTip(ev, `<b>${e.id} · ${e.label}</b><br>${e.a} ↔ ${e.b} · ${e.t} min<br>${isB ? "BLOCKED (click to open)" : (isW ? "WHAT-IF CUT" : "Open (click to cut)")}`));
    hit.addEventListener("mouseleave", hideTip);
    svg.append(ln, hit);

    if (e.bridge || isB || isW) {
      const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
      svg.appendChild(sel("text", {
        x: mx, y: my - 7, fill: isB ? "#f43f5e" : (isW ? "#d97706" : mutCol),
        "font-size": 10, "font-family": "ui-monospace,monospace", "text-anchor": "middle", "pointer-events": "none"
      }, (isB ? "✕ " : (isW ? "? " : "")) + e.label));
    }
  }

  const p = (wiOn && wiRes) ? wiRes : (st.pending_plan || st.active_plan);
  if (p && p.shipments) {
    const seen = {};
    for (const s of p.shipments) {
      const a = nodes[s.depot], b = nodes[s.zone];
      if (!a || !b) continue;
      const k = s.depot + ">" + s.zone;
      const off = ((seen[k] || 0) - 1) * 5;
      seen[k] = (seen[k] || 0) + 1;
      svg.appendChild(sel("line", {
        x1: a.x, y1: a.y + off, x2: b.x, y2: b.y + off,
        stroke: RC[s.resource] || "#38bdf8",
        "stroke-width": Math.max(1.5, Math.min(4.2, s.qty / 140)),
        opacity: st.pending_plan || wiRes ? 0.72 : 0.9,
        class: "flow", "pointer-events": "none"
      }));
    }
  }

  for (const [k, d] of Object.entries(st.depots)) {
    const gN = sel("g", {style: "cursor:pointer"});
    gN.appendChild(sel("rect", {x: d.x - 18, y: d.y - 18, width: 36, height: 36, rx: 7, fill: isLight ? "#e6fffa" : "#102829", stroke: "#14b8a6", "stroke-width": 2.2}));
    gN.appendChild(sel("text", {x: d.x, y: d.y + 4, fill: isLight ? "#0f766e" : "#ccfbf1", "font-size": 12, "font-weight": 700, "font-family": "ui-monospace,monospace", "text-anchor": "middle"}, k));
    gN.appendChild(sel("text", {x: d.x, y: d.y + 32, fill: mutCol, "font-size": 10, "font-weight": 500, "text-anchor": "middle"}, d.name));
    gN.addEventListener("mousemove", ev => showTip(ev, `<b>${k} · ${d.name}</b><br>Water: ${d.stock.water}<br>Medkit: ${d.stock.medkit}<br>Food: ${d.stock.food}`));
    gN.addEventListener("mouseleave", hideTip);
    svg.appendChild(gN);
  }

  const bz = p ? p.stats.by_zone : {};
  for (const [k, z] of Object.entries(st.zones)) {
    const col = sevCol(z.est_sev);
    const sh = bz[k] ? bz[k].pct_short : 0;
    const isSel = selZ === k;
    const gZ = sel("g", {style: "cursor:pointer"});
    if (isSel) {
      gZ.appendChild(sel("circle", {cx: z.x, cy: z.y, r: 30, fill: "none", stroke: "#14b8a6", "stroke-width": 2, "stroke-dasharray": "4 3"}));
    }
    gZ.appendChild(sel("circle", {cx: z.x, cy: z.y, r: 23, fill: surCol, stroke: col, "stroke-width": 3}));
    gZ.appendChild(sel("text", {x: z.x, y: z.y + 4, fill: txtCol, "font-size": 12, "font-weight": 700, "font-family": "ui-monospace,monospace", "text-anchor": "middle"}, k));
    gZ.appendChild(sel("text", {x: z.x, y: z.y - 29, fill: txtCol, "font-size": 11, "font-weight": 600, "text-anchor": "middle"}, z.name));
    if (p) {
      gZ.appendChild(sel("text", {
        x: z.x, y: z.y + 37, fill: sh > 45 ? "#f43f5e" : (sh > 25 ? "#d97706" : "#10b981"),
        "font-size": 10, "font-weight": 600, "font-family": "ui-monospace,monospace", "text-anchor": "middle"
      }, `${sh}% short`));
    }
    gZ.addEventListener("click", () => { selZ = (selZ === k ? null : k); drawZoneBar(cur); drawMap(cur); });
    gZ.addEventListener("mousemove", ev => showTip(ev, `<b>${k} · ${z.name}</b><br>Severity: ${z.est_sev}/10 · Pop: ${z.pop}<br>Demand: ${z.est_demand.water}w / ${z.est_demand.medkit}m / ${z.est_demand.food}f` + (p ? `<br>Shortfall: ${sh}%` : "")));
    gZ.addEventListener("mouseleave", hideTip);
    svg.appendChild(gZ);
  }

  for (const r of st.fleet.robots) {
    const c = !r.alive ? "#f43f5e" : (r.status === "ESTOP" ? "#f59e0b" : (r.kind === "drone" ? "#38bdf8" : (r.kind === "boat" ? "#14b8a6" : "#84cc16")));
    const gR = sel("g", {style: "cursor:pointer"});
    if (r.kind === "drone") {
      gR.appendChild(sel("polygon", {points: `${r.x},${r.y-10} ${r.x-9},${r.y+7} ${r.x+9},${r.y+7}`, fill: c, stroke: surCol, "stroke-width": 1.6}));
    } else if (r.kind === "boat") {
      gR.appendChild(sel("polygon", {points: `${r.x},${r.y-10} ${r.x+10},${r.y} ${r.x},${r.y+10} ${r.x-10},${r.y}`, fill: c, stroke: surCol, "stroke-width": 1.6}));
    } else {
      gR.appendChild(sel("rect", {x: r.x - 8, y: r.y - 8, width: 16, height: 16, rx: 3, fill: c, stroke: surCol, "stroke-width": 1.6}));
    }
    gR.appendChild(sel("text", {x: r.x, y: r.y - 13, fill: txtCol, "font-size": 9, "font-weight": 700, "font-family": "ui-monospace,monospace", "text-anchor": "middle"}, r.id));
    gR.addEventListener("mousemove", ev => showTip(ev, `<b>${r.id}</b> (${r.kind})<br>Status: ${r.status}<br>Battery: ${r.bat}%<br>Task: ${r.task_id || "idle"}`));
    gR.addEventListener("mouseleave", hideTip);
    svg.appendChild(gR);
  }
}

function renderIncidents(st) {
  const il = $("incList");
  il.innerHTML = "";
  const list = [...st.incidents].reverse().filter(a => incF === "all" || a.status === incF);
  $("bInc").textContent = st.incidents.length;
  if (!list.length) {
    il.appendChild(el("div", {class: "empty"}, st.incidents.length ? `No ${incF} incidents.` : "No reports yet. Click 'Load CAP Wave' to start."));
    return;
  }
  for (const inc of list) {
    const d = el("div", {class: "inc " + inc.status});
    const top = el("div", {class: "itop"});
    top.append(
      el("b", null, `${inc.incident_id} · ${inc.zone}`),
      el("span", {class: "badge " + (inc.status === "verified" ? "ok" : (inc.status === "flagged" ? "bad" : "warn"))}, inc.status)
    );
    d.appendChild(top);
    d.appendChild(el("div", {class: "iraw"}, inc.raw));
    const meta = el("div", {class: "imeta"});
    const l = el("span", null, `${inc.type} · S${inc.severity} · ${Math.round(inc.confidence * 100)}% · ~${inc.people_affected.estimate} ppl`);
    for (const f of inc.flags || []) l.appendChild(el("span", {class: "fl"}, f));
    meta.appendChild(l);
    d.appendChild(meta);

    if (inc.status !== "verified") {
      const act = el("div", {class: "iact"});
      const vb = el("button", {class: "mini ok"}, "Verify");
      vb.onclick = async () => { await api(`/incidents/${inc.incident_id}/verify`, "POST", {}); toast(`${inc.incident_id} verified & re-planned`, "ok"); refreshState(); };
      const db = el("button", {class: "mini ghost"}, "Dismiss");
      db.onclick = async () => { await api(`/incidents/${inc.incident_id}/dismiss`, "POST", {}); toast(`${inc.incident_id} dismissed`, "warn"); refreshState(); };
      act.append(vb, db);
      d.appendChild(act);
    }
    il.appendChild(d);
  }
}

function render(st) {
  cur = st;
  const p = st.pending_plan || st.active_plan;

  $("btnMode").textContent = st.offline ? "Rules (Offline)" : "LLM (Cloud)";
  $("btnLink").textContent = st.fleet.link_ok ? "Link OK" : "Link LOST";
  const es = $("btnEstop");
  es.classList.toggle("armed", st.fleet.estop);
  es.textContent = st.fleet.estop ? "CLEAR E-STOP" : "E-STOP";

  const unv = st.incidents.filter(a => a.status === "unverified").length;
  const flg = st.incidents.filter(a => a.status === "flagged").length;
  $("kInc").textContent = st.incidents.length;
  $("kIncSub").textContent = `${unv} unverified · ${flg} flagged · ${st.dups_dropped} dups`;
  $("kFill").textContent = p ? `${p.stats.fill_rate}%` : "—";
  $("kFillSub").textContent = p ? `${p.id} (${p.status})` : "no active plan";
  $("kWorst").textContent = p ? `${p.stats.worst_overall}%` : "—";
  $("kWorstSub").textContent = p ? `W:${p.stats.worst.water}% M:${p.stats.worst.medkit}% F:${p.stats.worst.food}%` : "fairness bound";
  $("kBlk").textContent = `${st.blocked.length}/${st.roads.length}`;
  $("kBlkSub").textContent = st.blocked.length ? st.blocked.join(", ") : "all roads open";
  const alive = st.fleet.robots.filter(b => b.alive).length;
  const openT = st.fleet.tasks.filter(t => t.state === "ACTIVE" || t.state === "PENDING").length;
  $("kFleet").textContent = `${alive}/${st.fleet.robots.length}`;
  $("kFleetSub").textContent = `${openT} active task(s)`;
  $("kMs").textContent = p ? `${p.solve_ms}ms` : "—";
  $("kSolver").textContent = p ? p.solver : "waiting";

  renderIncidents(st);

  const al = $("auditList");
  al.innerHTML = "";
  if (!st.audit.length) al.appendChild(el("div", {class: "empty"}, "No audit events yet."));
  for (const r of st.audit) {
    const row = el("div", {class: "au"});
    row.append(el("b", null, r.action), el("span", null, ` · ${r.actor}`), el("div", null, r.detail));
    al.appendChild(row);
  }

  drawMap(st);
  drawZoneBar(st);
  drawWiBar();

  $("fleetMeta").textContent = `${alive}/${st.fleet.robots.length} online · ${openT} open`;
  const fg = $("fleetGrid");
  fg.innerHTML = "";
  for (const b of st.fleet.robots) {
    const c = el("div", {class: "bot" + (b.alive ? "" : " dead")});
    const h = el("div", {class: "bh"});
    h.append(el("b", null, b.id), el("span", {class: "st"}, b.status));
    const bar = el("div", {class: "bb"});
    const fi = el("i");
    fi.style.width = b.bat + "%";
    fi.style.background = b.bat < 25 ? "#f43f5e" : (b.bat < 50 ? "#f59e0b" : "#10b981");
    bar.appendChild(fi);
    const bm = el("div", {class: "bm"});
    bm.append(el("span", null, `${b.kind} · ${b.bat}%`), el("span", null, b.task_id || "idle"));
    const btn = el("button", {class: "mini ghost"}, b.alive ? "Kill" : "Revive");
    btn.onclick = async () => {
      await api(`/fleet/${b.id}/${b.alive ? "kill" : "revive"}`, "POST");
      toast(`${b.id} ${b.alive ? "offline — re-auctioning task" : "back online"}`, b.alive ? "warn" : "ok");
      refreshState();
    };
    c.append(h, bar, bm, btn);
    fg.appendChild(c);
  }
  const ev = $("evLog");
  ev.innerHTML = "";
  for (const x of [...st.fleet.events].reverse()) ev.appendChild(el("div", null, x.msg));

  $("btnApprove").disabled = !st.pending_plan;
  $("btnReject").disabled = !st.pending_plan;
  if (!p) {
    $("planHdr").textContent = "No plan yet";
    $("planMeta").textContent = "Load CAP wave or click Re-plan";
    $("planBadge").className = "badge mut";
    $("planBadge").textContent = "—";
    $("planChk").classList.add("hidden");
    $("diffBox").innerHTML = `<div class="empty">No shipments planned.</div>`;
    $("shortBox").innerHTML = `<div class="empty">No shortfall data yet.</div>`;
    $("bDiff").textContent = "0";
  } else {
    $("planHdr").textContent = p.id;
    $("planMeta").textContent = `${p.trigger} · ${p.solve_ms}ms · ${p.shipments.length} routes`;
    const pb = $("planBadge");
    pb.textContent = p.status;
    pb.className = "badge " + (p.status === "approved" ? "ok" : (p.status === "rejected" ? "bad" : "warn"));
    const chk = $("planChk");
    chk.classList.remove("hidden");
    chk.className = "chkbox " + (p.check.ok ? "ok" : "bad");
    chk.textContent = (p.check.ok ? "Safety verified" : "Safety failed: " + p.check.errors.join("; "))
      + (p.check.warnings.length ? " · " + p.check.warnings.join(" · ") : "");

    const df = p.diff || {added: [], removed: [], changed: [], total: 0};
    $("bDiff").textContent = df.total;
    const db = $("diffBox");
    db.innerHTML = "";
    if (!df.total) {
      db.appendChild(el("div", {class: "empty"}, "No route changes from previous plan."));
    } else {
      for (const x of df.added) db.appendChild(el("div", {class: "drow dadd"}, `+ ${x.depot}→${x.zone} ${x.resource}: ${x.to}`));
      for (const x of df.changed) db.appendChild(el("div", {class: "drow dchg"}, `~ ${x.depot}→${x.zone} ${x.resource}: ${x.from}→${x.to}`));
      for (const x of df.removed) db.appendChild(el("div", {class: "drow ddel"}, `− ${x.depot}→${x.zone} ${x.resource}: ${x.from}`));
    }

    const sb = $("shortBox");
    sb.innerHTML = "";
    for (const [z, row] of Object.entries(p.stats.by_zone)) {
      const zc = el("div", {class: "zcard"});
      const zh = el("div", {class: "zh"});
      zh.append(el("b", null, `${z} · ${st.zones[z].name} (S${row.severity})`), el("span", {class: "mono"}, `${row.pct_short}% short`));
      zc.appendChild(zh);
      for (const [rn, rv] of Object.entries(row.resources)) {
        const rb = el("div", {class: "rbar"});
        const m = el("div", {class: "meter"});
        const fi = el("i");
        fi.style.width = Math.min(100, rv.pct) + "%";
        fi.style.background = rv.pct > 45 ? "#f43f5e" : (rv.pct > 25 ? "#f59e0b" : RC[rn]);
        m.appendChild(fi);
        rb.append(el("span", null, rn), m, el("span", {class: "mono", style: "text-align:right;font-size:10px"}, `${rv.sent}/${rv.need}`));
        zc.appendChild(rb);
      }
      sb.appendChild(zc);
    }
  }

  const hb = $("histBox");
  hb.innerHTML = "";
  for (const h of st.plan_history || []) {
    const r = el("div", {class: "hrow"});
    r.append(el("span", null, `${h.id} · ${h.status}`), el("span", null, `worst ${h.worst}% · ${h.ms}ms`));
    hb.appendChild(r);
  }

  if (!sevDirty && document.activeElement.tagName !== "INPUT") {
    $("inLam").value = st.policy.fairness;
    $("lamVal").textContent = st.policy.fairness;
    $("vw").value = st.policy.value.water;
    $("vm").value = st.policy.value.medkit;
    $("vf").value = st.policy.value.food;
    const sl = $("sevList");
    sl.innerHTML = "";
    for (const [z, zv] of Object.entries(st.zones)) {
      const row = el("div", {class: "sev-row"});
      const inp = el("input", {type: "range", min: 1, max: 10, value: zv.severity, "data-z": z});
      const out = el("b", {class: "mono"}, String(zv.severity));
      inp.oninput = () => { sevDirty = true; out.textContent = inp.value; };
      row.append(el("span", null, `${z} ${zv.name}`), inp, out);
      sl.appendChild(row);
    }
  }
}

function renderBench(r) {
  const bx = $("benchBox");
  bx.innerHTML = "";
  const ms = r.methods;
  const cols = {prahari: "#10b981", greedy: "#f59e0b", fcfs: "#f43f5e"};

  const g1 = el("div", {class: "bgrp"});
  g1.appendChild(el("h4", null, "Worst-Zone Shortfall % (lower = fairer)"));
  for (const k of ["prahari", "greedy", "fcfs"]) {
    const v = ms[k];
    const row = el("div", {class: "bbar"});
    const trk = el("div", {class: "trk"});
    const fi = el("i"); fi.style.width = v.worst_pct_mean + "%"; fi.style.background = cols[k];
    trk.appendChild(fi);
    row.append(el("span", null, k.toUpperCase()), trk, el("span", {class: "mono"}, `${v.worst_pct_mean}%`));
    g1.appendChild(row);
  }

  const g2 = el("div", {class: "bgrp"});
  g2.appendChild(el("h4", null, "Weighted Unmet Demand (mean)"));
  const maxW = Math.max(ms.prahari.weighted_unmet_mean, ms.greedy.weighted_unmet_mean, ms.fcfs.weighted_unmet_mean, 1);
  for (const k of ["prahari", "greedy", "fcfs"]) {
    const v = ms[k];
    const row = el("div", {class: "bbar"});
    const trk = el("div", {class: "trk"});
    const fi = el("i"); fi.style.width = (100 * v.weighted_unmet_mean / maxW) + "%"; fi.style.background = cols[k];
    trk.appendChild(fi);
    row.append(el("span", null, k.toUpperCase()), trk, el("span", {class: "mono"}, `${Math.round(v.weighted_unmet_mean)}`));
    g2.appendChild(row);
  }

  const dw = (ms.greedy.worst_pct_mean - ms.prahari.worst_pct_mean).toFixed(1);
  const ins = el("div", {class: "binsight"},
    `Across ${r.seeds} seeded disasters, PRAHARI cuts worst-zone shortfall by ${dw} pts vs Greedy (${ms.prahari.worst_pct_mean}% vs ${ms.greedy.worst_pct_mean}%), preventing starvation in low-severity zones. Avg solve: ${ms.prahari.solve_ms_mean} ms.`
  );
  bx.append(g1, g2, ins);
}

document.querySelectorAll(".tabs").forEach(grp => {
  grp.querySelectorAll(".tab").forEach(btn => {
    btn.onclick = () => {
      grp.querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      grp.parentElement.querySelectorAll(".tview").forEach(v => v.classList.remove("active"));
      $(btn.dataset.t).classList.add("active");
    };
  });
});

$("incFilter").querySelectorAll(".fchip").forEach(b => {
  b.onclick = () => {
    incF = b.dataset.f;
    $("incFilter").querySelectorAll(".fchip").forEach(x => x.classList.remove("active"));
    b.classList.add("active");
    if (cur) renderIncidents(cur);
  };
});
document.querySelectorAll(".qchips button").forEach(b => {
  b.onclick = () => { $("repKind").value = b.dataset.k; $("repTxt").value = b.dataset.s; $("repTxt").focus(); };
});
document.querySelectorAll(".presets button").forEach(b => {
  b.onclick = () => { sevDirty = true; $("inLam").value = b.dataset.lam; $("lamVal").textContent = b.dataset.lam; };
});

$("repForm").onsubmit = async e => {
  e.preventDefault();
  const txt = $("repTxt").value.trim();
  if (!txt) return;
  const r = await api("/reports", "POST", {text: txt, kind: $("repKind").value});
  $("repTxt").value = "";
  toast(r.dups ? "Duplicate report dropped" : `Report ingested → ${r.plan_id}`, r.dups ? "warn" : "ok");
  refreshState();
};
$("btnMode").onclick = async () => {
  if (!cur) return;
  const r = await api("/mode", "POST", {offline: !cur.offline});
  toast(`Extractor set to ${r.offline ? "offline rules" : "cloud LLM"}`, "ok");
  refreshState();
};
$("btnLink").onclick = async () => {
  if (!cur) return;
  const r = await api("/mode", "POST", {offline: cur.offline, link_ok: !cur.fleet.link_ok});
  toast(`Operator link ${r.link_ok ? "restored" : "lost — fleet returning home"}`, r.link_ok ? "ok" : "warn");
  refreshState();
};
$("btnSeed").onclick = async () => {
  const r = await api("/sim/seed", "POST");
  toast(`CAP wave loaded: ${r.added} new, ${r.dups} dup · ${r.plan_id}`, "ok");
  refreshState();
};
$("btnPlan").onclick = async () => {
  const p = await api("/plans", "POST");
  toast(`Generated ${p.id} in ${p.solve_ms}ms`, "ok");
  refreshState();
};
$("btnReset").onclick = async () => {
  await api("/sim/reset", "POST");
  selZ = null; wiBlk.clear(); wiRes = null; wiOn = false; sevDirty = false;
  $("btnWhatIfMode").textContent = "What-If: OFF";
  toast("Scenario reset", "warn");
  refreshState();
};
$("btnEstop").onclick = async () => {
  if (!cur) return;
  const r = await api("/fleet/estop", "POST", {on: !cur.fleet.estop});
  toast(r.estop ? "EMERGENCY STOP ENGAGED" : "Emergency stop cleared", r.estop ? "bad" : "ok");
  refreshState();
};
$("btnWhatIfMode").onclick = () => {
  wiOn = !wiOn;
  if (!wiOn) { wiBlk.clear(); wiRes = null; }
  $("btnWhatIfMode").textContent = wiOn ? "What-If: ON" : "What-If: OFF";
  drawWiBar();
  if (cur) drawMap(cur);
};
$("btnExport").onclick = async () => {
  const data = await api("/export");
  const blob = new Blob([JSON.stringify(data, null, 2)], {type: "application/json"});
  const a = el("a", {href: URL.createObjectURL(blob), download: `prahari-export-${Date.now()}.json`});
  a.click();
  toast("Exported plan & audit JSON", "ok");
};
$("btnApprove").onclick = async () => {
  if (!cur || !cur.pending_plan) return;
  const p = await api(`/plans/${cur.pending_plan.id}/approve`, "POST", {role: "commander", actor: "NDMA-IC-01"});
  toast(`Approved ${p.id} — dispatched to fleet`, "ok");
  refreshState();
};
$("btnReject").onclick = async () => {
  if (!cur || !cur.pending_plan) return;
  const s = $("rejReason").value.trim() || "operator override";
  const p = await api(`/plans/${cur.pending_plan.id}/reject`, "POST", {reason: s, role: "commander", actor: "NDMA-IC-01"});
  $("rejReason").value = "";
  toast(`Rejected ${p.id}: ${s}`, "warn");
  refreshState();
};
$("inLam").oninput = () => { sevDirty = true; $("lamVal").textContent = $("inLam").value; };
$("btnPol").onclick = async () => {
  const severity = {};
  document.querySelectorAll("#sevList input").forEach(inp => { severity[inp.dataset.z] = +inp.value; });
  const r = await api("/policy", "POST", {
    fairness: +$("inLam").value,
    value: {water: +$("vw").value, medkit: +$("vm").value, food: +$("vf").value},
    severity
  });
  sevDirty = false;
  toast(`Policy applied → ${r.plan_id}`, "ok");
  refreshState();
};
$("btnBench").onclick = async () => {
  const n = +$("benchSeeds").value;
  $("benchBox").innerHTML = `<div class="empty">Running ${n} seeded scenarios…</div>`;
  renderBench(await api(`/metrics?fresh=1&seeds=${n}`));
};

function setConn(ok, label) {
  $("conn").className = "conn " + (ok ? "on" : "off");
  $("conn").querySelector("span").textContent = label;
}

function refreshState() {
  api("/state").then(render).catch(() => {});
}

function startPolling() {
  if (pollT) return;
  setConn(true, "Live");
  pollT = setInterval(refreshState, 1800);
}

function connect() {
  if (location.hostname.endsWith(".vercel.app")) {
    startPolling();
    return;
  }
  const proto = location.protocol === "https:" ? "wss" : "ws";
  try {
    ws = new WebSocket(`${proto}://${location.host}/stream`);
  } catch {
    startPolling();
    return;
  }
  ws.onopen = () => {
    wsFails = 0;
    if (pollT) { clearInterval(pollT); pollT = null; }
    setConn(true, "Live");
  };
  ws.onmessage = e => render(JSON.parse(e.data));
  ws.onclose = () => {
    wsFails++;
    if (wsFails >= 2) {
      startPolling();
    } else {
      setConn(false, "Retry");
      setTimeout(connect, 1200);
    }
  };
}

const TOUR_KEY = "prahari_tour_done";
const TOUR_STEPS = [
  {
    sel: null,
    logo: true,
    title: "Welcome to PRAHARI",
    body: "An AI-assisted urban flood control room. It fuses noisy reports, computes fair rationing plans, and dispatches robots — always with a human in command.",
    tags: [["Sense", "t-lav"], ["Optimize", "t-ora"], ["Approve & Act", "t-spr"]],
    next: "Start Quick Tour"
  },
  {
    sel: "main > aside.panel:first-of-type",
    tab: "tabInc",
    title: "Report Intake & Rumor Control",
    body: "Submit English, Hindi, Hinglish, or sensor readings — or click the quick chips. Duplicates drop automatically, prompt-injection rumors get flagged, and you can Verify or Dismiss items manually.",
    tags: [["Hindi / English", "t-lav"], ["Dedup", "t-ora"], ["Verify / Dismiss", "t-spr"]]
  },
  {
    sel: ".map-card",
    title: "Live Map & What-If Preview",
    body: "Explore real geography across India, Mumbai, Chennai, and the Bay of Bengal with live weather & sea-wave feeds. Click any corridor or bridge to cut/reopen it, or toggle What-If to preview cuts safely first.",
    tags: [["Live Map", "t-ora"], ["Rescue boat", "t-spr"], ["What-If mode", "t-lav"]]
  },
  {
    sel: ".fleet-card",
    title: "Robot Fleet & Task Auction",
    body: "Five Indian agency units (GARUDA UAVs, VAJRA ground units, SAGAR rescue boat) bid on tasks by travel time, battery, and capability. Kill a unit to watch its task re-auction immediately.",
    tags: [["5 units", "t-lav"], ["Auto re-auction", "t-ora"], ["Battery handoff", "t-spr"]]
  },
  {
    sel: "main > aside.panel:last-of-type",
    tab: "tabPlan",
    title: "Approve Plans, Policy & Benchmarks",
    body: "Review safety checks and the exact route diff before approving or rejecting. Tune fairness λ and zone severities in Policy, or compare PRAHARI vs Greedy vs FCFS in Bench.",
    tags: [["Safety Gate", "t-spr"], ["Fairness λ", "t-lav"], ["30-seed Bench", "t-ora"]]
  },
  {
    sel: ".hbar",
    title: "Ready for Your First Flood Wave",
    body: "Click Load CAP Wave to populate realistic alerts, test Offline / Link LOST modes, switch Light or Dark theme, and remember E-STOP always overrides every robot. Reopen this tour anytime via Guide.",
    tags: [["Load CAP Wave", "t-ora"], ["Guide", "t-lav"], ["E-STOP", "t-spr"]],
    next: "Load Demo & Start",
    finishSeed: true
  }
];
let tourIdx = 0;

function pickTab(tid) {
  const btn = document.querySelector(`.tab[data-t="${tid}"]`);
  if (btn) btn.click();
}

function posTour(target) {
  const card = $("tourCard"), spot = $("tourSpot"), wrap = $("tour");
  const vw = window.innerWidth, vh = window.innerHeight;
  const cw = Math.min(360, vw - 24);
  const ch = card.offsetHeight || 280;
  if (!target) {
    wrap.classList.remove("has-spot");
    spot.classList.add("hidden");
    card.style.left = Math.max(12, (vw - cw) / 2) + "px";
    card.style.top = Math.max(12, (vh - ch) / 2) + "px";
    return;
  }
  const r = target.getBoundingClientRect();
  const pad = 6;
  wrap.classList.add("has-spot");
  spot.classList.remove("hidden");
  spot.style.left = Math.max(2, r.left - pad) + "px";
  spot.style.top = Math.max(2, r.top - pad) + "px";
  spot.style.width = Math.min(vw - 4, r.width + pad * 2) + "px";
  spot.style.height = Math.min(vh - 4, r.height + pad * 2) + "px";

  let x = r.right + 16;
  let y = r.top;
  if (x + cw > vw - 12) x = r.left - cw - 16;
  if (x < 12) {
    x = Math.max(12, Math.min(vw - cw - 12, r.left + (r.width - cw) / 2));
    y = (r.bottom + 14 + ch < vh - 12) ? r.bottom + 14 : Math.max(12, r.top - ch - 14);
  }
  y = Math.max(12, Math.min(vh - ch - 12, y));
  card.style.left = x + "px";
  card.style.top = y + "px";
}

function showTourStep(i) {
  tourIdx = Math.max(0, Math.min(TOUR_STEPS.length - 1, i));
  const st = TOUR_STEPS[tourIdx];
  if (st.tab) pickTab(st.tab);
  $("tourStep").textContent = `${tourIdx + 1} / ${TOUR_STEPS.length}`;
  $("tourLogo").classList.toggle("hidden", !st.logo);
  $("tourTitle").textContent = st.title;
  $("tourBody").textContent = st.body;
  const tg = $("tourTags");
  tg.innerHTML = "";
  for (const [label, cls] of st.tags || []) tg.appendChild(el("span", {class: cls}, label));
  const dt = $("tourDots");
  dt.innerHTML = "";
  TOUR_STEPS.forEach((_, idx) => dt.appendChild(el("i", idx === tourIdx ? {class: "on"} : null)));
  $("tourPrev").disabled = tourIdx === 0;
  const nb = $("tourNext");
  nb.textContent = st.next || "Next";
  nb.className = "btn " + (st.finishSeed ? "ok" : "pri");
  const target = st.sel ? document.querySelector(st.sel) : null;
  requestAnimationFrame(() => posTour(target));
}

function openTour(start = 0) {
  $("tour").classList.remove("hidden");
  showTourStep(start);
}

function closeTour(mark = true) {
  $("tour").classList.add("hidden");
  $("tourSpot").classList.add("hidden");
  if (mark) localStorage.setItem(TOUR_KEY, "1");
}

$("btnGuide").onclick = () => openTour(0);
$("tourSkip").onclick = () => closeTour(true);
$("tourDim").onclick = () => closeTour(true);
$("tourPrev").onclick = () => showTourStep(tourIdx - 1);
$("tourNext").onclick = async () => {
  const st = TOUR_STEPS[tourIdx];
  if (tourIdx < TOUR_STEPS.length - 1) {
    showTourStep(tourIdx + 1);
    return;
  }
  closeTour(true);
  if (st.finishSeed && (!cur || !cur.incidents.length)) {
    const r = await api("/sim/seed", "POST");
    toast(`CAP wave loaded: ${r.added} new, ${r.dups} dup · ${r.plan_id}`, "ok");
    refreshState();
  }
};
window.addEventListener("resize", () => {
  if (!$("tour").classList.contains("hidden")) {
    const s = TOUR_STEPS[tourIdx];
    posTour(s.sel ? document.querySelector(s.sel) : null);
  }
});
document.addEventListener("keydown", e => {
  if ($("tour").classList.contains("hidden")) return;
  if (e.key === "Escape") closeTour(true);
  if (e.key === "ArrowRight") $("tourNext").click();
  if (e.key === "ArrowLeft" && tourIdx > 0) showTourStep(tourIdx - 1);
});

document.querySelectorAll(".mreg").forEach(b => {
  b.onclick = () => setRegionView(b.dataset.reg);
});
$("btnBmStreet")?.addEventListener("click", () => setBasemap("street"));
$("btnBmSat")?.addEventListener("click", () => setBasemap("sat"));
$("btnLiveSync")?.addEventListener("click", () => fetchLiveIntel(true));

window.addEventListener("resize", () => {
  if (lmap) lmap.invalidateSize();
});

initLiveMap();
runPreloader();
refreshState();
fetchLiveIntel(false);
setInterval(() => fetchLiveIntel(false), 180000);
connect();
setTimeout(() => { if (lmap) lmap.invalidateSize(); }, 2400);
if (!localStorage.getItem(TOUR_KEY)) {
  const delay = matchMedia("(prefers-reduced-motion: reduce)").matches ? 150 : 1950;
  setTimeout(() => openTour(0), delay);
}

/* ---- AI Emergency Intelligence Guide & Integrated SOS ---- */
(() => {
  const modal = $("emgModal");
  if (!modal) return;

  let dir = [];
  let loaded = false;
  let selectedLoc = null; // {state, district, taluka, city, lat, lon, source}
  let searchTimer = null;

  const setOpts = (selEl, values, pick) => {
    selEl.innerHTML = "";
    const uniq = [...new Set(values)];
    for (const v of uniq) {
      const o = el("option", {value: v}, v);
      if (v === pick) o.selected = true;
      selEl.appendChild(o);
    }
  };

  function updateLocMeta(note = "") {
    const m = $("emgLocMeta");
    if (!m || !selectedLoc) return;
    const src = selectedLoc.source === "gps"
      ? "GPS live coordinates"
      : (selectedLoc.source === "osm_nominatim_live" ? "OpenStreetMap Nominatim live" : "India directory ready");
    m.textContent = `${src} · ${Number(selectedLoc.lat).toFixed(4)}° N, ${Number(selectedLoc.lon).toFixed(4)}° E` + (note ? ` · ${note}` : "");
  }

  function syncCascade(prefState, prefDist, prefTal, prefCity) {
    const sEl = $("emgState"), dEl = $("emgDistrict"), tEl = $("emgTaluka"), cEl = $("emgCity");
    if (!dir.length) return;
    const states = dir.map(r => r.state);
    const st = states.includes(prefState) ? prefState : states[0];
    setOpts(sEl, states, st);

    const byS = dir.filter(r => r.state === st);
    const dists = byS.map(r => r.district);
    const dist = dists.includes(prefDist) ? prefDist : dists[0];
    setOpts(dEl, dists, dist);

    const byD = byS.filter(r => r.district === dist);
    const tals = byD.map(r => r.taluka);
    const tal = tals.includes(prefTal) ? prefTal : tals[0];
    setOpts(tEl, tals, tal);

    const byT = byD.filter(r => r.taluka === tal);
    const cities = byT.map(r => r.city);
    const city = cities.includes(prefCity) ? prefCity : cities[0];
    setOpts(cEl, cities, city);

    const row = byT.find(r => r.city === city) || byT[0] || dir[0];
    selectedLoc = {
      state: row.state, district: row.district, taluka: row.taluka,
      city: row.city, lat: row.lat, lon: row.lon, source: "directory"
    };
    updateLocMeta();
  }

  function applyCustomLoc(item) {
    if (!dir.some(r => r.state === item.state && r.district === item.district && r.taluka === item.taluka && r.city === item.city)) {
      dir.push({
        state: item.state || "India",
        district: item.district || item.city || "District",
        taluka: item.taluka || item.district || item.city || "Taluka",
        city: item.city || item.district || "Area",
        lat: Number(item.lat),
        lon: Number(item.lon)
      });
    }
    syncCascade(item.state, item.district, item.taluka, item.city);
    selectedLoc = {
      state: item.state, district: item.district, taluka: item.taluka,
      city: item.city, lat: Number(item.lat), lon: Number(item.lon),
      source: item.source || "osm_nominatim_live"
    };
    updateLocMeta();
  }

  async function ensureLocations() {
    if (loaded) return;
    try {
      const data = await api("/emergency/locations");
      dir = data.locations || [];
      loaded = true;
      syncCascade("Maharashtra", "Palghar", "Palghar", "Palghar");
    } catch {
      $("emgLocMeta").textContent = "Could not reach backend location directory.";
    }
  }

  function openEmg() {
    modal.classList.remove("hidden");
    ensureLocations();
  }

  function closeEmg() {
    modal.classList.add("hidden");
    $("emgSearchRes")?.classList.add("hidden");
  }

  $("btnEmgGuide")?.addEventListener("click", openEmg);
  $("emgClose")?.addEventListener("click", closeEmg);
  $("emgDim")?.addEventListener("click", closeEmg);

  document.addEventListener("keydown", e => {
    if (e.key === "Escape" && !modal.classList.contains("hidden")) closeEmg();
  });

  $("emgState")?.addEventListener("change", e => syncCascade(e.target.value));
  $("emgDistrict")?.addEventListener("change", e => syncCascade($("emgState").value, e.target.value));
  $("emgTaluka")?.addEventListener("change", e => syncCascade($("emgState").value, $("emgDistrict").value, e.target.value));
  $("emgCity")?.addEventListener("change", e => syncCascade($("emgState").value, $("emgDistrict").value, $("emgTaluka").value, e.target.value));

  // Quick search (local India directory + live OSM Nominatim)
  $("emgSearch")?.addEventListener("input", e => {
    const q = e.target.value.trim();
    const box = $("emgSearchRes");
    clearTimeout(searchTimer);
    if (q.length < 2) { box.classList.add("hidden"); return; }
    searchTimer = setTimeout(async () => {
      try {
        const res = await api(`/emergency/search?q=${encodeURIComponent(q)}`);
        const items = res.results || [];
        if (!items.length) {
          box.innerHTML = `<div class="empty" style="padding:8px">No matching Indian location found.</div>`;
        } else {
          box.innerHTML = items.map((it, idx) =>
            `<button type="button" class="emg-sitem" data-idx="${idx}">
              <span>${esc(it.label)}</span>
              <small>${it.source === "osm_nominatim_live" ? "OSM LIVE" : "DIR"}</small>
            </button>`
          ).join("");
          box.querySelectorAll(".emg-sitem").forEach(btn => {
            btn.onclick = () => {
              const picked = items[Number(btn.dataset.idx)];
              applyCustomLoc(picked);
              $("emgSearch").value = picked.city;
              box.classList.add("hidden");
            };
          });
        }
        box.classList.remove("hidden");
      } catch {
        box.classList.add("hidden");
      }
    }, 260);
  });

  // Browser GPS capture
  $("emgGpsBtn")?.addEventListener("click", () => {
    if (!navigator.geolocation) {
      toast("Geolocation not supported in this browser", "warn");
      return;
    }
    toast("Requesting GPS coordinates…", "");
    navigator.geolocation.getCurrentPosition(
      pos => {
        const lat = Number(pos.coords.latitude.toFixed(5));
        const lon = Number(pos.coords.longitude.toFixed(5));
        const acc = Math.round(pos.coords.accuracy || 0);
        selectedLoc = {
          ...(selectedLoc || {state: "India", district: "", taluka: "", city: "GPS Pin"}),
          lat, lon, source: "gps"
        };
        updateLocMeta(`±${acc}m`);
        toast(`GPS lock acquired (${lat}, ${lon})`, "ok");
      },
      () => toast("GPS permission denied — using selected area coordinates", "warn"),
      {enableHighAccuracy: true, timeout: 6000}
    );
  });

  function renderResults(data) {
    const out = $("emgResults");
    if (!out) return;
    const vf = data.verified_facts || {};
    const ag = data.ai_guidance || {};
    const wx = vf.weather;

    const alertsHtml = (vf.official_alerts && vf.official_alerts.length)
      ? `<ul class="emg-list">${vf.official_alerts.map(a => `<li><b>[Sev ${esc(a.severity)}]</b> ${esc(a.text)} <span class="hint">(${esc(a.source)})</span></li>`).join("")}</ul>`
      : `<div class="hint">No matching area alert among ${vf.alerts_total_feed || 0} active feed items (${vf.alerts_live ? "NDMA SACHET live" : "cached sample"}).</div>`;

    const wxHtml = wx
      ? `<div class="emg-wx">
           <div><span>Condition</span><b>${esc(wx.condition)}</b></div>
           <div><span>Temp / Rain</span><b>${wx.temp_c}°C / ${wx.rain_mm}mm</b></div>
           <div><span>Wind / Gust</span><b>${wx.wind_kmh} / ${wx.gust_kmh} km/h</b></div>
           <div><span>Humidity</span><b>${wx.humidity}%</b></div>
         </div>`
      : `<div class="hint">Live weather unavailable right now (offline/timeout).</div>`;

    const facHtml = (vf.nearby_facilities && vf.nearby_facilities.length)
      ? vf.nearby_facilities.map(f =>
          `<div class="emg-fac">
            <div><b>${esc(f.name)}</b> <span class="hint">· ${esc(f.kind)}${f.phone ? " · " + esc(f.phone) : ""}</span></div>
            <a href="${esc(f.map_url)}" target="_blank" rel="noopener noreferrer">${f.distance_km} km ↗</a>
          </div>`
        ).join("")
      : `<div class="hint">${vf.facilities_live ? "No named hospitals/fire/police stations mapped within 5 km on OSM." : "OpenStreetMap Overpass facility lookup unavailable offline — no unverified facilities fabricated."}</div>`;

    const pCls = ag.priority_level === "CRITICAL" ? "bad" : (ag.priority_level === "ELEVATED" ? "warn" : "ok");

    out.innerHTML = `
      <section class="emg-panel verified">
        <div class="emg-panel-h">
          <b>Verified Live Context</b>
          <span class="badge ${vf.live ? "ok" : "warn"}">${vf.live ? "LIVE FETCHED" : "CACHED / OFFLINE"}</span>
        </div>
        <div class="emg-sec">
          <h4>NDMA SACHET Official Alerts (${esc(vf.alerts_source)})</h4>
          ${alertsHtml}
        </div>
        <div class="emg-sec">
          <h4>Local Weather — ${esc(data.location.city)} (${data.location.lat}, ${data.location.lon})</h4>
          ${wxHtml}
        </div>
        <div class="emg-sec">
          <h4>Nearby Mapped OSM Facilities — 5 km (${esc(vf.facilities_source)})</h4>
          ${facHtml}
        </div>
      </section>

      <section class="emg-panel guidance">
        <div class="emg-panel-h">
          <b>Safety Guidance</b>
          <span class="badge ${pCls}">${esc(ag.priority_level || "STANDARD")}</span>
        </div>
        <div class="emg-disc">${esc(ag.disclaimer)}</div>
        <div class="emg-sec">
          <h4>Immediate Actions</h4>
          <ul class="emg-list">${(ag.immediate_steps || []).map(s => `<li>${esc(s)}</li>`).join("")}</ul>
        </div>
        <div class="emg-sec">
          <h4>Do NOT Do</h4>
          <ul class="emg-list">${(ag.avoid || []).map(s => `<li>${esc(s)}</li>`).join("")}</ul>
        </div>
        <div class="emg-sec">
          <h4>Keep Ready</h4>
          <ul class="emg-list">${(ag.essentials || []).map(s => `<li>${esc(s)}</li>`).join("")}</ul>
        </div>
        ${(ag.notes && ag.notes.length) ? `<div class="emg-sec"><h4>Situational Notes</h4><ul class="emg-list">${ag.notes.map(s => `<li>${esc(s)}</li>`).join("")}</ul></div>` : ""}
      </section>
    `;
    out.classList.remove("hidden");
  }

  // Analyze & Get Live Guidance
  $("emgForm")?.addEventListener("submit", async e => {
    e.preventDefault();
    const desc = $("emgDesc").value.trim();
    if (desc.length < 4) {
      toast("Please describe what happened (at least 4 characters)", "warn");
      $("emgDesc").focus();
      return;
    }
    const btn = $("emgAnalyzeBtn");
    btn.disabled = true;
    btn.textContent = "Checking live feeds…";
    try {
      const payload = {
        state: selectedLoc?.state || $("emgState").value || "Maharashtra",
        district: selectedLoc?.district || $("emgDistrict").value || "Palghar",
        taluka: selectedLoc?.taluka || $("emgTaluka").value || "Palghar",
        city: selectedLoc?.city || $("emgCity").value || "Palghar",
        emergency_type: $("emgType").value,
        people_affected: Math.max(1, Number($("emgPeople").value) || 1),
        danger_level: $("emgDanger").value,
        description: desc,
        lat: selectedLoc?.lat ?? null,
        lon: selectedLoc?.lon ?? null
      };
      const data = await api("/emergency/guide", "POST", payload);
      renderResults(data);
      toast("Verified live context & safety guidance ready", "ok");
    } finally {
      btn.disabled = false;
      btn.textContent = "Analyze & Get Live Guidance";
    }
  });

  // Integrated SOS button
  $("emgSosBtn")?.addEventListener("click", async () => {
    const btn = $("emgSosBtn");
    btn.disabled = true;
    btn.textContent = "Dispatching SOS…";
    try {
      const desc = $("emgDesc").value.trim() || `Emergency SOS triggered for ${$("emgType").value}. Immediate assistance requested.`;
      const payload = {
        state: selectedLoc?.state || $("emgState").value || "Maharashtra",
        district: selectedLoc?.district || $("emgDistrict").value || "",
        taluka: selectedLoc?.taluka || $("emgTaluka").value || "",
        city: selectedLoc?.city || $("emgCity").value || "",
        emergency_type: $("emgType").value,
        people_affected: Math.max(1, Number($("emgPeople").value) || 1),
        danger_level: $("emgDanger").value,
        description: desc,
        lat: selectedLoc?.lat ?? null,
        lon: selectedLoc?.lon ?? null
      };
      const r = await api("/emergency/sos", "POST", payload);
      const box = $("emgSosOut");
      const unitTxt = r.estop_active
        ? "E-STOP active — queued for operator clearance"
        : (r.assigned_unit ? `Assigned ${r.assigned_unit} (${r.task_id})` : `Queued (${r.task_id || "pending"})`);
      const smsHref = `sms:112?body=${encodeURIComponent(r.share_text)}`;
      box.innerHTML = `
        <div class="emg-sos-top">
          <b>SOS DISPATCHED · ${esc(r.sos_id)} (${esc(r.incident_id)})</b>
          <span class="badge bad">SEVERITY 10 · ${esc(r.zone)}</span>
        </div>
        <div class="hint">Logged in PRAHARI control room (${esc(r.zone_name)}), audit trail &amp; plan ${esc(r.plan_id)}. Fleet: <b>${esc(unitTxt)}</b></div>
        <div class="emg-sos-msg">${esc(r.share_text)}</div>
        <div class="emg-sos-btns">
          <a href="tel:112" class="btn estop mini">Call 112 Now</a>
          <a href="${smsHref}" class="btn pri mini">SMS Alert</a>
          <button type="button" id="emgCopySos" class="btn lav mini">Copy SOS Text</button>
          <button type="button" id="emgViewSosMap" class="btn ok mini">View on Map</button>
        </div>
      `;
      box.classList.remove("hidden");
      $("emgCopySos")?.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(r.share_text);
          toast("SOS message copied to clipboard", "ok");
        } catch {
          toast("Select & copy the SOS text box manually", "warn");
        }
      });
      $("emgViewSosMap")?.addEventListener("click", () => {
        closeEmg();
        selZ = r.zone;
        refreshState();
        if (lmap) lmap.flyTo([r.lat, r.lon], 9, {duration: 0.7});
      });
      refreshState();
      toast(`SOS ${r.sos_id} logged & dispatched → ${r.zone}`, "bad");
    } finally {
      btn.disabled = false;
      btn.textContent = "SOS — Dispatch Help & Share Location";
    }
  });
})();
