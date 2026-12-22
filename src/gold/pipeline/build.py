"""Clean, clip and reproject every raw source into data/build/*.parquet (EPSG:32610).

Each step reads only data/raw/ (and earlier build outputs) and is safe to re-run.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
from shapely import force_2d

from gold.config import BUILD, CRS_LATLON, CRS_METRIC, NHD_HU4, RAW, REGION_COUNTIES, WA_STATE_FIPS


def _save(gdf: gpd.GeoDataFrame | pd.DataFrame, name: str) -> Path:
    BUILD.mkdir(parents=True, exist_ok=True)
    path = BUILD / f"{name}.parquet"
    gdf.to_parquet(path)
    print(f"  {name}: {len(gdf):,} rows")
    return path


def load(name: str) -> gpd.GeoDataFrame:
    path = BUILD / f"{name}.parquet"
    try:
        return gpd.read_parquet(path)
    except ValueError:  # no geometry column
        return pd.read_parquet(path)


def _geojson(path: Path) -> gpd.GeoDataFrame:
    gdf = gpd.read_file(path)
    if gdf.crs is None:
        gdf = gdf.set_crs(CRS_LATLON)
    return gdf


# --- region ------------------------------------------------------------------------------------

def build_region() -> None:
    counties = gpd.read_file(next((RAW / "census" / "counties").glob("*.shp")))
    counties = counties[(counties.STATEFP == WA_STATE_FIPS) & counties.NAME.isin(REGION_COUNTIES)]
    missing = set(REGION_COUNTIES) - set(counties.NAME)
    assert not missing, f"counties not found: {missing}"
    counties = counties.to_crs(CRS_METRIC)[["NAME", "geometry"]].rename(columns={"NAME": "county"})
    _save(counties, "counties")
    region = gpd.GeoDataFrame({"name": ["western-washington"]}, geometry=[counties.union_all()], crs=CRS_METRIC)
    _save(region, "region")


def _clip(gdf: gpd.GeoDataFrame, by_point: bool = True) -> gpd.GeoDataFrame:
    region = load("region").geometry.iloc[0]
    gdf = gdf.to_crs(CRS_METRIC)
    test = gdf.geometry.representative_point() if by_point else gdf.geometry
    return gdf[test.intersects(region)].copy()


# --- mineral occurrences -----------------------------------------------------------------------

# How far a site's true position may be from its mapped point, by the source's accuracy note.
ACCURACY_M = {
    "gps coordinates": 30,
    "usgs 7.5-minute topographic map": 150,
    "generally from usgs 7.5-minute topographic map": 250,
    "coordinates estimated from legal description": 500,
    "coordinates estimated from location description": 1000,
    "coordinate accuracy highly variable": 1500,
    "mining district centroid": 5000,
}
# How much to trust a site, by the same note.
ACCURACY_TRUST = {30: 1.0, 150: 1.0, 250: 0.95, 500: 0.9, 1000: 0.8, 1500: 0.65, 5000: 0.3}

PLACER_RE = re.compile(r"\bplacer|\bgravels?\b|\bbars?\b|black sand", re.I)
# Ocean-beach placers: wave-concentrated fine gold in beach sand, not stream gold.
BEACH_RE = re.compile(r"\bbeach|high-tide|ocean|\bspit\b|mouth of (the )?columbia|island at mouth|\btide\b", re.I)


def _occurrences(raw: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    df = raw.copy()
    for c in df.columns:
        if df[c].dtype == object and c != "geometry":
            df[c] = df[c].fillna("").astype(str).str.strip()
    acc = df["LOCATION_ACCURACY"].str.lower().map(ACCURACY_M).fillna(1500).astype(int)
    text = df["SITE_NAME"] + " " + df["ALTERNATE_NAMES"] + " " + df["COMMENTS"] + " " + df["LOCATION_DESCRIPTION"]
    out = gpd.GeoDataFrame(
        {
            "site_id": df["SITE_ID"].astype(str),
            "name": df["SITE_NAME"],
            "alt_names": df["ALTERNATE_NAMES"],
            "county": df["COUNTY"],
            "district": df["MINING_DISTRICT"],
            "primary_commodity": df["PRIMARY_COMMODITY"],
            "commodities": df["COMMODITIES"],
            "ore_minerals": df["ORE_MINERALS"],
            "location_description": df["LOCATION_DESCRIPTION"],
            "assays": df["ASSAYS"],
            "production": df["PRODUCTION"],
            "comments": df["COMMENTS"],
            "accuracy_note": df["LOCATION_ACCURACY"],
            "uncertainty_m": acc,
            "trust": acc.map(ACCURACY_TRUST).fillna(0.65),
            "is_placer": text.str.contains(PLACER_RE),
            "is_beach": text.str.contains(BEACH_RE) & text.str.contains(PLACER_RE),
            "has_production": df["PRODUCTION"].str.lower().isin(["yes", "y", "true"]) | df["PRODUCTION"].str.match(r"^\d"),
            "has_assays": df["ASSAYS"].str.len() > 0,
        },
        geometry=df.geometry,
        crs=df.crs,
    )
    return out


def build_occurrences() -> None:
    gold = _clip(_occurrences(_geojson(RAW / "dnr" / "gold_sites.geojson")))
    # Placers within ~1 km of the outer-coast shoreline are beach placers too, even when the
    # record doesn't say "beach" (Yellow Banks, Point Brown, Moclips River ...).
    coast = load("region").boundary.iloc[0]
    lon = gold.to_crs(CRS_LATLON).geometry.x
    gold["is_beach"] = gold.is_beach | (gold.is_placer & (lon < -123.6) & (gold.geometry.distance(coast) < 1000))
    gold["has_gold"] = gold.commodities.str.contains(r"\bAu\b|gold", case=False) | gold.primary_commodity.str.contains(
        r"\bAu\b|gold", case=False)
    _save(gold, "gold_sites")
    metallic = _clip(_occurrences(_geojson(RAW / "dnr" / "metallic_sites.geojson")))
    _save(metallic, "metallic_sites")

    districts = _clip(_geojson(RAW / "dnr" / "mining_districts.geojson"))
    districts = districts.rename(columns={"DistrictNm": "district", "Other_Name": "other_name", "Notes": "notes"})
    _save(districts[["district", "other_name", "notes", "geometry"]], "mining_districts")

    aml = _clip(_geojson(RAW / "dnr" / "abandoned_mines.geojson"))
    keep = [c for c in ["IAML_ID", "site_name", "mining_district", "production", "years_of_operation",
                        "on_floodplain", "surface_waters_in_area", "note", "ownership"] if c in aml.columns]
    _save(aml[keep + ["geometry"]], "abandoned_mines")


# --- geology -----------------------------------------------------------------------------------

LITH_RULES: list[tuple[str, str]] = [
    ("ultramafic", r"ultramafic|serpentin|peridotite|dunite|harzburgite"),
    ("intrusive", r"granodiorite|tonalite|quartz diorite|quartz monzonite|granite|gabbro|diorite|intrusive|batholith|pluton|\bstock\b|porphyr"),
    ("metamorphic", r"schist|phyllite|gneiss|greenschist|greenstone|amphibolite|metamorph|m[eé]lange|slate|argillite|metavolcanic|metasediment|marble|quartzite|migmatite"),
    ("glacial", r"glacia|drift|\btill\b|outwash|glaciomarine|glaciolacustrine|ice-contact"),
    ("alluvium", r"alluvi|terrace|fan deposit|landslide|mass-wasting|colluvi|beach|dune|artificial fill|peat"),
    ("volcanic", r"andesite|basalt|volcanic|tuff|breccia|rhyolite|dacite|lahar|pyroclastic"),
    ("sedimentary", r"sandstone|siltstone|conglomerate|shale|mudstone|limestone|marine"),
]
MINERALIZED_RE = re.compile(r"quartz vein|vein|mineraliz|sulfide|sulphide|pyrite|hydrothermal|altered|shear zone", re.I)


def _lith_class(text: str) -> str:
    for cls, pat in LITH_RULES:
        if re.search(pat, text, re.I):
            return cls
    return "other"


def build_geology() -> None:
    units = _clip(_geojson(RAW / "dnr" / "geology_units.geojson"), by_point=False)
    _save(geology_from_units(units), "geology")
    faults = _clip(_geojson(RAW / "dnr" / "faults.geojson"), by_point=False)
    _save(faults[["geometry"]], "faults")


def geology_from_units(units: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Join 1:100k map units to their descriptions and classify the rock (shared by west and east)."""
    units = units.to_crs(CRS_METRIC)
    dmu = pd.DataFrame(json.loads((RAW / "dnr" / "geology_dmu.geojson").read_text())["features"])
    dmu = pd.json_normalize(dmu["properties"])
    dmu = dmu.drop_duplicates("DMU_FEATURE_QUAD_UNIT")[
        ["DMU_FEATURE_QUAD_UNIT", "DMU_100K_MAP_UNIT", "DMU_100K_FULL_NAME", "DMU_100K_AGE", "DMU_100K_DESCRIPTION"]]
    units = units.merge(dmu, left_on="MAP_UNIT_100K_QUAD_UNIT", right_on="DMU_FEATURE_QUAD_UNIT", how="left")
    # Fall back to a statewide match on the unit code where the quad-specific row is missing.
    by_code = dmu.drop_duplicates("DMU_100K_MAP_UNIT").set_index("DMU_100K_MAP_UNIT")
    for col in ["DMU_100K_FULL_NAME", "DMU_100K_AGE", "DMU_100K_DESCRIPTION"]:
        units[col] = units[col].fillna(units["MAP_UNIT_100K"].map(by_code[col]))
    units = units.fillna({"DMU_100K_FULL_NAME": "", "DMU_100K_AGE": "", "DMU_100K_DESCRIPTION": ""})
    name = units["DMU_100K_FULL_NAME"].astype(str)
    desc = units["DMU_100K_DESCRIPTION"].astype(str)
    out = gpd.GeoDataFrame(
        {
            "unit": units["MAP_UNIT_100K"].astype(str),
            "unit_label": units["MAP_UNIT_100K_LABEL"].astype(str),
            "unit_name": name,
            "age": units["DMU_100K_AGE"].astype(str),
            "lith_class": [_lith_class(n) if _lith_class(n) != "other" else _lith_class(d) for n, d in zip(name, desc)],
            "mineralized": (name + " " + desc).str.contains(MINERALIZED_RE),
            "description": desc.str.slice(0, 600),
        },
        geometry=units.geometry,
        crs=units.crs,
    )
    return out[out.geometry.notna() & ~out.geometry.is_empty]


# --- streams -----------------------------------------------------------------------------------

STREAM_FTYPES = [460, 558]  # StreamRiver, ArtificialPath (river centerlines through lakes and wide rivers)


def build_streams() -> None:
    parts = []
    for hu4 in NHD_HU4:
        gdb = next((RAW / "nhdplus_hr" / hu4).glob("*.gdb"))
        fl = pyogrio.read_dataframe(gdb, layer="NHDFlowline",
                                    columns=["NHDPlusID", "GNIS_Name", "LengthKM", "FType", "FCode"])
        fl = fl[fl.FType.isin(STREAM_FTYPES)]
        vaa = pyogrio.read_dataframe(gdb, layer="NHDPlusFlowlineVAA", read_geometry=False, columns=[
            "NHDPlusID", "StreamOrde", "HydroSeq", "UpHydroSeq", "DnHydroSeq", "LevelPathI", "TerminalPa", "PathLength",
            "Divergence", "TotDASqKm", "MaxElevSmo", "MinElevSmo", "Slope", "StartFlag"])
        erom = pyogrio.read_dataframe(gdb, layer="NHDPlusEROMMA", read_geometry=False,
                                      columns=["NHDPlusID", "QEMA", "VEMA"])
        fl = fl.merge(vaa, on="NHDPlusID").merge(erom, on="NHDPlusID", how="left")
        fl["hu4"] = hu4
        parts.append(fl)
    streams = gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=parts[0].crs)
    streams["geometry"] = force_2d(streams.geometry.values)
    streams = streams.to_crs(CRS_METRIC)
    streams = streams[streams.HydroSeq > 0]
    streams = _clip(streams)
    streams["NHDPlusID"] = streams["NHDPlusID"].astype("int64")
    for c in ["HydroSeq", "UpHydroSeq", "DnHydroSeq", "LevelPathI", "TerminalPa"]:
        streams[c] = streams[c].astype("int64")
    # VAA elevations are in centimetres; slope is m/m with -9998 for "unknown".
    streams["elev_max_m"] = streams.MaxElevSmo / 100.0
    streams["elev_min_m"] = streams.MinElevSmo / 100.0
    streams["Slope"] = streams.Slope.where(streams.Slope >= 0, np.nan)
    streams = streams.drop(columns=["MaxElevSmo", "MinElevSmo"])
    streams["GNIS_Name"] = streams.GNIS_Name.fillna("")
    county = gpd.sjoin(gpd.GeoDataFrame(geometry=streams.geometry.interpolate(0.5, normalized=True), crs=CRS_METRIC),
                       load("counties"), how="left", predicate="within")
    streams["county"] = county.groupby(level=0)["county"].first().reindex(streams.index).fillna("")
    _save(streams.reset_index(drop=True), "streams")


# --- land status, claims, people -----------------------------------------------------------------

def build_land() -> None:
    pad = _clip(_geojson(RAW / "padus" / "padus_wa.geojson"), by_point=False)
    keep = ["FeatClass", "Category", "Own_Type", "Own_Name", "Mang_Type", "Mang_Name", "Des_Tp", "Unit_Nm",
            "Pub_Access", "GAP_Sts"]
    _save(pad[keep + ["geometry"]], "padus")
    tribal = gpd.read_file(next((RAW / "census" / "tribal").glob("*.shp")))
    # Reservations and off-reservation trust land only (MTFCC G2100). Statistical areas such as
    # the Samish TDSA (G2160) are census geography, not tribal land.
    tribal = tribal[tribal.MTFCC == "G2100"]
    tribal = _clip(tribal, by_point=False)
    _save(tribal[["NAME", "geometry"]].rename(columns={"NAME": "name"}), "tribal")


def build_claims() -> None:
    for name in ["claims_active", "claims_closed"]:
        path = RAW / "blm" / f"{name}.geojson"
        gdf = _clip(_geojson(path))
        keep = ["CSE_NR", "CSE_NAME", "BLM_PROD", "CSE_DISP", "LOC_DT", "RCRD_ACRS"]
        gdf = gdf[[c for c in keep if c in gdf.columns] + ["geometry"]]
        gdf["is_placer"] = gdf.BLM_PROD.fillna("").str.lower().str.contains("placer")
        _save(gdf, name)


def build_zcta() -> None:
    path = next((RAW / "census" / "zcta").glob("*.txt"))
    z = pd.read_csv(path, sep="\t", dtype={"GEOID": str})
    z.columns = [c.strip() for c in z.columns]
    z = z[z.GEOID.str.startswith("98") | z.GEOID.str.startswith("99")]
    gdf = gpd.GeoDataFrame({"zip": z.GEOID}, geometry=gpd.points_from_xy(z.INTPTLONG, z.INTPTLAT), crs=CRS_LATLON)
    _save(gdf.to_crs(CRS_METRIC), "zcta")


def build_rules() -> None:
    from gold.rules.gold_and_fish import parse, write_csv

    rows = parse((RAW / "wdfw" / "wdfw02150.txt").read_text())
    write_csv(rows, BUILD / "gold_and_fish.csv")
    print(f"  gold_and_fish: {len(rows)} rows")


DRIVABLE = ["motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential",
            "service", "track", "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link",
            "living_street", "road"]
TRAILS = ["path", "footway", "bridleway", "steps"]


def build_roads() -> None:
    pbf = RAW / "osm" / "washington-latest.osm.pbf"
    lines = pyogrio.read_dataframe(pbf, layer="lines", columns=["highway", "name"],
                                   where="highway IS NOT NULL")
    lines = lines[lines.highway.isin(DRIVABLE + TRAILS)]
    lines["kind"] = np.where(lines.highway.isin(TRAILS), "trail", "road")
    lines = _clip(lines.set_crs(CRS_LATLON, allow_override=True), by_point=False)
    _save(lines[["highway", "name", "kind", "geometry"]].reset_index(drop=True), "roads")


def build_reaches() -> None:
    """Evidence, score and legal status for every reach: the table runs read."""
    from gold.score.access import access
    from gold.score.features import compute_features
    from gold.score.legal import legal
    from gold.score.score import score

    feats, snaps = compute_features()
    scored = score(feats)
    print("  scored")
    leg = legal(feats)
    print("  legal status joined")
    acc = access(feats)
    print("  access joined")
    reaches = gpd.GeoDataFrame(pd.concat([feats.drop(columns="geometry"), scored, leg, acc], axis=1),
                               geometry=feats.geometry, crs=CRS_METRIC)
    _save(reaches, "reaches")
    _save(snaps, "site_snaps")


def build_history() -> None:
    """Bulletin 42 (1955) entries, linked to the WGS gold sites by county and name."""
    from gold.history.bulletin42 import parse, text_from_pdf
    from gold.history.match import link_sites

    entries = parse(text_from_pdf(RAW / "texts" / "ger_b42_gold_in_washington.pdf"))
    entries = entries[entries.county.isin(REGION_COUNTIES)].reset_index(drop=True)
    _save(entries, "history_entries")
    links = link_sites(entries, load("gold_sites"))
    _save(links, "history_links")


def build_gauges() -> None:
    """Active USGS daily-discharge gauges, snapped to the stream network."""
    from gold.flows.gauges import build_gauges as _build
    from gold.pipeline.sources import REGION_BBOX

    _save(_build(REGION_BBOX), "gauges")


def build_shore() -> None:
    """Rockhounding: one row per ShoreZone shore unit, scored for beach agates."""
    from gold.rocks.build import build_shore as _build

    _save(_build(load), "shore")


def build_statewide() -> None:
    """All-Washington layers for the mineral-sites map and "sites" runs (the west-only layers stay as they are)."""
    from gold.rocks.sites import build_statewide as _build

    for name, gdf in _build(load).items():
        _save(gdf, name)


def build_mineral_sites() -> None:
    """Statewide documented gem, crystal and specimen-mineral sites, scored; plus the viewer's map layer."""
    from gold.rocks.sites import build_mineral_sites as _build

    _save(_build(load), "mineral_sites")


def build_rock_sites() -> None:
    """Rockhounding inland: documented gem and ornamental stone sites (WGS + USGS MRDS)."""
    from gold.rocks.inland import build_rock_sites as _build

    _save(_build(load), "rock_sites")


def build_rock_reaches() -> None:
    """Rockhounding inland: per-material scores for every stream reach (river gravels)."""
    from gold.rocks.inland import build_rock_reaches as _build

    _save(_build(load), "rock_reaches")


STEPS = {
    "region": build_region,
    "occurrences": build_occurrences,
    "geology": build_geology,
    "streams": build_streams,
    "land": build_land,
    "claims": build_claims,
    "zcta": build_zcta,
    "rules": build_rules,
    "roads": build_roads,
    "history": build_history,
    "gauges": build_gauges,
    "shore": build_shore,
    "rock_sites": build_rock_sites,
    "rock_reaches": build_rock_reaches,
    "statewide": build_statewide,
    "mineral_sites": build_mineral_sites,
    "reaches": build_reaches,
}


def build_all(only: list[str] | None = None) -> None:
    for name, step in STEPS.items():
        if only and name not in only:
            continue
        print(f"build {name}")
        step()
