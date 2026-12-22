import * as maplibregl from "maplibre-gl";
import { type GeoJSONSource, type Map as MLMap, Marker } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "./style.css";
import type { BeachEvidence, GoDay, Result, RiverEvidence, RockNote, Run, RunIndexEntry, SiteEvidence, Spot, Water } from "./types";

// Vite pre-bundles maplibre-gl, which breaks its default worker lookup; point it at the file.
maplibregl.setWorkerUrl(workerUrl);

const KM_PER_MI = 1.609344;

// --- mode -------------------------------------------------------------------------------------
// One app, two modes on the same map and code: /goldpanning and /rockhounding. Each mode's runs
// are published to runs/<mode>/ and served at /<mode>/index.json and /<mode>/<runId>/….

type Mode = "goldpanning" | "rockhounding";
const MODES: Record<Mode, { title: string; footer: string; empty: string }> = {
  goldpanning: {
    title: "Gold panning",
    footer: "Research aid, not permission. Confirm land ownership, mining claims and the current WDFW <em>Gold and Fish</em> pamphlet before you dig.",
    empty: "No runs yet. Create one with <code>uv run gold run --zip 98294 --miles 60</code>.",
  },
  rockhounding: {
    title: "Rockhounding",
    footer: "Research aid, not permission. Collecting rules differ by land manager: national parks and most state parks don't allow it. Confirm before you take anything.",
    empty: "Beach agates are coming next: beaches ranked by gravel and source rock, with a calendar of daylight low tides after storms. See <code>docs/rockhounding-plan.md</code>.",
  },
};
if (!location.pathname.startsWith("/goldpanning") && !location.pathname.startsWith("/rockhounding"))
  history.replaceState(null, "", "/goldpanning" + location.hash);
const mode: Mode = location.pathname.startsWith("/rockhounding") ? "rockhounding" : "goldpanning";
const BASE = `/${mode}`;
const $ = <T extends HTMLElement>(sel: string) => document.querySelector(sel) as T;

// --- formatting -------------------------------------------------------------------------------

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const fmtMMDD = (s: string) => `${MONTHS[Number(s.slice(0, 2)) - 1]} ${Number(s.slice(3))}`;
const todayMMDD = () => {
  const d = new Date();
  return `${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
const esc = (s: unknown) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);
const mi = (km: number | null | undefined) => (km == null ? "?" : `${(km / KM_PER_MI).toFixed(km < 3 ? 1 : 0)} mi`);

type Season = { label: string; cls: "open" | "closed" | "varies" | "hpa" | "unknown"; openNow: boolean | null };

function season(r: Result): Season {
  const g = r.evidence.gold_and_fish ?? { status: "", window_start_mmdd: null, window_end_mmdd: null };
  if (g.status === "submit-application") return { label: "Needs written HPA", cls: "hpa", openNow: false };
  if (g.status === "varies") return { label: "Season varies by reach", cls: "varies", openNow: null };
  if (g.status !== "open-window" || !g.window_start_mmdd || !g.window_end_mmdd)
    return { label: "Season unknown: check WDFW", cls: "unknown", openNow: null };
  const [s, e, t] = [g.window_start_mmdd, g.window_end_mmdd, todayMMDD()];
  const open = s <= e ? s <= t && t <= e : t >= s || t <= e;
  return open
    ? { label: `Open now, until ${fmtMMDD(e)}`, cls: "open", openNow: true }
    : { label: `Closed now, opens ${fmtMMDD(s)}`, cls: "closed", openNow: false };
}

const LAND: Record<string, [string, string]> = {
  verify: ["Rules unclear: verify", "varies"],
  unknown: ["Ownership unknown", "unknown"],
  open: ["Public land", "open"],
  "open-wilderness": ["Wilderness: hand tools", "open"],
  check: ["Check land rules", "varies"],
  private: ["Private: ask permission", "closed"],
  closed: ["Closed to prospecting", "closed"],
};

const scoreColor = (s: number) =>
  s >= 80 ? "#b8860b" : s >= 65 ? "#d4a017" : s >= 50 ? "#e3b94d" : s >= 35 ? "#c9b98a" : "#9e9e9e";

// --- state ------------------------------------------------------------------------------------

let run: Run | null = null;
let selected: string | null = null;
let markers: Marker[] = [];
let spotMarkers: Marker[] = [];
let terrainOn = true;
const filters = { showPrivate: false, openNow: false, hikeMi: 2, sort: "score" as "score" | "distance" };

const isBeach = () => run?.kind === "beach-agates";
const isRock = () => run?.mode === "rockhounding";
const isSites = () => run?.kind === "sites";

// Straight-line walk: from the nearest public beach access point (beaches) or road (streams).
function accessKm(r: Result): number | null {
  const a = r.evidence.access as unknown as Record<string, number | null>;
  return isBeach() ? a.straight_line_km : a.straight_line_km_to_road;
}

function goodDay(r: Result): boolean {
  if (isBeach()) return (r.calendar?.days ?? []).some((d) => d.rating === "great" || d.rating === "good");
  if (isSites()) return ((r.evidence as unknown as SiteEvidence).terrain.season_months ?? []).includes(new Date().getMonth() + 1);
  if (isRock()) return r.water?.now?.level === "low" || r.water?.now?.level === "very low";
  return season(r).openNow === true;
}

function visible(r: Result): boolean {
  const land = r.evidence.land.status;
  if (land === "closed") return false;
  if (land === "private" && !filters.showPrivate) return false;
  if ((accessKm(r) ?? 99) > filters.hikeMi * KM_PER_MI) return false;
  if (filters.openNow && !goodDay(r)) return false;
  return true;
}

function shown(): Result[] {
  if (!run) return [];
  const list = run.results.filter(visible);
  list.sort((a, b) => (filters.sort === "score" ? b.score - a.score : a.distance_km - b.distance_km));
  return list;
}

// --- map --------------------------------------------------------------------------------------

const map: MLMap = new maplibregl.Map({
  container: "map",
  center: [-121.6, 47.8],
  zoom: 8,
  style: {
    version: 8,
    sources: {
      topo: {
        type: "raster", tileSize: 256, maxzoom: 16,
        tiles: ["https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/tile/{z}/{y}/{x}"],
        attribution: "USGS The National Map",
      },
      imagery: {
        type: "raster", tileSize: 256, maxzoom: 16,
        tiles: ["https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/{z}/{y}/{x}"],
        attribution: "USGS The National Map",
      },
    },
    layers: [
      { id: "topo", type: "raster", source: "topo" },
      { id: "imagery", type: "raster", source: "imagery", layout: { visibility: "none" } },
    ],
  },
});
// isStyleLoaded() is false while tiles stream in, so track the first load ourselves.
let mapReady = false;
map.once("load", () => { mapReady = true; });
map.addControl(new maplibregl.NavigationControl(), "top-left");
map.addControl(new maplibregl.ScaleControl({ unit: "imperial" }), "bottom-left");

function circle(lon: number, lat: number, km: number): GeoJSON.Feature {
  const pts: [number, number][] = [];
  for (let i = 0; i <= 96; i++) {
    const a = (i / 96) * 2 * Math.PI;
    const dLat = (km / 111.32) * Math.sin(a);
    const dLon = (km / (111.32 * Math.cos((lat * Math.PI) / 180))) * Math.cos(a);
    pts.push([lon + dLon, lat + dLat]);
  }
  return { type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: pts } };
}

function ensureLayers() {
  if (map.getSource("results")) return;
  map.addSource("radius", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
  map.addLayer({ id: "radius", type: "line", source: "radius",
    paint: { "line-color": "#5b4a1f", "line-width": 1.5, "line-dasharray": [3, 3], "line-opacity": 0.7 } });
  map.addSource("results", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
  map.addLayer({ id: "results-casing", type: "line", source: "results",
    paint: { "line-color": "#1b1408", "line-width": ["case", ["==", ["get", "id"], ""], 9, 7], "line-opacity": 0.55 },
    layout: { "line-cap": "round", "line-join": "round" } });
  map.addLayer({ id: "results", type: "line", source: "results",
    paint: { "line-color": ["get", "color"], "line-width": 5 },
    layout: { "line-cap": "round", "line-join": "round" } });
  map.on("click", "results", (e) => {
    const id = e.features?.[0]?.properties?.id;
    if (id) select(String(id), false);
  });
  map.on("mouseenter", "results", () => (map.getCanvas().style.cursor = "pointer"));
  map.on("mouseleave", "results", () => (map.getCanvas().style.cursor = ""));
}

function drawMap(list: Result[]) {
  ensureLayers();
  if (!run) return;
  (map.getSource("radius") as GeoJSONSource).setData({
    type: "FeatureCollection",
    features: [circle(run.origin.lon, run.origin.lat, run.params.miles * KM_PER_MI)],
  });
  (map.getSource("results") as GeoJSONSource).setData({
    type: "FeatureCollection",
    features: list.map((r) => ({
      type: "Feature", geometry: r.geometry, properties: { id: r.id, color: scoreColor(r.score) },
    })),
  });
  markers.forEach((m) => m.remove());
  markers = list.map((r, i) => {
    const el = document.createElement("button");
    el.className = `pin${r.id === selected ? " sel" : ""}`;
    el.textContent = String(i + 1);
    el.style.background = scoreColor(r.score);
    el.title = `${r.stream} (${r.score})`;
    el.addEventListener("click", (ev) => { ev.stopPropagation(); select(r.id, false); });
    return new Marker({ element: el }).setLngLat(r.center).addTo(map);
  });
  for (const s of run.sites ?? []) {
    const el = document.createElement("div");
    el.className = "site";
    el.title = `${s.name}: ${s.materials}${s.description ? " — " + s.description : ""}`;
    markers.push(new Marker({ element: el }).setLngLat([s.lon, s.lat]).addTo(map));
  }
  const sel = list.find((r) => r.id === selected);
  if (sel?.access_lonlat) {
    const el = document.createElement("div");
    el.className = "access";
    el.title = `Public access: ${(sel.evidence as unknown as BeachEvidence).access.public_access_point ?? ""}`;
    el.textContent = "P";
    markers.push(new Marker({ element: el }).setLngLat(sel.access_lonlat).addTo(map));
  }
  const home = document.createElement("div");
  home.className = "home";
  home.title = `ZIP ${run.origin.zip}`;
  markers.push(new Marker({ element: home }).setLngLat([run.origin.lon, run.origin.lat]).addTo(map));
}

// --- list and detail --------------------------------------------------------------------------

const RATING_CLS: Record<string, string> = { great: "open", good: "open", fair: "varies", poor: "unknown" };
const MATERIAL_LABEL: Record<string, string> = {
  jade: "Jade", petrified_wood: "Petrified wood", agate_jasper: "Agate & jasper", crystals: "Quartz crystals",
  garnet: "Garnet", other_gems: "Other gems", opal: "Opal", turquoise: "Turquoise", beryl: "Beryl",
  fluorite: "Fluorite", barite: "Barite", thulite_epidote: "Thulite & epidote", kyanite: "Kyanite group",
  olivine: "Olivine", mica_feldspar: "Mica & feldspar", soapstone: "Soapstone & serpentine", gem_unspecified: "Gem",
};

function rockChips(r: Result): string {
  const [landLabel, landCls] = LAND[r.evidence.land.status] ?? [r.evidence.land.status, "unknown"];
  const land = `<span class="chip ${landCls}" title="${esc(r.evidence.land.note)}">${esc(r.evidence.land.status === "open" ? "Collecting allowed" : landLabel)}</span>`;
  if (isBeach()) {
    const best = (r.calendar?.days ?? []).find((d) => d.rating === "great") ?? (r.calendar?.days ?? []).find((d) => d.rating === "good");
    const day = best ? `<span class="chip ${RATING_CLS[best.rating]}">${best.rating === "great" ? "Great" : "Good"} day: ${esc(dayName(best.date))}</span>` : "";
    return land + day;
  }
  if (isSites()) {
    const e = r.evidence as unknown as SiteEvidence;
    const inSeason = (e.terrain.season_months ?? []).includes(new Date().getMonth() + 1);
    return land + (r.materials ?? []).map((m) => `<span class="chip mat">${esc(MATERIAL_LABEL[m] ?? m)}</span>`).join("") +
      (e.land.active_mining_claim_within_400m ? `<span class="chip closed">Active claim nearby</span>` : "") +
      `<span class="chip ${inSeason ? "open" : "unknown"}" title="${esc(e.terrain.likely_season)}">${inSeason ? "In season" : "Out of season"}</span>`;
  }
  return land + (r.materials ?? []).map((m) => `<span class="chip mat">${esc(MATERIAL_LABEL[m] ?? m)}</span>`).join("") + waterChip(r.water);
}

const dayName = (iso: string) => new Date(iso + "T12:00:00").toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });

function chips(r: Result): string {
  if (isRock()) return rockChips(r);
  const s = season(r);
  const [landLabel, landCls] = LAND[r.evidence.land.status] ?? [r.evidence.land.status, "unknown"];
  const claims = r.evidence.active_claims_here;
  return `<span class="chip ${landCls}">${esc(landLabel)}</span><span class="chip ${s.cls}">${esc(s.label)}</span>` +
    (claims.count ? `<span class="chip closed">Active claim nearby</span>` : "") +
    waterChip(r.water) +
    (r.evidence.land.large_river_bed_may_be_state_aquatic_land
      ? `<span class="chip varies" title="${esc(r.evidence.land.aquatic_land_note)}">Big river: DNR aquatic-land permit?</span>` : "");
}

const WATER_CLS: Record<string, string> = { "very low": "open", low: "open", normal: "unknown", high: "varies", "very high": "closed" };

function waterChip(w: Water | null | undefined): string {
  if (!w?.now?.level) return "";
  return `<span class="chip ${WATER_CLS[w.now.level] ?? "unknown"}" title="${esc(w.gauge.gauge_name)}, ${esc(new Date(w.now.time).toLocaleString())}">Water ${esc(w.now.level)}</span>`;
}

const SPOT_COLOR: Record<string, string> = {
  bar: "#d4a017", gradient: "#c0582b", narrows: "#6b4f9e", bench: "#8a6d3b", confluence: "#2f7fbf",
};
const SPOT_FACTS: Record<string, (s: Spot) => string> = {
  bar: (s) => `${s.area_m2} m², ${s.height_above_water_m} m above the water${s.inside_of_bend ? ", inside of a bend" : ""}${s.below_gradient_break ? ", below a steep run" : ""}`,
  gradient: (s) => `bed slope ${s.slope_above_pct}% above → ${s.slope_below_pct}% below`,
  narrows: (s) => `valley floor ${s.valley_floor_width_m} m wide (typical ${s.typical_width_m} m), banks ~${s.bank_slope_deg}°`,
  bench: (s) => `${s.area_m2} m², ${s.height_above_water_m} m above the water, ${s.distance_from_water_m} m from it`,
  confluence: (s) => `${esc(s.tributary)} joins`,
};

function spotsHtml(r: Result): string {
  const t = r.terrain;
  if (!t) return "";
  if (!t.spots.length) return `<h4>Dig spots from lidar</h4><p class="muted">${esc(t.note ?? "No clear spots found in the terrain.")}</p>`;
  return `<h4>Dig spots from lidar <label class="tint"><input type="checkbox" id="tint" ${terrainOn ? "checked" : ""}> terrain tint</label></h4>
    <ul class="spots">${t.spots.map((s) => `<li data-spot="${s.label}"><span class="spot" style="background:${SPOT_COLOR[s.kind]}">${s.label}</span>
      <b>${esc(s.what)}</b> <span class="muted">${(s.m_from_top / 1000 / KM_PER_MI).toFixed(2)} mi down the stretch · ${SPOT_FACTS[s.kind]?.(s) ?? ""}</span></li>`).join("")}</ul>
    <p class="muted small">Found automatically from ${t.lidar?.name ? `lidar (${esc(t.lidar.name)}, ${t.lidar.pixel_m} m)` : "USGS 3DEP elevation"}. The tint shows height above the water: blue at water level, gold at bar height, tan for benches. Terrain changes after floods; check each spot on the ground.</p>`;
}

function waterHtml(r: Result): string {
  const w = r.water;
  if (!w) return "";
  const h = w.history;
  const flows = h.median_flow_by_month_cfs_est_here;
  const max = Math.max(...Object.values(flows), 1);
  const g = r.evidence.gold_and_fish ?? { status: "", window_start_mmdd: null, window_end_mmdd: null };
  const inWindow = (m: string) => {
    if (g.status !== "open-window" || !g.window_start_mmdd || !g.window_end_mmdd) return false;
    const k = MONTHS.indexOf(m) + 1, a = Number(g.window_start_mmdd.slice(0, 2)), b = Number(g.window_end_mmdd.slice(0, 2));
    return a <= b ? k >= a && k <= b : k >= a || k <= b;
  };
  const bars = MONTHS.map((m) => {
    const v = flows[m] ?? 0;
    const cls = h.best_months_in_work_window.includes(m) ? "best" : inWindow(m) ? "win" : "";
    return `<div class="mbar ${cls}" title="${m}: ~${v} cfs"><i style="height:${Math.max(2, Math.round((v / max) * 48))}px"></i><span>${m[0]}</span></div>`;
  }).join("");
  const flood = h.floods.map((f) => `${esc(f.season)}: biggest flow ${f.vs_typical_yearly_peak >= 1 ? `<b>${f.vs_typical_yearly_peak}× a typical year's peak</b>` : `${f.vs_typical_yearly_peak}× a typical year's peak`} (${esc(f.date)})`).join("<br>");
  const fresh = h.floods.some((f) => f.vs_typical_yearly_peak >= 1.2);
  const now = w.now ? `<p><b>Now:</b> ${esc(w.now.level ?? "unknown")} for the date${w.now.percentile_for_date != null ? ` (${w.now.percentile_for_date}th percentile)` : ""} · ~${w.now.flow_cfs_est_here.toLocaleString()} cfs here
    <span class="muted">(${w.now.flow_cfs_at_gauge.toLocaleString()} cfs at the gauge, ${esc(new Date(w.now.time).toLocaleString())}${run?.conditions_updated ? `; refresh with <code>gold conditions ${esc(run.id)}</code>` : ""})</span></p>` : "";
  return `<h4>Water</h4>
    ${now}
    <div class="months">${bars}</div>
    <p class="small">Typical flow by month, estimated for this stretch. <span class="swatch best"></span> best months (lowest water inside the work window) · <span class="swatch win"></span> other work-window months.
      ${h.best_months_in_work_window.length ? `<br><b>Best time:</b> ${esc(h.best_months_in_work_window.join(", "))}.` : ""}</p>
    ${flood ? `<p class="small">${flood}${fresh ? `<br><b>A big flood moved gravel recently</b>: bars and bedrock cracks may hold fresh gold.` : ""}</p>` : ""}
    <p class="muted small">Gauge: ${esc(w.gauge.gauge_name)} (${w.gauge.same_stream ? `same stream, ${w.gauge.distance_km} km ${esc(w.gauge.relation)}` : `nearby stream ${w.gauge.distance_km} km away, used as a guide`}${w.gauge.regulated ? "; flow is dam-regulated" : ""}). ${h.record_years} years of daily records. Estimates are rough.</p>`;
}

function accountsHtml(r: Result): string {
  const acc = r.evidence.placer_accounts_on_this_stream_1955;
  if (!acc?.length) return "";
  return `<h4>Placer accounts on this stream (1955)</h4>
    <ul class="accounts">${acc.map((a) => `<li><b>${esc(a.name)}</b>: ${esc(a.text)}</li>`).join("")}</ul>
    <p class="muted small">From Huntting, <i>Gold in Washington</i> (WA Division of Mines and Geology Bulletin 42, 1955). Values are 1950s dollars per cubic yard, when gold was $35/oz.</p>`;
}

function showTerrain(r: Result | null) {
  spotMarkers.forEach((m) => m.remove());
  spotMarkers = [];
  if (map.getLayer("terrain")) map.removeLayer("terrain");
  if (map.getSource("terrain")) map.removeSource("terrain");
  if (!r?.terrain || !run) return;
  const ov = r.terrain.overlay;
  if (ov && terrainOn) {
    map.addSource("terrain", { type: "image", url: `${BASE}/${run.id}/terrain/${ov.image}`, coordinates: ov.coordinates as [[number, number], [number, number], [number, number], [number, number]] });
    map.addLayer({ id: "terrain", type: "raster", source: "terrain", paint: { "raster-opacity": 0.85 } }, "radius");
  }
  spotMarkers = r.terrain.spots.map((s) => {
    const el = document.createElement("div");
    el.className = "spot pin-spot";
    el.textContent = s.label;
    el.style.background = SPOT_COLOR[s.kind];
    el.title = `${s.label}: ${s.what}`;
    return new Marker({ element: el }).setLngLat([s.lon, s.lat]).addTo(map);
  });
}

function renderList() {
  const list = shown();
  const ol = $<HTMLOListElement>("#list");
  if (!run) { ol.innerHTML = ""; return; }
  ol.innerHTML = list.length
    ? list.map((r, i) => `
      <li data-id="${r.id}" class="${r.id === selected ? "sel" : ""}">
        <div class="row1"><span class="num" style="background:${scoreColor(r.score)}">${i + 1}</span>
          <span class="name">${esc(r.stream)}</span><span class="score">${r.score}</span></div>
        <div class="row2">${esc(r.county)} County · ${mi(r.distance_km)} away · ${mi(accessKm(r))} from ${isBeach() ? "a public access point" : "road"} (approx.)</div>
        <div class="row3">${chips(r)}</div>
        ${r.note ? `<p class="headline">${esc(r.note.headline)}</p>` : `<p class="headline muted">${r.note_status === "pending" ? "Field note pending" : "No field note (outside the default view)"}</p>`}
      </li>`).join("")
    : `<li class="empty">Nothing matches these filters. Try a longer hike, private land, or turning off "open now".</li>`;
  ol.querySelectorAll<HTMLLIElement>("li[data-id]").forEach((li) =>
    li.addEventListener("click", () => select(li.dataset.id!, true)));
  drawMap(list);
}

function bar(label: string, v: number) {
  return `<div class="bar"><span>${esc(label)}</span><i style="width:${Math.round(v * 100)}%"></i><b>${v.toFixed(2)}</b></div>`;
}

const COMPONENT_LABELS: Record<string, string> = {
  gold_sources_upstream: "Gold sources upstream",
  documented_placer_nearby: "Documented placer nearby",
  mining_district: "Mining district",
  favourable_rock_upstream: "Favourable rock upstream",
  gold_trap_shape: "Gold-trap stream shape",
  name_hint: "Name hint",
};

function renderDetail(r: Result) {
  if (isRock()) return renderRockDetail(r);
  const e = r.evidence;
  const st = e.stretch;
  const n = r.note;
  const verdict = n?.second_opinion.verdict;
  const el = $<HTMLElement>("#detail");
  el.hidden = false;
  el.innerHTML = `
    <button class="close" aria-label="Close">×</button>
    <h2>${esc(r.stream)}</h2>
    <div class="sub">${esc(r.county)} County · score <b>${r.score}</b> (top ${Math.max(0.1, 100 - e.score.percentile_in_western_wa).toFixed(1)}% of western WA streams) · ${r.stretch_km} km stretch</div>
    <div class="row3">${chips(r)}</div>
    ${n ? `
      <h3>${esc(n.headline)}</h3>
      <p>${esc(n.why)}</p>
      <h4>Where to dig</h4><ul>${n.where_to_dig.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
      <h4>Cautions</h4><ul class="cautions">${n.cautions.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
      <div class="opinion ${verdict}"><b>Second opinion: ${verdict === "agree" ? "score looks right" : verdict === "stronger" ? "may be better than scored" : "may be weaker than scored"}.</b> ${esc(n.second_opinion.reason)}</div>`
      : `<p class="muted">${r.note_status === "pending" ? "Field note pending: run <code>gold resume " + esc(run?.id) + "</code>." : "No field note was written for this stretch (it was outside the default view when the run was made)."}</p>`}
    ${spotsHtml(r)}
    ${waterHtml(r)}
    <h4>Why it scored this way</h4>
    ${Object.entries(e.score.components_0_to_1).map(([k, v]) => bar(COMPONENT_LABELS[k] ?? k, v)).join("")}
    <div class="mult">Size factor ×${e.score.multipliers.pannable_size} · glacial-gravel factor ×${e.score.multipliers.glacial_gravel_penalty}</div>
    <h4>Known gold upstream (within 15 km)</h4>
    ${e.upstream_sources_within_15km.length ? `<table><tr><th>Site</th><th>Type</th><th>Upstream</th><th>Notes</th></tr>
      ${e.upstream_sources_within_15km.map((s) => `<tr><td>${esc(s.name)}</td><td>${esc(s.type.replace("metallic-with-gold", "metal mine (lists gold)").replace("metallic-no-gold", "metal prospect (no gold)"))}</td><td>${s.distance_km_upstream} km</td>
        <td>${s.recorded_production ? "produced" : ""}${s.assays_on_record ? (s.recorded_production ? ", " : "") + "assays" : ""}${s.location_uncertainty_m >= 1000 ? ` <span class="muted">(±${(s.location_uncertainty_m / 1000).toFixed(1)} km)</span>` : ""}</td></tr>${s.bulletin_42_1955 ? `<tr class="b42"><td colspan="4">1955: ${esc(s.bulletin_42_1955)}</td></tr>` : ""}`).join("")}</table>`
      : `<p class="muted">No documented sites within 15 km upstream.</p>`}
    ${e.mining_claims_within_15km_upstream ? (() => {
      const c = e.mining_claims_within_15km_upstream!;
      const total = c.placer_claims_closed + c.placer_claims_active + c.lode_claims_closed + c.lode_claims_active;
      return total ? `<h4>Mining claims upstream (within 15 km)</h4>
        <p>Placer: ${c.placer_claims_active} active, ${c.placer_claims_closed} closed · Lode: ${c.lode_claims_active} active, ${c.lode_claims_closed} closed
        ${c.nearest_placer_claim_names.length ? `<br><span class="muted">Nearest placer claims: ${esc(c.nearest_placer_claim_names.join(", "))}</span>` : ""}</p>` : "";
    })() : ""}
    ${accountsHtml(r)}
    <h4>Rock</h4>
    <p>Here: ${esc(st.bedrock_or_deposit_here.unit ?? "unknown")} <span class="muted">(${esc(st.bedrock_or_deposit_here.class ?? "")}${st.bedrock_or_deposit_here.age ? ", " + esc(st.bedrock_or_deposit_here.age) : ""})</span></p>
    <ul>${e.upstream_geology.map((g) => `<li>${esc(g.unit)} <span class="muted">${g.km_of_stream} km of stream, gold affinity ${g.gold_affinity}</span></li>`).join("")}</ul>
    <h4>Stream</h4>
    <p>${st.mean_annual_flow_cfs ?? "?"} cfs average flow · gradient ${st.gradient_pct ?? "?"}% (above: ${st.gradient_upstream_pct ?? "?"}%) · elevation ${st.elevation_m ?? "?"} m${st.mining_district ? ` · ${esc(st.mining_district)} district` : ""}${st.tributaries_joining_at_top ? " · tributary joins at top" : ""}</p>
    <h4>Rules and land</h4>
    <p>${esc(e.land.note)}${e.land.units ? ` <span class="muted">(${esc(e.land.units)})</span>` : ""}</p>
    ${e.land.aquatic_land_note ? `<p>${esc(e.land.aquatic_land_note)}</p>` : ""}
    <p><b>Gold and Fish:</b> ${esc(e.gold_and_fish.rule)} <span class="muted">(matched as: ${esc(e.gold_and_fish.how_matched)})</span></p>
    ${e.active_claims_here.count ? `<p><b>Active claims in this quarter-section:</b> ${esc(e.active_claims_here.names ?? e.active_claims_here.count)}</p>` : ""}
    <p class="links"><a href="https://www.google.com/maps/search/?api=1&query=${r.center[1]},${r.center[0]}" target="_blank" rel="noopener">Open in Google Maps</a>
      · ${r.center[1].toFixed(5)}, ${r.center[0].toFixed(5)}</p>`;
  el.querySelector(".close")!.addEventListener("click", () => { el.hidden = true; selected = null; showTerrain(null); renderList(); });
  el.querySelector<HTMLInputElement>("#tint")?.addEventListener("change", (ev) => {
    terrainOn = (ev.target as HTMLInputElement).checked;
    showTerrain(r);
  });
  el.querySelectorAll<HTMLLIElement>("li[data-spot]").forEach((li) => li.addEventListener("click", () => {
    const s = r.terrain?.spots.find((x) => x.label === li.dataset.spot);
    if (s) map.flyTo({ center: [s.lon, s.lat], zoom: Math.max(map.getZoom(), 16) });
  }));
  el.scrollTop = 0;
}

function calendarHtml(r: Result): string {
  const days = r.calendar?.days ?? [];
  if (!days.length) return "";
  const cell = (d: GoDay) => `<div class="day ${d.rating}" title="${esc(d.storm ?? "No storm in the last few days")}">
      <b>${esc(dayName(d.date).split(",")[0])}</b><span>${esc(dayName(d.date).split(", ").slice(-1)[0])}</span>
      <i>${d.rating}</i><small>${d.low_ft != null ? `${d.low_ft} ft @ ${esc(d.low_time)}` : d.no_daylight_low ? "low tide in dark" : "no low"}</small></div>`;
  const best = days.filter((d) => d.rating === "great" || d.rating === "good");
  return `<h4>Next 7 days</h4><div class="days">${days.map(cell).join("")}</div>
    ${best.map((d) => `<p class="small"><b>${esc(dayName(d.date))}</b> (${d.rating}): low ${d.low_ft} ft at ${esc(d.low_time)}, walk ${esc(d.walk_window)}${d.storm ? `, after ${esc(d.storm)}` : ""}.</p>`).join("")}
    <p class="muted small">Good days are daylight low tides, best within three days after a storm (waves ${r.calendar!.storm_threshold.wave_m} m+ or gusts ${r.calendar!.storm_threshold.gust_mph} mph+), in Nov–Mar. Tides: NOAA station ${esc(r.calendar!.tide_station)}${r.calendar!.buoy ? `; storms: NDBC ${esc(r.calendar!.buoy)} and the NWS forecast` : ""}.
    ${run?.conditions_updated ? `Updated ${esc(new Date(run.conditions_updated).toLocaleString())}; refresh with <code>gold rocks conditions ${esc(run.id)}</code>.` : ""}</p>`;
}

function rockNoteHtml(n: RockNote | null, r: Result): string {
  if (!n) return `<p class="muted">${r.note_status === "pending" ? "Field note pending: run <code>gold resume " + esc(run?.id) + "</code>." : "No field note was written for this place (it was outside the default view)."}</p>`;
  const v = n.second_opinion.verdict;
  return `<h3>${esc(n.headline)}</h3><p>${esc(n.why)}</p>
    <h4>Where to look</h4><ul>${n.where_to_look.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    <h4>How to spot them</h4><ul>${n.how_to_look.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    <h4>Cautions</h4><ul class="cautions">${n.cautions.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    <div class="opinion ${v}"><b>Second opinion: ${v === "agree" ? "score looks right" : v === "stronger" ? "may be better than scored" : "may be weaker than scored"}.</b> ${esc(n.second_opinion.reason)}</div>`;
}

function renderRockDetail(r: Result) {
  const el = $<HTMLElement>("#detail");
  el.hidden = false;
  const n = r.note as unknown as RockNote | null;
  let body = "";
  if (isSites()) {
    const e = r.evidence as unknown as SiteEvidence;
    body = `
      ${spotsHtml(r)}
      <h4>The record</h4>
      <p><b>${esc(e.site.materials)}</b>${e.site.recorded_as ? ` <span class="muted">(recorded as ${esc(e.site.recorded_as)})</span>` : ""}</p>
      ${e.site.description ? `<p>“${esc(e.site.description)}”</p>` : ""}
      <p class="muted small">${esc(e.site.source)}${e.site.location ? ` · ${esc(e.site.location)}` : ""}${e.site.location_accuracy ? ` · location: ${esc(e.site.location_accuracy)}` : ""}</p>
      <h4>Why it scored this way</h4>
      ${Object.entries(e.score.components_0_to_1).map(([k, v]) => bar(k.replace(/_/g, " "), v)).join("")}
      ${e.nearby_sites_same_material_within_5km?.length ? `<h4>Nearby sites with the same material</h4><ul>${e.nearby_sites_same_material_within_5km.map((n) => `<li>${esc(n.name)} <span class="muted">${n.distance_km} km · ${esc(n.materials)}</span></li>`).join("")}</ul>` : ""}
      <h4>Terrain and season</h4><p>Elevation ${e.terrain.elevation_m ?? "?"} m · best ${esc(e.terrain.likely_season)}${e.site.east_of_cascades ? " · east of the Cascades" : ""}</p>
      ${e.rock_within_1km ? `<p class="muted small">Rock within 1 km: ${esc(e.rock_within_1km)}</p>` : ""}
      <h4>Land and access</h4>
      <p>${esc(e.land.reason)}. ${esc(e.land.note)}${e.land.active_mining_claim_within_400m ? " An active mining claim is within 400 m: stay off claimed ground unless the claimant agrees." : ""}</p>
      <p>${mi(e.access.straight_line_km_to_road)} from a road, ${mi(e.access.straight_line_km_to_trail)} from a trail (straight line).</p>`;
  } else if (isBeach()) {
    const e = r.evidence as unknown as BeachEvidence;
    const sup = e.sediment_supply;
    body = `
      ${calendarHtml(r)}
      <h4>Why it scored this way</h4>
      ${Object.entries(e.score.components_0_to_1).map(([k, v]) => bar(k.replace("_", " "), v)).join("")}
      <h4>Beach</h4>
      <p>${esc(e.beach.type)} <span class="muted">(${esc(e.beach.detail)})</span> · ${esc(e.beach.exposure_to_waves ?? "")}${e.beach.open_ocean ? " · open ocean" : ""}${e.beach.intertidal_width_m ? ` · intertidal about ${e.beach.intertidal_width_m} m wide` : ""}</p>
      <p>Sediment from ${esc(sup.main_source ?? "unknown sources")}${sup.abundance ? ` (${esc(sup.abundance)})` : ""}${sup.river_mouth_within_3km ? ` · ${esc(sup.river_mouth_within_3km.river)} mouth ${sup.river_mouth_within_3km.distance_km} km away, ${Math.round(sup.river_mouth_within_3km.volcanic_share_upstream * 100)}% volcanic upstream` : ""}</p>
      <h4>Rock behind the beach</h4><p>${esc(e.source_rock_within_1_5km.units ?? "unknown")}</p>
      <h4>Land and access</h4>
      <p>${esc(e.land.reason)}. ${esc(e.land.note)}</p>
      <p>${e.access.public_access_point ? `Nearest public access: <b>${esc(e.access.public_access_point)}</b>, ${mi(e.access.straight_line_km)} (straight line)${e.access.parking ? ` · parking: ${esc(e.access.parking)}` : ""}${e.access.fee ? ` · fee: ${esc(e.access.fee)}` : ""}` : "No public access point recorded nearby."}</p>`;
  } else {
    const e = r.evidence as unknown as RiverEvidence;
    body = `
      ${spotsHtml(r)}
      ${waterHtml(r)}
      <h4>Materials</h4>
      ${e.materials.map((m) => bar(m.material, m.score / 100)).join("")}
      <h4>Documented sites upstream (within 25 km)</h4>
      ${e.documented_sites_upstream_within_25km?.length ? `<table><tr><th>Site</th><th>Material</th><th>Upstream</th></tr>
        ${e.documented_sites_upstream_within_25km.map((s) => `<tr><td>${esc(s.name)}</td><td>${esc(s.materials)}</td><td>${s.distance_km_upstream} km</td></tr>${s.description ? `<tr class="b42"><td colspan="3">${esc(s.description)}</td></tr>` : ""}`).join("")}</table>`
        : `<p class="muted">None documented; the score rests on the rock upstream.</p>`}
      ${e.host_rock_upstream?.length ? `<h4>Host rock upstream</h4><ul>${e.host_rock_upstream.map((h) => `<li>${esc(h.unit)} <span class="muted">(${esc(h.class)}, ${h.km_of_stream} km of stream; for ${esc(h.for)})</span></li>`).join("")}</ul>` : ""}
      <h4>Stream</h4><p>${e.stretch.mean_annual_flow_cfs ?? "?"} cfs average flow · gradient ${e.stretch.gradient_pct ?? "?"}% · elevation ${e.stretch.elevation_m ?? "?"} m · gravel-bar shape ${e.score.gravel_bars_0_to_1}</p>
      <h4>Land</h4><p>${esc(e.land.reason)}. ${esc(e.land.note)}</p>`;
  }
  el.innerHTML = `
    <button class="close" aria-label="Close">×</button>
    <h2>${esc(r.stream)}</h2>
    <div class="sub">${esc(r.county)} County · score <b>${r.score}</b> (top ${Math.max(0.1, 100 - ((r.evidence.score as unknown as { percentile_in_western_wa?: number; percentile_in_washington?: number }).percentile_in_western_wa ?? (r.evidence.score as unknown as { percentile_in_washington: number }).percentile_in_washington)).toFixed(1)}% in ${isSites() ? "Washington" : "western WA"})</div>
    <div class="row3">${chips(r)}</div>
    ${rockNoteHtml(n, r)}
    ${body}
    <p class="links"><a href="https://www.google.com/maps/search/?api=1&query=${r.center[1]},${r.center[0]}" target="_blank" rel="noopener">Open in Google Maps</a>
      · ${r.center[1].toFixed(5)}, ${r.center[0].toFixed(5)}</p>`;
  el.querySelector(".close")!.addEventListener("click", () => { el.hidden = true; selected = null; showTerrain(null); renderList(); });
  el.querySelector<HTMLInputElement>("#tint")?.addEventListener("change", (ev) => {
    terrainOn = (ev.target as HTMLInputElement).checked;
    showTerrain(r);
  });
  el.querySelectorAll<HTMLLIElement>("li[data-spot]").forEach((li) => li.addEventListener("click", () => {
    const s = r.terrain?.spots.find((x) => x.label === li.dataset.spot);
    if (s) map.flyTo({ center: [s.lon, s.lat], zoom: Math.max(map.getZoom(), 16) });
  }));
  el.scrollTop = 0;
}

function select(id: string, fly: boolean) {
  const r = run?.results.find((x) => x.id === id);
  if (!r) return;
  selected = id;
  renderDetail(r);
  if (mapReady) showTerrain(r); else map.once("load", () => showTerrain(r));
  renderList();
  document.querySelector(`#list li[data-id="${id}"]`)?.scrollIntoView({ block: "nearest" });
  if (fly) map.flyTo({ center: r.center, zoom: Math.max(map.getZoom(), 14) });
}

// --- loading ----------------------------------------------------------------------------------

// Plain-language read of how good this search area is compared with western WA as a whole.
function verdictLine(r: Run): string {
  if (r.mode === "rockhounding") {
    const best = r.counts.score_max_in_radius ?? 0;
    const what = r.kind === "beach-agates" ? "beach" : r.kind === "sites" ? "site" : "stream";
    return best >= 60 ? `Strong area: the best ${what} here scores ${best}, among the top in ${r.kind === "sites" ? "Washington" : "western Washington"}.`
      : best >= 45 ? `Moderate area: the best ${what} scores ${best}.` : `Thin area: nothing scores above ${best}; consider a larger radius.`;
  }
  const best = r.counts.score_max_in_radius ?? 0;
  const p90 = r.counts.score_p90_western_wa ?? 0;
  if (best >= 75) return `Strong area: the best stretch here scores ${best}, among the top gold streams in western Washington.`;
  if (best >= 50) return `Moderate area: the best stretch scores ${best}. Worth a trip, but the region's best streams score higher.`;
  if (best >= p90) return `Weak area: the best stretch scores ${best}. Expect little more than fine "flour" gold; a longer drive may pay off.`;
  return `Very little here: nothing scores above ${best}. Consider a larger radius.`;
}

async function loadRun(id: string) {
  const res = await fetch(`${BASE}/${id}/results.json`);
  run = (await res.json()) as Run;
  selected = null;
  showTerrain(null);
  $<HTMLElement>("#detail").hidden = true;
  filters.hikeMi = run.params.max_hike_mi ?? 2;
  const c = run.counts;
  const checked = isSites() ? `${c.sites_in_radius?.toLocaleString()} documented sites in range · ${c.closed_excluded?.toLocaleString()} closed`
    : isBeach() ? `${c.shore_units_in_radius?.toLocaleString()} shoreline units checked · ${c.closed_excluded?.toLocaleString()} closed`
    : `${c.reaches_in_radius?.toLocaleString()} stream segments checked · ${c.closed_land_excluded?.toLocaleString()} on closed land excluded`;
  $<HTMLElement>("#f-open-label").textContent = isSites() ? "In season now" : isBeach() ? "Good day this week" : isRock() ? "Low water now" : "Open now only";
  if (isBeach()) filters.hikeMi = 0.75;  // runs pick beaches within 1.5 km of a public access point
  $<HTMLElement>("#run-meta").innerHTML = `
    ${run.label ? `<b>${esc(run.label)}</b><br>` : ""}ZIP <b>${esc(run.params.zip)}</b>, ${run.params.miles} mi · ${new Date(run.created).toLocaleDateString()}<br>
    <span class="muted">${checked} ·
    notes by ${esc(run.params.model)} · engine ${esc(run.engine_version)}</span>
    <div class="verdict">${verdictLine(run)}</div>`;
  $<HTMLInputElement>("#f-hike").value = String(filters.hikeMi);
  $<HTMLElement>("#f-hike-v").textContent = `${filters.hikeMi} mi`;
  const bounds = new maplibregl.LngLatBounds();
  run.results.forEach((r) => bounds.extend(r.center));
  bounds.extend([run.origin.lon, run.origin.lat]);
  const go = () => { renderList(); map.fitBounds(bounds, { padding: 60, duration: 0 }); };
  if (mapReady) go(); else map.once("load", go);
  location.hash = id;
}

async function init() {
  const m = MODES[mode];
  document.title = `${m.title} · Gold in them Hills`;
  $<HTMLElement>("#mode-title").textContent = m.title;
  $<HTMLElement>("footer").innerHTML = m.footer;
  document.querySelectorAll<HTMLAnchorElement>("#modes a").forEach((a) =>
    a.classList.toggle("on", a.getAttribute("href") === BASE));
  const res = await fetch(`${BASE}/index.json`);
  const picker = $<HTMLSelectElement>("#run-picker");
  const isJson = res.headers.get("content-type")?.includes("json");
  if (!res.ok || !isJson) {  // the dev server answers a missing file with the app page
    picker.hidden = true;
    $<HTMLElement>("#filters").hidden = true;
    $<HTMLElement>("#run-meta").innerHTML = m.empty;
    return;
  }
  const index = (await res.json()) as RunIndexEntry[];
  picker.innerHTML = index.map((x) =>
    `<option value="${esc(x.id)}">${esc(x.label || x.id)} (${esc(x.zip)}, ${x.miles} mi)</option>`).join("");
  picker.addEventListener("change", () => loadRun(picker.value));
  const wanted = location.hash.slice(1);
  const first = index.find((x) => x.id === wanted)?.id ?? index[0]?.id;
  if (first) { picker.value = first; await loadRun(first); }
}

$<HTMLInputElement>("#f-private").addEventListener("change", (e) => { filters.showPrivate = (e.target as HTMLInputElement).checked; renderList(); });
$<HTMLInputElement>("#f-open").addEventListener("change", (e) => { filters.openNow = (e.target as HTMLInputElement).checked; renderList(); });
$<HTMLInputElement>("#f-hike").addEventListener("input", (e) => {
  filters.hikeMi = Number((e.target as HTMLInputElement).value);
  $<HTMLElement>("#f-hike-v").textContent = `${filters.hikeMi} mi`;
  renderList();
});
$<HTMLSelectElement>("#f-sort").addEventListener("change", (e) => { filters.sort = (e.target as HTMLSelectElement).value as "score" | "distance"; renderList(); });
// --- statewide mineral sites layer (both modes) ----------------------------------------------------

const GROUP_COLOR: Record<string, string> = { gem: "#8e44ad", specimen: "#16a085", carving: "#7f8c8d", mine: "#a0522d" };
let mineralsOn = false;

async function toggleMinerals(on: boolean) {
  mineralsOn = on;
  $<HTMLButtonElement>("#minerals-toggle").classList.toggle("on", on);
  if (!map.getSource("minerals")) {
    const res = await fetch("/_layers/mineral_sites.geojson");
    if (!res.ok || !res.headers.get("content-type")?.includes("json")) {
      $<HTMLButtonElement>("#minerals-toggle").title = "Build it with: uv run gold build --only mineral_sites";
      return;
    }
    map.addSource("minerals", { type: "geojson", data: await res.json() });
    map.addLayer({ id: "minerals", type: "circle", source: "minerals", paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 6, ["match", ["get", "group"], "mine", 2, 3.5], 12, ["match", ["get", "group"], "mine", 4, 7]],
      "circle-color": ["match", ["get", "group"], "gem", GROUP_COLOR.gem, "specimen", GROUP_COLOR.specimen, "carving", GROUP_COLOR.carving, GROUP_COLOR.mine],
      "circle-opacity": ["match", ["get", "group"], "mine", 0.55, 0.9],
      "circle-stroke-width": ["case", ["==", ["get", "legal"], "closed"], 1.5, 0.8],
      "circle-stroke-color": ["case", ["==", ["get", "legal"], "closed"], "#c0392b", "#ffffff"],
    } });
    map.on("click", "minerals", (e) => {
      const f = e.features?.[0];
      if (!f) return;
      const p = f.properties as Record<string, string>;
      const coords = (f.geometry as GeoJSON.Point).coordinates as [number, number];
      new maplibregl.Popup({ maxWidth: "320px" }).setLngLat(coords).setHTML(`
        <b>${esc(p.name)}</b><br><span class="muted">${esc(p.materials)}</span>
        ${p.description && p.description !== "null" ? `<p>${esc(p.description)}</p>` : ""}
        <p><span class="chip ${(LAND[p.legal] ?? ["", "unknown"])[1]}">${esc(p.legal === "open" ? "Collecting allowed" : (LAND[p.legal] ?? [p.legal])[0])}</span>
        ${p.claim === "true" ? `<span class="chip closed">Active claim nearby</span>` : ""}</p>
        <p class="muted small">${esc(p.legal_reason)}<br>${esc(p.source)}${p.group === "mine" ? " · old mine: reference only; never enter openings" : ""}</p>`).addTo(map);
    });
    map.on("mouseenter", "minerals", () => (map.getCanvas().style.cursor = "pointer"));
    map.on("mouseleave", "minerals", () => (map.getCanvas().style.cursor = ""));
  }
  map.setLayoutProperty("minerals", "visibility", on ? "visible" : "none");
}

$<HTMLButtonElement>("#minerals-toggle").addEventListener("click", () => {
  const go = () => toggleMinerals(!mineralsOn);
  if (mapReady) go(); else map.once("load", go);
});

document.querySelectorAll<HTMLButtonElement>("#basemap-toggle button[data-base]").forEach((b) =>
  b.addEventListener("click", () => {
    const base = b.dataset.base!;
    map.setLayoutProperty("topo", "visibility", base === "topo" ? "visible" : "none");
    map.setLayoutProperty("imagery", "visibility", base === "imagery" ? "visible" : "none");
    document.querySelectorAll("#basemap-toggle button[data-base]").forEach((x) => x.classList.toggle("on", x === b));
  }));

init();
