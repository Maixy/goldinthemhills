"""Rockhounding runs (beach agates): rank beaches near a ZIP code, gather evidence, build 7-day
go-day calendars, and hand the notes to the shared engine (same claude -p provider, cache,
pause/resume and publishing as gold panning; runs live in runs/rockhounding/).
"""

from __future__ import annotations

import json
import random
import string
from datetime import datetime, timezone

import geopandas as gpd
import pandas as pd
from pydantic import BaseModel, Field

from gold.config import CRS_LATLON, ENGINE_VERSION
from gold.engine import run as engine
from gold.pipeline.build import load
from gold.rocks import timing
from gold.rocks.build import EXPOSURE_NAME, LEGAL_NOTES, SED_SOURCE, WEIGHTS

MI_TO_KM = 1.609344
DEFAULT_PROMPT_SET = "rocks-v2"
NOT_BEACH = {"Mud flat", "Estuary wetland", "Channel", "Man-made"}
DEFAULT_STATUSES = {"open", "check", "verify", "unknown"}
MAX_ACCESS_KM = 1.5


class SecondOpinion(BaseModel):
    verdict: str = Field(description="One of: stronger, agree, weaker.")
    reason: str


class RockNote(BaseModel):
    headline: str = Field(description="Under 90 characters, plain.")
    why: str = Field(description="2-4 plain sentences on why this beach was chosen.")
    where_to_look: list[str] = Field(description="3-5 places on this beach to search.")
    how_to_look: list[str] = Field(description="2-3 beginner tips for spotting agates.")
    cautions: list[str] = Field(description="1-4 legal and safety points.")
    second_opinion: SecondOpinion


def _num(x, nd=2):
    return engine._num(x, nd)


def _name(r) -> str:
    for n in (r.access_beach, r.access_point, r.shore_name):
        if n:
            return n
    return f"{r.county} County shoreline" if r.county else "Unnamed shoreline"


def _evidence(r, pct: float) -> dict:
    src = SED_SOURCE.get(r.sed_source)
    return {
        "beach": {
            "name": _name(r), "county": r.county, "shore_name": r.shore_name or None,
            "type": r.beach_type, "detail": r.beach_detail,
            "exposure_to_waves": EXPOSURE_NAME.get(r.exposure_code), "open_ocean": bool(r.outer_coast),
            "intertidal_width_m": _num(r.intertidal_width_m, 0), "length_m": int(r.length_m),
        },
        "score": {
            "total": _num(r.score, 1), "percentile_in_western_wa": _num(pct, 1),
            "components_0_to_1": {"gravel": _num(r.gravel), "source_rock": _num(r.source_rock),
                                  "supply": _num(r.supply), "exposure": _num(r.exposure),
                                  "name_hint": _num(r.name_hint)},
            "weights": WEIGHTS,
        },
        "source_rock_within_1_5km": {
            "units": r.rock_units or None, "volcanic_share": _num(r.volcanic_share),
            "glacial_share": _num(r.glacial_share),
            "note": "Agates form in basalt (volcanic) cavities; glacial drift and river gravels carry them in.",
        },
        "sediment_supply": {
            "main_source": src, "abundance": {"A": "abundant", "M": "moderate", "S": "scarce"}.get(r.sed_abund),
            "river_mouth_within_3km": ({"river": r.river_name, "distance_km": _num(r.river_km, 1),
                                        "drainage_km2": _num(r.river_km2, 0),
                                        "volcanic_share_upstream": _num(r.river_volcanic)}
                                       if r.river_name else None),
        },
        "land": {"status": r.legal_status, "reason": r.legal_reason, "note": LEGAL_NOTES[r.legal_status],
                 "upland_manager": r.manager or None, "land_unit": r.land_unit or None,
                 "tideland_owner": r.tideland_owner or None},
        "access": {"public_access_point": r.access_point or None, "straight_line_km": _num(r.access_km),
                   "parking": r.access_parking or None, "fee": r.access_fee or None},
        "timing": {"season": "November to March: winter storms strip sand and expose fresh gravel",
                   "tide_station": r.tide_station_name or None,
                   "best_conditions": "a daylight low tide within about three days after a storm"},
    }


def create_rock_run(zip_code: str, miles: float, provider: str = "claude-code", model: str = engine.DEFAULT_MODEL,
                    prompt_set: str = DEFAULT_PROMPT_SET, n_main: int = 15, n_also: int = 10, n_more: int = 40,
                    label: str = "", calendars: bool = True) -> dict:
    shore = load("shore")
    lat, lon, origin = engine._origin(zip_code)
    mids = shore.geometry.interpolate(0.5, normalized=True)
    dist_km = mids.distance(origin) / 1000
    in_radius = dist_km <= miles * MI_TO_KM
    pct = shore.score.rank(pct=True) * 100
    beach = ~shore.beach_type.isin(NOT_BEACH)
    cands = shore[in_radius & beach & (shore.legal_status != "closed")].sort_values("score", ascending=False)
    default = cands.legal_status.isin(DEFAULT_STATUSES) & (cands.access_km <= MAX_ACCESS_KM)

    picked, n_def, n_oth = [], 0, 0
    used_names: dict[tuple[bool, str], int] = {}
    for i in cands.index:
        is_def = bool(default[i])
        if (is_def and n_def >= n_main + n_also) or (not is_def and n_oth >= n_more):
            continue
        nm = (is_def, _name(cands.loc[i]))
        if used_names.get(nm, 0) >= 1:
            continue  # one pick per named beach or access point
        if any(mids[i].distance(mids[j]) < 1000 for j, _ in picked):
            continue
        tier = ("main" if n_def < n_main else "also") if is_def else "more"
        n_def += is_def
        n_oth += not is_def
        picked.append((i, tier))
        used_names[nm] = 1
        if n_def >= n_main + n_also and n_oth >= n_more:
            break

    results = []
    for rank, (i, tier) in enumerate(picked, 1):
        r = shore.loc[i]
        geom_ll = gpd.GeoSeries([r.geometry], crs=shore.crs).to_crs(CRS_LATLON).simplify(0.00003).iloc[0]
        mid_ll = gpd.GeoSeries([mids[i]], crs=shore.crs).to_crs(CRS_LATLON).iloc[0]
        results.append({
            "rank": rank, "tier": tier, "id": str(int(r.unit_id)), "stream": _name(r), "county": r.county,
            "score": _num(r.score, 1), "distance_km": _num(dist_km[i], 1),
            "center": [round(mid_ll.x, 5), round(mid_ll.y, 5)],
            "geometry": json.loads(gpd.GeoSeries([geom_ll]).to_json())["features"][0]["geometry"],
            "access_lonlat": r.access_lonlat if isinstance(r.access_lonlat, list) else None,
            "beach": {"lat": round(mid_ll.y, 5), "lon": round(mid_ll.x, 5), "tide_station": r.tide_station,
                      "buoy": r.buoy, "outer_coast": bool(r.outer_coast), "exposure_code": r.exposure_code},
            "evidence": _evidence(r, pct[i]),
            "calendar": None,
            "note": None,
            "note_status": "pending" if tier != "more" else "not-requested",
        })
    if calendars:
        refresh_calendars(results)

    rid = (f"{zip_code}-{int(miles)}mi-agates-{datetime.now():%Y%m%d}-"
           f"{''.join(random.choices(string.ascii_lowercase, k=4))}")
    state = {
        "id": rid, "mode": "rockhounding", "kind": "beach-agates", "label": label, "created": engine._now(),
        "status": "ranked", "engine_version": ENGINE_VERSION,
        "params": {"zip": zip_code, "miles": miles, "provider": provider, "model": model, "prompt_set": prompt_set,
                   "n_main": n_main, "n_also": n_also, "n_more": n_more, "max_access_km": MAX_ACCESS_KM},
        "weights": WEIGHTS,
        "origin": {"zip": zip_code, "lat": round(lat, 5), "lon": round(lon, 5)},
        "counts": {"shore_units_in_radius": int(in_radius.sum()),
                   "closed_excluded": int((in_radius & beach & (shore.legal_status == "closed")).sum()),
                   "candidates": int(len(cands)), "default_view_candidates": int(default.sum()),
                   "score_max_in_radius": _num(shore.score[in_radius & beach].max(), 1),
                   "score_p90_western_wa": _num(shore.score[beach].quantile(0.9), 1)},
        "usage": {"calls": 0, "input_tokens": 0, "output_tokens": 0, "api_equivalent_usd": 0.0},
        "results": results,
        "conditions_updated": engine._now(),
    }
    engine.save_state(state)
    print(f"run {rid}: {len(results)} beaches ranked "
          f"({sum(r['tier'] == 'main' for r in results)} main, {sum(r['tier'] == 'also' for r in results)} also, "
          f"{sum(r['tier'] == 'more' for r in results)} more)")
    return state


def refresh_calendars(results: list[dict]) -> int:
    n = 0
    for r in results:
        if r["tier"] == "more":
            continue
        try:
            r["calendar"] = timing.calendar(r["beach"])
            n += 1
        except Exception as e:  # a flaky service should not sink a run
            print(f"  calendar for #{r['rank']} failed: {e}")
    good = sum(1 for r in results if r.get("calendar") for d in r["calendar"]["days"] if d["rating"] in ("great", "good"))
    print(f"  calendars: {n} beaches, {good} good-or-great days in the next week")
    return n


def conditions(run_id: str) -> dict:
    state = engine.load_state(run_id)
    if state.get("kind") == "river":
        from gold.engine.water import refresh_now
        refresh_now(state["results"])
    else:
        refresh_calendars(state["results"])
    state["conditions_updated"] = engine._now()
    engine.publish(state)
    return state


def run(zip_code: str, miles: float, notes: bool = True, **kw) -> dict:
    state = create_rock_run(zip_code, miles, **kw)
    if notes:
        state = engine.write_notes(state)
    engine.publish(state)
    return state
