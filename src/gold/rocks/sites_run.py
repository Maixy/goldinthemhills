"""Rockhounding runs for in-place mineral sites (mountains and east side): documented gem,
crystal and specimen-mineral localities near a ZIP code, anywhere in Washington."""

from __future__ import annotations

import random
import string
from datetime import datetime

import geopandas as gpd

from gold.config import CRS_LATLON, ENGINE_VERSION
from gold.engine import run as engine
from gold.pipeline.build import load
from gold.rocks.sites import LEGAL_NOTES, WEIGHTS
from gold.spots import terrain

MI_TO_KM = 1.609344
DEFAULT_PROMPT_SET = "rocks-sites-v1"
DEFAULT_STATUSES = {"open", "check", "verify"}


def _num(x, nd=2):
    return engine._num(x, nd)


def _evidence(r, g, pct: float) -> dict:
    ks = set(r.kinds.split(","))
    near = g[(~g.map_only) & (g.index != r.name) & (g.distance(r.geometry) < 5000)]
    near = near[[bool(ks & set(k.split(","))) for k in near.kinds]] if len(near) else near
    return {
        "site": {"name": r["name"], "county": r.county, "materials": r.materials, "recorded_as": r.mineral or None,
                 "description": r.description or None, "location": r.location or None, "source": r.source,
                 "location_accuracy": r.accuracy or None, "east_of_cascades": bool(r.east)},
        "score": {"total": _num(r.score, 1), "percentile_in_washington": _num(pct, 1),
                  "components_0_to_1": {"record_quality": _num(r.record), "nearby_sites_same_material": _num(r.cluster),
                                        "host_rock_within_1km": _num(r.host_share), "access": _num(r.access),
                                        "material_appeal": _num(r.appeal)},
                  "weights": WEIGHTS},
        "nearby_sites_same_material_within_5km": [
            {"name": x["name"], "materials": x.materials, "distance_km": round(float(x.geometry.distance(r.geometry)) / 1000, 1),
             "description": x.description or None} for _, x in near.head(5).iterrows()] or None,
        "rock_within_1km": r.rock_units or None,
        "terrain": {"elevation_m": _num(r.elev_m, 0), "likely_season": r.season,
                    "season_months": [int(m) for m in str(r.season_months).split(",") if m]},
        "land": {"status": r.legal_status, "reason": r.legal_reason, "note": LEGAL_NOTES[r.legal_status],
                 "active_mining_claim_within_400m": bool(r.active_claim_nearby), "manager": r.manager or None,
                 "land_unit": r.land_unit or None},
        "access": {"straight_line_km_to_road": _num(r.road_km), "straight_line_km_to_trail": _num(r.trail_km)},
    }


def create_sites_run(zip_code: str, miles: float, provider: str = "claude-code", model: str = engine.DEFAULT_MODEL,
                     prompt_set: str = DEFAULT_PROMPT_SET, n_main: int = 15, n_also: int = 10, n_more: int = 40,
                     max_hike_mi: float = 2.0, label: str = "", lidar: bool = True) -> dict:
    g = load("mineral_sites")
    lat, lon, origin = engine._origin(zip_code)
    dist_km = g.distance(origin) / 1000
    in_r = dist_km <= miles * MI_TO_KM
    col = ~g.map_only
    pct = g.score.where(col).rank(pct=True) * 100
    cands = g[in_r & col & (g.legal_status != "closed")].sort_values("score", ascending=False)
    default = cands.legal_status.isin(DEFAULT_STATUSES) & (cands.road_km <= max_hike_mi * MI_TO_KM)
    picked, n_def, n_oth, names = [], 0, 0, set()
    for i in cands.index:
        is_def = bool(default[i])
        if (is_def and n_def >= n_main + n_also) or (not is_def and n_oth >= n_more):
            continue
        nm = (is_def, cands.at[i, "name"])
        if nm in names or any(g.geometry[i].distance(g.geometry[j]) < 500 for j, _ in picked):
            continue
        tier = ("main" if n_def < n_main else "also") if is_def else "more"
        n_def += is_def
        n_oth += not is_def
        names.add(nm)
        picked.append((i, tier))
    rid = (f"{zip_code}-{int(miles)}mi-sites-{datetime.now():%Y%m%d}-"
           f"{''.join(random.choices(string.ascii_lowercase, k=4))}")
    run_dir = engine._run_dir(rid, "rockhounding")
    results = []
    ll = g.to_crs(CRS_LATLON).geometry
    for rank, (i, tier) in enumerate(picked, 1):
        r = g.loc[i]
        p = ll[i]
        res = {
            "rank": rank, "tier": tier, "id": r.site_id, "stream": r["name"], "county": r.county,
            "score": _num(r.score, 1), "distance_km": _num(dist_km[i], 1), "center": [round(p.x, 5), round(p.y, 5)],
            "geometry": {"type": "Point", "coordinates": [round(p.x, 5), round(p.y, 5)]},
            "materials": [k for k in r.kinds.split(",")], "evidence": _evidence(r, g, pct[i]),
            "note": None, "note_status": "pending" if tier != "more" else "not-requested",
        }
        if lidar and tier != "more":
            try:
                ov = terrain.point_overlay(r.site_id, r.geometry.x, r.geometry.y, run_dir / "terrain" / f"{r.site_id}.png")
                res["terrain"] = {"spots": [], "overlay": ov} if ov else None
            except Exception as e:
                print(f"  terrain for #{rank} failed: {e}")
        results.append(res)
    state = {
        "id": rid, "mode": "rockhounding", "kind": "sites", "label": label, "created": engine._now(),
        "status": "ranked", "engine_version": ENGINE_VERSION,
        "params": {"zip": zip_code, "miles": miles, "provider": provider, "model": model, "prompt_set": prompt_set,
                   "n_main": n_main, "n_also": n_also, "n_more": n_more, "max_hike_mi": max_hike_mi},
        "weights": WEIGHTS, "origin": {"zip": zip_code, "lat": round(lat, 5), "lon": round(lon, 5)},
        "counts": {"sites_in_radius": int((in_r & col).sum()), "closed_excluded": int((in_r & col & (g.legal_status == "closed")).sum()),
                   "candidates": int(len(cands)), "score_max_in_radius": _num(g.score[in_r & col].max(), 1),
                   "score_p90_washington": _num(g.score[col].quantile(0.9), 1)},
        "usage": {"calls": 0, "input_tokens": 0, "output_tokens": 0, "api_equivalent_usd": 0.0},
        "results": results,
    }
    engine.save_state(state)
    print(f"run {rid}: {len(results)} sites ranked ({sum(r['tier'] == 'main' for r in results)} main, "
          f"{sum(r['tier'] == 'also' for r in results)} also, {sum(r['tier'] == 'more' for r in results)} more)")
    return state
