"""Gold in them Hills command line.

  gold fetch [--only NAME ...] [--force]     download sources into data/raw/
  gold fetch --prebuilt                      download ready-built layers into data/build/ instead
  gold build [--only STEP ...]               clean and score into data/build/
  gold run --zip 98294 --miles 60            rank, write field notes, publish a run
  gold resume <runId>                        continue a paused run (usage limit, Ctrl-C)
  gold renote <runId> [--prompt-set v2] [--model ...]   rewrite a run's field notes, same ranking
  gold spots <runId>                         add missing lidar dig spots, rewrite those notes
  gold conditions <runId>                    refresh current river flows for a run (no model calls)
  gold layers                                regenerate the viewer's statewide mineral-sites layer
  gold publish <runId>                       re-publish a run's results.json
  gold list                                  list published runs
  gold show <runId>                          print a run's ranked list
  gold validate                              check the scorer against held-out known placers

Rockhounding (beach agates):
  gold rocks run --zip 98520 --miles 40      beaches (agates, 7-day calendars) and river gravels (jade, petrified
                                             wood, agate/jasper, crystals, garnet); one run per kind
  gold rocks run ... --kind river --material jade   one kind, one material
  gold rocks run --zip 98926 --kind sites    documented gem/crystal/specimen sites, anywhere in WA (incl. east side)
  gold rocks conditions <runId>              refresh the calendars (tides, storms; no model calls)
  gold rocks list | show <runId> | check     published runs, one run's list, named-beach sanity check

Runs use the logged-in Claude account via `claude -p` (default model claude-haiku-5-5).
`--provider fake` does an offline run with placeholder notes.
"""

from __future__ import annotations

import argparse
import json
import sys

from gold.config import GOLD_RUNS


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="gold", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("fetch", help="download sources")
    f.add_argument("--only", nargs="*")
    f.add_argument("--force", action="store_true")
    f.add_argument("--prebuilt", nargs="?", const="", metavar="TAG",
                   help="download the built layers from a GitHub release instead (default: current snapshot)")

    b = sub.add_parser("build", help="build data/build/ layers and the scored reaches table")
    b.add_argument("--only", nargs="*")

    r = sub.add_parser("run", help="create a run for a ZIP code and radius")
    r.add_argument("--zip", required=True)
    r.add_argument("--miles", type=float, default=60)
    r.add_argument("--provider", default="claude-code", choices=["claude-code", "fake"])
    r.add_argument("--model", default=None, help="default claude-haiku-5-5")
    r.add_argument("--prompt-set", default="v3")
    r.add_argument("--top", type=int, default=15)
    r.add_argument("--also", type=int, default=10)
    r.add_argument("--more", type=int, default=40, help="extra ranked stretches outside the default filters")
    r.add_argument("--max-hike-mi", type=float, default=2.0)
    r.add_argument("--label", default="")
    r.add_argument("--no-notes", action="store_true", help="rank and publish without field notes")
    r.add_argument("--no-lidar", action="store_true", help="skip lidar dig spots (faster)")

    for name in ("resume", "publish", "show", "conditions", "spots"):
        s = sub.add_parser(name)
        s.add_argument("run_id")
    rn = sub.add_parser("renote", help="rewrite field notes for an existing run (ranking unchanged)")
    rn.add_argument("run_id")
    rn.add_argument("--prompt-set", default=None)
    rn.add_argument("--model", default=None)
    rn.add_argument("--provider", default=None, choices=["claude-code", "fake"])
    sub.add_parser("list")
    sub.add_parser("layers", help="regenerate the viewer's statewide map layers (mineral sites)")
    rk = sub.add_parser("rocks", help="rockhounding: beach agates")
    rsub = rk.add_subparsers(dest="rcmd", required=True)
    rr = rsub.add_parser("run")
    rr.add_argument("--zip", required=True)
    rr.add_argument("--miles", type=float, default=40)
    rr.add_argument("--kind", default="beach,river,sites",
                    help="beach, river, sites (in-place mineral sites, statewide), comma-separated; default all three")
    rr.add_argument("--material", default=None, help="river runs: jade, petrified_wood, agate_jasper, crystals, "
                                                       "garnet, other_gems (default: best of all)")
    rr.add_argument("--max-hike-mi", type=float, default=2.0)
    rr.add_argument("--no-lidar", action="store_true")
    rr.add_argument("--provider", default="claude-code", choices=["claude-code", "fake"])
    rr.add_argument("--model", default=None)
    rr.add_argument("--prompt-set", default=None)
    rr.add_argument("--top", type=int, default=15)
    rr.add_argument("--also", type=int, default=10)
    rr.add_argument("--more", type=int, default=40)
    rr.add_argument("--label", default="")
    rr.add_argument("--no-notes", action="store_true")
    for name in ("conditions", "show"):
        x = rsub.add_parser(name)
        x.add_argument("run_id")
    rsub.add_parser("list")
    rsub.add_parser("check", help="where well-known agate beaches rank")
    v = sub.add_parser("validate")
    v.add_argument("--holdout", type=float, default=0.3)
    v.add_argument("--seeds", type=int, default=3)
    v.add_argument("--strict", action="store_true", help="hide whole 10 km cells of placers")

    a = ap.parse_args(argv)

    if a.cmd == "fetch":
        if a.prebuilt is not None:
            from gold.pipeline.prebuilt import TAG, fetch_prebuilt
            fetch_prebuilt(a.prebuilt or TAG, force=a.force)
            return 0
        from gold.pipeline.sources import fetch_all
        fetch_all(a.only, a.force)
    elif a.cmd == "build":
        from gold.pipeline.build import build_all
        build_all(a.only)
    elif a.cmd == "run":
        from gold.engine import run as R
        model = a.model or (R.DEFAULT_MODEL if a.provider == "claude-code" else "fake-model")
        state = R.create_run(a.zip, a.miles, provider=a.provider, model=model, prompt_set=a.prompt_set,
                             n_main=a.top, n_also=a.also, n_more=a.more, max_hike_mi=a.max_hike_mi, label=a.label,
                             lidar=not a.no_lidar)
        if not a.no_notes:
            state = R.write_notes(state)
        R.publish(state)
        return 2 if state["status"] == "paused" else 0
    elif a.cmd == "resume":
        from gold.engine import run as R
        state = R.resume(a.run_id)
        return 2 if state["status"] == "paused" else 0
    elif a.cmd == "renote":
        from gold.engine import run as R
        st = R.load_state(a.run_id)
        for k in ("prompt_set", "model", "provider"):
            if getattr(a, k):
                st["params"][k] = getattr(a, k)
        for r in st["results"]:
            if r["tier"] in ("main", "also"):
                r["note"], r["note_status"] = None, "pending"
        st["status"] = "ranked"
        st = R.write_notes(st)
        R.publish(st)
        return 2 if st["status"] == "paused" else 0
    elif a.cmd == "spots":
        from gold.engine import run as R
        st = R.fill_spots(a.run_id)
        return 2 if st["status"] == "paused" else 0
    elif a.cmd == "conditions":
        from gold.engine import run as R
        if R.load_state(a.run_id).get("mode") == "rockhounding":
            from gold.rocks.run import conditions
            conditions(a.run_id)
        else:
            R.conditions(a.run_id)
    elif a.cmd == "rocks":
        return _rocks(a)
    elif a.cmd == "layers":
        from gold.pipeline.build import load
        from gold.rocks.sites import write_layer
        write_layer(load("mineral_sites"))
    elif a.cmd == "publish":
        from gold.engine import run as R
        R.publish(R.load_state(a.run_id))
    elif a.cmd == "list":
        path = GOLD_RUNS / "index.json"
        for x in (json.loads(path.read_text()) if path.exists() else []):
            print(f"{x['id']:<34} {x['status']:<9} {x['results']:>3} stretches  top {x['top_score']:>5}  "
                  f"{x['model']}  {x['label']}")
    elif a.cmd == "show":
        from gold.engine import run as R
        st = R.load_state(a.run_id)
        for x in st["results"]:
            ev = x["evidence"]
            print(f"#{x['rank']:>2} {x['tier']:<4} {x['score']:>5} {x['stream'][:34]:<34} {x['county']:<10} "
                  f"{x['distance_km']:>5} km  land={ev['land']['status']:<15} rule={ev['gold_and_fish']['status']:<18} "
                  f"road={ev['access']['straight_line_km_to_road']} km")
            if x.get("note"):
                print(f"      {x['note']['headline']}")
    elif a.cmd == "validate":
        from gold.score.validate import validate
        validate(a.holdout, a.seeds, a.strict)
    return 0


def _rocks(a) -> int:
    from gold.config import ROCK_RUNS
    from gold.engine import run as R
    from gold.rocks import run as K

    if a.rcmd == "run":
        from gold.rocks import river as V
        model = a.model or (R.DEFAULT_MODEL if a.provider == "claude-code" else "fake-model")
        code = 0
        for kind in [k.strip() for k in a.kind.split(",") if k.strip()]:
            if kind == "beach":
                st = K.create_rock_run(a.zip, a.miles, provider=a.provider, model=model,
                                       prompt_set=a.prompt_set or K.DEFAULT_PROMPT_SET, n_main=a.top, n_also=a.also,
                                       n_more=a.more, label=a.label or f"Beach agates near {a.zip}")
            elif kind == "sites":
                from gold.rocks import sites_run as S
                st = S.create_sites_run(a.zip, a.miles, provider=a.provider, model=model,
                                        prompt_set=a.prompt_set or S.DEFAULT_PROMPT_SET, n_main=a.top, n_also=a.also,
                                        n_more=a.more, max_hike_mi=a.max_hike_mi,
                                        label=a.label or f"Mineral sites near {a.zip}", lidar=not a.no_lidar)
            elif kind == "river":
                what = (a.material or "river gravels").replace("_", " ")
                st = V.create_river_run(a.zip, a.miles, provider=a.provider, model=model,
                                        prompt_set=a.prompt_set or V.DEFAULT_PROMPT_SET, n_main=a.top, n_also=a.also,
                                        n_more=a.more, max_hike_mi=a.max_hike_mi, material=a.material,
                                        label=a.label or f"{what.capitalize()} near {a.zip}", lidar=not a.no_lidar)
            else:
                raise SystemExit(f"unknown kind {kind!r}")
            if not a.no_notes:
                st = R.write_notes(st)
            R.publish(st)
            code = max(code, 2 if st["status"] == "paused" else 0)
        return code
    if a.rcmd == "conditions":
        K.conditions(a.run_id)
    elif a.rcmd == "list":
        path = ROCK_RUNS / "index.json"
        for x in (json.loads(path.read_text()) if path.exists() else []):
            print(f"{x['id']:<40} {x['status']:<9} {x['results']:>3} beaches  top {x['top_score']:>5}  {x['label']}")
    elif a.rcmd == "show":
        st = R.load_state(a.run_id)
        for x in st["results"]:
            ev = x["evidence"]
            days = (x.get("calendar") or {}).get("days") or []
            best = ", ".join(f"{d['date'][5:]} {d['rating']}" for d in days if d["rating"] in ("great", "good"))
            what = ev["beach"]["type"] if "beach" in ev else ", ".join(x.get("materials") or [])
            print(f"#{x['rank']:>2} {x['tier']:<4} {x['score']:>5} {x['stream'][:32]:<32} {x['county']:<12} "
                  f"{x['distance_km']:>5} km  {what[:28]:<28} land={ev['land']['status']:<8} {best}")
            if x.get("note"):
                print(f"      {x['note']['headline']}")
    elif a.rcmd == "check":
        from gold.rocks.validate import named_beaches
        named_beaches()
    return 0


if __name__ == "__main__":
    sys.exit(main())
