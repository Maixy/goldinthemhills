"""Mountain and east-side mineral sites: documented gem, crystal and specimen-mineral localities
across all of Washington, scored for a rockhounding trip, plus a statewide map layer.

Sources: WGS nonmetallic mineral locations (descriptions from Bulletin 37), USGS MRDS, and WGS
metallic mineral locations (old mines: map-only reference, never ranked, since dumps are hazardous
and often on claims). Statewide geology, PAD-US land, tribal reservations and BLM claims decide
legal status and host rock; OSM gives straight-line access; USGS 3DEP gives elevation for a
snow-season estimate.

Outputs: data/build/{state_region,counties_wa,padus_wa,tribal_wa,claims_active_wa,geology_east}.parquet,
data/build/mineral_sites.parquet, and runs/_layers/mineral_sites.geojson for the viewer.
"""

from __future__ import annotations

import json
import re

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio

from gold.config import CRS_LATLON, CRS_METRIC, RAW, RUNS
from gold.fetch import SESSION

LAYER_DIR = RUNS / "_layers"

# key: (label, group, pattern over name + mineral + description)
MATERIALS: dict[str, tuple[str, str, str]] = {
    "agate_jasper": ("Agate, jasper and chalcedony", "gem",
                     r"agate|jasp|chalcedon|carnelian|bloodstone|geode|thunderegg|plasma"),
    "opal": ("Opal", "gem", r"\bopal\b(?!ized)|precious opal|fire opal|common opal"),
    "petrified_wood": ("Petrified or opalized wood", "gem",
                       r"petrified|opalized (wood|log)|silicified wood|fossil wood|agatized wood|\bwood\b|\blogs?\b"),
    "jade": ("Jade (nephrite)", "gem", r"\bjade|nephrite"),
    "crystals": ("Quartz crystals and amethyst", "gem", r"quartz crystal|amethyst|smoky quartz|rock crystal"),
    "turquoise": ("Turquoise", "gem", r"turquoise"),
    "garnet": ("Garnet", "specimen", r"garnet|gamet|grossular"),
    "beryl": ("Beryl", "specimen", r"beryl|aquamarine|emerald"),
    "fluorite": ("Fluorite", "specimen", r"fluorite|fluorspar"),
    "barite": ("Barite", "specimen", r"barite"),
    "thulite_epidote": ("Thulite, zoisite and epidote", "specimen", r"thulite|zoisite|epidote"),
    "kyanite": ("Kyanite, andalusite and sillimanite", "specimen", r"kyanite|andalusite|sillimanite|staurolite"),
    "olivine": ("Olivine", "specimen", r"olivine|peridot(?!ite)"),
    "mica_feldspar": ("Mica and feldspar (pegmatite)", "specimen", r"\bmica\b|muscovite|biotite|feldspar|pegmatite"),
    "soapstone": ("Soapstone and serpentine (carving stone)", "carving", r"talc|soapstone|serpentin"),
}
WGS_MINERAL_KIND = {
    "Quartz crystal": "crystals", "Garnet": "garnet", "Beryl": "beryl", "Fluorite": "fluorite", "Barite": "barite",
    "Olivine": "olivine", "Mica": "mica_feldspar", "Feldspar": "mica_feldspar", "Serpentine": "soapstone",
    "Talc and soapstone": "soapstone", "Andalusite, sillimanite, and kyanite": "kyanite",
}
NOT_COLLECTIBLE = r"rockery|wall rock|building stone|crushed rock|riprap|scoria|suitable for"
HOST = {  # host-rock keywords in 1:100k unit names and descriptions, and helpful rock classes
    "agate_jasper": (r"amygd|agate|chalcedon|jasper|vesicul|geode|rhyolit", {"volcanic"}),
    "opal": (r"opal|vesicul|basalt", {"volcanic"}),
    "petrified_wood": (r"wood|logs|interbed|ellensburg|vantage", set()),
    "jade": (r"serpentin|nephrite", {"ultramafic"}),
    "crystals": (r"miarolitic|vug|quartz vein|pegmatite", {"intrusive"}),
    "turquoise": (r"turquoise|alter", set()),
    "garnet": (r"garnet", {"metamorphic"}),
    "beryl": (r"pegmatite|beryl", {"intrusive"}),
    "fluorite": (r"fluorite", {"intrusive"}),
    "barite": (r"barite", set()),
    "thulite_epidote": (r"thulite|zoisite|epidote|skarn", {"metamorphic"}),
    "kyanite": (r"kyanite|sillimanite|andalusite|schist", {"metamorphic"}),
    "olivine": (r"dunite|olivine|peridotite", {"ultramafic"}),
    "mica_feldspar": (r"pegmatite", {"intrusive"}),
    "soapstone": (r"serpentin|talc|soapstone", {"ultramafic"}),
}
GROUP_APPEAL = {"gem": 1.0, "specimen": 0.75, "carving": 0.55}
# What a beginner would be excited to find; common pegmatite mica and carving stone rank lower.
APPEAL = {"agate_jasper": 1.0, "opal": 1.0, "petrified_wood": 1.0, "jade": 1.0, "crystals": 1.0, "turquoise": 1.0,
          "garnet": 0.85, "beryl": 0.85, "fluorite": 0.85, "thulite_epidote": 0.8, "kyanite": 0.75, "olivine": 0.7,
          "barite": 0.65, "mica_feldspar": 0.45, "soapstone": 0.45}
WEIGHTS = {"record": 0.35, "cluster": 0.20, "host_rock": 0.15, "access": 0.15, "appeal": 0.15}
ACC_TRUST = {"gps": 1.0, "exact": 1.0, "quarter": 0.85, "section": 0.75, "township": 0.4, "multiple": 0.5,
             "highly variable": 0.4}
DRIVABLE = ["motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential",
            "service", "track", "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link"]
TRAILS = ["path", "footway", "bridleway", "steps"]

LEGAL_NOTES = {
    "open": "Personal collecting with hand tools is generally allowed (reasonable amounts, not for sale).",
    "verify": "Collecting rules are unclear here; confirm with the land manager before taking anything.",
    "check": "Public land: check the managing agency's rules before collecting.",
    "private": "Private land: collect only with the owner's permission.",
    "closed": "Collecting is not allowed here.",
}


def _kinds(text: str) -> list[str]:
    t = (text or "").lower()
    return [k for k, (_, _, p) in MATERIALS.items() if re.search(p, t)]


def _trust(acc: str) -> float:
    a = (acc or "").lower()
    return next((v for k, v in ACC_TRUST.items() if k in a), 0.6)


# --- statewide base layers -----------------------------------------------------------------------

def build_statewide(load) -> dict[str, gpd.GeoDataFrame]:
    from gold.pipeline.build import geology_from_units

    counties = gpd.read_file(next((RAW / "census" / "counties").glob("*.shp")))
    counties = counties[counties.STATEFP == "53"].to_crs(CRS_METRIC)[["NAME", "geometry"]].rename(columns={"NAME": "county"})
    state = gpd.GeoDataFrame({"name": ["washington"]}, geometry=[counties.union_all()], crs=CRS_METRIC)
    shape = state.geometry.iloc[0]

    pad = gpd.read_file(RAW / "padus" / "padus_wa_state.geojson").to_crs(CRS_METRIC)
    pad = pad[pad.FeatClass == "Fee"][["Mang_Name", "Mang_Type", "Des_Tp", "Unit_Nm", "geometry"]]
    tribal = gpd.read_file(next((RAW / "census" / "tribal").glob("*.shp")))
    tribal = tribal[tribal.MTFCC == "G2100"].to_crs(CRS_METRIC)
    tribal = tribal[tribal.intersects(shape)][["NAME", "geometry"]].rename(columns={"NAME": "name"})
    claims = gpd.read_file(RAW / "blm" / "claims_active_state.geojson").to_crs(CRS_METRIC)
    keep = [c for c in ["CSE_NR", "CSE_NAME", "BLM_PROD"] if c in claims.columns]
    claims = claims[keep + ["geometry"]]

    west = load("region").geometry.iloc[0]
    east = gpd.read_file(RAW / "dnr" / "geology_units_east.geojson").set_crs(CRS_LATLON, allow_override=True)
    east = east.to_crs(CRS_METRIC)
    east = east[~east.geometry.representative_point().within(west) & east.geometry.representative_point().within(shape)]
    geo_east = geology_from_units(east)
    return {"state_region": state, "counties_wa": counties, "padus_wa": pad, "tribal_wa": tribal,
            "claims_active_wa": claims, "geology_east": geo_east}


# --- sites ---------------------------------------------------------------------------------------

def _collect() -> pd.DataFrame:
    rows = []
    for f in json.loads((RAW / "dnr" / "nonmetallic_sites.geojson").read_text())["features"]:
        p = f["properties"]
        if p.get("LONGITUDE") is None:
            continue
        text = " ".join(str(p.get(k) or "") for k in ("SITE_NAME", "MINERAL", "SITE_DESCRIPTION"))
        kinds = _kinds(text)
        if p.get("MINERAL") in WGS_MINERAL_KIND and WGS_MINERAL_KIND[p["MINERAL"]] not in kinds:
            kinds.append(WGS_MINERAL_KIND[p["MINERAL"]])
        vague = False
        if not kinds and p.get("MINERAL") == "Gem and ornamental stones":
            kinds, vague = ["agate_jasper"] if re.search(r"agate|jasp", text, re.I) else [], True
        if not kinds or re.search(NOT_COLLECTIBLE, text, re.I):
            continue
        # Only gem/ornamental and specimen-mineral records: industrial beds (diatomite with opal nodules,
        # pumice with rotten logs, building stone) are not collecting sites.
        if p.get("MINERAL") != "Gem and ornamental stones" and p.get("MINERAL") not in WGS_MINERAL_KIND:
            continue
        rows.append({"site_id": f"wgs-nm-{p['SITE_ID']}", "source": "WGS nonmetallic (Bulletin 37)",
                     "name": p["SITE_NAME"], "kinds": ",".join(dict.fromkeys(kinds)), "mineral": p.get("MINERAL") or "",
                     "description": (p.get("SITE_DESCRIPTION") or "")[:500],
                     "location": p.get("LOCATION_DESCRIPTION") or "", "accuracy": p.get("LOCATION_ACCURACY") or "",
                     "vague": vague, "map_only": False, "lon": p["LONGITUDE"], "lat": p["LATITUDE"]})
    m = pd.read_csv(RAW / "usgs" / "mrds" / "csv" / "mrds.csv", low_memory=False)
    m = m[m.state == "Washington"]
    for r in m.itertuples():
        com = " ".join(str(x) for x in (r.commod1, r.commod2, r.commod3) if isinstance(x, str))
        if re.search(r"gold|silver|copper|lead|zinc|molybdenum|tungsten|iron|chromium|nickel|mercury|antimony|"
                     r"manganese|uranium|sand|gravel|stone|clay|limestone|cement|diatomite|peat|pumice", com, re.I):
            continue
        ore = r.ore if isinstance(r.ore, str) else ""
        kinds = _kinds(f"{r.site_name} {com} {ore}")
        vague = not kinds and bool(re.search(r"gem", com, re.I))
        if not kinds and not vague:
            continue
        rows.append({"site_id": f"mrds-{r.dep_id}", "source": "USGS MRDS", "name": r.site_name,
                     "kinds": ",".join(kinds or ["agate_jasper"]) if not vague else "gem_unspecified",
                     "mineral": com, "description": ore[:300], "location": "", "accuracy": "",
                     "vague": vague, "map_only": False, "lon": r.longitude, "lat": r.latitude})
    # Old metal mines: map-only reference layer.
    for f in json.loads((RAW / "dnr" / "metallic_sites.geojson").read_text())["features"]:
        p = f["properties"]
        g = f.get("geometry")
        if not g:
            continue
        lon, lat = g["coordinates"][:2]
        rows.append({"site_id": f"wgs-m-{p.get('OBJECTID')}", "source": "WGS metallic mineral locations",
                     "name": p.get("SITE_NAME") or p.get("NAME") or "", "kinds": "mine",
                     "mineral": str(p.get("COMMODITIES") or p.get("PRIMARY_COMMODITY") or ""),
                     "description": (f"Ore minerals: {p['ORE_MINERALS']}" if p.get("ORE_MINERALS") else ""),
                     "location": p.get("LOCATION_DESCRIPTION") or "", "accuracy": str(p.get("LOCATION_ACCURACY") or ""),
                     "vague": False, "map_only": True, "lon": lon, "lat": lat})
    df = pd.DataFrame(rows).dropna(subset=["lon", "lat"])
    return df


def _elevations(ll: gpd.GeoSeries) -> np.ndarray:
    url = "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/getSamples"
    out = np.full(len(ll), np.nan)
    pts = [[round(p.x, 6), round(p.y, 6)] for p in ll]
    import time
    for i in range(0, len(pts), 25):
        chunk = pts[i:i + 25]
        for attempt in range(5):  # the service answers 502 now and then
            try:
                r = SESSION.post(url, data={"geometry": json.dumps({"points": chunk, "spatialReference": {"wkid": 4326}}),
                                            "geometryType": "esriGeometryMultipoint", "returnFirstValueOnly": "true",
                                            "f": "json"}, timeout=120)
                if r.status_code != 200:
                    raise RuntimeError(f"HTTP {r.status_code}")
                for smp in r.json().get("samples", []):
                    v = smp.get("value")
                    if v not in (None, "NoData"):
                        out[i + int(smp["locationId"])] = float(v)
                break
            except Exception as e:  # elevation is a nice-to-have
                if attempt == 4:
                    print(f"  elevation batch {i}: {e}")
                time.sleep(2 * (attempt + 1))
    return out


def season(elev_m: float, east: bool) -> tuple[str, list[int]]:
    """Rough snow-free (and heat) season from elevation and side of the Cascades."""
    if elev_m != elev_m:
        return "unknown elevation", []
    if elev_m >= 1700:
        return "July to September (high snow country)", [7, 8, 9]
    if elev_m >= 1200:
        return "June to October", [6, 7, 8, 9, 10]
    if elev_m >= 600:
        return "April or May to November", [5, 6, 7, 8, 9, 10, 11]
    if east:
        return "March to May and September to November (summers are hot)", [3, 4, 5, 9, 10, 11]
    return "most of the year", list(range(1, 13))


def _legal(mgr: str, des: str, unit: str, tribal: bool, name: str = "") -> tuple[str, str]:
    if "state park" in (name or "").lower():
        return "closed", f"{name}: RCW 79A.05.165 forbids removing natural objects from state parks"
    if tribal:
        return "closed", "Tribal land"
    if mgr == "NPS":
        return "closed", "National park: collecting rocks and minerals is prohibited"
    if mgr == "FWS":
        return "closed", "National wildlife refuge: collecting is prohibited"
    if mgr in ("DOD", "ARMY", "NAVY", "USAF", "USACE"):
        return "closed", "Military or federal project land"
    if mgr == "SPR":
        return "closed", f"State park{': ' + unit if unit else ''}: RCW 79A.05.165 forbids removing natural objects"
    if mgr == "BLM":
        return "open", ("BLM land: casual collecting of reasonable amounts is allowed; petrified wood is limited to "
                        "25 lb plus one piece a day, 250 lb a year (43 CFR 3622)")
    if mgr == "USFS":
        wild = "Wilderness" in (unit or "") or des == "WA"
        return "open", ("National forest: personal collecting with hand tools is generally allowed"
                        + ("; wilderness rules apply" if wild else ""))
    if mgr == "SDNR":
        return "verify", "WA DNR land: DNR allows personal rockhounding on trust land, but natural areas are closed; confirm"
    if mgr == "SFW":
        return "verify", "WDFW wildlife area: check WDFW rules"
    if mgr:
        return "check", f"Public land ({mgr}{': ' + unit if unit else ''}): check its rules"
    return "private", "No public-land record: likely private; ask permission"


def build_mineral_sites(load) -> gpd.GeoDataFrame:
    df = _collect()
    g = gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(df.lon, df.lat), crs=CRS_LATLON)
    state = load("state_region").geometry.iloc[0]
    g = g.to_crs(CRS_METRIC)
    g = g[g.within(state.buffer(1000))].reset_index(drop=True)
    # MRDS repeats many state records: drop MRDS points within 1.5 km of a state point sharing a material.
    wgs = g[g.source.str.startswith("WGS nonmetallic")]
    dup = []
    for i, r in g[g.source == "USGS MRDS"].iterrows():
        near = wgs[wgs.distance(r.geometry) < 1500]
        if any(set(r.kinds.split(",")) & set(k.split(",")) for k in near.kinds) or (r.vague and len(near)):
            dup.append(i)
    g = g.drop(index=dup).reset_index(drop=True)
    print(f"  sites: {len(g)} ({(~g.map_only).sum()} collectible, {g.map_only.sum()} old mines for reference)")

    west = load("region").geometry.iloc[0]
    g["east"] = ~g.within(west)
    counties = load("counties_wa")
    c = gpd.sjoin(g[["geometry"]], counties, how="left", predicate="within")
    g["county"] = c[~c.index.duplicated()]["county"].fillna("").to_numpy()

    # Land and claims.
    pad = load("padus_wa")
    j = gpd.sjoin(g[["geometry"]], pad, how="left", predicate="within")
    j = j[~j.index.duplicated()]
    g["manager"] = j.Mang_Name.fillna("").to_numpy()
    g["designation"] = j.Des_Tp.fillna("").to_numpy()
    g["land_unit"] = j.Unit_Nm.fillna("").to_numpy()
    g["tribal"] = g.within(load("tribal_wa").union_all())
    legal = [_legal(m, d, u, t, n) for m, d, u, t, n in zip(g.manager, g.designation, g.land_unit, g.tribal, g["name"])]
    g["legal_status"] = [x[0] for x in legal]
    g["legal_reason"] = [x[1] for x in legal]
    claims = load("claims_active_wa")
    near_claim = gpd.sjoin_nearest(g[["geometry"]], claims[["geometry"]], how="left", max_distance=400)
    g["active_claim_nearby"] = near_claim[~near_claim.index.duplicated()].index_right.notna().to_numpy()

    # Access: straight-line distance to the nearest drivable road and trail (OSM, statewide).
    pbf = RAW / "osm" / "washington-latest.osm.pbf"
    lines = pyogrio.read_dataframe(pbf, layer="lines", columns=["highway"], where="highway IS NOT NULL")
    lines = lines[lines.highway.isin(DRIVABLE + TRAILS)].set_crs(CRS_LATLON, allow_override=True).to_crs(CRS_METRIC)
    for kind, types in (("road", DRIVABLE), ("trail", TRAILS)):
        sub = lines[lines.highway.isin(types)]
        n = gpd.sjoin_nearest(g[["geometry"]], sub[["geometry"]], how="left", max_distance=30000, distance_col="d")
        g[f"{kind}_km"] = (n[~n.index.duplicated()]["d"] / 1000).round(2).to_numpy()

    # Host rock within 1 km and elevation (collectible sites only).
    geo = pd.concat([load("geology"), load("geology_east")], ignore_index=True)
    geo = gpd.GeoDataFrame(geo, geometry="geometry", crs=CRS_METRIC)
    geo["text"] = (geo.unit_name.astype(str) + " " + geo.description.astype(str)).str.lower()
    col = g[~g.map_only]
    ring = gpd.GeoDataFrame({"sid": col.index}, geometry=col.geometry.buffer(1000), crs=CRS_METRIC)
    inter = gpd.overlay(ring, geo[["text", "lith_class", "unit_name", "geometry"]], how="intersection",
                        keep_geom_type=True)
    inter["a"] = inter.area
    host = pd.Series(0.0, index=g.index)
    units = pd.Series("", index=g.index)
    for sid, grp in inter.groupby("sid"):
        kinds = g.at[sid, "kinds"].split(",")
        best = 0.0
        for k in kinds:
            if k not in HOST:
                continue
            pat, classes = HOST[k]
            ok = grp.text.str.contains(pat, regex=True) | grp.lith_class.isin(classes)
            best = max(best, float(grp.a[ok].sum() / grp.a.sum()))
        host[sid] = round(best, 2)
        units[sid] = "; ".join(grp.groupby("unit_name").a.sum().sort_values(ascending=False).head(3).index)
    g["host_share"] = host
    g["rock_units"] = units
    elev = np.full(len(g), np.nan)
    elev[~g.map_only.to_numpy()] = _elevations(col.to_crs(CRS_LATLON).geometry)
    g["elev_m"] = np.round(elev, 0)
    seasons = [season(e, east) for e, east in zip(g.elev_m, g.east)]
    g["season"] = [s[0] for s in seasons]
    g["season_months"] = [",".join(map(str, s[1])) for s in seasons]

    # Score (collectible sites only).
    trust = g.accuracy.map(_trust)
    specific = (~g.vague).astype(float)
    desc = (g.description.str.len() > 40).astype(float)
    record = np.clip(0.5 * specific + 0.3 * desc + 0.2, 0, 1) * trust
    groups = g.kinds.str.split(",").apply(lambda ks: max((APPEAL.get(k, 0.5) for k in ks), default=0.5))
    cluster = []
    pts = g.geometry
    for i, r in g.iterrows():
        if r.map_only:
            cluster.append(0.0); continue
        ks = set(r.kinds.split(","))
        near = g[(~g.map_only) & (pts.distance(r.geometry) < 5000) & (g.index != i)]
        n = sum(bool(ks & set(k.split(","))) for k in near.kinds)
        cluster.append(n / (n + 2))
    g["cluster"] = np.round(cluster, 2)
    access = np.select([g.road_km <= 0.5, g.road_km <= 2, g.road_km <= 5], [1.0, 0.7, 0.4], 0.15)
    access = np.maximum(access, np.where(g.trail_km <= 0.5, 0.6, 0))
    g["access"] = np.round(access, 2)
    g["record"] = np.round(record, 2)
    g["appeal"] = groups.round(2)
    g["score"] = np.where(g.map_only, 0, (100 * (WEIGHTS["record"] * g.record + WEIGHTS["cluster"] * g.cluster
                                               + WEIGHTS["host_rock"] * g.host_share + WEIGHTS["access"] * g.access
                                               + WEIGHTS["appeal"] * g.appeal)).round(1))
    g["materials"] = g.kinds.apply(lambda ks: "; ".join(MATERIALS[k][0] if k in MATERIALS else
                                                        ("Old mine (reference only)" if k == "mine" else "Gem, unspecified")
                                                        for k in ks.split(",")))
    g["group"] = g.kinds.apply(lambda ks: "mine" if ks == "mine" else
                               min((MATERIALS[k][1] for k in ks.split(",") if k in MATERIALS), default="gem",
                                   key=lambda x: ["gem", "specimen", "carving"].index(x)))
    write_layer(g)
    return g.drop(columns=["lon", "lat"])


def write_layer(g: gpd.GeoDataFrame) -> None:
    """Compact GeoJSON for the viewer's statewide "Mineral sites" layer."""
    LAYER_DIR.mkdir(parents=True, exist_ok=True)
    ll = g.to_crs(CRS_LATLON)
    feats = []
    for (_, r), p in zip(g.iterrows(), ll.geometry):
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(p.x, 5), round(p.y, 5)]},
                      "properties": {"id": r.site_id, "name": r["name"], "materials": r.materials, "group": r.group,
                                     "description": r.description or None, "source": r.source,
                                     "legal": r.legal_status, "legal_reason": r.legal_reason,
                                     "claim": bool(r.active_claim_nearby), "mineral": r.mineral or None}})
    (LAYER_DIR / "mineral_sites.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    print(f"  map layer: {LAYER_DIR / 'mineral_sites.geojson'} ({len(feats)} sites)")
