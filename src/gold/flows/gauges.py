"""USGS stream gauges: when is the water low, has a flood moved gravel since last season,
and what is the river doing right now.

Source: the USGS Water Data OGC API (api.waterdata.usgs.gov), daily mean discharge (00060/00003)
and the latest instantaneous value. No key needed for this volume.

A stretch gets a gauge on its own stream (up or downstream, similar drainage) when there is one,
or else a nearby gauge of similar size used as a guide. Gauge flows are scaled to the stretch by the
ratio of NHDPlus mean annual flows, so "est. here" numbers are rough.
"""

from __future__ import annotations

import json
import math
import re
import time
from datetime import date, datetime, timedelta, timezone

import geopandas as gpd
import numpy as np
import pandas as pd
import requests

from gold.config import BUILD, CRS_LATLON, CRS_METRIC, RAW
from gold.fetch import SESSION

API = "https://api.waterdata.usgs.gov/ogcapi/v0/collections"
DAILY_DIR = RAW / "usgs" / "daily"
YEARS = 30
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _get_json(url: str, params: dict | None = None) -> dict:
    for attempt in range(5):
        try:
            r = SESSION.get(url, params=params, timeout=120)
            if r.status_code == 429:
                time.sleep(10 * (attempt + 1)); continue
            r.raise_for_status()
            return r.json()
        except requests.RequestException:
            if attempt == 4:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError(f"gave up on {url}")


def _paged(collection: str, params: dict) -> list[dict]:
    out, url, p = [], f"{API}/{collection}/items", {"f": "json", "limit": 10000, **params}
    while url:
        d = _get_json(url, p)
        out += d.get("features", [])
        url = next((l["href"] for l in d.get("links", []) if l.get("rel") == "next"), None)
        p = None
    return out


# --- build: gauge list snapped to the stream network -----------------------------------------

def _stream_name(site_name: str) -> str:
    s = re.split(r"\s+(?:NEAR|NR|AT|BELOW|BLW|BL|ABOVE|ABV|AB|AT MOUTH|TRIB)\b", site_name.upper())[0]
    s = s.replace(" R ", " RIVER ").replace(" CR ", " CREEK ")
    s = re.sub(r"\bR$", "RIVER", s)
    s = re.sub(r"\bCR$", "CREEK", s)
    s = re.sub(r"\bN F\b|\bNF\b", "NORTH FORK", s)
    s = re.sub(r"\bS F\b|\bSF\b", "SOUTH FORK", s)
    s = re.sub(r"\bM F\b|\bMF\b", "MIDDLE FORK", s)
    return s.title()


def build_gauges(bbox: tuple[float, float, float, float]) -> gpd.GeoDataFrame:
    from gold.pipeline.build import load

    raw = RAW / "usgs" / "gauges.json"
    raw.parent.mkdir(parents=True, exist_ok=True)
    feats = _paged("time-series-metadata", {"bbox": ",".join(map(str, bbox)), "parameter_code": "00060",
                                            "statistic_id": "00003"})
    raw.write_text(json.dumps(feats))
    cutoff = (date.today() - timedelta(days=60)).isoformat()
    rows = []
    for f in feats:
        p = f["properties"]
        if not f.get("geometry") or (p.get("end") or "") < cutoff:
            continue
        rows.append({"gauge_id": p["monitoring_location_id"], "daily_begin": (p.get("begin") or "")[:10],
                     "lon": f["geometry"]["coordinates"][0], "lat": f["geometry"]["coordinates"][1]})
    g = pd.DataFrame(rows).drop_duplicates("gauge_id")
    names = {}
    for chunk in np.array_split(g.gauge_id.to_numpy(), max(1, len(g) // 80)):
        for f in _paged("monitoring-locations", {"id": ",".join(chunk)}):
            names[f["id"]] = f["properties"]["monitoring_location_name"]
    g["name"] = g.gauge_id.map(names).fillna("")
    g = gpd.GeoDataFrame(g, geometry=gpd.points_from_xy(g.lon, g.lat), crs=CRS_LATLON).to_crs(CRS_METRIC)
    region = load("region").geometry.iloc[0].buffer(2000)
    g = g[g.within(region)].reset_index(drop=True)

    reaches = load("reaches")[["name", "order", "drainage_km2", "flow_cfs", "geometry"]]
    reach_pos, how = [], []
    for row in g.itertuples():
        idx = reaches.sindex.query(row.geometry.buffer(400), predicate="intersects")
        cand = reaches.iloc[idx]
        if cand.empty:
            reach_pos.append(-1); how.append("none"); continue
        d = cand.distance(row.geometry)
        stream = _stream_name(row.name)
        named = cand[cand.name.str.lower() == stream.lower()]
        if not named.empty:
            pick = d[named.index].idxmin(); how.append("name")
        else:
            big = cand[cand.order >= cand.order.max() - 1]
            pick = d[big.index].idxmin(); how.append("nearest")
        reach_pos.append(int(reaches.index.get_loc(pick)))
    g["reach"] = reach_pos
    g["snap_how"] = how
    g["reach_name"] = [reaches.name.iat[k] if k >= 0 else "" for k in reach_pos]
    wrong_stream = (g.snap_how == "nearest") & (g.reach_name != "")
    works = g.name.str.contains(r"\b(?:CANAL|FLUME|DIVERSION|DITCH|POWERHOUSE|TAILRACE)\b", regex=True)
    g = g[(g.reach >= 0) & ~wrong_stream & ~works].reset_index(drop=True)
    g["drainage_km2"] = reaches.drainage_km2.to_numpy()[g.reach]
    g["flow_cfs"] = reaches.flow_cfs.to_numpy()[g.reach]
    return g.drop(columns=["lon", "lat"])


# --- daily values and statistics -------------------------------------------------------------

def daily(gauge_id: str, max_age_hours: float = 20) -> pd.Series:
    """Daily mean discharge for the last YEARS years, cached and topped up when stale."""
    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    path = DAILY_DIR / f"{gauge_id}.parquet"
    old = pd.read_parquet(path).value if path.exists() else pd.Series(dtype=float)
    fresh = path.exists() and time.time() - path.stat().st_mtime < max_age_hours * 3600
    if fresh:
        return old
    start = (old.index.max() - pd.Timedelta(days=45)).date() if len(old) else \
        date(date.today().year - YEARS, 10, 1)
    feats = _paged("daily", {"monitoring_location_id": gauge_id, "parameter_code": "00060",
                             "statistic_id": "00003", "time": f"{start.isoformat()}/..",
                             "properties": "time,value"})
    new = pd.Series({pd.Timestamp(f["properties"]["time"]): float(f["properties"]["value"])
                     for f in feats if f["properties"].get("value") not in (None, "")}, dtype=float)
    keep = old[old.index < pd.Timestamp(start)] if len(old) else None
    s = pd.concat([keep, new]).sort_index() if keep is not None else new.sort_index()
    s = s[~s.index.duplicated(keep="last")]
    s.to_frame("value").to_parquet(path)
    return s


def latest(gauge_id: str) -> tuple[str, float] | None:
    try:
        feats = _get_json(f"{API}/latest-continuous/items",
                          {"f": "json", "monitoring_location_id": gauge_id, "parameter_code": "00060"})
    except Exception:
        return None
    for f in feats.get("features", []):
        v = f["properties"].get("value")
        if v not in (None, ""):
            return f["properties"]["time"], float(v)
    return None


def _season_start(today: date) -> date:
    """Start of the current high-water season: the most recent Oct 1."""
    return date(today.year if today.month >= 10 else today.year - 1, 10, 1)


def summarize(s: pd.Series, scale: float, today: date | None = None) -> dict:
    """History-only facts (stable, safe to show the writer) for a gauge scaled to a stretch."""
    today = today or date.today()
    s = s[s.index >= pd.Timestamp(today.year - YEARS, 10, 1)]
    monthly = s.groupby(s.index.month).median().reindex(range(1, 13))
    here = (monthly * scale).round(0)
    low = float(here.min())
    low_months = [m for m in range(1, 13) if here[m] <= low * 1.35]
    wy = s.index.year + (s.index.month >= 10)
    ann_max = s.groupby(wy).max()
    ann_max = ann_max[ann_max.index < wy.max()]  # complete water years only
    typical_peak = float(ann_max.median()) if len(ann_max) else math.nan
    since = _season_start(today)
    season = s[s.index >= pd.Timestamp(since)]
    last = s[(s.index >= pd.Timestamp(since.year - 1, 10, 1)) & (s.index < pd.Timestamp(since))]
    def flood(part: pd.Series, label: str) -> dict | None:
        if part.empty or not typical_peak:
            return None
        mx = float(part.max())
        return {"season": label, "biggest_daily_flow_cfs_at_gauge": round(mx),
                "date": part.idxmax().date().isoformat(),
                "vs_typical_yearly_peak": round(mx / typical_peak, 2)}
    vals = here.dropna()
    flat = bool(len(vals) == 12 and vals.min() > 0 and vals.max() / vals.min() < 2.0)
    return {
        "flow_looks_regulated": flat,
        "median_flow_by_month_cfs_est_here": {MONTHS[m - 1]: int(here[m]) for m in range(1, 13)
                                              if not math.isnan(here[m])},
        "low_water_months": [MONTHS[m - 1] for m in low_months],
        "typical_yearly_peak_daily_flow_cfs_at_gauge": round(typical_peak) if typical_peak == typical_peak else None,
        "floods": [x for x in (flood(last, f"{since.year - 1}-{since.year % 100:02d} winter"),
                               flood(season, f"{since.year}-{(since.year + 1) % 100:02d} season so far")) if x],
        "record_years": int(len(ann_max)),
    }


def current(gauge_id: str, s: pd.Series, scale: float) -> dict | None:
    """Right now at the gauge, ranked against the same week in past years."""
    got = latest(gauge_id)
    if got is None and len(s):
        got = (s.index.max().isoformat(), float(s.iloc[-1]))
    if got is None:
        return None
    t, v = got
    when = pd.Timestamp(t)
    naive = when.tz_convert(None) if when.tzinfo else when
    doy = naive.day_of_year
    hist = s[s.index < naive - pd.Timedelta(days=30)]
    d = (hist.index.day_of_year - doy) % 366
    window = hist[(d <= 7) | (d >= 359)]
    pct = float((window < v).mean() * 100) if len(window) > 50 else None
    level = None if pct is None else (
        "very low" if pct < 10 else "low" if pct < 30 else "normal" if pct < 70 else
        "high" if pct < 90 else "very high")
    return {"time": when.isoformat(), "flow_cfs_at_gauge": round(v), "flow_cfs_est_here": round(v * scale),
            "percentile_for_date": None if pct is None else round(pct), "level": level}


# --- picking a gauge for a stretch -----------------------------------------------------------

def pick(i: int, graph, reaches: pd.DataFrame, gauges: pd.DataFrame, mid, exclude: set | None = None) -> dict | None:
    if gauges is None or gauges.empty:
        return None
    by_reach = {int(r): k for k, r in enumerate(gauges.reach)}
    area = reaches.drainage_km2.to_numpy()
    flow = reaches.flow_cfs.to_numpy()
    here_a = max(area[i], 0.1)
    best = None

    regulated = gauges.name.str.contains(
        r"POWERPLANT|POWERHOUSE|\bDAM\b|RESERVOIR|DIVERSION|\bLAKE\b", regex=True).to_numpy()

    exclude = exclude or set()

    def consider(k: int, relation: str, km: float):
        nonlocal best
        g = gauges.iloc[k]
        if g.gauge_id in exclude:
            return
        ratio = max(g.drainage_km2, 0.1) / here_a
        if not (0.05 <= ratio <= 20):
            return
        cost = abs(math.log(ratio)) + km / 100
        if best is None or cost < best[0]:
            best = (cost, k, relation, km)

    j, km, hops = i, 0.0, 0
    while j >= 0 and km <= 100 and hops < 5000:
        if j in by_reach:
            consider(by_reach[j], "downstream", km)
        km += graph.length[j]
        j = graph.dn[j]; hops += 1
    for j, km in graph.upstream(i, 50).items():
        if j in by_reach and j != i:
            consider(by_reach[j], "upstream", km)
    if best is None:
        d = gauges.distance(mid) / 1000
        for k in np.argsort(d.to_numpy())[:20]:
            if d.iat[k] > 40:
                break
            g = gauges.iloc[k]
            ratio = max(g.drainage_km2, 0.1) / here_a
            if 0.1 <= ratio <= 10 and g.gauge_id not in exclude:
                cost = abs(math.log(ratio)) + d.iat[k] / 20 + (2 if regulated[k] else 0)
                if best is None or cost < best[0]:
                    best = (cost, int(k), "nearby", float(d.iat[k]))
    if best is None:
        return None
    _, k, relation, km = best
    g = gauges.iloc[k]
    gf = flow[int(g.reach)]
    scale = (flow[i] / gf) if gf and flow[i] and gf > 0 else here_a / max(g.drainage_km2, 0.1)
    same = relation in ("upstream", "downstream")
    return {"gauge_id": g.gauge_id, "gauge_name": re.sub(r"\s+", " ", g["name"]).title().replace(", Wa", ", WA"),
            "relation": relation, "distance_km": round(km, 1), "same_stream": same,
            "regulated": bool(regulated[k]),
            "scale_to_here": round(float(scale), 3)}
