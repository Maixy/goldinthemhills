"""A run: rank the stretches around a ZIP code, gather evidence, write field notes, publish.

Runs live in runs/goldpanning/<runId>/ (git-ignored: they reveal where you search).
  state.json    everything the run knows; rewritten after every step, so a run can resume
  results.json  the published dataset the viewer reads
runs/goldpanning/index.json lists published runs. Model answers are cached in runs/_cache/ (shared by all modes) by input hash,
so re-running or resuming never pays twice for the same note.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import string
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Literal

import geopandas as gpd
import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from gold.config import BUILD, CRS_LATLON, ENGINE_VERSION, GOLD_RUNS, PROMPTS, ROCK_RUNS, RUNS
from gold.engine.provider import ProviderError, make_provider
from gold.engine.spots import add_spots
from gold.engine.water import add_water, refresh_now
from gold.history.match import entry_brief, stream_accounts
from gold.pipeline.build import load
from gold.score.score import weights_dict

MI_TO_KM = 1.609344
CACHE = RUNS / "_cache"
DEFAULT_MODEL = "claude-haiku-5-5"
DEFAULT_PROMPT_SET = "v3"
UPSTREAM_SEARCH_KM = 15.0


# --- note schema ------------------------------------------------------------------------------

class SecondOpinion(BaseModel):
    verdict: Literal["stronger", "agree", "weaker"]
    reason: str


class FieldNote(BaseModel):
    headline: str = Field(description="Under 90 characters, plain.")
    why: str = Field(description="2-4 plain sentences on why this stretch was chosen.")
    where_to_dig: list[str] = Field(description="3-5 specific spots to try on this stretch.")
    cautions: list[str] = Field(description="1-4 legal and safety points.")
    second_opinion: SecondOpinion


def note_schema(mode: str):
    if mode == "rockhounding":
        from gold.rocks.run import RockNote
        return RockNote
    return FieldNote


# --- helpers ----------------------------------------------------------------------------------

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


MODE_DIRS = {"goldpanning": GOLD_RUNS, "rockhounding": ROCK_RUNS}


def _run_dir(run_id: str, mode: str = "goldpanning"):
    return MODE_DIRS[mode] / run_id


def save_state(state: dict) -> None:
    d = _run_dir(state["id"], state.get("mode", "goldpanning"))
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "state.json.tmp"
    tmp.write_text(json.dumps(state, indent=1, default=_json_default))
    tmp.replace(d / "state.json")


def load_state(run_id: str) -> dict:
    for mode in MODE_DIRS:
        path = _run_dir(run_id, mode) / "state.json"
        if path.exists():
            return json.loads(path.read_text())
    raise SystemExit(f"no run named {run_id}")


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if np.isnan(o) else round(float(o), 4)
    if isinstance(o, np.bool_):
        return bool(o)
    raise TypeError(type(o))


def _num(x, nd=2):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    return round(float(x), nd)


class Graph:
    """Upstream adjacency over the reaches table."""

    def __init__(self, reaches: pd.DataFrame):
        pos = pd.Series(np.arange(len(reaches)), index=reaches.hydroseq.to_numpy())
        pos = pos[~pos.index.duplicated()]
        self.dn = pos.reindex(reaches.dn_hydroseq.to_numpy()).fillna(-1).astype(int).to_numpy()
        self.children: dict[int, list[int]] = {}
        for i, d in enumerate(self.dn):
            if d >= 0:
                self.children.setdefault(int(d), []).append(i)
        self.length = reaches.length_km.to_numpy()
        self.level = reaches.level_path.to_numpy()

    def upstream(self, i: int, max_km: float) -> dict[int, float]:
        """Reaches upstream of i (inclusive) with distance in km from i's midpoint."""
        out = {i: 0.0}
        stack = [(i, self.length[i] / 2)]
        while stack:
            j, dist = stack.pop()
            for c in self.children.get(j, []):
                dc = dist + self.length[c] / 2 if c == i else dist + self.length[c]
                if dc <= max_km and c not in out:
                    out[c] = dist + self.length[c] / 2
                    stack.append((c, dc))
        return out

    def stretch(self, i: int, min_km: float = 1.2) -> list[int]:
        """The reach plus neighbours on the same stream until the stretch is ~min_km long."""
        seq, total = [i], self.length[i]
        lp = self.level[i]
        up = i
        down = i
        while total < min_km:
            grew = False
            nxt = [c for c in self.children.get(up, []) if self.level[c] == lp]
            if nxt:
                up = nxt[0]; seq.insert(0, up); total += self.length[up]; grew = True
            d = self.dn[down]
            if total < min_km and d >= 0 and self.level[d] == lp:
                down = d; seq.append(down); total += self.length[down]; grew = True
            if not grew:
                break
        return seq


# --- ranking ----------------------------------------------------------------------------------

def _origin(zip_code: str) -> tuple[float, float, object]:
    z = load("zcta")
    row = z[z["zip"] == zip_code]
    if row.empty:
        raise SystemExit(f"ZIP code {zip_code} not found in the Census ZCTA list")
    pt = row.geometry.iloc[0]
    ll = gpd.GeoSeries([pt], crs=row.crs).to_crs(CRS_LATLON).iloc[0]
    return ll.y, ll.x, pt


def _select(cands: pd.DataFrame, graph: Graph, mids: gpd.GeoSeries, n_main: int, n_also: int, n_more: int,
            default_mask: pd.Series) -> list[tuple[int, str]]:
    """Greedy pick by score with variety: per list (default view / the rest), at most 2 picks
    per stream path, at least 3 km apart, and at most 2 per stream name."""
    picked: list[tuple[int, str]] = []
    by_path: dict[tuple[bool, int], list[int]] = {}
    by_name: dict[tuple[bool, str], int] = {}
    n_default = n_other = 0
    for i in cands.index:
        is_default = bool(default_mask[i])
        if is_default and n_default >= n_main + n_also:
            continue
        if not is_default and n_other >= n_more:
            continue
        lp = (is_default, int(cands.at[i, "level_path"]))
        name = (is_default, cands.at[i, "name"])
        if len(by_path.get(lp, [])) >= 2:
            continue
        if any(mids[i].distance(mids[j]) < 3000 for j in by_path.get(lp, [])):
            continue
        if name[1] and by_name.get(name, 0) >= 2:
            continue
        if is_default:
            tier = "main" if n_default < n_main else "also"
            n_default += 1
        else:
            tier = "more"
            n_other += 1
        picked.append((i, tier))
        by_path.setdefault(lp, []).append(i)
        if name[1]:
            by_name[name] = by_name.get(name, 0) + 1
        if n_default >= n_main + n_also and n_other >= n_more:
            break
    return picked


def _unnamed(i: int, reaches: pd.DataFrame, graph: Graph) -> str:
    j, hops = graph.dn[i], 0
    while j >= 0 and hops < 200:
        nm = reaches.name.iat[j]
        if nm:
            return f"Unnamed tributary of {nm}"
        j, hops = graph.dn[j], hops + 1
    return "Unnamed stream"


class History:
    """Bulletin 42 (1955) entries: by WGS site, and placer accounts by stream."""

    def __init__(self):
        try:
            self.entries = load("history_entries")
            links = load("history_links")
        except FileNotFoundError:
            self.entries, links = None, pd.DataFrame(columns=["site_id", "entry"])
        self.by_site = dict(zip(links.site_id, links.entry))

    def site(self, site_id) -> str | None:
        if self.entries is None or site_id not in self.by_site:
            return None
        return entry_brief(self.entries.loc[self.by_site[site_id]])["text"]

    def stream(self, name: str, county: str) -> list[dict]:
        if self.entries is None or not name:
            return []
        return stream_accounts(self.entries, name, county)


def _evidence(i: int, r: pd.Series, reaches: pd.DataFrame, graph: Graph, snaps: pd.DataFrame,
              percentile: float, history: History) -> dict:
    up = graph.upstream(i, UPSTREAM_SEARCH_KM)
    near = snaps[snaps.reach.isin(up.keys())].copy()
    near["distance_km"] = near.reach.map(up).astype(float).round(1)
    is_claim = near.kind.astype(str).str.contains("claim")
    claims_up = near[is_claim]
    s = near[~is_claim].copy()
    kind_rank = s.kind.astype(object).map(
        {"placer": 0, "lode": 1, "metallic-with-gold": 2, "metallic-no-gold": 3}).fillna(3).astype(float)
    s["rank"] = kind_rank * 100 + s.distance_km - s.has_production.astype(float) * 5
    s = s.sort_values("rank").head(10)
    sources = [
        {
            "name": x["name"], "type": x["kind"], "distance_km_upstream": x["distance_km"],
            "recorded_production": bool(x["has_production"]), "assays_on_record": bool(x["has_assays"]),
            "district": x["district"] or None, "commodities": x["commodities"] or None,
            "location_uncertainty_m": int(x["uncertainty_m"]),
            "location_description": x["location_description"] or None,
            "bulletin_42_1955": history.site(x["site_id"]),
        }
        for _, x in s.iterrows()
    ]
    claim_counts = claims_up.kind.astype(str).value_counts().to_dict()
    claim_summary = {
        "placer_claims_closed": int(claim_counts.get("placer-claim-closed", 0)),
        "placer_claims_active": int(claim_counts.get("placer-claim-active", 0)),
        "lode_claims_closed": int(claim_counts.get("lode-claim-closed", 0)),
        "lode_claims_active": int(claim_counts.get("lode-claim-active", 0)),
        "nearest_placer_claim_names": sorted(
            set(claims_up[claims_up.kind.astype(str).str.startswith("placer")].sort_values("distance_km").name.head(8))
            - {""})[:5],
    }
    u = reaches.loc[list(up.keys()), ["unit_name", "lith_class", "unit_age", "unit_affinity", "length_km"]]
    u = u[u.unit_name != ""]
    geo = (u.groupby(["unit_name", "lith_class", "unit_age"])
           .agg(km=("length_km", "sum"), affinity=("unit_affinity", "first")).reset_index())
    geo["w"] = geo.km * (1 + geo.affinity.clip(lower=0))
    geo = geo.sort_values("w", ascending=False).head(4)
    return {
        "stretch": {
            "stream": r["name"] or _unnamed(i, reaches, graph),
            "county": r.county,
            "stream_order": int(r.order),
            "mean_annual_flow_cfs": _num(r.flow_cfs, 0),
            "velocity_ft_per_s": _num(r.velocity_fps, 1),
            "gradient_pct": _num(r.slope * 100, 2),
            "gradient_upstream_pct": _num(r.slope_up * 100, 2),
            "gradient_break_ratio": _num(r.break_ratio, 1),
            "tributaries_joining_at_top": int(max(r.inflows - 1, 0)),
            "elevation_m": _num(r.elev_m, 0),
            "drainage_area_km2": _num(r.drainage_km2, 1),
            "mining_district": r.district or None,
            "bedrock_or_deposit_here": {"unit": r.unit_name or None, "class": r.lith_class or None,
                                        "age": r.unit_age or None},
            "near_mapped_fault": bool(r.near_fault),
        },
        "score": {
            "total": _num(r.score, 1),
            "percentile_in_western_wa": _num(percentile, 1),
            "components_0_to_1": {
                "gold_sources_upstream": _num(r.c_gold_upstream), "documented_placer_nearby": _num(r.c_placer_near),
                "mining_district": _num(r.c_district), "favourable_rock_upstream": _num(r.c_geology),
                "gold_trap_shape": _num(r.c_trap), "name_hint": _num(r.c_name),
            },
            "multipliers": {"pannable_size": _num(r.m_pannable), "glacial_gravel_penalty": _num(r.m_glacial)},
        },
        "upstream_sources_within_15km": sources,
        "placer_accounts_on_this_stream_1955": history.stream(r["name"], r.county) or None,
        "mining_claims_within_15km_upstream": claim_summary,
        "gold_sources_upstream_breakdown": {
            "note": "weighted evidence flowing down the network, fading with distance (beyond 15 km included)",
            "lode_mines": _num(r.lode_up), "placers": _num(r.placer_up),
            "other_metal_occurrences": _num(r.metal_up), "mining_claims": _num(r.claims_up)},
        "upstream_geology": [
            {"unit": g.unit_name, "class": g.lith_class, "age": g.unit_age, "km_of_stream": round(g.km, 1),
             "gold_affinity": round(float(g.affinity), 2)} for g in geo.itertuples()],
        "land": {"status": r.land_status, "note": r.land_note, "units": r.land_units or None,
                 "large_river_bed_may_be_state_aquatic_land": bool(r.aquatic_lands_possible),
                 "aquatic_land_note": ("Beds of navigable rivers are state-owned aquatic lands; WA DNR says panning "
                                       "there needs a use authorization from its Aquatic Resources Division.")
                 if r.aquatic_lands_possible else None},
        "active_claims_here": {"count": int(r.claims_active_n), "placer": bool(r.claims_active_placer),
                               "names": r.claims_active_names or None},
        "gold_and_fish": {"status": r.rule_status, "rule": r.rule_text, "how_matched": r.rule_source,
                          "window_start_mmdd": r.rule_start or None, "window_end_mmdd": r.rule_end or None},
        "access": {"straight_line_km_to_road": _num(r.road_km), "nearest_road_type": r.road_type or None,
                   "straight_line_km_to_trail": _num(r.trail_km)},
    }


def create_run(zip_code: str, miles: float, provider: str = "claude-code", model: str = DEFAULT_MODEL,
               prompt_set: str = DEFAULT_PROMPT_SET, n_main: int = 15, n_also: int = 10, n_more: int = 40,
               max_hike_mi: float = 2.0, label: str = "", lidar: bool = True) -> dict:
    reaches = load("reaches")
    snaps = load("site_snaps")
    lat, lon, origin = _origin(zip_code)
    graph = Graph(reaches)
    history = History()
    mids = reaches.geometry.interpolate(0.5, normalized=True)
    dist_km = mids.distance(origin) / 1000
    in_radius = dist_km <= miles * MI_TO_KM
    pct = reaches.score.rank(pct=True) * 100

    cands = reaches[in_radius & (reaches.land_status != "closed")].sort_values("score", ascending=False)
    default_mask = cands.land_status.isin(["open", "open-wilderness", "check"]) & (
        cands.road_km <= max_hike_mi * MI_TO_KM)
    picks = _select(cands, graph, mids, n_main, n_also, n_more, default_mask)

    results = []
    for rank, (i, tier) in enumerate(picks, 1):
        r = reaches.loc[i]
        seq = graph.stretch(i)
        geom = gpd.GeoSeries(reaches.geometry.iloc[seq].tolist(), crs=reaches.crs).union_all()
        geom_ll = gpd.GeoSeries([geom], crs=reaches.crs).to_crs(CRS_LATLON).simplify(0.00005).iloc[0]
        mid_ll = gpd.GeoSeries([mids[i]], crs=reaches.crs).to_crs(CRS_LATLON).iloc[0]
        results.append({
            "rank": rank,
            "tier": tier,
            "reach_pos": int(i),
            "reach_seq": [int(j) for j in seq],
            "id": str(int(r.nhdplus_id)),
            "stream": r["name"] or _unnamed(i, reaches, graph),
            "county": r.county,
            "score": _num(r.score, 1),
            "distance_km": _num(dist_km[i], 1),
            "center": [round(mid_ll.x, 5), round(mid_ll.y, 5)],
            "geometry": json.loads(gpd.GeoSeries([geom_ll]).to_json())["features"][0]["geometry"],
            "stretch_km": _num(sum(graph.length[j] for j in seq), 2),
            "evidence": _evidence(i, r, reaches, graph, snaps, pct[i], history),
            "note": None,
            "note_status": "pending" if tier != "more" else "not-requested",
        })

    add_water(results, reaches, graph, mids)
    refresh_now(results)
    rid = f"{zip_code}-{int(miles)}mi-{datetime.now():%Y%m%d}-{''.join(random.choices(string.ascii_lowercase, k=4))}"
    if lidar:
        add_spots(results, reaches, graph, _run_dir(rid))

    counts = {
        "reaches_in_radius": int(in_radius.sum()),
        "closed_land_excluded": int((in_radius & (reaches.land_status == "closed")).sum()),
        "candidates": int(len(cands)),
        "default_view_candidates": int(default_mask.sum()),
        "score_p90_in_radius": _num(reaches.score[in_radius].quantile(0.9), 1),
        "score_max_in_radius": _num(reaches.score[in_radius].max(), 1),
        "score_p90_western_wa": _num(reaches.score.quantile(0.9), 1),
    }
    state = {
        "id": rid,
        "label": label,
        "created": _now(),
        "status": "ranked",
        "engine_version": ENGINE_VERSION,
        "params": {"zip": zip_code, "miles": miles, "provider": provider, "model": model,
                   "prompt_set": prompt_set, "n_main": n_main, "n_also": n_also, "n_more": n_more,
                   "max_hike_mi": max_hike_mi},
        "weights": weights_dict(),
        "data": {"reaches_built": datetime.fromtimestamp((BUILD / "reaches.parquet").stat().st_mtime,
                                                          timezone.utc).isoformat(timespec="seconds"),
                 "gold_and_fish_edition": "2021 (WDFW publication 02150)"},
        "origin": {"zip": zip_code, "lat": round(lat, 5), "lon": round(lon, 5)},
        "counts": counts,
        "usage": {"calls": 0, "input_tokens": 0, "output_tokens": 0, "api_equivalent_usd": 0.0},
        "results": results,
        "conditions_updated": _now(),
    }
    save_state(state)
    print(f"run {rid}: {len(results)} stretches ranked "
          f"({sum(r['tier'] == 'main' for r in results)} main, {sum(r['tier'] == 'also' for r in results)} also, "
          f"{sum(r['tier'] == 'more' for r in results)} more)")
    return state


# --- notes ------------------------------------------------------------------------------------

def _prompts(prompt_set: str) -> tuple[str, str]:
    d = PROMPTS / prompt_set
    return (d / "system.md").read_text(), (d / "user.md").read_text()


def _cache_key(model: str, system: str, user: str) -> str:
    return hashlib.sha256(f"{model}\n{system}\n{user}".encode()).hexdigest()


def write_notes(state: dict, concurrency: int = 3) -> dict:
    p = state["params"]
    provider = make_provider(p["provider"], p["model"])
    system, user_tpl = _prompts(p["prompt_set"])
    schema = note_schema(state.get("mode", "goldpanning"))
    CACHE.mkdir(parents=True, exist_ok=True)
    todo = [r for r in state["results"] if r["note_status"] in ("pending", "error")]
    if not todo:
        state["status"] = "noted"
        return state
    state["status"] = "noting"
    save_state(state)
    print(f"writing {len(todo)} field notes with {p['provider']}:{p['model']}")

    def one(r: dict):
        user = user_tpl.replace("{evidence}", json.dumps(r["evidence"], indent=1, default=_json_default))
        key = _cache_key(f"{p['provider']}:{p['model']}", system, user)
        cached = CACHE / f"{key}.json"
        if cached.exists():
            return r, json.loads(cached.read_text()), None, True
        last = None
        for attempt in range(3):
            try:
                c = provider.complete(system, user, schema)
                payload = {"note": c.data.model_dump(), "model": c.model, "input_tokens": c.input_tokens,
                           "output_tokens": c.output_tokens, "cost_usd": c.cost_usd, "duration_ms": c.duration_ms}
                if p["provider"] != "fake":
                    cached.write_text(json.dumps(payload))
                return r, payload, None, False
            except ProviderError as e:
                last = e
                if e.kind in ("usage-limit", "fatal"):
                    break
                time.sleep(2 * (attempt + 1))
        return r, None, last, False

    paused = None
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(one, r) for r in todo]
        for fut in as_completed(futures):
            r, payload, err, from_cache = fut.result()
            if payload:
                r["note"] = payload["note"]
                r["note_status"] = "done"
                r["note_model"] = payload["model"]
                if not from_cache:
                    u = state["usage"]
                    u["calls"] += 1
                    u["input_tokens"] += payload["input_tokens"]
                    u["output_tokens"] += payload["output_tokens"]
                    u["api_equivalent_usd"] = round(u["api_equivalent_usd"] + payload["cost_usd"], 4)
                print(f"  #{r['rank']:>2} {r['stream'][:40]:<40} {'(cached)' if from_cache else ''}")
            else:
                r["note_status"] = "error"
                r["note_error"] = str(err)
                if err and err.kind in ("usage-limit", "fatal"):
                    paused = err
                print(f"  #{r['rank']:>2} {r['stream'][:40]:<40} FAILED: {err}", file=sys.stderr)
            save_state(state)
    if paused:
        state["status"] = "paused"
        state["paused_reason"] = str(paused)
        save_state(state)
        print(f"paused: {paused}. Continue later with: gold resume {state['id']}")
    else:
        state["status"] = "noted"
        save_state(state)
    return state


# --- publish ----------------------------------------------------------------------------------

def publish(state: dict) -> None:
    mode = state.get("mode", "goldpanning")
    d = _run_dir(state["id"], mode)
    pending = sum(r["note_status"] in ("pending", "error") for r in state["results"])
    if state["status"] == "noted":
        state["status"] = "complete"
    state["published"] = _now()
    save_state(state)
    (d / "results.json").write_text(json.dumps(state, default=_json_default))
    index_path = MODE_DIRS[mode] / "index.json"
    index = json.loads(index_path.read_text()) if index_path.exists() else []
    index = [x for x in index if x["id"] != state["id"]]
    index.append({
        "id": state["id"], "label": state.get("label", ""), "zip": state["params"]["zip"],
        "miles": state["params"]["miles"], "created": state["created"], "status": state["status"],
        "model": f"{state['params']['provider']}:{state['params']['model']}", "results": len(state["results"]),
        "notes_pending": pending, "top_score": max((r["score"] for r in state["results"]), default=0),
    })
    index.sort(key=lambda x: x["created"], reverse=True)
    index_path.write_text(json.dumps(index, indent=1))
    print(f"published {state['id']} ({pending} notes pending)")


def run(zip_code: str, miles: float, **kw) -> dict:
    state = create_run(zip_code, miles, **kw)
    state = write_notes(state)
    publish(state)
    return state


def fill_spots(run_id: str) -> dict:
    """Find lidar spots for stretches that lack them, then rewrite just those notes."""
    state = load_state(run_id)
    reaches = load("reaches")
    graph = Graph(reaches)
    gained = add_spots(state["results"], reaches, graph, _run_dir(run_id), only_missing=True)
    for r in gained:
        r["note"], r["note_status"] = None, "pending"
    save_state(state)
    state = write_notes(state)
    publish(state)
    return state


def conditions(run_id: str) -> dict:
    """Refresh what the rivers are doing now (no model calls) and republish."""
    state = load_state(run_id)
    n = refresh_now(state["results"])
    state["conditions_updated"] = _now()
    print(f"current flow updated for {n} stretches")
    publish(state)
    return state


def resume(run_id: str) -> dict:
    state = load_state(run_id)
    state = write_notes(state)
    publish(state)
    return state
