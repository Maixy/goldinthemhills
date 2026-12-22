"""Every external data source, and how to fetch it into data/raw/.

Each fetcher is idempotent: it skips files that are already downloaded.
`gold fetch --force <name>` re-downloads one source.
"""

from __future__ import annotations

import subprocess
import zipfile
from dataclasses import dataclass
from typing import Callable

from gold.config import NHD_HU4, RAW
from gold.fetch import arcgis_layer, download

# Western Washington plus a margin; layers are clipped to the county outline in the build step.
REGION_BBOX = (-124.85, 45.53, -120.65, 49.01)
# All of Washington, for statewide layers (mineral sites map, "sites" rockhounding runs).
STATE_BBOX = (-124.85, 45.53, -116.90, 49.01)
EAST_BBOX = (-121.80, 45.53, -116.90, 49.01)

DNR = "https://gis.dnr.wa.gov/site1/rest/services/Public_Geology"
BLM_CLAIMS = "https://nlsdbpubgis.blm.gov/arcgis/rest/services/Mining_Claims/MiningClaims/MapServer"
PADUS = "https://services.arcgis.com/v01gqwM5QqNysAAi/ArcGIS/rest/services/Manager_Name_PADUS/FeatureServer/0"
NHD_URL = "https://prd-tnm.s3.amazonaws.com/StagedProducts/Hydrography/NHDPlusHR/Beta/GDB/NHDPLUS_H_{hu4}_HU4_GDB.zip"
CENSUS = "https://www2.census.gov/geo"
OSM_URL = "https://download.geofabrik.de/north-america/us/washington/washington-latest.osm.pbf"
DNR_AQ = "https://gis.dnr.wa.gov/site3/rest/services/Aquatics"
ECOLOGY_ACCESS_ZIP = "https://fortress.wa.gov/ecy/gispublic/DataDownload/SEA_OCN_PublicBeachAccess.zip"
COOPS_STATIONS = "https://api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/stations.json?type=tidepredictions"
NDBC_STATIONS = "https://www.ndbc.noaa.gov/activestations.xml"
GOLD_AND_FISH_PDF ="https://wdfw.wa.gov/sites/default/files/publications/02150/wdfw02150.pdf"


@dataclass
class Source:
    name: str
    description: str
    fetch: Callable[[bool], None]


def _unzip(path, dest):
    if not dest.exists():
        with zipfile.ZipFile(path) as z:
            z.extractall(dest)


def _dnr(layer: str, name: str, **kw):
    return lambda force: arcgis_layer(f"{DNR}/{layer}", RAW / "dnr" / f"{name}.geojson", force=force, **kw)


def _nhd(force: bool) -> None:
    for hu4 in NHD_HU4:
        z = download(NHD_URL.format(hu4=hu4), RAW / "nhdplus_hr" / f"NHDPLUS_H_{hu4}_HU4_GDB.zip", force=force)
        _unzip(z, RAW / "nhdplus_hr" / hu4)


def _census(force: bool) -> None:
    for rel, name in [
        ("tiger/GENZ2024/shp/cb_2024_us_county_500k.zip", "counties"),
        ("tiger/GENZ2024/shp/cb_2024_us_aiannh_500k.zip", "tribal"),
        ("docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_zcta_national.zip", "zcta"),
    ]:
        z = download(f"{CENSUS}/{rel}", RAW / "census" / f"{name}.zip", force=force)
        _unzip(z, RAW / "census" / name)


def _gold_and_fish(force: bool) -> None:
    pdf = download(GOLD_AND_FISH_PDF, RAW / "wdfw" / "wdfw02150.pdf", force=force)
    txt = pdf.with_suffix(".txt")
    if force or not txt.exists():
        subprocess.run(["pdftotext", "-layout", str(pdf), str(txt)], check=True)


def _ecology_access(force: bool) -> None:
    z = download(ECOLOGY_ACCESS_ZIP, RAW / "ecology" / "access.zip", force=force)
    _unzip(z, RAW / "ecology" / "access")


SOURCES: list[Source] = [
    Source("gold_sites", "WGS gold and silver occurrences (DDS-30)",
           _dnr("Mines_and_Minerals/MapServer/12", "gold_sites")),
    Source("metallic_sites", "WGS all metallic occurrences (pathfinder metals)",
           _dnr("Mines_and_Minerals/MapServer/13", "metallic_sites")),
    Source("mining_districts", "WGS historic mining districts",
           _dnr("Mines_and_Minerals/MapServer/22", "mining_districts")),
    Source("abandoned_mines", "WGS inactive and abandoned mine field inventory",
           _dnr("Mines_and_Minerals/MapServer/8", "abandoned_mines")),
    Source("geology_units", "WGS 1:100,000 geologic map units (GeMS)",
           _dnr("100K_Surface_Geology_WA_GeMS/MapServer/11", "geology_units",
                bbox=REGION_BBOX, chunk=250, simplify_deg=0.00005)),
    Source("geology_dmu", "WGS 1:100,000 description of map units",
           _dnr("100K_Surface_Geology_WA_GeMS/MapServer/13", "geology_dmu", geometry=False, chunk=1000)),
    Source("faults", "WGS 1:100,000 faults",
           _dnr("100K_Surface_Geology_WA_GeMS/MapServer/7", "faults", bbox=REGION_BBOX)),
    Source("claims_active", "BLM MLRS active mining claims",
           lambda force: arcgis_layer(f"{BLM_CLAIMS}/1", RAW / "blm" / "claims_active.geojson",
                                      bbox=REGION_BBOX, force=force)),
    Source("claims_closed", "BLM MLRS closed mining claims",
           lambda force: arcgis_layer(f"{BLM_CLAIMS}/2", RAW / "blm" / "claims_closed.geojson",
                                      bbox=REGION_BBOX, force=force)),
    Source("padus", "USGS PAD-US 4.1 protected areas (owner, manager, designation)",
           lambda force: arcgis_layer(PADUS, RAW / "padus" / "padus_wa.geojson",
                                      where="State_Nm='WA'", bbox=REGION_BBOX, chunk=200,
                                      simplify_deg=0.00005, force=force)),
    Source("census", "Census counties, tribal areas and ZIP code (ZCTA) centroids", _census),
    Source("nhdplus_hr", "USGS NHDPlus High Resolution streams", _nhd),
    Source("gold_and_fish", "WDFW Gold and Fish pamphlet (work times)", _gold_and_fish),
    Source("bulletin42", "Huntting 1955, Gold in Washington (WA DMG Bulletin 42)",
           lambda force: download("https://file.dnr.wa.gov/publications/ger_b42_gold_in_washington.pdf",
                                  RAW / "texts" / "ger_b42_gold_in_washington.pdf", force=force)),
    # --- statewide (mountain and east-side mineral sites) ---
    Source("geology_units_east", "WGS 1:100,000 geologic map units, east of the Cascade crest",
           _dnr("100K_Surface_Geology_WA_GeMS/MapServer/11", "geology_units_east",
                bbox=EAST_BBOX, chunk=250, simplify_deg=0.00005)),
    Source("padus_state", "USGS PAD-US 4.1 protected areas, all of Washington",
           lambda force: arcgis_layer(PADUS, RAW / "padus" / "padus_wa_state.geojson",
                                      where="State_Nm='WA'", bbox=STATE_BBOX, chunk=200,
                                      simplify_deg=0.00005, force=force)),
    Source("claims_active_state", "BLM MLRS active mining claims, all of Washington",
           lambda force: arcgis_layer(f"{BLM_CLAIMS}/1", RAW / "blm" / "claims_active_state.geojson",
                                      bbox=STATE_BBOX, force=force)),
    # --- rockhounding ---
    Source("nonmetallic_sites", "WGS nonmetallic mineral occurrences (gem and ornamental stones, crystals, garnet)",
           _dnr("Mines_and_Minerals/MapServer/11", "nonmetallic_sites")),
    Source("mrds", "USGS Mineral Resources Data System (gemstone occurrences)",
           lambda force: _unzip(download("https://mrdata.usgs.gov/mrds/mrds-csv.zip",
                                         RAW / "usgs" / "mrds" / "mrds-csv.zip", force=force),
                                RAW / "usgs" / "mrds" / "csv")),
    Source("shorezone", "WA DNR ShoreZone Inventory: shore units with beach type, exposure, sediment",
           lambda force: arcgis_layer(f"{DNR_AQ}/ShoreZone_Inventory/MapServer/19",
                                      RAW / "dnr" / "shorezone_units.geojson", chunk=500, force=force)),
    Source("shorezone_types", "WA DNR ShoreZone shoreline type names",
           lambda force: arcgis_layer(f"{DNR_AQ}/ShoreZone_Inventory/MapServer/2",
                                      RAW / "dnr" / "shorezone_types.geojson", geometry=False, chunk=1000,
                                      force=force)),
    Source("aquatic_ownership", "WA DNR aquatic parcel ownership (state, private, tribal tidelands)",
           lambda force: arcgis_layer(f"{DNR_AQ}/Washington_State_Aquatic_Lands_and_Boundaries/MapServer/1",
                                      RAW / "dnr" / "aquatic_ownership.geojson", bbox=REGION_BBOX, chunk=500,
                                      simplify_deg=0.00003, force=force)),
    Source("beach_access", "Ecology Coastal Atlas public beach access points and shoreline ownership lines",
           _ecology_access),
    Source("tide_stations", "NOAA CO-OPS tide prediction stations",
           lambda force: download(COOPS_STATIONS, RAW / "noaa" / "tide_stations.json", force=force)),
    Source("buoys", "NOAA NDBC active buoy and coastal stations",
           lambda force: download(NDBC_STATIONS, RAW / "noaa" / "ndbc_stations.xml", force=force)),
    Source("osm", "OpenStreetMap Washington extract (roads and trails)",
           lambda force: download(OSM_URL, RAW / "osm" / "washington-latest.osm.pbf", force=force)),
]


def fetch_all(only: list[str] | None = None, force: bool = False) -> None:
    for s in SOURCES:
        if only and s.name not in only:
            continue
        print(f"fetch {s.name}: {s.description}")
        s.fetch(force)
