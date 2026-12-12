"""Water timing for a run's stretches: which gauge, low-water months, recent floods, flow now."""

from __future__ import annotations

import sys
from datetime import date

from gold.flows import gauges as G

MONTH_NO = {m: k + 1 for k, m in enumerate(G.MONTHS)}


def _window_months(ev: dict) -> list[str]:
    gf = ev.get("gold_and_fish") or {}
    s, e = gf.get("window_start_mmdd"), gf.get("window_end_mmdd")
    if gf.get("status") != "open-window" or not s or not e:
        return []
    a, b = int(s[:2]), int(e[:2])
    months = list(range(a, b + 1)) if a <= b else list(range(a, 13)) + list(range(1, b + 1))
    return [G.MONTHS[m - 1] for m in months]


def _best_months(hist: dict, window: list[str]) -> list[str]:
    flows = hist.get("median_flow_by_month_cfs_est_here", {})
    pool = [m for m in window if m in flows] or [m for m in hist.get("low_water_months", [])]
    if not pool:
        return []
    low = min(flows.get(m, 1e12) for m in pool)
    return [m for m in pool if flows.get(m, 1e12) <= low * 1.35]


def add_water(results: list[dict], reaches, graph, mids, today: date | None = None) -> None:
    """Attach gauge history to each stretch (results[k]['water']) and a stable summary to evidence."""
    try:
        from gold.pipeline.build import load
        gauges = load("gauges")
    except FileNotFoundError:
        print("  no gauges built (gold build --only gauges); skipping water timing")
        return
    series: dict[str, object] = {}
    for r in results:
        i = r["reach_pos"]
        exclude: set[str] = set()
        g = hist = None
        for _ in range(4):
            g = G.pick(i, graph, reaches, gauges, mids[i], exclude)
            if g is None:
                break
            try:
                if g["gauge_id"] not in series:
                    series[g["gauge_id"]] = G.daily(g["gauge_id"])
                hist = G.summarize(series[g["gauge_id"]], g["scale_to_here"], today)
            except Exception as e:  # network trouble should not sink a run
                print(f"  gauge {g['gauge_id']}: {e}", file=sys.stderr)
                hist = None
                break
            if hist["flow_looks_regulated"]:
                if not g["same_stream"]:
                    exclude.add(g["gauge_id"])  # a dam-controlled river is a poor guide for another stream
                    g = hist = None
                    continue
                g["regulated"] = True
            break
        if g is None or hist is None:
            r["water"] = None
            continue
        window = _window_months(r["evidence"])
        hist["best_months_in_work_window"] = _best_months(hist, window)
        r["water"] = {"gauge": g, "history": hist, "now": None}
        r["evidence"]["water"] = {
            "gauge": f"{g['gauge_name']} ({'same stream, ' + g['relation'] if g['same_stream'] else 'nearby stream used as a guide'}"
                     f", {g['distance_km']} km)",
            "estimates_are_rough": True,
            **{k: hist[k] for k in ("median_flow_by_month_cfs_est_here", "low_water_months",
                                    "best_months_in_work_window", "floods")},
        }
    print(f"  water timing: {sum(1 for r in results if r.get('water'))}/{len(results)} stretches "
          f"from {len(series)} gauges")


def refresh_now(results: list[dict]) -> int:
    """Current flow for each stretch's gauge (no model calls)."""
    n, cache = 0, {}
    for r in results:
        w = r.get("water")
        if not w:
            continue
        gid = w["gauge"]["gauge_id"]
        try:
            if gid not in cache:
                s = G.daily(gid)
                cache[gid] = (s, G.current(gid, s, 1.0))
            s, now = cache[gid]
        except Exception as e:
            print(f"  gauge {gid}: {e}", file=sys.stderr)
            continue
        if now:
            scale = w["gauge"]["scale_to_here"]
            w["now"] = {**now, "flow_cfs_est_here": round(now["flow_cfs_at_gauge"] * scale)}
            n += 1
    return n
