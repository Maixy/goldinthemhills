# Rockhounding plan: mountain and east-side mineral sites

Status: **v1 built (2026-12-22)**. See "Decisions and what v1 does" at the end.

## Goal

Beaches and river gravels cover float: stones that water has already moved. Many of Washington's best rockhounding spots are **in place**: outcrops, dig beds and old prospects in the mountains, especially east of the Cascade crest. Examples are opalized wood between basalt flows, agate and geode beds, thulite and garnet lenses, amethyst in quartz veins, opal in basalt cavities, and quartz-crystal vugs.

This plan adds:
1. **A statewide deposit layer on the map**, in both modes: every documented gem, crystal and specimen-mineral site, coloured by material, with its description, source and land status on click.
2. **A third rockhounding kind, "sites"** (`gold rocks run --zip … --kind sites`): documented sites and promising host-rock areas near a ZIP code, ranked and given field notes like beaches and rivers.
3. **Eastern Washington**, which the tool doesn't cover yet. This is the first step beyond the 19 western counties.

## What the data already holds (checked 2026-12-22)

| Source | Statewide | East of the crest | Notes |
|---|---|---|---|
| WGS nonmetallic mineral locations (already fetched) | 1,902 | 878 | East-side ornamental and specimen sites: barite 45, gem and ornamental stones 22 (opalized wood and logs, precious and fire opal, jasper, agate, thulite, amethyst, turquoise), serpentine 19, massive quartz 19, mica 18, fluorite 17, kyanite group 11, garnet 9, beryl 9. Descriptions are short, from Bulletin 37. |
| USGS MRDS (already fetched) | 11,081 | 5,917 | Mostly metal prospects. Gem, crystal and mineral-specimen records are a small subset with thin descriptions. Used to fill gaps, at lower trust. |
| WGS metallic mineral locations (already fetched) | 1,847 | — | Mine dumps can hold specimen minerals (garnet, pyrite, epidote, quartz), but dumps are hazardous and often on claims or private land. Map layer only, not ranked (see decisions). |
| WGS 1:100k geology | statewide in the service | — | Currently fetched for the west only. Host rock for each material (basalt with cavities, rhyolite, schist, pegmatite, serpentinite). Unit descriptions mention opal, wood, agate and so on. |
| PAD-US, Census tribal areas, counties | statewide | — | Currently clipped to the west; refetch for the whole state. |
| OSM roads and trails | statewide | — | The Washington extract we already have covers the whole state. |
| USGS 3DEP lidar | statewide (patchier east) | — | Terrain tint and outcrop or bench detection at a site, as in the other modes. |
| NRCS SNOTEL snow depth (AWDB API) | statewide | — | Optional timing: is a mountain site likely snow-free now? To check. |

## Legal: what applies

- **BLM land** (much of the east-side scablands and ridges): casual collecting of reasonable amounts of rocks and minerals is allowed. Petrified wood has its own limit: 25 lb plus one piece per day, 250 lb per year (43 CFR 3622). Saddle Mountain is the well-known BLM petrified-wood area.
- **National forest** (Okanogan-Wenatchee, Colville, Gifford Pinchot, Mt. Baker–Snoqualmie): personal collecting with hand tools is generally allowed. Seasonal fire closures and wilderness rules apply.
- **State parks: no.** For example, Ginkgo Petrified Forest State Park (RCW 79A.05.165).
- **DNR trust land:** "verify", as in the river mode.
- **WDFW wildlife areas:** check their rules.
- **Tribal land: excluded.** The Yakama, Colville and Spokane reservations cover large areas of the east side.
- **Active mining claims:** collecting there can conflict with the claimant's rights. Flag them, as gold does.
- **Private land:** ask permission. Many famous east-side spots (for example Ellensburg blue agate country) are mostly private.
- **Never enter mine openings.** Treat dumps and adits as hazards.

## Scoring a site

Units:
- **Documented sites:** WGS nonmetallic points, plus MRDS records with gem or specimen commodities.
- **Host-rock areas:** 1:100k polygons whose descriptions name the material, near a road or trail, on legal land, with no documented site. These are shown as "may be worth exploring".

Signals:
1. **Material and record quality:** a specific material and a real description ("opalized logs abundant between basalt flows") beat "gemstone, details unknown". Location accuracy (section or better) earns trust.
2. **Cluster:** several documented sites within a few km for the same material.
3. **Host rock:** the share of the surrounding 1 km in units that host the material.
4. **Access:** straight-line distance to a road or trail. Elevation and slope come from 3DEP.
5. **Legal:** open, verify, check or private, from the table above. Closed sites stay on the map but are never ranked.

Field notes explain:
- what the material looks like in place,
- how to collect it legally (hand tools, limits),
- safety: snow, fire closures, rattlesnakes and heat east of the crest, and mine hazards,
- the land status.

## Map layer (both modes)

- All documented sites statewide, as small symbols coloured by material, with a toggle in the map corner: "Show mineral sites".
- Clicking one shows the name, material, the Bulletin 37 description, the source, location accuracy and land status (closed sites are labelled, not hidden).
- Precomputed once into `rock_sites_statewide.geojson` and served with the runs, so the viewer still needs no backend.

## Timing

- **Snow:** for high sites, a snow-free estimate from elevation and month, or from nearby SNOTEL stations if its API proves easy to use.
- **Fire season:** a note pointing to the forest's current closures. There's no clean statewide closures feed to rely on.
- **East-side heat:** spring and fall are best for the scablands.

## Validation

- **Holdout:** hide 30% of the documented sites for each material and check that host rock plus clusters rank them highly among candidate areas. This works for materials with enough sites, such as opalized wood and agate.
- **Sanity list** (by name, the commonly cited areas):
  - Saddle Mountain (petrified wood, BLM)
  - the Red Top Mountain area (agate and geodes, national forest; MRDS has a "Redtop–Cle Elum Lake Locality")
  - the Snoqualmie Pass crystal areas (Hansen Creek, Denny Mountain; national forest)
  - Ellensburg blue agate (mostly private, so it should show as private)
  - Ginkgo (closed, state park)

## Phases

| # | Goal | Main work |
|---|---|---|
| 1 | Statewide base | Refetch geology, PAD-US, tribal areas and counties for all of WA. Make the region configurable (west, or the whole state). |
| 2 | Deposit layer | Classify WGS nonmetallic and MRDS records into materials, including specimen minerals (thulite, fluorite, barite, beryl, kyanite). Add legal status. Add the statewide map layer and click popups in the viewer. |
| 3 | "Sites" kind | Candidates, scoring, `gold rocks run --kind sites`, notes prompt, viewer detail (with lidar tint where available). |
| 4 | Timing | Snow estimate, then SNOTEL if usable. Seasonal notes. |
| 5 | Validation | Holdout per material and the named-area check. |
| later | East-side rivers | Add the NHDPlus HR units for eastern WA (1701 Pend Oreille–Spokane, 1702 Upper Columbia, 1703 Yakima, 1707 Middle Columbia, 1706 Lower Snake) so river-gravel and gold modes work east of the crest. That's several GB of raw downloads, so it could be built and then the raw files deleted. |

## Open decisions (answered below)

1. Region: whole state for the sites map and "sites" runs, with east-side rivers later? (Recommended, because east-side rivers cost several GB of disk.)
2. Include **metallic mine dumps** as specimen sites, or keep them as a map-only reference layer? I recommend map-only, for safety and claims.
3. Show **host-rock areas without documented sites** as candidates, or documented sites only at first?
4. Material list: add specimen minerals (thulite, fluorite, barite, beryl, kyanite, garnet) alongside gems, or gems only?

## Decisions and what v1 does (2026-12-22)

**Decisions:**
- **Region:** the whole state for the map and "sites"; east-side rivers later.
- **Old metal mines:** map-only.
- **Candidates:** documented sites only for now; host-rock areas come later.
- **Materials:** specimen minerals included.

**What v1 does:**
- **Statewide base** (`gold fetch --only geology_units_east padus_state claims_active_state`, then `gold build --only statewide`): east-side 1:100k geology (33,085 units) built with the same rock classification as the west, statewide PAD-US fee land, all 39 counties, reservations (30), and 2,624 active BLM claims. The west-only layers used by gold and rivers are unchanged.
- **Sites** (`gold build --only mineral_sites`):
  - 327 collectible sites (237 east of the crest) and 1,847 old metal mines kept for reference.
  - Materials: agate and jasper, opal, petrified or opalized wood, jade, quartz crystals and amethyst, turquoise, garnet, beryl, fluorite, barite, thulite and epidote, the kyanite group, olivine, pegmatite mica and feldspar, and soapstone or serpentine.
  - Industrial records (diatomite with opal nodules, pumice, building stone) are left out.
  - MRDS repeats of state records are dropped.
- **Each site gets:**
  - Land status: tribal, NPS, FWS, military and state parks are closed (a named state park closes even if the point falls off its parcel). BLM land is open, with the petrified-wood limit. National forest is open. DNR and WDFW land are "verify". No public record means private.
  - An "active claim within 400 m" flag.
  - Straight-line road and trail distance.
  - Elevation from 3DEP.
  - A season estimate from elevation and side of the crest.
- **Score:** record quality (specific material, real description, location accuracy) 35%, nearby sites with the same material 20%, host rock within 1 km 15%, access 15%, material appeal 15%.
- **Runs** (`gold rocks run --zip … --kind sites`): rank documented sites, with a terrain tint around each one and notes from prompt `rocks-sites-v1`.
- **Map layer:** `runs/_layers/mineral_sites.geojson` (regenerate with `gold layers`). It's a "Mineral sites" toggle in both modes, coloured by gem, specimen, carving stone or old mine, with a red ring on closed land, and the record, land status and claim flag on click.
- **Checks:** Ginkgo is closed. Red Top, Denny Mountain and the Snoqualmie Pass crystal sites are open (national forest). The state's Saddle Mountains point falls off BLM land, so it shows as private, and that may be a location problem in the record.

**Not yet:** host-rock areas without a documented site, SNOTEL snow data, east-side rivers, and a per-material holdout test.
