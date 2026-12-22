# Data sources — Western Washington pilot

Status key: ✅ in the pipeline (`gold fetch` / `gold build`) · 🟡 located, not yet used · ❓ still to find

Western Washington here means the counties west of the Cascade crest:
Whatcom, Skagit, Snohomish, King, Pierce, Lewis, Skamania, Clark, Cowlitz,
Wahkiakum, Pacific, Grays Harbor, Mason, Thurston, Kitsap, Jefferson, Clallam,
Island, San Juan.

## 1. Where gold has been found (strongest signal)

| Source | Status | Notes |
|---|---|---|
| WA Geological Survey (WGS) *Mines and Minerals* service, layer 12 "Gold and Silver Locations" — `gis.dnr.wa.gov/site1/rest/services/Public_Geology/Mines_and_Minerals/MapServer/12` | ✅ | 1,467 sites statewide; **459 in western WA** (Snohomish 188, King 95, Whatcom 83, Pierce 23, Skagit 23, Skamania 19, Clallam 11 …). ~100 are placers (Snohomish 47, Whatcom 17, Clallam 10). 88 have recorded production. Fields: name, commodities, ore minerals, district, assays, production, location accuracy. Source of record: WGS Digital Data Series 30 v2.0 (2023). |
| Same service, layer 22 "Mining Districts" (polygons) | ✅ | Historic districts: Monte Cristo, Silverton, Sultan, Darrington, Index, Slate Creek, Mount Baker, Ruby Creek, Money Creek, Miller River, etc. |
| Same service, layers 8–9 "Inactive and Abandoned Mines" | ✅ (fetched, not yet scored) | Field-visited sites with on-the-ground notes (incl. `on_floodplain`, `surface_waters_in_area`). |
| USGS MRDS (`mrdata.usgs.gov/mrds/mrds-csv.zip`) | 🟡 | Reachable, not used yet. National; mostly overlaps WGS, but useful for cross-checking and deposit-type labels. |
| **Huntting 1955, *Gold in Washington*** (WA DMG Bulletin 42) — `file.dnr.wa.gov/publications/ger_b42_gold_in_washington.pdf` | ✅ | Every known lode and placer gold occurrence, county by county: township-range-section, deposit, assays (often $ per cubic yard), production. The OCR text is parsed into 145 western-WA entries (`gold build --only history`); 111 WGS gold sites link to their entry by county and name, and placer entries are matched to streams by name ("on Sultan R."), respecting forks. |
| WGS Bulletin 37 (Huntting 1956, *Inventory of Washington Minerals*) | 🟡 | Same author and much the same entries as Bulletin 42 for gold; not needed while B42 is used. |

**Data-quality warning:** 331 of 459 western-WA gold sites are flagged "coordinate accuracy highly variable". The scorer must treat each site as a fuzzy area, not a precise pin, and should lean on the site's stream and district rather than its exact coordinates.

## 2. Bedrock geology

| Source | Status | Notes |
|---|---|---|
| WGS 1:100,000 surface geology (GeMS) — `Public_Geology/100K_Surface_Geology_WA_GeMS/MapServer` layers 11 (units), 13 (descriptions), 7 (faults) | ✅ | Full statewide coverage. Primary geology layer. |
| WGS 1:24,000 surface geology (DS-10) | 🟡 | The map service needs a login; look for the zipped download on the DNR GIS data page. Patchy coverage, but more detailed where it exists. Not used yet. |
| WGS 1:500k / 1:250k geology | ✅ | Fallback / overview. |

## 3. Geochemistry (lab-measured gold in stream sediment)

| Source | Status | Notes |
|---|---|---|
| USGS NGDB geochemistry release (Nov 2025, DOI 10.5066/P1FXE9GK; ScienceBase item 63a107a0d34e0de3a1f2795f) | 🟡 | 1.5M samples nationally; a 297 MB Parquet zip exists, but ScienceBase serves it only through its browser app (direct and S3 links return HTML/403). Download `Geochem_DataRelease_2025_11_18.parquet.zip` by hand from the DOI page into `data/raw/ngdb/`. Gold is spread across several columns with **mixed ppm/ppb units**, so normalize carefully. |
| NURE HSSR stream sediments | ❓ | Check which western WA 1°×2° quads were sampled. |
| WGS Rock Geochemistry layer | 🟡 | Reachable, not used. Mostly major oxides; low value for gold. |

## 4. Streams and terrain (where gold settles)

| Source | Status | Notes |
|---|---|---|
| USGS NHDPlus HR (HUC4 1711 Puget Sound, 1710 coastal, 1708 lower Columbia) | ✅ | Stream lines, flow direction, upstream catchments. |
| **USGS 3DEP 1 m bare-earth lidar** (`elevation.nationalmap.gov/.../3DEPElevation/ImageServer`, `exportImage`) | ✅ | Downloaded per stretch during a run (cached in `data/raw/dem/`). Most western WA valleys have 1 m lidar (e.g. WA_Western_North_2016, WA_GlacierPeak_2014, WA_KingCounty_2021). Used for dig spots and the terrain tint. |
| **USGS Water Data OGC API** (`api.waterdata.usgs.gov/ogcapi/v0`) | ✅ | 168 active daily-discharge gauges in the region (`gold build --only gauges`), snapped to the stream network. 30 years of daily means per gauge (cached in `data/raw/usgs/daily/`) give monthly flows, low-water months and flood history; `latest-continuous` gives flow now. |
| WA DNR lidar portal | 🟡 | Same lidar as 3DEP in most places; no programmatic download needed. |

## 5. Can I legally pan here?

| Source | Status | Notes |
|---|---|---|
| **WDFW *Gold and Fish* pamphlet** (2021 edition; WAC 220-660-300) | ✅ | **The pamphlet is the permit.** Each stream has an authorized work window, and some are "Submit Application" (not allowed under the pamphlet). This table needs to be turned into data and joined to streams. It is critical. |
| BLM MLRS mining claims, active and closed (`nlsdbpubgis.blm.gov` MiningClaims MapServer layers 1–2) | ✅ | Active claims are a legal flag; closed and active placer claims also count as evidence people found gold. Located only to the quarter-section. |
| PAD-US 4.1 (USGS, `Manager_Name_PADUS` feature service) | ✅ | Federal, state and local protected land: Olympic NP and North Cascades NP (panning prohibited), wilderness, Mt. Baker–Snoqualmie and Gifford Pinchot NF. |
| Tribal reservation boundaries (Census AIANNH) | ✅ | Exclude. |
| WA DNR state trust lands | ✅ | Answered: DNR says "Gold panning is not allowed on State Trust lands" (dnr.wa.gov rockhounding page), so they are treated as closed. Beds of navigable rivers are state aquatic lands and need a DNR use authorization; rivers over 1,000 cfs are flagged. |

## 6. Access and helpers

| Source | Status | Notes |
|---|---|---|
| OpenStreetMap (Geofabrik WA extract) | ✅ | Roads and trails, for straight-line access distance. |
| Census ZCTA gazetteer | ✅ | Converts a ZIP code to a point. |
| Stream names (GNIS, via NHD) | ✅ | "Gold Creek", "Nugget …", "Placer …". |
| WDFW blog: *Panning for gold in Washington waters — rules, hot spots and tips* | 🟡 | Official hints about where panning is popular. |

## Sources consulted
- https://gis.dnr.wa.gov/site1/rest/services/Public_Geology/Mines_and_Minerals/MapServer
- https://gis.dnr.wa.gov/site1/rest/services/Public_Geology/100k_Surface_Geology/MapServer
- https://wdfw.wa.gov/licenses/environmental/hpa/types/prospecting
- https://lawfilesext.leg.wa.gov/Law/WACArchive/2024/pdf/WAC%20220%20-660%20%20CHAPTER/WAC%20220%20-660%20-300.pdf
- https://www.idl.idaho.gov/wp-content/uploads/sites/2/2023/06/Washington_-Rules-for-Mineral-Prospecting-and-Placer-Mining.pdf
- https://catalog.data.gov/dataset/blm-natl-mlrs-mining-claims-not-closed
- https://catalog.data.gov/dataset/geochemical-data-for-rock-sediment-soil-and-mineral-samples-united-states-and-territo-2023
- https://wdfw.medium.com/panning-for-gold-in-washington-waters-rules-hot-spots-and-tips-628ded956b7a
- https://dnr.wa.gov/node/457 (DNR rockhounding and gold panning guidance)
- https://services.arcgis.com/v01gqwM5QqNysAAi/ArcGIS/rest/services/Manager_Name_PADUS/FeatureServer
- https://nlsdbpubgis.blm.gov/arcgis/rest/services/Mining_Claims/MiningClaims/MapServer

## 7. Rockhounding

| Source | Status | Notes |
|---|---|---|
| **WA DNR ShoreZone Inventory** (`gis.dnr.wa.gov/site3/.../Aquatics/ShoreZone_Inventory/MapServer`, layers 19 and 2) | ✅ | 7,365 shore units, 1994–2000 aerial video survey. Gives shoreline type (gravel beach, sand flat, rock platform …), wave exposure, sediment source (bluffs, rivers, drift) and abundance, and intertidal width. |
| **WA DNR aquatic parcel ownership** (`…/Washington_State_Aquatic_Lands_and_Boundaries/MapServer/1`) | ✅ | 43,842 tideland parcels: state-owned, private ("PRIVATE UNKNOWN"), tribal, city, port. |
| **Ecology Coastal Atlas public beach access** (`fortress.wa.gov/ecy/gispublic/DataDownload/SEA_OCN_PublicBeachAccess.zip`) | ✅ | 1,001 access points (parking, fees, state park flag) and 1,553 shoreline lines classed by owner and public access. The Atlas's map services block scripts (403); the zip download works. |
| **NOAA CO-OPS tide predictions** (`api.tidesandcurrents.noaa.gov`) | ✅ | High and low tides per station, fetched at run time for 7 days. |
| **NOAA NDBC observations** (`ndbc.noaa.gov/data/realtime2/<id>.txt`) | ✅ | Wave height and gusts for the last ~45 days, to spot recent storms. |
| **NWS gridpoint forecast** (`api.weather.gov`) | ✅ | Wave height and gusts for the coming week. |
| **WGS nonmetallic mineral locations** (`Mines_and_Minerals/MapServer/11`) | ✅ | 1,902 sites statewide; in western WA it includes 29 gem and ornamental stone sites, quartz crystal, garnet, serpentine and olivine. Descriptions come from Bulletin 37. |
| **USGS MRDS** (`mrdata.usgs.gov/mrds/mrds-csv.zip`) | ✅ | Adds 16 gemstone, garnet and quartz records not already in the WGS layer. |
| Mindat | ✗ | Not used (decided: no API key). |
