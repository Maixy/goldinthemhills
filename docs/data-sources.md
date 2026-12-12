# Data sources — Western Washington pilot

Status key: ✅ verified reachable and inspected · 🟡 located, not yet downloaded · ❓ still to find

Western Washington here means the counties west of the Cascade crest:
Whatcom, Skagit, Snohomish, King, Pierce, Lewis, Skamania, Clark, Cowlitz,
Wahkiakum, Pacific, Grays Harbor, Mason, Thurston, Kitsap, Jefferson, Clallam,
Island, San Juan.

## 1. Where gold has been found (strongest signal)

| Source | Status | Notes |
|---|---|---|
| WA Geological Survey (WGS) *Mines and Minerals* service, layer 12 "Gold and Silver Locations" — `gis.dnr.wa.gov/site1/rest/services/Public_Geology/Mines_and_Minerals/MapServer/12` | ✅ | 1,467 sites statewide; **459 in western WA** (Snohomish 188, King 95, Whatcom 83, Pierce 23, Skagit 23, Skamania 19, Clallam 11 …). ~100 are placers (Snohomish 47, Whatcom 17, Clallam 10). 88 have recorded production. Fields: name, commodities, ore minerals, district, assays, production, location accuracy. Source of record: WGS Digital Data Series 30 v2.0 (2023). |
| Same service, layer 22 "Mining Districts" (polygons) | ✅ | Historic districts: Monte Cristo, Silverton, Sultan, Darrington, Index, Slate Creek, Mount Baker, Ruby Creek, Money Creek, Miller River, etc. |
| Same service, layers 8–9 "Inactive and Abandoned Mines" | ✅ | Field-visited sites with on-the-ground notes (incl. `on_floodplain`, `surface_waters_in_area`). |
| USGS MRDS (`mrdata.usgs.gov/mrds/mrds-csv.zip`) | ✅ | National; mostly overlaps WGS, but useful for cross-checking and deposit-type labels. |
| WGS Bulletin 37 (Huntting 1956, *Inventory of Washington Minerals*) and OFR 90-18 | 🟡 | Cited in the gold layer's comments for assays and production; the original text gives placer descriptions (which bar, which gravel). Worth extracting for the top sites. |

**Data-quality warning:** 331 of 459 western-WA gold sites are flagged "coordinate accuracy highly variable". The scorer must treat each site as a fuzzy area, not a precise pin, and should lean on the site's stream and district rather than its exact coordinates.

## 2. Bedrock geology

| Source | Status | Notes |
|---|---|---|
| WGS 1:100,000 surface geology (GeMS) — `Public_Geology/100K_Surface_Geology_WA_GeMS/MapServer` | ✅ | Full statewide coverage. Primary geology layer. |
| WGS 1:24,000 surface geology (DS-10) | 🟡 | The map service needs a login; look for the zipped download on the DNR GIS data page. Patchy coverage, but more detailed where it exists. |
| WGS 1:500k / 1:250k geology | ✅ | Fallback / overview. |

## 3. Geochemistry (lab-measured gold in stream sediment)

| Source | Status | Notes |
|---|---|---|
| USGS NGDB 1962–2023 data release (data.usgs.gov) | 🟡 | 1.5M samples nationally. The mrdata WFS for sediment is currently broken, so we need the bulk download. Gold is spread across several columns (`Au_ppm_AA`, `Au_ppm_FA`, …) with **mixed ppm/ppb units**, so normalize carefully. |
| NURE HSSR stream sediments | ❓ | Check which western WA 1°×2° quads were sampled. |
| WGS Rock Geochemistry layer | ✅ | Mostly major oxides; low value for gold. |

## 4. Streams and terrain (where gold settles)

| Source | Status | Notes |
|---|---|---|
| USGS NHDPlus HR (HUC4 1711 Puget Sound, 1710 coastal, 1708 lower Columbia) | 🟡 | Stream lines, flow direction, upstream catchments. |
| USGS 3DEP 10 m DEM | 🟡 | Stream gradient; finding where steep reaches flatten. |
| WA DNR lidar | 🟡 | Much finer terrain detail; possibly useful later for old tailings and terraces. |

## 5. Can I legally pan here?

| Source | Status | Notes |
|---|---|---|
| **WDFW *Gold and Fish* pamphlet** (2021 edition; WAC 220-660-300) | 🟡 | **The pamphlet is the permit.** Each stream has an authorized work window, and some are "Submit Application" (not allowed under the pamphlet). This table needs to be turned into data and joined to streams. It is critical. |
| BLM MLRS "Mining Claims – Not Closed" (BLM EGIS hub, data.gov) | 🟡 | Active claims; located only to the quarter-section, so treat as a zone. |
| PAD-US (USGS) | 🟡 | Federal, state and local protected land: Olympic NP and North Cascades NP (panning prohibited), wilderness, Mt. Baker–Snoqualmie and Gifford Pinchot NF. |
| Tribal reservation boundaries (Census AIANNH) | 🟡 | Exclude. |
| WA DNR state trust lands and county parcels | ❓ | Whether recreational panning is allowed on DNR land needs confirming. |

## 6. Access and helpers

| Source | Status | Notes |
|---|---|---|
| OpenStreetMap (Geofabrik WA extract) | 🟡 | Roads, trails, gates. |
| Census ZCTA | 🟡 | Converts a ZIP code to a point. |
| GNIS place names | 🟡 | "Gold Creek", "Nugget …", "Placer …". |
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
