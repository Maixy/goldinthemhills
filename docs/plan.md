# Gold in them Hills: plan

A personal, local tool that ranks stream stretches within a radius of a ZIP code by how likely they are to hold panning-grade gold, and says whether panning is legal there. Pilot region: **western Washington**. Depth and accuracy come before area covered.

## Decisions (settled 2026-12-11)

| # | Decision |
|---|---|
| Region | Western Washington: the 19 counties west of the Cascade crest. |
| Users | Just me, on my computer. No hosting. |
| Gear | Hand tools only: pan, small non-motorized sluice, classifier. Motorized gear is out of scope. |
| Unit | Rank stream stretches of about 0.5–1 mile, with suggested spots inside each as hints. |
| Ranking | By gold potential. Distance is shown, with a "nearest" sort. |
| Hike | Default limit is 2 miles straight-line from the nearest road (labelled approximate). The viewer has a slider. |
| Private land | Hidden by default, with a toggle that shows it as "ask permission". |
| Claims | Kept, flagged "active claim nearby". |
| Seasons | Everything shown with open/closed status computed from today's date, plus an "open now" filter. |
| Unknown rules | Shown with a warning, never silently hidden. |
| Results | 15 main + 10 "also worth a look" get field notes. Up to 40 more (private, long hike) are included without notes. |
| Notes | 3–5 beginner "where to dig" bullets, cautions, and Claude's second opinion on the score. |
| Claude | **Writer + second opinion.** Claude never changes the ranking. Notes come from `claude -p` on the account plan (no API key), model **Haiku 5.5**, following the engi pattern in mikespace. |
| Architecture | Python pipeline, scorer and run engine. The TypeScript viewer only shows pre-generated runs. |
| Privacy | The repo is public: code, prompts and docs only. `data/` and `runs/` are git-ignored. |
| Limits | Notes are cached by input hash. A usage limit pauses the run, `gold resume` continues it, and `--provider fake` runs offline. |
| Map | USGS topo by default, USGS imagery toggle. |
| Bar for v1 | Hidden known placers rank in the top 20% of comparable nearby streams at least 70% of the time, and glacial lowland rivers don't crowd the top. |

## Architecture

```
src/gold/pipeline/   fetch (sources.py) and build (build.py): data/raw → data/build
src/gold/rules/      Gold and Fish pamphlet table → rows
src/gold/score/      features (network evidence), score, legal, access, validate
src/gold/engine/     run state, evidence, claude -p provider, publish
src/gold/prompts/v1/ field-note prompt
viewer/              Vite + MapLibre page reading runs/
```

## How a stretch is scored

Every NHDPlus HR flowline in western Washington (712,786 segments across the Puget Sound, coastal and lower Columbia units) gets these signals. Each is kept visible in the results.

1. **Gold sources upstream (36%).** WGS gold lode and placer sites, other metallic occurrences (those listing gold count 5× more than copper-only prospects), and closed and active BLM placer/lode claims are attached to the stream network. Their weight then flows downstream, fading by e^(−distance/12 km). Sites are weighted by production and by how precisely they are located. Placers attach to the named or larger stream nearby, not the closest side channel.
2. **Documented placer nearby (22%).** The same accumulation with a 3 km fade.
3. **Mining district (10%).** Inside a historic district, or draining one.
4. **Gold-hosting rock upstream (15%).** For each 1:100k map unit, gold lode sites per km² against the regional average, shrunk toward the unit's lithology class (a weights-of-evidence approach), plus nearby mapped faults.
5. **Gold-trap shape (14%).** Gradient breaks (steep above, gentler here), confluences, and workable gradient.
6. **Name hint (3%).** Names like "Gold Creek".

These are multiplied by a **pannable-size** factor (mean annual flow) and a **glacial-gravel** penalty (glacial deposits with no real source upstream).

## Legal layer
- **Land:** PAD-US 4.1 plus Census tribal areas.
  - Closed: national parks, wildlife refuges, military land, tribal land, and **WA DNR State Trust land** (DNR: "Gold panning is not allowed on State Trust lands").
  - Open: national forest and BLM land (wilderness allowed with hand tools only).
  - Check: other state and local land.
  - Private: no public-land record.
  - Rivers averaging over 1,000 cfs are flagged: their beds may be state-owned aquatic land, which needs a DNR use authorization.
- **Claims:** BLM MLRS active claims (located only to the quarter-section).
- **Work window:** the 2021 *Gold and Fish* table is parsed into 862 rows. A listed water governs reaches with its name in that county and inherits down to unlisted tributaries (pamphlet rule 2). "All other X tributaries" rows apply where present, and the county general window applies otherwise. Where a water has several sections, the stretch's distance from the mouth picks the section when the landmark can be located (mouth, river mile, tributary junction, or a landmark another row pins to a river mile). Falls, dams and bridges without river miles stay "varies".

## Validation (`gold validate`)

The test hides placers from the evidence, rescores, and ranks each hidden placer's stretch against pannable-size streams (order 3+, 1–6000 cfs) within 25 km. Lode mines stay visible, as they would to a prospector.

| Run (2026-12-11, all of western WA, 82 stream placers) | In top 20% of comparable nearby streams | Median percentile |
|---|---|---|
| Random 30% of placers hidden, 5 seeds | **74%** (bar 70%) | 92 |
| Whole 10 km cells hidden (`--strict`), 5 seeds | **54%** | 86 |

- The strict test hides whole clusters, so one cell can take ten Gold Bar–area placers at once, and the result swings a lot by seed (it was 81% on the Puget Sound unit alone). Its misses are mostly placers on the big Skykomish mainstem, which the scorer ranks below the Index-area tributaries upstream. For hand panning that is arguably right, so I haven't tuned against it with so few placers. Changing the upstream fade distance (8–30 km) moves it only ±2 points.
- 14 **ocean-beach placers** (Olympic coast, Ocean Shores, Long Beach) are a different deposit: wave-sorted beach sand, not stream gold. They are left out of the evidence and the test. A beach layer could be added separately; most of the Olympic coast is national park anyway.
- Glacial lowland reaches make up under 1% of the top 1% of reaches.

## Field notes and second opinion

Prompt v2 (default) explains that the score is a rank and that missing production records are normal for Washington placers. With v1, Haiku called every score "weaker" (50 of 50). With v2 the split on the Sultan run is 17 agree, 5 weaker, 3 stronger, and on Battle Ground 14 / 10 / 1. The dissents point at real things: copper-only sources, scores carried by claims, a producing placer on the stretch itself. `gold renote <runId> --prompt-set vN` rewrites a run's notes without re-ranking.

A run uses 25 `claude -p` calls on Haiku (about 3 minutes; about $0.06 API-equivalent, billed to the plan).

## Phases

| # | Goal | Status |
|---|---|---|
| 0 | Discovery | Done |
| 1 | Data pipeline | Done (`gold fetch`, `gold build`) |
| 2 | Recommender + run engine | Done (`gold run/resume/show/list`) |
| 3 | Viewer | Done (`viewer/`) |
| 4 | Validation | First pass done; tune further |
| 5 | Field loop | Not started: log trips, feed results back |

## Next

- Stream-sediment geochemistry (USGS NGDB / NURE): measured gold and pathfinder metals. Not yet in the score.
- Bulletin 37 (Huntting 1956) text for the top districts: which bar, which gravel, production figures.
- Resolve more pamphlet sections (named falls, dams, bridges) with GNIS points.
- Field-trip log (phase 5).
- Expand beyond western Washington once the field loop says the scoring is useful.

## Known risks

- Site coordinates: ~72% of western WA gold sites have "highly variable" locations. Matching is to the watershed, and trust is weighted down.
- Legal data is scattered and changes. Every result says to verify before you go.
- Glacial flour gold makes lowland rivers look better than they pan. The scorer penalises them unless a real source is upstream.
- Straight-line road distance ignores gates, cliffs and river crossings.
