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
                   # dnr.wa.gov rockhounding guidance: "Gold panning is not allowed on State Trust lands."
                   "SDNR": "WA DNR State Trust land: gold panning not allowed",
                   "FWS": "National Wildlife Refuge: prospecting prohibited",
                   "DOD": "Military land: no public access"}
OPEN_MANAGERS = {"USFS": "National Forest: casual hand panning generally allowed",
                 "BLM": "BLM land: casual hand panning generally allowed"}
CHECK_MANAGERS = {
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


class _Sections:
    """Place a reach within a listed water's sections ("Mouth to Boulder Creek", "Upstream of
    river mile 9.4") using distance upstream from the water's mouth.

    Landmarks it can locate: the mouth, river/stream miles, "N feet upstream", tributary
    junctions (a reach with the landmark's name flowing into this water), and landmarks that
    another row of the same water pins to a river mile ("Diversion Dam at river mile 9.4").
    Falls, dams, bridges and highways without a river mile stay unresolved, and the reach
    keeps every section's window ("varies").
    """

    SEG = [
        (re.compile(r"^mouth to (?P<b>.+)$"), "mouth", "b"),
        (re.compile(r"^upstream of (?P<a>.+?)(?: and tributaries)?$"), "a", None),
        (re.compile(r"^(?P<a>.+?) to (?:the )?headwaters$"), "a", None),
        (re.compile(r"^(?P<a>.+?) to (?P<b>.+)$"), "a", "b"),
    ]

    def __init__(self, f: pd.DataFrame, names: np.ndarray, rules: pd.DataFrame):
        self.f = f
        self.names = names
        self.path = f.path_km.to_numpy() if "path_km" in f else None
        self.length = f.length_km.to_numpy()
        self.rules = rules
        self.dn_name = pd.Series(names).reindex(
            pd.Series(np.arange(len(f)), index=f.hydroseq.to_numpy())
            .reindex(f.dn_hydroseq.to_numpy()).fillna(-1).astype(int).to_numpy()).to_numpy()
        self.dn_idx = pd.Series(np.arange(len(f)), index=f.hydroseq.to_numpy()).reindex(
            f.dn_hydroseq.to_numpy()).fillna(-1).astype(int).to_numpy()
        self._mouth: dict[str, float] = {}
        self._segments: dict = {}
        self._by_name = pd.Series(np.arange(len(f))).groupby(names).apply(list).to_dict()

    def mouth(self, stream: str) -> float | None:
        if stream not in self._mouth:
            idx = np.array(self._by_name.get(stream, []), dtype=int)
            if len(idx) == 0 or self.path is None:
                return None
            lp = self.f.level_path.to_numpy()[idx]
            main = pd.Series(lp).value_counts().index[0]
            self._mouth[stream] = float(self.path[idx[lp == main]].min())
        return self._mouth[stream]

    def landmark(self, text: str, stream: str, pinned: dict[str, float]) -> float | None:
        t = text.strip().lower()
        if t in ("mouth", "the mouth", "mouth of river", "mouth of creek"):
            return 0.0
        m = re.search(r"(?:river|stream) mile ([\d.]+)", t)
        if m:
            return float(m.group(1)) * 1.609344
        m = re.match(r"^([\d,]+) feet upstream", t)
        if m:
            return float(m.group(1).replace(",", "")) * 0.0003048
        for head, km in pinned.items():
            if head and head in t:
                return km
        trib = _norm(re.sub(r"^(the )?confluence (with|of) ", "", t))
        if re.search(r"\b(creek|river|fork|slough)\b", trib):
            cand = np.array(self._by_name.get(trib, []), dtype=int)
            hits = cand[self.dn_name[cand] == stream] if len(cand) else cand
            if len(hits):
                d = self.dn_idx[hits[0]]
                mouth = self.mouth(stream)
                if d >= 0 and mouth is not None:
                    return float(self.path[d] + self.length[d] - mouth)
        return None

    def segments(self, stream: str, rows: tuple[int, ...]) -> dict[int, tuple[float, float] | None]:
        """Each row's (from_km, to_km) above the mouth, or None where a landmark can't be placed.
        Cached per stream and row set: computing landmarks scans the whole network."""
        key = (stream, rows)
        if key in self._segments:
            return self._segments[key]
        quals = {r: self.rules.at[r, "qualifier"].lower().strip() for r in rows}
        pinned = {}
        for q in quals.values():
            for m in re.finditer(r"([a-z .'’-]+?) at (?:river|stream) mile ([\d.]+)", q):
                head = re.sub(r"^(mouth to|upstream of|the)\s+", "", m.group(1).strip())
                pinned[head] = float(m.group(2)) * 1.609344
        out: dict[int, tuple[float, float] | None] = {}
        for r, q in quals.items():
            seg = None
            for pat, a, b in self.SEG:
                m = pat.match(q)
                if m:
                    lo = 0.0 if a == "mouth" else self.landmark(m["a"], stream, pinned)
                    hi = float("inf") if b is None else self.landmark(m["b"], stream, pinned)
                    if lo is not None and hi is not None:
                        seg = (lo, hi)
                    break
            out[r] = seg
        self._segments[key] = out
        return out

    def resolve(self, i: int, rows: list[int]) -> list[int] | None:
        stream = self.names[i]
        mouth = self.mouth(stream)
        if mouth is None:
            return None
        pos = float(self.path[i] + self.length[i] / 2 - mouth)
        segs = self.segments(stream, tuple(rows))
        inside = [r for r, seg in segs.items() if seg is not None and seg[0] <= pos <= seg[1]]
        return inside if len(inside) == 1 else None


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

    sections = _Sections(f, names, rules)

    governing: list[list[int] | None] = [None] * n
    source: list[str] = [""] * n  # listed | tributary | other-tributaries | county-general
    gov_stream = [""] * n  # name of the listed water a reach inherits from
    for i in net.downstream_first:
        own = own_match(i)
        if own:
            if len(own) > 1:
                picked = sections.resolve(i, own)
                if picked is not None:
                    governing[i], source[i], gov_stream[i] = picked, "listed-section", names[i]
                    continue
            governing[i], source[i], gov_stream[i] = own, "listed", names[i]
            continue
        d = net.dn[i]
        if d >= 0 and governing[d] is not None and county[d] == county[i] and source[d] != "county-general":
            parent_stream = gov_stream[d]
            other = trib_rows.get((county[i], parent_stream))
            if other is not None and names[i] != parent_stream:
                governing[i], source[i], gov_stream[i] = [other], "other-tributaries", parent_stream
            else:
                governing[i], source[i], gov_stream[i] = governing[d], "tributary" if source[d] in ("listed", "listed-section") else source[d], parent_stream
            continue
        g = general.get(county[i])
        governing[i], source[i], gov_stream[i] = ([g] if g is not None else None), "county-general", ""

    status, text, start, end, lines = [], [], [], [], []
    memo: dict[tuple[int, ...], tuple[str, str, str, str, str]] = {}

    def describe(g: tuple[int, ...]) -> tuple[str, str, str, str, str]:
        rows = rules.loc[list(g)]
        sts = set(rows.status)
        if sts == {"open-window"} and rows[["start", "end"]].drop_duplicates().shape[0] == 1:
            st = "open-window"
        elif sts == {"submit-application"}:
            st = "submit-application"
        elif "see-below" in sts:
            st = "unknown"
        else:
            st = "varies"
        ow = rows[rows.status == "open-window"]
        return (st, " | ".join(_row_text(r) for _, r in rows.iterrows()),
                ow.start.iloc[0] if st == "open-window" else "",
                ow.end.iloc[0] if st == "open-window" else "",
                ",".join(str(x) for x in rows.line))

    for i in range(n):
        g = governing[i]
        if not g:
            d = ("unknown", "County not in pamphlet table", "", "", "")
        else:
            key = tuple(g)
            if key not in memo:
                memo[key] = describe(key)
            d = memo[key]
        status.append(d[0]); text.append(d[1]); start.append(d[2]); end.append(d[3]); lines.append(d[4])
    return pd.DataFrame({
        "rule_status": status,
        "rule_source": source,
        "rule_text": text,
        "rule_start": start,
        "rule_end": end,
        "rule_lines": lines,
    }, index=f.index)


# Beds of navigable rivers are state-owned aquatic lands; DNR says panning there needs a use
# authorization from its Aquatic Resources Division. Navigability isn't mapped here, so large
# rivers are flagged as a proxy.
AQUATIC_FLOW_CFS = 1000


def legal(f: gpd.GeoDataFrame) -> pd.DataFrame:
    mids = gpd.GeoDataFrame(geometry=f.geometry.interpolate(0.5, normalized=True), crs=CRS_METRIC).reset_index(drop=True)
    land = classify_land(mids)
    claims = claims_at(mids)
    windows = work_windows(f.reset_index(drop=True))
    out = pd.concat([land, claims, windows], axis=1)
    out["aquatic_lands_possible"] = (f.flow_cfs.fillna(0) >= AQUATIC_FLOW_CFS).to_numpy()
    out.index = f.index
    return out


def is_open_on(start: str, end: str, mmdd: str) -> bool | None:
    """Whether MM-DD falls inside a window that may wrap past the new year."""
    if not start or not end:
        return None
    if start <= end:
        return start <= mmdd <= end
    return mmdd >= start or mmdd <= end
