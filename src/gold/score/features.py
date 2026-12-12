"""Per-reach evidence for western Washington, computed once per data build.

Every stream reach (an NHDPlus HR flowline, typically a few hundred metres to ~2 km)
gets a set of separate, explainable signals. `score.py` combines them; `legal.py`
adds land status and work windows. Nothing here depends on a user's ZIP code, so the
result is cached as data/build/reaches.parquet and every run reuses it.

The core idea is network accumulation: evidence at a reach (a mine, a placer, a
favourable rock unit) flows downstream, fading with distance, so a reach scores
high when gold sources sit upstream of it, not merely near it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import geopandas as gpd
import numpy as np
import pandas as pd

from gold.config import CRS_METRIC
from gold.pipeline.build import load


@dataclass(frozen=True)
class Params:
    decay_upstream_km: float = 12.0  # how far gold from a source is carried in meaningful amounts
    decay_local_km: float = 3.0  # "a known placer is right here"
    snap_lode_min_m: float = 800.0  # lode sites sit on hillsides: snap to a stream this far away
    snap_max_m: float = 3000.0


P = Params()

NAME_HINT_RE = re.compile(r"\b(gold|nugget|placer|bonanza|eldorado|el dorado|ophir|color|colour|sluice)\b", re.I)


# --- network helpers ----------------------------------------------------------------------------

class Network:
    """Index arrays for walking the flow network by HydroSeq."""

    def __init__(self, streams: pd.DataFrame):
        self.n = len(streams)
        hs = streams.HydroSeq.to_numpy()
        pos = pd.Series(np.arange(self.n), index=hs)
        pos = pos[~pos.index.duplicated()]
        self.dn = pos.reindex(streams.DnHydroSeq.to_numpy()).fillna(-1).astype(int).to_numpy()
        self.up = pos.reindex(streams.UpHydroSeq.to_numpy()).fillna(-1).astype(int).to_numpy()
        self.upstream_first = np.argsort(-hs, kind="stable")
        self.downstream_first = self.upstream_first[::-1]
        self.length_km = streams.LengthKM.fillna(0).to_numpy()
        self.inflows = np.bincount(self.dn[self.dn >= 0], minlength=self.n)

    def accumulate(self, local: np.ndarray, decay_km: float) -> np.ndarray:
        """Sum `local` over each reach and everything upstream, decayed by distance travelled.

        `local` is (n,) or (n, k). Returns the same shape.
        """
        acc = np.array(local, dtype=float, copy=True)
        keep = np.exp(-self.length_km / decay_km)
        dn = self.dn
        for i in self.upstream_first:
            d = dn[i]
            if d >= 0:
                acc[d] += acc[i] * keep[i]
        return acc


def _midpoints(streams: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(geometry=streams.geometry.interpolate(0.5, normalized=True), crs=CRS_METRIC)


def snap(points: gpd.GeoDataFrame, streams: gpd.GeoDataFrame, radius_m: pd.Series) -> pd.Series:
    """Index of the nearest reach for each point within its own radius (-1 when none)."""
    if points.empty:
        return pd.Series(dtype=int)
    j = gpd.sjoin_nearest(points[["geometry"]], streams[["geometry"]], how="left",
                          max_distance=P.snap_max_m, distance_col="dist")
    j = j[~j.index.duplicated()]
    ok = j["dist"] <= radius_m.reindex(j.index)
    return j["index_right"].where(ok, -1).fillna(-1).astype(int)


def snap_placer(points: gpd.GeoDataFrame, streams: gpd.GeoDataFrame, radius_m: pd.Series) -> pd.Series:
    """Placers sit in the channel of a real stream, often a big one ("Skagit River Placer").

    Among reaches within the site's radius, prefer one whose name appears in the site name,
    then larger streams, then nearer ones — instead of the nearest tiny side channel.
    """
    if points.empty:
        return pd.Series(dtype=int)
    buf = gpd.GeoDataFrame({"site": points.index, "r": radius_m.reindex(points.index).clip(upper=P.snap_max_m)},
                           geometry=points.geometry.buffer(radius_m.reindex(points.index).clip(upper=P.snap_max_m)),
                           crs=CRS_METRIC)
    j = gpd.sjoin(buf, streams[["GNIS_Name", "StreamOrde", "geometry"]], predicate="intersects")
    if j.empty:
        return pd.Series(-1, index=points.index)
    j["dist"] = points.geometry.loc[j.site].distance(streams.geometry.loc[j.index_right], align=False).to_numpy()
    site_text = points[["name", "alt_names", "location_description"]].fillna("").agg(" ".join, axis=1).str.lower()
    names = j.GNIS_Name.fillna("").str.lower()
    j["name_match"] = [bool(n) and n in site_text[s] for n, s in zip(names, j.site)]
    j["pref"] = 3.0 * j.name_match + 0.6 * j.StreamOrde - j.dist / 400.0
    best = j.sort_values("pref", ascending=False).drop_duplicates("site").set_index("site")["index_right"]
    return best.reindex(points.index).fillna(-1).astype(int)


def _bincount(idx: pd.Series, weights: pd.Series, n: int) -> np.ndarray:
    m = idx >= 0
    return np.bincount(idx[m].to_numpy(), weights=weights[m].to_numpy(), minlength=n)


# --- geology affinity ---------------------------------------------------------------------------

def geology_affinity(geology: gpd.GeoDataFrame, lode_sites: gpd.GeoDataFrame) -> pd.DataFrame:
    """How strongly each map unit hosts gold lode occurrences, relative to its area.

    Weights-of-evidence style: log(observed / expected) with shrinkage toward the unit's
    lithology class, so a small unit with one mine is not over-trusted.
    """
    g = geology[["unit", "lith_class", "mineralized", "geometry"]].copy()
    g["area_km2"] = g.geometry.area / 1e6
    hits = gpd.sjoin(lode_sites[["trust", "geometry"]], g[["unit", "lith_class", "geometry"]], predicate="within")
    total_area = g.area_km2.sum()
    rate = hits.trust.sum() / total_area  # weighted sites per km²

    cls = g.groupby("lith_class").area_km2.sum().to_frame("area")
    cls["n"] = hits.groupby("lith_class").trust.sum()
    cls = cls.fillna(0)
    cls["ratio"] = (cls.n + 1) / (cls.area * rate + 1)

    unit = g.groupby("unit").agg(area=("area_km2", "sum"), lith_class=("lith_class", "first"),
                                 mineralized=("mineralized", "max"))
    unit["n"] = hits.groupby("unit").trust.sum()
    unit = unit.fillna({"n": 0})
    prior = unit.lith_class.map(cls.ratio)
    a = 3.0  # pseudo-sites pulling toward the class ratio
    unit["ratio"] = (unit.n + a * prior) / (unit.area * rate + a)
    unit.loc[unit.mineralized, "ratio"] *= 1.25
    unit["affinity"] = np.log(unit.ratio).clip(-2, 3)
    return unit


# --- main --------------------------------------------------------------------------------------

def compute_features(exclude_site_ids: set[str] | None = None, verbose: bool = True) -> gpd.GeoDataFrame:
    """Evidence for every reach. `exclude_site_ids` hides sites (used by validation)."""
    log = print if verbose else (lambda *a, **k: None)
    exclude = exclude_site_ids or set()
    streams = load("streams")
    net = Network(streams)
    n = len(streams)
    mids = _midpoints(streams)
    log(f"  {n:,} reaches")

    # Mineral occurrences --------------------------------------------------------------------
    gold = load("gold_sites")
    gold = gold[~gold.site_id.isin(exclude)]
    # Beach placers are wave-sorted coastal sand, not evidence for the stream they sit beside.
    gold = gold[~gold.is_beach]
    placer = gold[gold.is_placer]
    lode = gold[~gold.is_placer]
    metallic = load("metallic_sites")
    metallic = metallic[~metallic.site_id.isin(set(gold.site_id)) & ~metallic.site_id.isin(exclude)]

    lode_idx = snap(lode, streams, lode.uncertainty_m.clip(lower=P.snap_lode_min_m))
    placer_idx = snap_placer(placer, streams, placer.uncertainty_m.clip(lower=300))
    metal_idx = snap(metallic, streams, metallic.uncertainty_m.clip(lower=P.snap_lode_min_m))
    w_lode = lode.trust * np.where(lode.has_production, 1.5, 1.0) * np.where(lode.has_gold, 1.0, 0.5)
    w_placer = placer.trust * np.where(placer.has_production, 2.0, 1.0)
    # Other metallic occurrences: those listing gold count more; copper, iron, tungsten and the
    # like are only weak pathfinders (southwest WA has many copper prospects with no gold).
    metal_has_gold = (metallic.commodities.str.contains(r"\bAu\b|gold", case=False)
                      | metallic.primary_commodity.str.contains(r"\bAu\b|gold", case=False))
    w_metal = metallic.trust * np.where(metal_has_gold, 0.5, 0.1)

    # Claims: closed and active placer claims are evidence that people found gold there.
    claims = []
    claim_snaps = []
    for name, w_placer_claim, w_lode_claim in [("claims_closed", 0.5, 0.15), ("claims_active", 0.5, 0.15)]:
        c = load(name)
        c = gpd.GeoDataFrame(c[["is_placer", "CSE_NAME"]], geometry=c.geometry.representative_point(), crs=CRS_METRIC)
        idx = snap(c, streams, pd.Series(800.0, index=c.index))
        claims.append(_bincount(idx, pd.Series(np.where(c.is_placer, w_placer_claim, w_lode_claim), index=c.index), n))
        status = name.split("_")[1]
        claim_snaps.append(pd.DataFrame({
            "site_id": "", "name": c.CSE_NAME.fillna("").astype(str),
            "kind": np.where(c.is_placer, f"placer-claim-{status}", f"lode-claim-{status}"),
            "district": "", "commodities": "", "has_production": False, "has_assays": False,
            "accuracy_note": "quarter-section", "uncertainty_m": 400, "location_description": "", "comments": "",
            "reach": idx.reindex(c.index).fillna(-1).astype(int)}))
    local_claims = claims[0] + claims[1]

    local = np.column_stack([
        _bincount(lode_idx, pd.Series(w_lode, index=lode.index), n),
        _bincount(placer_idx, pd.Series(w_placer, index=placer.index), n),
        _bincount(metal_idx, pd.Series(w_metal, index=metallic.index), n),
        local_claims,
    ])
    up = net.accumulate(local, P.decay_upstream_km)
    near_placer = net.accumulate(local[:, 1], P.decay_local_km)
    log("  occurrences accumulated")

    # Districts --------------------------------------------------------------------------------
    districts = load("mining_districts")
    d = gpd.sjoin(mids, districts[["district", "geometry"]], how="left", predicate="within")
    in_district = d.groupby(level=0).district.first().reindex(range(n)).fillna("")
    district_up = net.accumulate(np.where(in_district != "", net.length_km, 0.0), P.decay_upstream_km)

    # Geology ----------------------------------------------------------------------------------
    geology = load("geology")
    aff = geology_affinity(geology, lode[lode.trust >= 0.6])
    gj = gpd.sjoin(mids, geology[["unit", "unit_name", "lith_class", "age", "geometry"]], how="left", predicate="within")
    gj = gj[~gj.index.duplicated()].reindex(range(n))
    unit_aff = gj.unit.map(aff.affinity).fillna(0.0).to_numpy()
    pos_aff = np.clip(unit_aff, 0, None)
    geo_acc = net.accumulate(np.column_stack([pos_aff * net.length_km, net.length_km]), P.decay_upstream_km)
    geo_up = geo_acc[:, 0] / np.maximum(geo_acc[:, 1], 1e-6)

    faults = load("faults")
    fj = gpd.sjoin(mids, faults, predicate="dwithin", distance=300)
    near_fault = np.zeros(n, dtype=bool)
    near_fault[fj.index.unique()] = True
    fault_up = net.accumulate(np.where(near_fault, net.length_km, 0.0), P.decay_upstream_km)
    log("  geology joined")

    # Stream shape ----------------------------------------------------------------------------
    slope = streams.Slope.to_numpy()
    slope_up = np.where(net.up >= 0, slope[np.clip(net.up, 0, None)], np.nan)
    break_ratio = slope_up / np.maximum(slope, 1e-4)

    out = gpd.GeoDataFrame(
        {
            "nhdplus_id": streams.NHDPlusID.to_numpy(),
            "name": streams.GNIS_Name.to_numpy(),
            "county": streams.county.to_numpy(),
            "hu4": streams.hu4.to_numpy(),
            "level_path": streams.LevelPathI.to_numpy(),
            "hydroseq": streams.HydroSeq.to_numpy(),
            "dn_hydroseq": streams.DnHydroSeq.to_numpy(),
            "order": streams.StreamOrde.to_numpy(),
            "length_km": net.length_km,
            "path_km": streams.PathLength.to_numpy(),  # km from this reach's downstream end to the network outlet
            "drainage_km2": streams.TotDASqKm.to_numpy(),
            "flow_cfs": streams.QEMA.to_numpy(),
            "velocity_fps": streams.VEMA.to_numpy(),
            "elev_m": ((streams.elev_max_m + streams.elev_min_m) / 2).to_numpy(),
            "slope": slope,
            "slope_up": slope_up,
            "break_ratio": break_ratio,
            "inflows": net.inflows,
            "lode_here": local[:, 0],
            "placer_here": local[:, 1],
            "lode_up": up[:, 0],
            "placer_up": up[:, 1],
            "metal_up": up[:, 2],
            "claims_up": up[:, 3],
            "placer_near": near_placer,
            "district": in_district.to_numpy(),
            "district_up_km": district_up,
            "unit": gj.unit.fillna("").to_numpy(),
            "unit_name": gj.unit_name.fillna("").to_numpy(),
            "lith_class": gj.lith_class.fillna("").to_numpy(),
            "unit_age": gj.age.fillna("").to_numpy(),
            "unit_affinity": unit_aff,
            "geo_up": geo_up,
            "near_fault": near_fault,
            "fault_up_km": fault_up,
            "name_hint": streams.GNIS_Name.str.contains(NAME_HINT_RE).to_numpy(),
        },
        geometry=streams.geometry.to_numpy(),
        crs=CRS_METRIC,
    )

    # Which reach each site was attached to, for the evidence shown with each result.
    snaps = []
    for kind, sites, idx in [("lode", lode, lode_idx), ("placer", placer, placer_idx), ("metallic", metallic, metal_idx)]:
        s = pd.DataFrame({
            "site_id": sites.site_id, "name": sites.name, "kind": kind, "district": sites.district,
            "commodities": sites.commodities, "has_production": sites.has_production,
            "has_assays": sites.has_assays, "accuracy_note": sites.accuracy_note,
            "uncertainty_m": sites.uncertainty_m, "location_description": sites.location_description.str.slice(0, 300),
            "comments": sites.comments.str.slice(0, 300), "reach": idx.reindex(sites.index).fillna(-1).astype(int),
        })
        if kind == "metallic":
            s["kind"] = np.where(metal_has_gold.reindex(sites.index), "metallic-with-gold", "metallic-no-gold")
        snaps.append(s)
    snaps = pd.concat(snaps + claim_snaps, ignore_index=True)
    snaps = snaps[snaps.reach >= 0].reset_index(drop=True)
    return out, snaps
