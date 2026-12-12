import * as maplibregl from "maplibre-gl";
import { type GeoJSONSource, type Map as MLMap, Marker } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "./style.css";
import type { Result, Run, RunIndexEntry } from "./types";

// Vite pre-bundles maplibre-gl, which breaks its default worker lookup; point it at the file.
maplibregl.setWorkerUrl(workerUrl);

const KM_PER_MI = 1.609344;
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
  const g = r.evidence.gold_and_fish;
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
const filters = { showPrivate: false, openNow: false, hikeMi: 2, sort: "score" as "score" | "distance" };

function visible(r: Result): boolean {
  const land = r.evidence.land.status;
  if (land === "closed") return false;
  if (land === "private" && !filters.showPrivate) return false;
  const road = r.evidence.access.straight_line_km_to_road ?? 99;
  if (road > filters.hikeMi * KM_PER_MI) return false;
  if (filters.openNow && season(r).openNow !== true) return false;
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
  const home = document.createElement("div");
  home.className = "home";
  home.title = `ZIP ${run.origin.zip}`;
  markers.push(new Marker({ element: home }).setLngLat([run.origin.lon, run.origin.lat]).addTo(map));
}

// --- list and detail --------------------------------------------------------------------------

function chips(r: Result): string {
  const s = season(r);
  const [landLabel, landCls] = LAND[r.evidence.land.status] ?? [r.evidence.land.status, "unknown"];
  const claims = r.evidence.active_claims_here;
  return `<span class="chip ${landCls}">${esc(landLabel)}</span><span class="chip ${s.cls}">${esc(s.label)}</span>` +
    (claims.count ? `<span class="chip closed">Active claim nearby</span>` : "") +
    (r.evidence.land.large_river_bed_may_be_state_aquatic_land
      ? `<span class="chip varies" title="${esc(r.evidence.land.aquatic_land_note)}">Big river: DNR aquatic-land permit?</span>` : "");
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
        <div class="row2">${esc(r.county)} County · ${mi(r.distance_km)} away · ${mi(r.evidence.access.straight_line_km_to_road)} from road (approx.)</div>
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
    <h4>Why it scored this way</h4>
    ${Object.entries(e.score.components_0_to_1).map(([k, v]) => bar(COMPONENT_LABELS[k] ?? k, v)).join("")}
    <div class="mult">Size factor ×${e.score.multipliers.pannable_size} · glacial-gravel factor ×${e.score.multipliers.glacial_gravel_penalty}</div>
    <h4>Known gold upstream (within 15 km)</h4>
    ${e.upstream_sources_within_15km.length ? `<table><tr><th>Site</th><th>Type</th><th>Upstream</th><th>Notes</th></tr>
      ${e.upstream_sources_within_15km.map((s) => `<tr><td>${esc(s.name)}</td><td>${esc(s.type.replace("metallic-with-gold", "metal mine (lists gold)").replace("metallic-no-gold", "metal prospect (no gold)"))}</td><td>${s.distance_km_upstream} km</td>
        <td>${s.recorded_production ? "produced" : ""}${s.assays_on_record ? (s.recorded_production ? ", " : "") + "assays" : ""}${s.location_uncertainty_m >= 1000 ? ` <span class="muted">(±${(s.location_uncertainty_m / 1000).toFixed(1)} km)</span>` : ""}</td></tr>`).join("")}</table>`
      : `<p class="muted">No documented sites within 15 km upstream.</p>`}
    ${e.mining_claims_within_15km_upstream ? (() => {
      const c = e.mining_claims_within_15km_upstream!;
      const total = c.placer_claims_closed + c.placer_claims_active + c.lode_claims_closed + c.lode_claims_active;
      return total ? `<h4>Mining claims upstream (within 15 km)</h4>
        <p>Placer: ${c.placer_claims_active} active, ${c.placer_claims_closed} closed · Lode: ${c.lode_claims_active} active, ${c.lode_claims_closed} closed
        ${c.nearest_placer_claim_names.length ? `<br><span class="muted">Nearest placer claims: ${esc(c.nearest_placer_claim_names.join(", "))}</span>` : ""}</p>` : "";
    })() : ""}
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
  el.querySelector(".close")!.addEventListener("click", () => { el.hidden = true; selected = null; renderList(); });
  el.scrollTop = 0;
}

function select(id: string, fly: boolean) {
  const r = run?.results.find((x) => x.id === id);
  if (!r) return;
  selected = id;
  renderDetail(r);
  renderList();
  document.querySelector(`#list li[data-id="${id}"]`)?.scrollIntoView({ block: "nearest" });
  if (fly) map.flyTo({ center: r.center, zoom: Math.max(map.getZoom(), 13) });
}

// --- loading ----------------------------------------------------------------------------------

// Plain-language read of how good this search area is compared with western WA as a whole.
function verdictLine(r: Run): string {
  const best = r.counts.score_max_in_radius ?? 0;
  const p90 = r.counts.score_p90_western_wa ?? 0;
  if (best >= 75) return `Strong area: the best stretch here scores ${best}, among the top gold streams in western Washington.`;
  if (best >= 50) return `Moderate area: the best stretch scores ${best}. Worth a trip, but the region's best streams score higher.`;
  if (best >= p90) return `Weak area: the best stretch scores ${best}. Expect little more than fine "flour" gold; a longer drive may pay off.`;
  return `Very little here: nothing scores above ${best}. Consider a larger radius.`;
}

async function loadRun(id: string) {
  const res = await fetch(`/${id}/results.json`);
  run = (await res.json()) as Run;
  selected = null;
  $<HTMLElement>("#detail").hidden = true;
  filters.hikeMi = run.params.max_hike_mi ?? 2;
  $<HTMLInputElement>("#f-hike").value = String(filters.hikeMi);
  $<HTMLElement>("#f-hike-v").textContent = `${filters.hikeMi} mi`;
  const c = run.counts;
  $<HTMLElement>("#run-meta").innerHTML = `
    ZIP <b>${esc(run.params.zip)}</b>, ${run.params.miles} mi · ${new Date(run.created).toLocaleDateString()}<br>
    <span class="muted">${c.reaches_in_radius?.toLocaleString()} stream segments checked · ${c.closed_land_excluded?.toLocaleString()} on closed land excluded ·
    notes by ${esc(run.params.model)} · engine ${esc(run.engine_version)}</span>
    <div class="verdict">${verdictLine(run)}</div>`;
  const bounds = new maplibregl.LngLatBounds();
  run.results.forEach((r) => bounds.extend(r.center));
  bounds.extend([run.origin.lon, run.origin.lat]);
  const go = () => { renderList(); map.fitBounds(bounds, { padding: 60, duration: 0 }); };
  if (map.isStyleLoaded()) go(); else map.once("load", go);
  location.hash = id;
}

async function init() {
  const res = await fetch("/index.json");
  const picker = $<HTMLSelectElement>("#run-picker");
  if (!res.ok) {
    $<HTMLElement>("#run-meta").innerHTML = `No runs yet. Create one with <code>uv run gold run --zip 98294 --miles 60</code>.`;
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
document.querySelectorAll<HTMLButtonElement>("#basemap-toggle button").forEach((b) =>
  b.addEventListener("click", () => {
    const base = b.dataset.base!;
    map.setLayoutProperty("topo", "visibility", base === "topo" ? "visible" : "none");
    map.setLayoutProperty("imagery", "visibility", base === "imagery" ? "visible" : "none");
    document.querySelectorAll("#basemap-toggle button").forEach((x) => x.classList.toggle("on", x === b));
  }));

init();
