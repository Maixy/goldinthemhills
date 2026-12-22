"""Inland rockhounding runs: rank river and creek stretches near a ZIP code for float collecting
(jade, petrified wood, agate and jasper, quartz crystals, garnet, other gems) on gravel bars.

Reuses the gold tool almost entirely: its stream network and stretch picking, USGS gauge timing
(best low-water months, recent floods), lidar gravel-bar pins and terrain tint, and the shared
note engine. Runs live in runs/rockhounding/ next to the beach runs.
"""

from __future__ import annotations

import json
import random
import string
from datetime import datetime

import geopandas as gpd
import numpy as np
import pandas as pd

from gold.config import CRS_LATLON, ENGINE_VERSION
from gold.engine import run as engine
from gold.engine.spots import add_spots
from gold.engine.water import add_water, refresh_now
from gold.pipeline.build import load
from gold.rocks.inland import HOST, MATERIALS, WEIGHTS
from gold.score.features import snap

MI_TO_KM = 1.609344
DEFAULT_PROMPT_SET = "rocks-river-v1"
DEFAULT_STATUSES = {"open", "check", "verify"}
LEGAL_NOTES = {
    "open": "Personal rock collecting is generally allowed here (hand tools, reasonable amounts, not for sale).",
    "verify": "Collecting rules are unclear here; confirm with the land manager before taking anything.",
    "check": "Check the land manager's rules before collecting.",
    "private": "Private land: collect only with the owner's permission.",
    "closed": "Collecting is not allowed here.",
}
SPOT_HINTS = {
    "bar": "Walk the head of the bar and its edge along the main current, where the largest and heaviest "
           "stones were dropped; scan wet stones and turn over the cobbles.",
    "gradient": "Where a steep run flattens out the river drops its biggest stones: check the first bars and "
                "cobble patches below it.",
    "narrows": "Bedrock pinches trap heavy cobbles just downstream; look at the gravel below the narrows.",
    "bench": "Older, higher gravels: check cut banks and tree roots for rounded river cobbles.",
    "confluence": "A side creek brings its own stones: check the bar where it joins and just below.",
}


def _num(x, nd=2):
    return engine._num(x, nd)


def _materials(row: pd.Series) -> list[dict]:
    best = row["rock_score"]
    out = []
    for kind, label in MATERIALS.items():
        sc = row[f"{kind}_score"]
        if sc >= max(30, 0.75 * best):
            out.append({"material": label, "key": kind, "score": _num(sc, 1),
                        "host_rock_km_upstream_faded": _num(row[f"{kind}_host_km"], 1),
                        "documented_sites_upstream_faded": _num(row[f"{kind}_sites"], 2)})
    return sorted(out, key=lambda m: -m["score"])


def _evidence(i: int, r: pd.Series, rr: pd.Series, reaches, graph, site_pos: pd.DataFrame,
              geo_text: pd.Series, pct: float) -> dict:
    up = graph.upstream(i, 25.0)
    mats = _materials(rr)
    keys = {m["key"] for m in mats}
    near = site_pos[site_pos.reach.isin(up.keys())].copy()
    near["distance_km"] = near.reach.map(up).astype(float).round(1)
    want = keys | {"jade_host"} if "jade" in keys else keys
    near = near[[bool(set(k.split(",")) & want) for k in near.kinds]] if len(near) else near
    sites = [{"name": x["name"], "materials": x["kinds"].replace("jade_host", "serpentinite (jade host rock)"),
              "distance_km_upstream": x["distance_km"], "description": x["description"] or None,
              "source": x["source"]} for _, x in near.sort_values("distance_km").head(8).iterrows()]
    # Host-rock units upstream for the top materials.
    units = reaches.loc[list(up.keys()), ["unit", "unit_name", "lith_class", "length_km"]]
    host_units = []
    for m in mats[:2]:
        classes, pat, _ = HOST[m["key"]]
        txt = units.unit.map(geo_text).fillna("")
        ok = units.lith_class.isin([c for c, w in classes.items() if w >= 0.25]) | txt.str.contains(pat, regex=True)
        g = units[ok].groupby(["unit_name", "lith_class"]).length_km.sum().sort_values(ascending=False).head(3)
        host_units += [{"for": m["material"], "unit": u, "class": c, "km_of_stream": round(float(v), 1)}
                       for (u, c), v in g.items()]
    return {
        "stretch": {
            "stream": r["name"] or engine._unnamed(i, reaches, graph), "county": r.county,
            "stream_order": int(r.order), "mean_annual_flow_cfs": _num(r.flow_cfs, 0),
            "gradient_pct": _num(r.slope * 100, 2), "elevation_m": _num(r.elev_m, 0),
            "drainage_area_km2": _num(r.drainage_km2, 1),
        },
        "score": {"total": _num(rr.rock_score, 1), "percentile_in_western_wa": _num(pct, 1),
                  "gravel_bars_0_to_1": _num(rr.gravel), "weights": WEIGHTS},
        "materials": mats,
        "documented_sites_upstream_within_25km": sites or None,
        "host_rock_upstream": host_units or None,
        "land": {"status": rr.rock_legal, "reason": rr.rock_legal_reason, "note": LEGAL_NOTES[rr.rock_legal],
                 "units": r.land_units or None},
        "access": {"straight_line_km_to_road": _num(r.road_km), "nearest_road_type": r.road_type or None,
                   "straight_line_km_to_trail": _num(r.trail_km)},
    }


def create_river_run(zip_code: str, miles: float, provider: str = "claude-code", model: str = engine.DEFAULT_MODEL,
                     prompt_set: str = DEFAULT_PROMPT_SET, n_main: int = 15, n_also: int = 10, n_more: int = 40,
                     max_hike_mi: float = 2.0, material: str | None = None, label: str = "",
                     lidar: bool = True) -> dict:
    reaches = load("reaches")
    rock = load("rock_reaches")
    if material:
        if material not in MATERIALS:
            raise SystemExit(f"unknown material {material!r}; choose from {', '.join(MATERIALS)}")
        rock = rock.assign(rock_score=rock[f"{material}_score"], rock_kind=material)
    graph = engine.Graph(reaches)
    lat, lon, origin = engine._origin(zip_code)
    mids = reaches.geometry.interpolate(0.5, normalized=True)
    dist_km = mids.distance(origin) / 1000
    in_radius = dist_km <= miles * MI_TO_KM
    pct = rock.rock_score.rank(pct=True) * 100
    ok = in_radius & (rock.rock_legal != "closed") & (rock.rock_score > 0)
    cands = reaches[ok].assign(score=rock.rock_score[ok]).sort_values("score", ascending=False)
    default = rock.rock_legal[cands.index].isin(DEFAULT_STATUSES) & (cands.road_km <= max_hike_mi * MI_TO_KM)
    picks = engine._select(cands, graph, mids, n_main, n_also, n_more, default)

    sites = load("rock_sites")
    sp = snap(sites, reaches[["geometry"]], pd.Series(2000.0, index=sites.index))
    site_pos = sites.assign(reach=sp.reindex(sites.index).fillna(-1).astype(int))
    site_pos = site_pos[site_pos.reach >= 0]
    geo = load("geology")
    geo_text = (geo.unit_name.astype(str) + " " + geo.description.astype(str)).str.lower().groupby(geo.unit.to_numpy()).first()

    results = []
    for rank, (i, tier) in enumerate(picks, 1):
        r, rr = reaches.loc[i], rock.loc[i]
        seq = graph.stretch(i)
        geom = gpd.GeoSeries(reaches.geometry.iloc[seq].tolist(), crs=reaches.crs).union_all()
        geom_ll = gpd.GeoSeries([geom], crs=reaches.crs).to_crs(CRS_LATLON).simplify(0.00005).iloc[0]
        mid_ll = gpd.GeoSeries([mids[i]], crs=reaches.crs).to_crs(CRS_LATLON).iloc[0]
        ev = _evidence(i, r, rr, reaches, graph, site_pos, geo_text, pct[i])
        results.append({
            "rank": rank, "tier": tier, "reach_pos": int(i), "reach_seq": [int(j) for j in seq],
            "id": str(int(r.nhdplus_id)), "stream": ev["stretch"]["stream"], "county": r.county,
            "score": _num(rr.rock_score, 1), "distance_km": _num(dist_km[i], 1),
            "center": [round(mid_ll.x, 5), round(mid_ll.y, 5)],
            "geometry": json.loads(gpd.GeoSeries([geom_ll]).to_json())["features"][0]["geometry"],
            "stretch_km": _num(sum(graph.length[j] for j in seq), 2),
            "materials": [m["key"] for m in ev["materials"]],
            "evidence": ev, "note": None,
            "note_status": "pending" if tier != "more" else "not-requested",
        })
    add_water(results, reaches, graph, mids)
    refresh_now(results)
    rid = (f"{zip_code}-{int(miles)}mi-{material or 'rivers'}-{datetime.now():%Y%m%d}-"
           f"{''.join(random.choices(string.ascii_lowercase, k=4))}")
    if lidar:
        add_spots(results, reaches, graph, engine._run_dir(rid, "rockhounding"), hints=SPOT_HINTS)
    # Documented sites within the radius, for the map.
    s_ll = sites.to_crs(CRS_LATLON)
    in_r = sites.distance(origin) / 1000 <= miles * MI_TO_KM
    state = {
        "id": rid, "mode": "rockhounding", "kind": "river", "material": material, "label": label,
        "created": engine._now(), "status": "ranked", "engine_version": ENGINE_VERSION,
        "params": {"zip": zip_code, "miles": miles, "provider": provider, "model": model, "prompt_set": prompt_set,
                   "n_main": n_main, "n_also": n_also, "n_more": n_more, "max_hike_mi": max_hike_mi},
        "weights": WEIGHTS,
        "origin": {"zip": zip_code, "lat": round(lat, 5), "lon": round(lon, 5)},
        "counts": {"reaches_in_radius": int(in_radius.sum()), "candidates": int(len(cands)),
                   "closed_land_excluded": int((in_radius & (rock.rock_legal == "closed")).sum()),
                   "score_max_in_radius": _num(rock.rock_score[in_radius].max(), 1),
                   "score_p90_western_wa": _num(rock.rock_score.quantile(0.9), 1)},
        "sites": [{"name": s["name"], "materials": s["kinds"].replace("jade_host", "serpentinite"),
                   "description": s["description"] or None, "lon": round(g.x, 5), "lat": round(g.y, 5)}
                  for (_, s), g in zip(sites[in_r].iterrows(), s_ll[in_r].geometry)],
        "usage": {"calls": 0, "input_tokens": 0, "output_tokens": 0, "api_equivalent_usd": 0.0},
        "results": results,
        "conditions_updated": engine._now(),
    }
    engine.save_state(state)
    print(f"run {rid}: {len(results)} stretches ranked "
          f"({sum(r['tier'] == 'main' for r in results)} main, {sum(r['tier'] == 'also' for r in results)} also, "
          f"{sum(r['tier'] == 'more' for r in results)} more)")
    return state
