"""Gold in them Hills command line.

  gold fetch [--only NAME ...] [--force]     download sources into data/raw/
  gold fetch --prebuilt                      download ready-built layers into data/build/ instead
  gold build [--only STEP ...]               clean and score into data/build/
  gold run --zip 98294 --miles 60            rank, write field notes, publish a run
  gold resume <runId>                        continue a paused run (usage limit, Ctrl-C)
  gold renote <runId> [--prompt-set v2] [--model ...]   rewrite a run's field notes, same ranking
  gold spots <runId>                         add missing lidar dig spots, rewrite those notes
  gold conditions <runId>                    refresh current river flows for a run (no model calls)
  gold publish <runId>                       re-publish a run's results.json
  gold list                                  list published runs
  gold show <runId>                          print a run's ranked list
  gold validate                              check the scorer against held-out known placers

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
        R.conditions(a.run_id)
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


if __name__ == "__main__":
    sys.exit(main())
