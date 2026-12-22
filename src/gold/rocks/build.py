"""Build the beach table for rockhounding: one row per ShoreZone shore unit (a few hundred metres
of shoreline), with what the beach is made of, what rock feeds it, who owns it, how to reach it,
and which tide station and buoy describe its water.

Output: data/build/shore.parquet (EPSG:32610, line geometry).
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
from shapely.geometry import Point

from gold.config import CRS_LATLON, CRS_METRIC, RAW

# --- beach material -----------------------------------------------------------------------------

# How likely each ShoreZone shoreline type is to hold an agate-bearing gravel lag. Agates sit in
# gravel; sand beaches only show gravel after storms strip them (handled with exposure below).
GRAVEL = {
    "Gravel beach": 1.0, "Rock with gravel beach": 0.85, "Sand and gravel beach": 0.8,
    "Rock with sand and gravel beach": 0.65, "Gravel flat": 0.55, "Sand and gravel flat": 0.4,
    "Sand beach": 0.3, "Rock platform": 0.25, "Rock with sand beach": 0.25, "Sand flat": 0.1,
    "Rock cliff": 0.05, "Man-made": 0.05, "Channel": 0.0, "Mud flat": 0.0, "Estuary wetland": 0.0,
}
EXPOSURE = {"VE": 1.0, "E": 0.85, "SE": 0.65, "SP": 0.4, "P": 0.2, "VP": 0.1}
EXPOSURE_NAME = {"VE": "very exposed", "E": "exposed", "SE": "semi-exposed", "SP": "semi-protected",
                 "P": "protected", "VP": "very protected"}
# ShoreZone sediment codes (NOAA ShoreZone dictionary; Washington uses the same protocol).
SED_SOURCE = {"B": "backshore (bluffs behind the beach)", "F": "rivers", "A": "longshore drift",
              "O": "offshore", "X": None}
SED_ABUND = {"A": 1.0, "M": 0.6, "S": 0.25}

# How well each rock class feeds agates: vesicle fillings in basalt are the classic source; glacial
# drift carries agates and jasper from far away; conglomerates recycle older gravels.
LITH_AGATE = {"volcanic": 1.0, "glacial": 0.7, "alluvium": 0.45, "sedimentary": 0.35, "intrusive": 0.15,
              "metamorphic": 0.15, "ultramafic": 0.1, "other": 0.2}

WEIGHTS = {"gravel": 0.30, "source_rock": 0.30, "supply": 0.20, "exposure": 0.15, "name": 0.05}

# --- legal --------------------------------------------------------------------------------------

LEGAL_NOTES = {
    "open": "Public land where personal rock collecting is generally allowed (hand tools, reasonable amounts).",
    "closed": "Collecting is not allowed here.",
    "verify": "Collecting rules are unclear here; confirm with the land manager before taking anything.",
    "check": "Public land or tideland; confirm the local rules before collecting.",
    "private": "Private tideland or upland: walk and collect only with the owner's permission.",
    "unknown": "Ownership unknown: confirm before going.",
}
# PAD-US manager codes (Mang_Name).
CLOSED_MGR = {"NPS": "National park: collecting rocks and minerals is prohibited (park compendium)",
              "FWS": "National wildlife refuge: collecting is prohibited",
              "DOD": "Military land", "TRIB": "Tribal land"}
OPEN_MGR = {"BLM": "BLM land: casual rock collecting is allowed",
            "USFS": "National forest: personal rock collecting is generally allowed"}
VERIFY_MGR = {"SPR": ("State park: RCW 79A.05.165 forbids removing natural objects from state parks; whether it "
                      "covers these beaches is unconfirmed"),
              "SDNR": "DNR land: rockhounding is allowed on some DNR land but not in natural areas",
              "SFW": "WDFW wildlife area: check WDFW rules"}
LOCAL_MGR = {"CITY": "City land", "CNTY": "County land", "REG": "Regional agency land", "JNT": "Jointly managed land"}


def _tideland_cat(owner: str) -> str:
    o = (owner or "").upper()
    if "TRIBE" in o or "NATION" in o:
        return "Tribal Lands"
    if o.startswith("PRIVATE"):
        return "Private Lands"
    if o == "STATE OF WASHINGTON":
        return "State Owned Aquatic Lands"
    if o.startswith("PORT OF"):
        return "Ports"
    if o in ("", "UNDETERMINED", "NOT APPLICABLE"):
        return ""
    return "Other Public Lands"


def _legal(row) -> tuple[str, str]:
    """(status, reason) from the upland manager, tideland owner and the Ecology access class."""
    mgr = row.manager or ""
    cls = row.access_class or ""
    if row.tribal_share > 0.5 or cls.startswith("TRIBE") or row.tideland == "Tribal Lands" or mgr == "TRIB":
        return "closed", "Tribal land"
    if mgr in CLOSED_MGR:
        return "closed", CLOSED_MGR[mgr]
    if cls.startswith("MILITARY"):
        return "closed", "Military land"
    if mgr in VERIFY_MGR:
        return "verify", VERIFY_MGR[mgr]
    if row.access_state_park or "State Parks" in (row.access_owner or ""):
        return "verify", VERIFY_MGR["SPR"]
    if row.outer_coast and (row.access_owner or "").lower() in ("state", "dnr") or (
            row.outer_coast and row.tideland == "State Owned Aquatic Lands"):
        return "verify", ("Ocean beach (Seashore Conservation Area, managed by State Parks): whether the state-park "
                          "rule on removing natural objects applies here is unconfirmed")
    if mgr in OPEN_MGR:
        return "open", OPEN_MGR[mgr]
    if row.tideland == "Private Lands" and not cls.startswith(("PUB", "OPW")):
        return "private", "Private tidelands"
    if cls.startswith(("PRIV", "CAMP", "OPWPRIV")):
        return "private", "Private beach (community, club or camp)"
    if mgr in LOCAL_MGR:
        return "check", f"{LOCAL_MGR[mgr]}{': ' + row.land_unit if row.land_unit else ''}: check local park rules"
    if cls.startswith(("PUB", "OPW")) or row.tideland in ("Other Public Lands", "Ports") or mgr:
        return "check", f"Public: {row.access_owner or row.land_unit or row.tideland_owner or mgr}"
    if row.tideland == "State Owned Aquatic Lands":
        return "verify", "State-owned tidelands (DNR): the rule for rock collecting is unclear"
    return "unknown", "Ownership not recorded"


# --- helpers ------------------------------------------------------------------------------------

def _majority(lines: gpd.GeoDataFrame, polys: gpd.GeoDataFrame, col: str, buffer_m: float = 30) -> pd.Series:
    """For each line, the value of `col` from the polygons covering most of its length."""
    if polys.empty:
        return pd.Series([None] * len(lines), index=lines.index)
    buf = lines[["geometry"]].copy()
    buf["geometry"] = lines.geometry.buffer(buffer_m)
    buf["line_id"] = lines.index
    inter = gpd.overlay(buf, polys[[col, "geometry"]], how="intersection", keep_geom_type=True)
    if inter.empty:
        return pd.Series([None] * len(lines), index=lines.index)
    inter["a"] = inter.area
    best = inter.sort_values("a", ascending=False).drop_duplicates("line_id").set_index("line_id")[col]
    return best.reindex(lines.index)


def _nearest(points_from: gpd.GeoSeries, targets: gpd.GeoDataFrame, cols: list[str], max_m: float):
    left = gpd.GeoDataFrame(geometry=points_from, crs=CRS_METRIC)
    j = gpd.sjoin_nearest(left, targets[cols + ["geometry"]], how="left", max_distance=max_m,
                          distance_col="dist_m")
    return j[~j.index.duplicated()].reindex(left.index)


# --- build --------------------------------------------------------------------------------------

def build_shore(load) -> gpd.GeoDataFrame:
    units = gpd.read_file(RAW / "dnr" / "shorezone_units.geojson").set_crs(CRS_LATLON, allow_override=True)
    types = pd.json_normalize(json.loads((RAW / "dnr" / "shorezone_types.geojson").read_text())["features"])
    types.columns = [c.replace("properties.", "") for c in types.columns]
    types = types.drop_duplicates("UNIT_ID").set_index("UNIT_ID")
    names, rep = types["BC_NAME"], types["REP_NAME"]
    units = units.to_crs(CRS_METRIC)
    region = load("region").geometry.iloc[0]
    units = units[units.intersects(region.buffer(3000))].copy()
    units = units[units.geometry.length > 20].reset_index(drop=True)

    out = gpd.GeoDataFrame({
        "unit_id": units.UNIT_ID.astype(int),
        "shore_name": units.SHORENAME.fillna("").str.strip().str.title(),
        "beach_type": units.UNIT_ID.map(rep).fillna(""),
        "beach_detail": units.UNIT_ID.map(names).fillna(""),
        "exposure_code": units.EXP_CLASS.fillna(""),
        "sed_source": units.SED_SOURCE.fillna("X"),
        "sed_abund": units.SED_ABUND.fillna(""),
        "intertidal_width_m": pd.to_numeric(units.ITZ_WIDTH, errors="coerce"),
        "length_m": units.geometry.length.round(0),
    }, geometry=units.geometry, crs=CRS_METRIC)
    mids = out.geometry.interpolate(0.5, normalized=True)

    # County.
    counties = load("counties")
    c = _nearest(mids, counties, ["county"], 5000)
    out["county"] = c["county"].fillna("").to_numpy()

    # Source rock: geology within 1.5 km (the bluffs and hills that feed the beach).
    geo = load("geology")[["lith_class", "unit_name", "age", "geometry"]]
    geo = geo[~geo.unit_name.str.strip().str.lower().isin(["water", "open water", "ice"])]  # not rock
    ring = gpd.GeoDataFrame({"sid": out.index}, geometry=mids.buffer(1500), crs=CRS_METRIC)
    inter = gpd.overlay(ring, geo, how="intersection", keep_geom_type=True)
    inter["a"] = inter.area
    mix = inter.groupby(["sid", "lith_class"]).a.sum().unstack(fill_value=0)
    share = mix.div(mix.sum(axis=1), axis=0)
    src = sum(share.get(k, 0) * v for k, v in LITH_AGATE.items())
    out["source_rock"] = src.reindex(out.index).fillna(0.2).round(3)
    out["volcanic_share"] = share.get("volcanic", pd.Series(dtype=float)).reindex(out.index).fillna(0).round(2)
    out["glacial_share"] = share.get("glacial", pd.Series(dtype=float)).reindex(out.index).fillna(0).round(2)
    top = (inter.groupby(["sid", "unit_name", "lith_class", "age"]).a.sum().reset_index()
           .sort_values("a", ascending=False).groupby("sid").head(3))
    out["rock_units"] = top.groupby("sid").apply(
        lambda g: "; ".join(f"{r.unit_name} ({r.lith_class}, {r.age})" for r in g.itertuples()),
        include_groups=False).reindex(out.index).fillna("")

    # River supply: rivers reaching the sea within 3 km, weighted by size and volcanic share upstream.
    reaches = load("reaches")[["name", "hydroseq", "dn_hydroseq", "drainage_km2", "lith_class", "length_km",
                               "geometry"]]
    known = set(reaches.hydroseq)
    mouths = reaches[~reaches.dn_hydroseq.isin(known) & (reaches.drainage_km2 > 20)].copy()
    mouths["geometry"] = mouths.geometry.apply(
        lambda g: Point((g.geoms[-1] if g.geom_type == "MultiLineString" else g).coords[-1][:2]))
    mouths = mouths.set_geometry("geometry")
    vol = _volcanic_upstream(reaches, mouths)
    mouths["volcanic_up"] = vol
    m = gpd.sjoin_nearest(gpd.GeoDataFrame({"sid": out.index}, geometry=mids, crs=CRS_METRIC),
                          mouths[["name", "drainage_km2", "volcanic_up", "geometry"]], how="left",
                          max_distance=3000, distance_col="river_m")
    m = m.sort_values("drainage_km2", ascending=False).drop_duplicates("sid").set_index("sid").reindex(out.index)
    out["river_name"] = m["name"].fillna("")
    out["river_km2"] = m["drainage_km2"].fillna(0).round(0)
    out["river_km"] = (m["river_m"] / 1000).round(1)
    out["river_volcanic"] = m["volcanic_up"].fillna(0).round(2)

    abund = out.sed_abund.map(SED_ABUND).fillna(0.25)
    bluff = (out.sed_source == "B").astype(float)
    river = np.clip(np.log10(out.river_km2.clip(lower=1)) / 4, 0, 1) * (0.4 + 0.6 * out.river_volcanic)
    out["supply"] = np.clip(0.45 * abund + 0.35 * bluff + 0.45 * river, 0, 1).round(3)
    out["exposure"] = out.exposure_code.map(EXPOSURE).fillna(0.3)
    g = out.beach_type.map(GRAVEL).fillna(0.1)
    sandy_exposed = out.beach_type.isin(["Sand beach", "Sand flat"]) & out.exposure_code.isin(["VE", "E"])
    out["gravel"] = np.where(sandy_exposed, 0.5, g)  # storms strip sand to gravel lenses on open coast

    # Ownership and access.
    pad = load("padus")
    pad = pad[pad.FeatClass == "Fee"]  # marine, proclamation and designation polygons cover open water
    tribal = load("tribal")
    out["manager"] = _majority(out, pad.rename(columns={"Mang_Name": "mgr"}), "mgr").fillna("").to_numpy()
    out["designation"] = _majority(out, pad.rename(columns={"Des_Tp": "des"}), "des").fillna("").to_numpy()
    out["land_unit"] = _majority(out, pad.rename(columns={"Unit_Nm": "unm"}), "unm").fillna("").to_numpy()
    tri = tribal.union_all()
    out["tribal_share"] = (out.geometry.intersection(tri.buffer(30)).length / out.geometry.length).round(2)
    aq = gpd.read_file(RAW / "dnr" / "aquatic_ownership.geojson").to_crs(CRS_METRIC)
    aq = aq[aq.geometry.notna() & aq.is_valid]
    owner = _majority(out, aq.rename(columns={"OWNER_AGENT_NM": "own"}), "own", 20).fillna("")
    out["tideland_owner"] = owner.str.title().to_numpy()
    out["tideland"] = [_tideland_cat(o) for o in owner]
    gdb = RAW / "ecology" / "access" / "SEA_OCN_PublicBeachAccess.gdb"
    lines = pyogrio.read_dataframe(gdb, layer="SEA_OCN_PublicBeachAccess_Lines").to_crs(CRS_METRIC)
    by_unit = lines.dropna(subset=["UNIT_ID"]).assign(UNIT_ID=lambda d: d.UNIT_ID.astype(int))
    by_unit = by_unit.sort_values("LENGTH", ascending=False).drop_duplicates("UNIT_ID").set_index("UNIT_ID")
    out["access_class"] = out.unit_id.map(by_unit.CLASS).fillna("")
    out["access_owner"] = out.unit_id.map(by_unit.OWNER).fillna("").str.title()
    out["access_beach"] = out.unit_id.map(by_unit.BEACH_NAME).fillna("").str.title()
    pts = pyogrio.read_dataframe(gdb, layer="SEA_OCN_PublicBeachAccess_Points").to_crs(CRS_METRIC)
    pts = pts[pts.Primary_Acccess_Type.isin(["Pedestrian", "ADA"])].copy()
    pts["geometry"] = pts.geometry.force_2d()
    a = _nearest(mids, pts.rename(columns={"Beach_Name": "access_name"}),
                 ["access_name", "State_Park", "Parking", "Access_Fee", "Restrooms"], 3000)
    out["access_point"] = a["access_name"].fillna("")
    out["access_km"] = (a["dist_m"] / 1000).round(2)
    out["access_parking"] = a["Parking"].fillna("")
    out["access_fee"] = a["Access_Fee"].fillna("")
    out["access_state_park"] = a["State_Park"].eq("Yes") & (a["dist_m"] < 400)
    ll = a.index.map(lambda k: pts.loc[a.at[k, "index_right"]].geometry if pd.notna(a.at[k, "index_right"]) else None)
    out["access_lonlat"] = [None if g is None else list(np.round(
        gpd.GeoSeries([g], crs=CRS_METRIC).to_crs(CRS_LATLON).iloc[0].coords[0][:2], 5)) for g in ll]
    out["outer_coast"] = (mids.to_crs(CRS_LATLON).x < -123.95) | out.exposure_code.isin(["VE"])
    legal = [_legal(r) for r in out.itertuples()]
    out["legal_status"] = [x[0] for x in legal]
    out["legal_reason"] = [x[1] for x in legal]

    # Name hint.
    text = (out.shore_name + " " + out.access_beach + " " + out.access_point).str.lower()
    out["name_hint"] = text.str.contains("agate").astype(float)

    # Tide station and buoy.
    out["tide_station"], out["tide_station_name"], out["tide_station_km"] = _tide_stations(mids)
    out["buoy"], out["buoy_name"], out["buoy_km"] = _buoys(mids)

    out["score"] = (100 * (WEIGHTS["gravel"] * out.gravel + WEIGHTS["source_rock"] * out.source_rock
                           + WEIGHTS["supply"] * out.supply + WEIGHTS["exposure"] * out.exposure
                           + WEIGHTS["name"] * out.name_hint)).round(1)
    return out


def _volcanic_upstream(reaches: pd.DataFrame, mouths: pd.DataFrame) -> list[float]:
    """Share of stream length upstream of each river mouth that runs through volcanic rock."""
    pos = pd.Series(np.arange(len(reaches)), index=reaches.hydroseq.to_numpy())
    pos = pos[~pos.index.duplicated()]
    dn = pos.reindex(reaches.dn_hydroseq.to_numpy()).fillna(-1).astype(int).to_numpy()
    children: dict[int, list[int]] = {}
    for i, d in enumerate(dn):
        if d >= 0:
            children.setdefault(int(d), []).append(i)
    lith = reaches.lith_class.to_numpy()
    length = reaches.length_km.to_numpy()
    out = []
    for hs, name in zip(mouths.hydroseq, mouths.name):
        if name == "Columbia River":
            out.append(0.8)  # most of its basin, outside this region, is Columbia River Basalt
            continue
        stack, tot, vol = [int(pos[hs])], 0.0, 0.0
        seen = set()
        while stack:
            j = stack.pop()
            if j in seen:
                continue
            seen.add(j)
            tot += length[j]
            vol += length[j] if lith[j] == "volcanic" else 0
            stack.extend(children.get(j, []))
        out.append(vol / tot if tot else 0)
    return out


def _tide_stations(mids: gpd.GeoSeries):
    st = json.loads((RAW / "noaa" / "tide_stations.json").read_text())["stations"]
    st = [s for s in st if s.get("state") in ("WA", "OR", "BC", "") and -125.5 < s["lng"] < -121.5
          and 45.3 < s["lat"] < 49.2]
    g = gpd.GeoDataFrame({"sid": [s["id"] for s in st], "sname": [s["name"] for s in st]},
                         geometry=gpd.points_from_xy([s["lng"] for s in st], [s["lat"] for s in st]),
                         crs=CRS_LATLON).to_crs(CRS_METRIC)
    j = _nearest(mids, g, ["sid", "sname"], 60000)
    return j["sid"].fillna("").to_numpy(), j["sname"].fillna("").to_numpy(), (j["dist_m"] / 1000).round(1).to_numpy()


def _buoys(mids: gpd.GeoSeries):
    root = ET.parse(RAW / "noaa" / "ndbc_stations.xml").getroot()
    rows = [s.attrib for s in root.iter("station")
            if s.get("met") == "y" and -126 < float(s.get("lon")) < -121.5 and 45.3 < float(s.get("lat")) < 49.3]
    g = gpd.GeoDataFrame({"bid": [r["id"] for r in rows], "bname": [r.get("name", "") for r in rows]},
                         geometry=gpd.points_from_xy([float(r["lon"]) for r in rows], [float(r["lat"]) for r in rows]),
                         crs=CRS_LATLON).to_crs(CRS_METRIC)
    j = _nearest(mids, g, ["bid", "bname"], 80000)
    return j["bid"].fillna("").to_numpy(), j["bname"].fillna("").to_numpy(), (j["dist_m"] / 1000).round(1).to_numpy()
