"""Inland rockhounding: where to find jade, petrified wood, agate and jasper, quartz crystals,
garnet and other gem stones in western Washington's river gravels.

Same method as the gold scorer, reusing its stream network: documented sites and the rock
that hosts each material are carried downstream with distance fading, then combined with the
stream's shape (gravel bars form where gradient eases) and size. Float collecting on gravel
bars is what a beginner can do almost anywhere it's legal; documented outcrop sites are listed
as evidence.

Outputs: data/build/rock_sites.parquet (points) and data/build/rock_reaches.parquet (scores per
material for every reach, aligned row for row with reaches.parquet).
"""

from __future__ import annotations

import json
import re

import geopandas as gpd
import numpy as np
import pandas as pd

from gold.config import CRS_LATLON, CRS_METRIC, RAW

MATERIALS = {
    "jade": "Jade (nephrite)",
    "petrified_wood": "Petrified wood",
    "agate_jasper": "Agate, jasper and chalcedony",
    "crystals": "Quartz crystals",
    "garnet": "Garnet",
    "other_gems": "Other gem stones (beryl, opal, olivine)",
}
SITE_RE = {
    "jade": r"\bjade|nephrite|jadeite",
    "petrified_wood": r"petrified wood|silicified wood|opalized wood|agatized wood|fossil wood|\bwood\b",
    "agate_jasper": r"agate|jasp|chalcedon|carnelian|bloodstone|geode|thunderegg",
    "crystals": r"quartz crystal|amethyst|smoky quartz|rock crystal",
    "garnet": r"garnet|gamet|grossular",
    "other_gems": r"beryl|\bopal|olivine|peridot(?!ite)|rhodonite|idocrase|vesuvianite",
}
NOT_GEM = r"rockery|wall rock|building stone|scoria|crushed rock|riprap"
# Host rock: (lithology class weights, keyword in the 1:100k unit name or description, keyword weight).
HOST = {
    "jade": ({"ultramafic": 1.0, "metamorphic": 0.1}, r"serpentin|nephrite|jade", 1.0),
    "petrified_wood": ({"sedimentary": 0.15, "volcanic": 0.1},
                       r"petrified wood|silicified wood|fossil wood|opalized wood|carbonized wood|\bwood\b|\blogs\b", 1.0),
    "agate_jasper": ({"volcanic": 0.5, "glacial": 0.2}, r"amygd|zeolite|agate|chalcedon|jasper|vesicul|pillow", 1.0),
    "crystals": ({"intrusive": 0.25}, r"miarolitic|quartz crystal|druse|vug|pegmatite", 1.0),
    "garnet": ({"metamorphic": 0.15}, r"garnet", 1.0),
    "other_gems": ({"ultramafic": 0.3, "intrusive": 0.05}, r"pegmatite|olivine|opal", 0.6),
}
NAME_RE = {
    "jade": r"\bjade", "petrified_wood": r"petrified|\bwood\b", "agate_jasper": r"agate|jasper|carnelian",
    "crystals": r"crystal|quartz", "garnet": r"garnet", "other_gems": r"\bopal|beryl|emerald|ruby|gem",
}
WEIGHTS = {"host_rock_upstream": 0.45, "documented_sites": 0.35, "gravel_bars": 0.12, "name_hint": 0.08}
HOST_DECAY_KM, SITE_DECAY_KM = 15.0, 12.0
ACC_TRUST = {"exact": 1.0, "within": 0.8, "section": 0.7, "quarter": 0.8, "township": 0.4, "multiple": 0.5}


def _kinds(text: str) -> list[str]:
    t = (text or "").lower()
    return [k for k, p in SITE_RE.items() if re.search(p, t)]


def build_rock_sites(load) -> gpd.GeoDataFrame:
    rows = []
    feats = json.loads((RAW / "dnr" / "nonmetallic_sites.geojson").read_text())["features"]
    for f in feats:
        p = f["properties"]
        if p.get("LONGITUDE") is None:
            continue
        text = " ".join(str(p.get(k) or "") for k in ("SITE_NAME", "MINERAL", "SITE_DESCRIPTION"))
        kinds = _kinds(text)
        if p.get("MINERAL") == "Quartz crystal" and "crystals" not in kinds:
            kinds.append("crystals")
        if p.get("MINERAL") == "Serpentine":
            kinds = kinds or ["jade_host"]
        if re.search(NOT_GEM, text, re.I):
            continue
        vague = False
        if not kinds and p.get("MINERAL") == "Gem and ornamental stones":
            kinds, vague = ["other_gems"], True
        if not kinds or (p.get("CATEGORY") == "Building Materials" and "jade_host" not in kinds):
            continue
        acc = str(p.get("LOCATION_ACCURACY") or "").lower()
        rows.append({"site_id": f"wgs-nm-{p['SITE_ID']}", "source": "WGS nonmetallic", "name": p["SITE_NAME"],
                     "kinds": ",".join(kinds), "mineral": p.get("MINERAL") or "",
                     "description": (p.get("SITE_DESCRIPTION") or "")[:400], "location": p.get("LOCATION_DESCRIPTION") or "",
                     "trust": next((v for k, v in ACC_TRUST.items() if k in acc), 0.6) * (0.5 if vague else 1),
                     "lon": p["LONGITUDE"], "lat": p["LATITUDE"]})
    m = pd.read_csv(RAW / "usgs" / "mrds" / "csv" / "mrds.csv", low_memory=False)
    m = m[(m.state == "Washington") & (m.longitude < -120.6)]
    for r in m.itertuples():
        com = " ".join(str(x) for x in (r.commod1, r.commod2, r.commod3) if isinstance(x, str))
        if not re.search(r"gemstone|garnet|quartz|beryl", com, re.I) or re.search(r"gold|copper|silver|lead|zinc", com, re.I):
            continue
        kinds = _kinds(f"{r.site_name} {com} {r.ore if isinstance(r.ore, str) else ''}")
        if not kinds and re.search(r"quartz", com, re.I):
            kinds = ["crystals"]
        vague = not kinds  # "Gemstone" with no material named
        kinds = kinds or ["other_gems"]
        rows.append({"site_id": f"mrds-{r.dep_id}", "source": "USGS MRDS", "name": r.site_name, "kinds": ",".join(kinds),
                     "mineral": com, "description": "", "location": "", "trust": 0.3 if vague else 0.6,
                     "lon": r.longitude, "lat": r.latitude})
    df = pd.DataFrame(rows)
    g = gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(df.lon, df.lat), crs=CRS_LATLON).to_crs(CRS_METRIC)
    region = load("region").geometry.iloc[0]
    g = g[g.within(region.buffer(2000))].copy()
    # MRDS largely repeats the state layer: drop MRDS sites within 1.5 km of a state site sharing a material.
    wgs = g[g.source != "USGS MRDS"]
    keep = []
    for i, r in g.iterrows():
        if r.source == "USGS MRDS":
            near = wgs[wgs.distance(r.geometry) < 1500]
            if any(set(r.kinds.split(",")) & set(k.split(",")) for k in near.kinds):
                continue
        keep.append(i)
    return g.loc[keep].drop(columns=["lon", "lat"]).reset_index(drop=True)


def build_rock_reaches(load) -> pd.DataFrame:
    from gold.score.features import Network, snap

    reaches = load("reaches")
    geo = load("geology")
    net = Network(reaches.rename(columns={"hydroseq": "HydroSeq", "dn_hydroseq": "DnHydroSeq",
                                          "length_km": "LengthKM"}).assign(UpHydroSeq=-1))
    # Host-rock affinity of the unit each reach runs through.
    text = (geo.unit_name.astype(str) + " " + geo.description.astype(str)).str.lower()
    unit_text = text.groupby(geo.unit.to_numpy()).first()
    rt = reaches.unit.map(unit_text).fillna("")
    lith = reaches.lith_class.fillna("other")
    L = reaches.length_km.fillna(0).to_numpy()
    out = pd.DataFrame(index=reaches.index)
    host_local = np.zeros((len(reaches), len(MATERIALS)))
    for k, kind in enumerate(MATERIALS):
        classes, pat, kw = HOST[kind]
        aff = lith.map(classes).fillna(0).to_numpy()
        hit = rt.str.contains(pat, regex=True).to_numpy()
        host_local[:, k] = L * np.maximum(aff, hit * kw)
    host_up = net.accumulate(host_local, HOST_DECAY_KM)

    # Documented sites, snapped to the nearest stream within 2 km (they are outcrops, not placers).
    sites = load("rock_sites")
    mids_ok = reaches[["geometry"]]
    pos = snap(sites, mids_ok, pd.Series(2000.0, index=sites.index))
    site_local = np.zeros((len(reaches), len(MATERIALS)))
    for s_i, r_i in pos.items():
        if r_i < 0:
            continue
        kinds = sites.at[s_i, "kinds"].split(",")
        for k, kind in enumerate(MATERIALS):
            w = 1.0 if kind in kinds else (0.3 if kind == "jade" and "jade_host" in kinds else 0)
            site_local[reaches.index.get_loc(r_i), k] += w * sites.at[s_i, "trust"]
    site_up = net.accumulate(site_local, SITE_DECAY_KM)

    names = reaches.name.fillna("").str.lower()
    gravel = np.clip(0.5 * reaches.c_trap.fillna(0) + 0.5 * np.clip(np.log10(reaches.flow_cfs.clip(lower=0.5)) / 3, 0, 1),
                     0, 1).to_numpy()
    tiny = (reaches.flow_cfs.fillna(0) < 2).to_numpy()  # too small to build gravel bars worth walking
    best = np.zeros(len(reaches))
    best_kind = np.array([""] * len(reaches), dtype=object)
    for k, kind in enumerate(MATERIALS):
        h = host_up[:, k] / (host_up[:, k] + 10.0)  # km of host rock upstream, saturating slowly
        s = site_up[:, k] / (site_up[:, k] + 0.5)
        n = names.str.contains(NAME_RE[kind], regex=True).astype(float).to_numpy()
        score = 100 * (WEIGHTS["host_rock_upstream"] * h + WEIGHTS["documented_sites"] * s
                       + WEIGHTS["gravel_bars"] * gravel + WEIGHTS["name_hint"] * n)
        score = np.where(tiny, score * 0.5, score)
        # Without any host rock or documented site upstream, gravel alone isn't evidence.
        score = np.where((h < 0.05) & (s < 0.05), score * 0.3, score)
        out[f"{kind}_score"] = np.round(score, 1)
        out[f"{kind}_host_km"] = np.round(host_up[:, k], 2)
        out[f"{kind}_sites"] = np.round(site_up[:, k], 2)
        better = score > best
        best = np.where(better, score, best)
        best_kind = np.where(better, kind, best_kind)
    out["rock_score"] = np.round(best, 1)
    out["rock_kind"] = best_kind
    out["gravel"] = np.round(gravel, 2)
    out["rock_legal"], out["rock_legal_reason"] = zip(*[_inland_legal(s, n, m) for s, n, m in zip(
        reaches.land_status, reaches.land_note.fillna(""), reaches.land_manager.fillna(""))])
    return out


def _inland_legal(status: str, note: str, mgr: str) -> tuple[str, str]:
    """Rockhounding rules differ from panning rules on the same land."""
    if mgr == "SDNR" or "State Trust" in note:
        return "verify", ("WA DNR State Trust land: DNR allows personal rockhounding with hand tools on trust "
                          "land, but one DNR page says otherwise; confirm with DNR")
    if status == "closed":
        return "closed", note or "Closed to collecting"
    if mgr == "USFS":
        return "open", "National forest: personal rock collecting (reasonable amounts, hand tools) is generally allowed"
    if mgr == "BLM":
        return "open", "BLM land: casual rock collecting is allowed"
    if mgr == "SPR":
        return "verify", "State park: RCW 79A.05.165 forbids removing natural objects"
    if status == "private":
        return "private", "Private land: ask permission"
    return "check", note or "Public land: check local rules"
