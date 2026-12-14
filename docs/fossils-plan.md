# Fossil hunting plan

Status: draft for discussion (2026-12-13). Nothing built yet. Would live at **`/fossils`**, alongside `/goldpanning` and `/rockhounding`, with ZIP-and-radius generation from the command line (`gold fossils run --zip … --miles …`).

## Goal

Rank places within a radius where a beginner can legally find **marine shell and plant fossils**, then say where on the site to look and when. Western Washington's fossils are mostly in marine sedimentary rocks of Eocene to Miocene age (roughly 50–5 million years old): clams, snails, crabs in concretions, and leaves in sandstone. They show up where water or weather keeps exposing fresh rock: sea bluffs and the beaches below them, river cutbanks, and road cuts.

This is the closest of the three new modes to the gold tool. There is a "documented sites" dataset (like the gold placers), a rock map that decides where fossils can be, and erosion events (storms, floods) that bring up fresh material.

## Data sources (checked 2026-12-13)

| Need | Source | Checked |
|---|---|---|
| Documented fossil sites | **Paleobiology Database (PBDB)** API (`paleobiodb.org/data1.2/colls/list.json`): collections with coordinates, formation, age and taxa. No key. | Tested: 897 Washington collections, **834 in western WA**. Top formations: Pysht, Lincoln Creek, Cowlitz, Crescent, Clallam, Blakeley, Makah, Quimper, Astoria. License (expected CC BY) to confirm. |
| Which rocks can hold fossils | WGS 1:100k geology (already in the pipeline): unit age, lithology and description text ("fossiliferous", "mollusks", "concretions") | — |
| Exposure: sea bluffs and beaches | ShoreZone shoreline type, from the rockhounding plan | Listed |
| Exposure: river cutbanks, road cuts | NHDPlus streams + 3DEP lidar (steep fresh slopes next to channels and roads), OSM roads | Already in the pipeline |
| Erosion timing | Storm waves and tides (rockhounding plan); river floods (gold tool gauges) | Reused |
| Legal | PAD-US, tribal, State Parks; a fossil rule table | Partly in the pipeline |

## Legal: what I found

- **National parks: no collecting.** The Olympic National Park compendium allows only unoccupied seashells, fruits, nuts and berries; rocks and minerals need a permit. Fossils fall under the same general ban on removing natural features.
- **BLM:** the Paleontological Resources Preservation Act and the 2022 Interior rule allow casual collecting of a reasonable amount of **common invertebrate and plant fossils** for personal, non-commercial use, with negligible surface disturbance. BLM guidance puts that at 25 lb per person per day. There is very little BLM land in western WA.
- **National forest:** governed by the Forest Service's own rule (36 CFR 291, 2015). I couldn't confirm whether casual collecting of common invertebrates is allowed without a permit. **To verify** before any forest site shows as open.
- **Vertebrate fossils** (bones, teeth) need a permit on all federal land. The tool will say so and never send people looking for them.
- **State parks: no.** RCW 79A.05.165 forbids removing natural objects.
- **DNR State Trust land:** DNR's pages contradict each other on fossil hunting. **To verify.**
- **Tribal land:** excluded. Several of the best Makah Formation sites are on the Makah Reservation.
- **Private land:** only with the owner's permission. Many road cuts are in a county or state road right-of-way, so the status is "check".

Statuses: open, likely open (verify), closed, private, unknown, the same vocabulary as rockhounding. Unknown is shown with a warning.

## Scoring a site

Candidate units:
- **Shore segments** (ShoreZone) where the bluff or platform is a fossil-bearing unit.
- **Stream stretches** (NHDPlus, from the gold tool) cutting through those units.
- **Road cuts:** OSM roads crossing those units where lidar shows a steep cut.

Signals:
1. **Documented sites nearby (strongest):** PBDB collections in the same unit or formation, by distance. This is the gold tool's "documented placer" signal, with the same fading by distance and trust weights (PBDB gives coordinate precision).
2. **Fossil affinity of the rock unit:** the gold tool's weights-of-evidence method, applied to PBDB collections per 1:100k unit, shrunk toward the unit's age and rock class. Units whose description mentions fossils or concretions get a boost.
3. **Fresh exposure:** eroding bluff (lidar height, ShoreZone class), cutbank on the outside of a bend (lidar, as in the gold spots), or a steep road cut.
4. **Access:** distance to road or trail and to a public beach access point.

**Where on the site** (lidar spots, as in the gold tool):
- **Bluff:** the talus at the base of a bluff, and the fresh fallen blocks.
- **Beach:** the concretion lag on the lower beach.
- **River:** the cutbank face (from below, not climbing it) and the gravel bar just downstream, where fossil-bearing cobbles collect.

**When:** reuse the rockhounding go-day logic for shore sites (a daylight low tide after a storm). For river sites, use the gold tool's gauge logic: after a flood, at low water.

## Validation

This mode can be tested the way the gold tool is, because PBDB is a real locality dataset:
- Hide 30% of PBDB collections, rescore, and check that the hidden ones fall in the top 20% of comparable candidate units nearby.
- Do a strict version that hides whole 10 km cells.
- Sanity check: Strait of Juan de Fuca bluffs in the Pysht, Clallam and Makah formations, and Lincoln Creek outcrops, should rank high whatever their legal status.

## Viewer

- **List:** sites ranked by score, with legal chips.
- **Detail:** formation and age, what fossils were recorded nearby (PBDB taxa in plain words: "clams, snails, crabs"), and lidar spots on the terrain tint.
- **Timing:** a 7-day calendar for shore sites (shared with rockhounding), or a "after the next high water" note for river sites.

## Phases

| # | Goal | Main work |
|---|---|---|
| 0 | Legal answers (runs alongside) | Confirm the 36 CFR 291 casual-collecting rule and DNR's fossil rule, and PBDB's license |
| 1 | PBDB + units | Fetch PBDB, snap to geology units, fossil affinity per unit |
| 2 | Candidates | Shore, stream and road-cut candidates; legal status |
| 3 | Score + validation | Signals, holdout test, named-site check |
| 4 | Spots + timing | Lidar spots for bluffs and cutbanks; reuse tide, storm and gauge timing |
| 5 | Run + notes + viewer | Prompt for fossil notes (identification tips, what's legal to keep) and the `/fossils` page |

Depends on the rockhounding refactor (shared engine and viewer) and its shoreline layers.

## Decisions (2026-12-13)

1. **Road cuts are included.** They're marked "check": road right-of-way rules are unclear, and the note always warns about traffic and loose slopes and says not to dig into the cut.
2. **Sites on private land are shown as "ask permission"**, hidden by default behind the same "show private land" toggle as the gold tool.
3. Region: same 19 counties, shore and inland together.
