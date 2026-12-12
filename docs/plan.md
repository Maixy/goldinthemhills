# Gold in them Hills — plan

A personal, local web app that ranks stream reaches within a radius of a ZIP code
by how likely they are to hold panning-grade gold, and says whether panning is
legal there. Pilot region: **western Washington**. Depth and accuracy come before
area covered.

## Decisions so far
- Pilot: western Washington only.
- Runs locally for one user. No hosting.
- Claude API writes the plain-English explanations, using only evidence the scorer computed.

## Architecture

```
data/raw/        downloaded source files (git-ignored)
pipeline/        Python scripts: download → clean → clip to western WA → load
data/gold.duckdb one local spatial database (DuckDB + spatial extension)
recommender/     standalone Python package + CLI: score reaches, explain them
app/             FastAPI backend + small MapLibre frontend
```

The recommender is the core. The web app is a thin layer over it.

## How a recommendation is made

1. **Locate:** ZIP code → point (Census ZCTA). Collect every stream reach (NHDPlus HR) inside the radius.
2. **Score each reach** on separate evidence signals, each kept visible:
   - **Known gold upstream:** WGS gold sites, especially placers and past producers, in the reach's upstream catchment, weighted by distance and by location accuracy.
   - **Historic district:** the reach is in or draining from a mapped mining district.
   - **Source rock upstream:** gold-associated geologic units in the catchment, such as quartz-vein-bearing metamorphics, intrusive contacts, and old gravels.
   - **Geochemistry:** gold or pathfinder metals (As, Sb, Cu) in nearby stream-sediment samples.
   - **Trap geometry:** gradient breaks, inside bends, confluences, and bedrock exposure (from the DEM).
   - **Name hints:** a small weight for names like "Gold Creek".
3. **Legal and access check:** the Gold and Fish work window for that stream and today's date; land status (national park, wilderness, tribal land, private); active BLM claims; distance to the nearest road.
4. **Explain:** Claude turns the evidence into a short field note covering why the spot scored well, where on the reach to dig, the legal status, and confidence. It must not invent places or facts.

The weights start as hand-set expert values. Phase 4 checks them against known producers such as the Sultan River and Nooksack placers.

## Phases

| # | Goal | Done when |
|---|---|---|
| 0 | Discovery | Every source in `data-sources.md` is ✅ or has a known substitute |
| 1 | Data pipeline | One command builds `gold.duckdb` for western WA from scratch |
| 2 | Recommender CLI | `gold recommend --zip 98294 --miles 25` prints a ranked, explained list |
| 3 | Web app | Map with ZIP and radius inputs, ranked list, and per-reach detail panel |
| 4 | Validation | Known placer streams rank in the top tier; known barren areas rank low; weights tuned |
| 5 | Field loop | Log trips (date, spot, result) and feed them back into scoring |

## Known risks
- **Location accuracy:** 72% of western WA gold sites have "highly variable" coordinates. The scorer uses catchment-level matching, not exact pins.
- **Legal data is scattered:** the Gold and Fish work-window table has to be turned into data by hand and checked against the latest edition. Every recommendation will say "verify before you go."
- **Glacial gold:** much of the Puget lowland gravel is glacial and spread thin. Sparse "flour gold" is common there, but concentrated deposits are rare. The scorer should tell these apart rather than overrate lowland rivers.
- **Honest output:** some radii will contain nothing good. The app says so.

## Open questions
- Is recreational panning allowed on WA DNR trust lands?
- Which western WA areas did NURE sample for stream sediment?
- Can we get the 1:24k geology as a download (the map service requires a login)?
