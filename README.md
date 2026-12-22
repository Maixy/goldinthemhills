# Gold in them Hills

A personal tool for treasure hunting in western Washington, with two modes on one map:

- **Gold panning** (`/goldpanning`): stream stretches ranked for panning, with lidar dig spots, water timing and 1955 survey accounts.
- **Rockhounding** (`/rockhounding`):
  - **beach agates:** beaches ranked by gravel, source rock and supply, each with a 7-day calendar of daylight low tides after storms.
  - **river gravels:** stretches ranked for jade, petrified wood, agate and jasper, quartz crystals and garnet, with the same lidar and water timing as gold.
  - **mineral sites:** documented gem, crystal and specimen-mineral localities anywhere in Washington, including the east side, each with land status, elevation-based season and field notes.
- **A statewide "Mineral sites" map layer** in both modes: 327 collectible sites plus 1,847 old mines for reference, coloured by type, with descriptions and land status on click.

Gold panning in more detail: a tool for finding promising gold-panning spots in western Washington. Give it a ZIP code and a distance. It ranks nearby stretches of stream using historic mines and placers, geology, stream shape and old mining claims. It checks land status and the WDFW *Gold and Fish* work window. For each top stretch it then:

- marks dig spots (gravel bars, gradient breaks, bedrock narrows, benches, confluences) found in 1 m lidar terrain,
- works out the best months from 30 years of USGS gauge records and flags recent floods that moved gravel,
- pulls the 1955 state survey's description of the placers and mines involved,

and Claude writes a short field note that uses all of it.

- [Plan and decisions](docs/plan.md)
- [Data sources](docs/data-sources.md)

> Recommendations are research aids, not permission. Always confirm the current WDFW *Gold and Fish* pamphlet, land ownership and mining claims before you dig.

## How it fits together

```
gold fetch   →  data/raw/      public sources (USGS, WA DNR, BLM, PAD-US, WDFW, Census, OSM)
gold build   →  data/build/    cleaned layers + reaches.parquet: every stream segment scored
gold run     →  runs/goldpanning/<id>/   ranked stretches for a ZIP + radius, field notes by Claude
viewer/      →  localhost:5178/goldpanning and /rockhounding (read-only map and list of published runs)
```

`data/` and `runs/` are git-ignored. Runs reveal where you search, so they stay on this computer.

Field notes are written by `claude -p` using your logged-in Claude account and plan, not an API key. The default model is Claude Haiku 5.5. Answers are cached in `runs/_cache/`, so re-running a search never pays twice for the same note.

## Setup

Needs [uv](https://docs.astral.sh/uv/), Node 20+, `pdftotext` (poppler) and Claude Code logged in.

```bash
uv sync
uv run gold fetch --prebuilt   # ~640 MB: ready-built layers from a GitHub release; enough to run searches
uv run gold layers             # the viewer's statewide "Mineral sites" map layer
# or rebuild everything from the original sources:
uv run gold fetch              # ~2.5 GB download, ~9 GB on disk once unzipped
uv run gold build              # ~1 hour
cd viewer && npm install
```

## Use

```bash
uv run gold run --zip 98294 --miles 60          # rank + field notes + publish (a few minutes)
uv run gold run --zip 98294 --miles 60 --provider fake   # offline dry run, no Claude usage
uv run gold resume <runId>                      # continue after a usage limit or Ctrl-C
uv run gold conditions <runId>                  # refresh "water now" from USGS gauges (no Claude usage)

uv run gold rocks run --zip 98294 --miles 60    # beach agates + river gravels: two runs
uv run gold rocks run --zip 98294 --kind river --material jade   # one kind, one material
uv run gold rocks conditions <runId>            # refresh tide/storm calendars or water now
uv run gold rocks run --zip 98294 --miles 100 --kind sites   # documented mineral sites, anywhere in WA
uv run gold rocks check                         # where well-known agate beaches rank
uv run gold list                                # published runs
uv run gold show <runId>                        # ranked list in the terminal
uv run gold validate --strict                   # test the scorer on hidden known placers

cd viewer && npm run dev                        # http://localhost:5178/goldpanning or /rockhounding
```

Run options: `--top 15 --also 10` set how many stretches get field notes in the default view (public land, within `--max-hike-mi 2`). `--more 40` adds further stretches, such as private land or longer hikes, without notes, so the viewer's filters have something to show. `--model claude-sonnet-5-5` gives richer notes. `--no-lidar` skips the terrain step (it downloads ~10 MB of elevation per stretch the first time and takes a few minutes per run).

## Refreshing data

Sources change: claims are filed and closed, and WDFW may publish a new pamphlet. Re-fetch a source with `uv run gold fetch --only claims_active claims_closed --force`, then run `uv run gold build`. Each run records when its data was built.
