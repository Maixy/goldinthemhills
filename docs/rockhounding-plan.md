# Rockhounding plan: beach agates first

Status: **v1 built (2026-12-21)**: beach agates plus inland river gravels (added to v1 at the user's request). See "What v1 does" at the end.

## Goal

Same idea as the gold tool: a ZIP code and a radius in, a ranked list out, with a short field note for each pick. For beach agates the hard part is **when to go** more than where, so the output is a ranked list of beaches plus a **go-days calendar** for the next few weeks.

A good agate day on a Washington beach needs:

1. **A gravel beach with the right source rock.** Agates sit in gravel, not clean sand. They come from basalt vesicle fillings and glacial drift, delivered by rivers, bluffs and longshore drift.
2. **Fresh gravel exposed.** Winter storms strip the sand and leave the gravel lag on top. Guides consistently say November–March is the best season.
3. **A low tide in daylight.** Winter's lowest tides in the Pacific Northwest often fall at night, so the useful days are fewer than a tide table suggests.
4. **Legal collecting.** This is the biggest trap; see below.

## One app, two modes

Decided 2026-12-13: gold panning moves to **`/goldpanning`** and the new work goes at **`/rockhounding`**, in the same repo, the same viewer and the same pipeline. Both modes keep ZIP-and-radius generation from the command line.

Done already (branch `modes`):
- Runs are published per mode: `runs/goldpanning/` and `runs/rockhounding/`. The note cache `runs/_cache/` is shared.
- The viewer reads its mode from the path, with a mode switch in the header. `/` goes to `/goldpanning`. `/rockhounding` shows a placeholder until the first run exists.

Still to do, as part of phase 1:

| Layer | Shared | Per mode |
|---|---|---|
| Pipeline | `fetch`, `build`, region, counties, PAD-US, tribal, geology, lidar service, ZCTA | gold: streams, sites, claims, pamphlet. Rock: ShoreZone, beach access, tide stations, buoys |
| Legal | land-status overlay and chip vocabulary | a rule table per mode, since collecting rules differ from panning rules |
| Timing | "conditions" pattern: history at run time, `conditions` refresh without Claude | gold: gauges. Rock: tides, daylight, storms |
| Engine | ZIP to origin, radius filter, variety picker, `claude -p` provider, cache, pause/resume, publish into `runs/<mode>/` | candidate units, evidence builder, note schema and prompts |
| Viewer | map, basemaps, run picker, list, filters frame, detail-panel frame, terrain overlay | gold: stretch detail and water panel. Rock: beach detail and go-day calendar |

CLI: `gold run …` stays as is. Rockhounding gets `gold rocks run --zip 98520 --miles 60` (beach agates first, with `--kind` later for inland modes), plus `gold rocks conditions <runId>`.

Refactor: move the shared parts of `engine/run.py` into `engine/core.py`, and put each mode's evidence and notes in `modes/goldpanning.py` and `modes/rockhounding.py`. Split `viewer/src/main.ts` the same way. Gold results must not change; checked by re-running Sultan and comparing ranks.

## What carries over from the gold tool

| Gold tool piece | Beach version |
|---|---|
| Pipeline (`fetch`/`build`), ArcGIS paging, caching | Same, new sources |
| Geology layer (1:100k map units) | Source rock behind and up-drift of each beach: basalt, glacial drift |
| Legal layer (PAD-US, tribal, DNR) | Same base, plus State Parks, the national park coast, private tidelands |
| Water timing from gauges | **Tides and waves** from NOAA instead of USGS |
| Lidar | Beach width, bluff height and berm, from the same 3DEP service |
| Run engine, `claude -p` notes, cache, viewer | Same, with a calendar view added |

## Data sources (checked 2026-12-13)

| Need | Source | Checked |
|---|---|---|
| Beach type (gravel, sand, rock) | **WA DNR ShoreZone Inventory**: shoreline types such as "Gravel beach", "Sand beach" and "Rock with gravel beach" (`gis.dnr.wa.gov/.../WADNR_PUBLIC_AQR_NS_HBTT/MapServer/51`, substrate layer 52) | Service listed; classes seen. Data is from 1994–2000. |
| Public access | **Ecology Coastal Atlas**: public beach access points and access lines from the Shoreline Public Access Project (downloadable) | Listed. Points collected 2008–2010. |
| Tides | **NOAA CO-OPS** predictions API (`api.tidesandcurrents.noaa.gov`): high/low times and heights, no key | Tested: Westport 9441102 returns hi/lo predictions. |
| Storm waves | **NOAA NDBC** buoys, e.g. 46041 Cape Elizabeth (`ndbc.noaa.gov/data/realtime2/<id>.txt`) | Tested: live feed works. Wave height was missing ("MM") in that reading; other buoys (46087, 46211 and others) are to be checked. |
| Storm forecast | NWS API (`api.weather.gov`), marine and coastal forecasts | Not checked yet |
| Daylight | Sunrise and sunset, computed locally | — |
| Source rock | WGS 1:100k geology (already in the pipeline) | — |
| Known localities | No Mindat (decided). Place names with "Agate" from USGS GNIS / NHD names, and agency pages that name agate beaches, used only as a weak hint and a sanity check. | — |

## Legal: what I found

- **Olympic National Park coast: no collecting.** The park compendium lists "Specimen collection (Take plant, fish, wildlife, rocks, or minerals)" as needing a permit. Only unoccupied seashells, fruits, nuts and berries may be gathered. That rules out Ruby, Rialto, Kalaloch and the wilderness coast.
- **State parks: probably no collecting.** RCW 79A.05.165 makes it a misdemeanor to remove "any … natural object in any state park" (as cited in a 2012 House bill analysis). It's unclear whether this covers the ocean beaches of the Seashore Conservation Area, which State Parks manages and where people hunt agates, for example near Ocean Shores and Moclips. **This needs a direct answer from State Parks before we tell anyone a beach is open.**
- **DNR:**
  - DNR says personal rockhounding with hand tools is allowed on State Trust lands without a permit, though one DNR page contradicts this.
  - State-owned aquatic lands (tidelands, beds) are a separate category, and I haven't found a clear beach-collecting rule for them.
- **Private tidelands:** Washington sold about 60% of its tidelands before 1971, and only about 30% of marine shoreline is publicly accessible (Ecology). On Puget Sound and the Strait this matters more than on the outer coast.
- **Tribal land:** excluded, as in the gold tool. Shi Shi Beach is reached through Makah land (to verify).
- **National forest and BLM:** personal collecting is generally allowed, but there's almost no beach.

Legal statuses: open, likely open (verify), closed, private, unknown. "Unknown" is shown with a warning and never hidden, as in the gold tool.

## Scoring a beach segment

The unit is a ShoreZone shoreline segment (a few hundred metres), linked to its nearest public access point. Signals:

1. **Gravel:** ShoreZone type, from gravel beach (best), through rock with gravel and mixed, down to sand (low).
2. **Source rock:** basalt, especially Crescent Formation-type volcanics, and glacial drift in the bluffs behind the beach and up-drift. Rivers that drain basalt and enter nearby add to it.
3. **Supply:** an eroding bluff behind the beach (from lidar bluff height and the ShoreZone class) and river mouths nearby.
4. **Name and agency hints (weak):** places named "Agate …", and beaches that agency pages (DNR, Ecology, State Parks) say produce agates. These are kept small so they don't stand in for real evidence.
5. **Exposure:** open-coast versus sheltered, which governs how hard storms rework the beach.

Then **go-days**, per beach, for the next 7 days. Tide predictions are exact that far ahead, and storm forecasts are still useful at that range:

- A daylight low tide below a threshold, with the tide falling during daylight hours.
- A storm in the past few days (buoy wave height and peak period above set levels).
- The season: November–March counts more.
- Rated great, good or meh, with the reason ("−0.8 ft low at 9:40 am, two days after 5 m swell").

A `gold conditions`-style refresh updates the storm part from buoys and forecasts without calling Claude.

## Validation

This is harder than gold, because there is no state database of agate finds.

- **Holdout:** not possible without a locality dataset (Mindat ruled out). The scoring is judged instead by the sanity check below and by your trips.
- **Sanity check:** the commonly named beaches (Damon Point, Moclips area, Long Beach and Ocean Park, Dungeness gravel, Maxwelton on Whidbey) should rank high on gravel and source rock, whatever their legal status.
- **Field loop:** your own trips. A phone-friendly trip log would matter here, since beach days come quickly after storms.

## Viewer

- **Mode switch:** `/goldpanning` or `/rockhounding` (done).
- **Beach list:** beaches ranked by score, each with legal and access chips.
- **Calendar strip:** the next 7 days for the selected beach, coloured by go-day rating.
- **Day detail:** the low-tide time and height, sunrise and sunset, the recent storm, and a falling-tide window to walk.
- **Note:** a Haiku field note on where on the beach to look (gravel lag lines, the berm crest after a storm, near river mouths) and how to look (wet stones, sun behind you, translucent glow).

## Phases

| # | Goal | Main work |
|---|---|---|
| 0 | Legal answers (runs alongside, doesn't block) | Ask WA State Parks whether RCW 79A.05.165 applies to Seashore Conservation Area beaches, confirm DNR aquatic lands, and check Shi Shi access. Until then those beaches show "verify" with a warning. |
| 1 | Beaches + legal | ShoreZone, access points, PAD-US/tribal/State Parks overlay, then segment status |
| 2 | Tides + daylight + storms | NOAA tide stations snapped to segments, daylight low-tide windows, buoy storm history |
| 3 | Score + run + notes | Source rock and supply signals, run engine reuse, prompt for beach notes |
| 4 | Viewer | Mode switch, calendar, day detail |
| 5 | Validation | Named-beach sanity check; field trips |
| later | Other rockhounding | Inland modes using the same engine: Hansen Creek quartz, Walker Valley geodes, river-gravel jasper and agate |

## Decisions (2026-12-13)

1. Same repo: `/goldpanning` + `/rockhounding`, with ZIP-and-radius generation from the command line.
2. Region: **all marine shoreline in the 19 western WA counties**: the outer coast, the Strait of Juan de Fuca and Puget Sound. On Puget Sound, private tidelands make the access and legal layer matter more.
3. Calendar: **7 days**.
4. Beaches with unresolved legal status are **shown with a warning**, as in the gold tool.
5. **No Mindat API key.** There is no locality holdout; validation relies on the named-beach check and trips.

## What v1 does (2026-12-21)

**Beach agates** (`gold rocks run --kind beach`, `src/gold/rocks/build.py`, `run.py`, `timing.py`)
- `gold build --only shore` scores all 7,360 ShoreZone units. Weights: gravel 30%, source rock within 1.5 km 30%, supply (sediment abundance, eroding bluffs, river mouths weighted by how much of the basin upstream is volcanic) 20%, wave exposure 15%, "agate" in names 5%.
- **Legal status** comes from the upland manager (PAD-US fee land), DNR tideland owner, Ecology's access class and tribal reservations:
  - Closed: national parks, refuges, military and tribal land.
  - "Verify": state parks (RCW 79A.05.165), the Seashore Conservation Area beaches, DNR and WDFW land, and state-owned tidelands.
  - Private: private tidelands.
- Runs pick one unit per named beach or access point, at least 1 km apart, within 1.5 km of a public access point.
- **Go-day calendar:** a "great" day needs a daylight low tide that is low for that station (relative to its tidal range, so Puget Sound's winter daytime lows of ~8 ft don't count), a storm in the last 3 days (buoy observations or the NWS forecast, with thresholds by exposure), and the Nov–Mar season.
- **Named-beach check** (`gold rocks check`): 12 of 13 commonly named agate beaches rank in the top 20% of western WA beach units. The exception is Dungeness, at the 78th percentile.

**River gravels** (`gold rocks run --kind river [--material jade]`, `src/gold/rocks/inland.py`, `river.py`)
- Materials: jade, petrified wood, agate and jasper, quartz crystals, garnet, other gems.
- Score weights: host rock upstream 45%, documented sites upstream 35%, gravel-bar shape and size 12%, name hint 8%.
  - Host rock comes from the 1:100k map, by lithology class and keywords in unit descriptions: serpentinite for jade, fossil wood for petrified wood, amygdaloidal volcanics for agate, vugs and miarolitic cavities for crystals, garnet.
  - Documented sites come from WGS nonmetallic and USGS MRDS records, carried downstream with distance fading on the gold tool's network.
- Top streams per material match the known collecting areas: jade on the Skagit, Stillaguamish, Suiattle and Sauk; petrified wood on the Toutle and Cowlitz; agate on the Chehalis and Skookumchuck; crystals on the Middle Fork Snoqualmie; garnet on the Skykomish and Skagit.
- Reuses the gold tool's stretch picking, USGS gauge timing, lidar gravel-bar pins (with rock-hunting tips) and terrain tint.
- Rockhounding land rules differ from panning: DNR trust land is "verify" (DNR says personal rockhounding is allowed, though one page contradicts it), and national forest and BLM land are "open".

**Fixes to the shared layers found along the way**
- Census tribal areas now include reservations and trust land only. The Samish TDSA, a statistical area covering much of Skagit and the San Juans, had been closing land in both modes.
- The viewer now draws lidar pins and the terrain tint reliably. It had been skipping them while map tiles were still loading.

**Not yet:** outcrop and dig sites as their own result type (documented sites show on the map and in the evidence), road cuts, and a holdout test for inland materials. There are too few documented sites per material for a holdout to mean much.
