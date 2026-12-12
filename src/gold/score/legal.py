"""Can you pan here, and when? Land status, mining claims and Gold and Fish work windows.

This is guidance for planning, not a legal determination: every result tells the user
to confirm the current pamphlet, land ownership and claims before digging.
"""

from __future__ import annotations

import re

import geopandas as gpd
import numpy as np
import pandas as pd

from gold.config import BUILD, CRS_METRIC
from gold.pipeline.build import load
from gold.score.features import Network

# --- land status ------------------------------------------------------------------------------

# PAD-US manager codes. Prospecting is prohibited in national parks (36 CFR 2.1), wildlife
# refuges and military land; casual hand panning is generally allowed on national forest and
# BLM land (including wilderness, without motorized or mechanized equipment).
CLOSED_MANAGERS = {"NPS": "National Park Service land: prospecting prohibited",
                   "FWS": "National Wildlife Refuge: prospecting prohibited",
                   "DOD": "Military land: no public access"}
OPEN_MANAGERS = {"USFS": "National Forest: casual hand panning generally allowed",
                 "BLM": "BLM land: casual hand panning generally allowed"}
CHECK_MANAGERS = {
    "SDNR": "WA DNR trust land: confirm whether recreational panning is allowed",
    "SFW": "WDFW land: confirm area rules",
    "SPR": "State park: panning usually needs park permission",
    "SDOL": "State land: confirm rules",
    "OTHS": "State land: confirm rules",
    "CITY": "City land: confirm rules",
    "CNTY": "County land: confirm rules",
    "REG": "Regional agency land: confirm rules",
    "RWD": "Water/utility district land: often closed, confirm",
    "UNKL": "Local government land: confirm rules",
}

LAND_ORDER = ["closed", "private", "check", "open", "open-wilderness"]


def classify_land(mids: gpd.GeoDataFrame) -> pd.DataFrame:
    pad = load("padus")
    pad = pad[pad.FeatClass.isin(["Fee", "Designation", "Proclamation"]) | pad.FeatClass.isna()]
    j = gpd.sjoin(mids, pad, how="left", predicate="within")
    tribal = load("tribal")
    tj = gpd.sjoin(mids, tribal, how="inner", predicate="within")
    tribal_name = tj.groupby(level=0).name.first()

    rows = []
    for i, g in j.groupby(level=0):
        managers = set(g.Mang_Name.dropna())
        types = set(g.Mang_Type.dropna()) | set(g.Own_Type.dropna())
        units = [u for u in g.Unit_Nm.dropna().unique() if u][:3]
        wilderness = (g.Des_Tp == "WA").any()
        fee = g[g.FeatClass == "Fee"]
        status, note, manager = "private", "No public-land record: likely private, permission required", ""
        if i in tribal_name.index:
            status, note, manager = "closed", f"Tribal land ({tribal_name[i]}): no prospecting without tribal permission", "TRIB"
        elif "TRIB" in types:
            status, note, manager = "closed", "Tribal land: no prospecting without tribal permission", "TRIB"
        elif managers & CLOSED_MANAGERS.keys():
            manager = sorted(managers & CLOSED_MANAGERS.keys())[0]
            status, note = "closed", CLOSED_MANAGERS[manager]
        elif (g.Pub_Access == "XA").any() and not (managers & OPEN_MANAGERS.keys()):
            status, note, manager = "closed", "Public access closed", ",".join(sorted(managers))
        elif managers & OPEN_MANAGERS.keys():
            manager = sorted(managers & OPEN_MANAGERS.keys())[0]
            status, note = ("open-wilderness", "Wilderness: hand tools only, no motorized or mechanized gear") if wilderness \
                else ("open", OPEN_MANAGERS[manager])
        elif not fee.empty and fee.Mang_Name.notna().any():
            manager = fee.Mang_Name.dropna().iloc[0]
            if manager in CHECK_MANAGERS:
                status, note = "check", CHECK_MANAGERS[manager]
            elif manager in {"PVT", "NGO", "UNK"}:
                status, note = "private", "Private or NGO land: permission required"
            else:
                status, note = "check", f"Managed by {manager}: confirm rules"
        rows.append((i, status, note, manager, "; ".join(units)))
    land = pd.DataFrame(rows, columns=["i", "land_status", "land_note", "land_manager", "land_units"]).set_index("i")
    return land.reindex(range(len(mids))).fillna(
        {"land_status": "private", "land_note": "No public-land record: likely private, permission required",
         "land_manager": "", "land_units": ""})


# --- claims -----------------------------------------------------------------------------------

def claims_at(mids: gpd.GeoDataFrame) -> pd.DataFrame:
    active = load("claims_active")
    j = gpd.sjoin(mids, active[["CSE_NAME", "BLM_PROD", "is_placer", "geometry"]], how="inner", predicate="within")
    g = j.groupby(level=0)
    out = pd.DataFrame({
        "claims_active_n": g.size(),
        "claims_active_placer": g.is_placer.any(),
        "claims_active_names": g.CSE_NAME.apply(lambda s: "; ".join(sorted(set(s.dropna()))[:4])),
    })
    out = out.reindex(range(len(mids)))
    return out.fillna({"claims_active_n": 0, "claims_active_placer": False, "claims_active_names": ""}).astype(
        {"claims_active_n": int, "claims_active_placer": bool})


# --- Gold and Fish work windows -----------------------------------------------------------------

def _norm(name: str) -> str:
    n = name.lower().replace("’", "'").strip()
    n = re.sub(r"\s+", " ", n)
    return n


TRIB_PATTERNS = [
    re.compile(r"^all other (?P<x>.+?) tributaries$", re.I),
    re.compile(r"^tributaries of (?P<x>.+?)$", re.I),
    re.compile(r"^other tributaries to (?:the )?(?P<x>.+?)(?: in .+ county)?$", re.I),
    re.compile(r"^(?P<x>.+?) tributaries$", re.I),
]


def _load_rules() -> pd.DataFrame:
    r = pd.read_csv(BUILD / "gold_and_fish.csv", dtype=str).fillna("")
    r["line"] = r.line.astype(int)
    r["depth"] = r.depth.astype(int)
    r["key"] = r.name.map(_norm)
    return r


def _row_text(row) -> str:
    q = f" ({row.qualifier})" if row.qualifier else ""
    return f"{row['name']}{q}: {row.window}"


def work_windows(f: pd.DataFrame) -> pd.DataFrame:
    """Which pamphlet rows govern each reach.

    A listed water's rule applies to the reaches carrying its name in that county, and
    to every unlisted tributary upstream of it (pamphlet rule 2), except where the county
    lists an "all other X tributaries" row. Unmatched reaches fall back to the county's
    general work time (rule 1).
    """
    rules = _load_rules()
    net = Network(pd.DataFrame({"HydroSeq": f.hydroseq, "DnHydroSeq": f.dn_hydroseq, "UpHydroSeq": -1,
                                "LengthKM": f.length_km}))
    n = len(f)
    names = f.name.map(_norm).to_numpy()
    county = f.county.to_numpy()

    named = rules[(rules.depth > 0) & (rules.wria != "")]
    by_county_name: dict[tuple[str, str], list[int]] = {}
    for idx, r in named.iterrows():
        key = r.key
        by_county_name.setdefault((r.county, key), []).append(idx)
    # Pamphlet names sometimes drop "River"/"Creek" (e.g. "South Fork Nooksack").
    stems = {}
    for (c, key), idxs in by_county_name.items():
        stems.setdefault(c, []).append((key, idxs))

    trib_rows: dict[tuple[str, str], int] = {}
    for idx, r in rules[rules.depth > 0].iterrows():
        for pat in TRIB_PATTERNS:
            m = pat.match(r["name"])
            if m:
                trib_rows[(r.county, _norm(m["x"]))] = idx
                break
    general = {r.county: idx for idx, r in rules[rules.depth == 0].iterrows()}

    def own_match(i: int) -> list[int] | None:
        nm = names[i]
        if not nm:
            return None
        hit = by_county_name.get((county[i], nm))
        if hit:
            return hit
        for key, idxs in stems.get(county[i], []):
            if nm.startswith(key + " ") or key.startswith(nm + " "):
                return idxs
        return None

    governing: list[list[int] | None] = [None] * n
    source: list[str] = [""] * n  # listed | tributary | other-tributaries | county-general
    gov_stream = [""] * n  # name of the listed water a reach inherits from
    for i in net.downstream_first:
        own = own_match(i)
        if own:
            governing[i], source[i], gov_stream[i] = own, "listed", names[i]
            continue
        d = net.dn[i]
        if d >= 0 and governing[d] is not None and county[d] == county[i] and source[d] != "county-general":
            parent_stream = gov_stream[d]
            other = trib_rows.get((county[i], parent_stream))
            if other is not None and names[i] != parent_stream:
                governing[i], source[i], gov_stream[i] = [other], "other-tributaries", parent_stream
            else:
                governing[i], source[i], gov_stream[i] = governing[d], "tributary" if source[d] == "listed" else source[d], parent_stream
            continue
        g = general.get(county[i])
        governing[i], source[i], gov_stream[i] = ([g] if g is not None else None), "county-general", ""

    status, text, start, end, lines = [], [], [], [], []
    for i in range(n):
        g = governing[i]
        if not g:
            status.append("unknown"); text.append("County not in pamphlet table"); start.append(""); end.append(""); lines.append("")
            continue
        rows = rules.loc[g]
        sts = set(rows.status)
        if sts == {"open-window"} and rows[["start", "end"]].drop_duplicates().shape[0] == 1:
            st = "open-window"
        elif sts == {"submit-application"}:
            st = "submit-application"
        elif "see-below" in sts:
            st = "unknown"
        else:
            st = "varies"
        status.append(st)
        text.append(" | ".join(_row_text(r) for _, r in rows.iterrows()))
        ow = rows[rows.status == "open-window"]
        start.append(ow.start.iloc[0] if st == "open-window" else "")
        end.append(ow.end.iloc[0] if st == "open-window" else "")
        lines.append(",".join(str(x) for x in rows.line))
    return pd.DataFrame({
        "rule_status": status,
        "rule_source": source,
        "rule_text": text,
        "rule_start": start,
        "rule_end": end,
        "rule_lines": lines,
    }, index=f.index)


def legal(f: gpd.GeoDataFrame) -> pd.DataFrame:
    mids = gpd.GeoDataFrame(geometry=f.geometry.interpolate(0.5, normalized=True), crs=CRS_METRIC).reset_index(drop=True)
    land = classify_land(mids)
    claims = claims_at(mids)
    windows = work_windows(f.reset_index(drop=True))
    out = pd.concat([land, claims, windows], axis=1)
    out.index = f.index
    return out


def is_open_on(start: str, end: str, mmdd: str) -> bool | None:
    """Whether MM-DD falls inside a window that may wrap past the new year."""
    if not start or not end:
        return None
    if start <= end:
        return start <= mmdd <= end
    return mmdd >= start or mmdd <= end
