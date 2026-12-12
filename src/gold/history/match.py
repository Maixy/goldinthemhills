"""Tie Bulletin 42 entries to the WGS gold sites and to streams.

Sites: same county, closest name (aliases in parentheses count), similarity >= 0.85.
Streams: placer entries in the stretch's county whose text names the stream ("on Sultan R.").
"""

from __future__ import annotations

import difflib
import re

import pandas as pd

_DROP = re.compile(r"\b(placers?|mines?|mining|co|company|inc|group|claims?|prospects?|the|gold|property)\b")
_SUFFIX = {"River": r"(?:R|River|Riv)\.?", "Creek": r"(?:Cr|Creek|Ck)\.?", "Gulch": r"(?:Gulch|G)\.?"}
_FORK = {"North": "N", "South": "S", "East": "E", "West": "W", "Middle": "M"}


def _norm(name: str) -> str:
    s = re.sub(r"[^a-z ]", " ", name.lower())
    s = _DROP.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def _aliases(name: str) -> list[str]:
    parts = [re.sub(r"\(.*?\)", "", name)] + re.findall(r"\(([^)]*)\)", name)
    out = []
    for p in parts:
        out += [x for x in re.split(r"[,.;]", p)]
    return [a for a in (_norm(x) for x in out) if a]


def link_sites(entries: pd.DataFrame, sites: pd.DataFrame) -> pd.DataFrame:
    """One row per (site_id, entry) link."""
    rows = []
    by_county = {c: g for c, g in entries.groupby("county")}
    for s in sites.itertuples():
        cand = by_county.get(s.county)
        if cand is None:
            continue
        best, best_score = None, 0.0
        # Primary name first; the site's alternate names only when that finds nothing.
        for names in (_aliases(s.name), _aliases(s.alt_names or "")):
            for e in cand.itertuples():
                if bool(s.is_placer) != (e.section == "placer") and "placer" in e.name.lower():
                    continue
                for a in _aliases(e.name):
                    for n in names:
                        sc = difflib.SequenceMatcher(None, a, n).ratio()
                        if sc > best_score:
                            best, best_score = e.Index, sc
            if best_score >= 0.85:
                break
        if best is not None and best_score >= 0.85:
            rows.append({"site_id": s.site_id, "entry": int(best), "similarity": round(best_score, 3)})
    return pd.DataFrame(rows, columns=["site_id", "entry", "similarity"])


def stream_pattern(stream: str) -> re.Pattern | None:
    """Regex for how the bulletin abbreviates a stream name: 'N. Fk. of Skykomish R.'."""
    m = re.match(r"^(?:(North|South|East|West|Middle) Fork )?(.+?) (River|Creek|Gulch)$", stream or "")
    if not m:
        return None
    core = re.escape(m.group(2)).replace(r"\ ", r"\s+")
    return re.compile(rf"\b{core}\s+{_SUFFIX[m.group(3)]}", re.I)


def stream_accounts(entries: pd.DataFrame, stream: str, county: str, limit: int = 4) -> list[dict]:
    pat = stream_pattern(stream)
    if pat is None:
        return []
    fork = re.match(r"^(North|South|East|West|Middle) Fork", stream or "")
    cand = entries[(entries.county == county) & (entries.section == "placer")]
    hits = []
    for e in cand.itertuples():
        loc = e.f_loc if isinstance(e.f_loc, str) else e.text[:200]
        if not pat.search(loc) and not pat.search(e.name):
            continue
        on_fork = re.search(r"\b([NSEWM])\.?\s*Fk\.?\s*(?:of\s+)?(?:the\s+)?" + pat.pattern[2:], loc, re.I)
        if fork and not (on_fork and on_fork.group(1).upper() == _FORK[fork.group(1)]):
            continue  # a fork stretch needs the entry to name that fork
        if not fork and on_fork:
            continue  # a mainstem stretch skips entries on one of its forks
        hits.append((0, e))
    hits.sort(key=lambda x: x[0])
    return [entry_brief(e) for _, e in hits[:limit]]


def entry_brief(e) -> dict:
    text = re.sub(r"\s*Ref:.*$", "", e.text).strip()
    return {"name": e.name, "kind": e.section, "text": text[:700]}
