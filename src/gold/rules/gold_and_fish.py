"""Parse the WDFW Gold and Fish pamphlet's "Authorized Work Times" table into rows.

The pamphlet (2021 edition, publication 02150) is the permit for hand-tool prospecting.
Its table is a tree: each county has a general work time; listed waters override it,
and a listed water's time applies to its tributaries unless a tributary is listed too.
Indentation in the PDF gives the tree.

Input:  `pdftotext -layout wdfw02150.pdf` output.
Output: one row per table line with county, depth, parent, name, WRIA stream number,
        reach qualifier and the parsed date window.
"""

from __future__ import annotations

import csv
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

HEADER = "Water Resource Inventory Area (WRIA) in parentheses"
HEADER_COL = 20  # column of HEADER when a county name starts at column 0

MONTHS = {m: i for i, m in enumerate(
    "January February March April May June July August September October November December".split(), 1)}
DATE_RE = re.compile(
    r"(?P<m1>[A-Z][a-z]+)\s+(?P<d1>\d{1,2})\s*(?:-|–|\s)\s*(?P<m2>[A-Z][a-z]+)\s+(?P<d2>\d{1,2})$")
WINDOW_RE = re.compile(
    r"\s{2,}(?P<window>(?:[A-Z][a-z]+ \d{1,2}\s*(?:-|–|\s)\s*[A-Z][a-z]+ \d{1,2})|Submit Application|See below|Closed|No work time)\s*$")
WRIA_RE = re.compile(r"\((?P<wria>\d{2}\.(?:\d{4}|MISC|[A-Z]+))\)")
COUNTY_RE = re.compile(r"^(?P<county>[A-Z][a-z]+(?: [A-Z][a-z]+)?) County$")


@dataclass
class Row:
    line: int
    county: str
    depth: int
    name: str
    wria: str | None
    qualifier: str
    window: str
    start: str | None  # MM-DD
    end: str | None  # MM-DD (may wrap past the new year)
    status: str  # open-window | submit-application | see-below | other
    parent_line: int | None = None
    path: list[str] = field(default_factory=list)


def parse_window(text: str) -> tuple[str | None, str | None, str]:
    t = text.strip()
    if t == "Submit Application":
        return None, None, "submit-application"
    if t == "See below":
        return None, None, "see-below"
    m = DATE_RE.match(t)
    if m and m["m1"] in MONTHS and m["m2"] in MONTHS:
        return (f"{MONTHS[m['m1']]:02d}-{int(m['d1']):02d}",
                f"{MONTHS[m['m2']]:02d}-{int(m['d2']):02d}", "open-window")
    return None, None, "other"


def parse(text: str) -> list[Row]:
    # Split on newlines only: str.splitlines() also splits on form feeds (page breaks).
    lines = text.replace("\f", "").split("\n")
    try:
        start = next(i for i, l in enumerate(lines) if l.strip() == "Authorized Work Times")
    except StopIteration:
        raise ValueError("work-times table not found")
    rows: list[Row] = []
    offset: int | None = None
    county: str | None = None
    stack: list[Row] = []  # ancestors within the current county
    pending = ""  # a name that wrapped onto the next line
    for i in range(start, len(lines)):
        raw = lines[i].rstrip()
        if HEADER in raw:
            offset = raw.index(HEADER) - HEADER_COL
            continue
        if offset is None or not raw.strip() or "WDFW |" in raw or raw.strip().isdigit():
            continue
        if "Mineral Prospecting" in raw or "Is Allowed Only" in raw or "Washington Counties and State Waters" in raw \
                or "Between These Dates" in raw:
            continue
        m = WINDOW_RE.search(raw)
        if not m:
            text_ = raw.strip()
            prev = rows[-1] if rows else None
            if prev is not None and (prev.qualifier.count("(") > prev.qualifier.count(")") or text_[:1].islower()):
                # The previous row's reach description wrapped onto this line.
                prev.qualifier = f"{prev.qualifier} {text_}".strip()
            elif county:
                # A long name that wrapped before its date: prefix the next row.
                pending = (pending + " " + text_).strip()
            continue
        left = raw[: m.start()]
        indent = len(left) - len(left.lstrip()) - offset
        name_full = (pending + " " + left.strip()).strip() if pending else left.strip()
        pending = ""
        window = re.sub(r"\s+", " ", m["window"])
        cm = COUNTY_RE.match(name_full)
        if cm and indent <= 0:
            county = cm["county"]
            stack = []
            s, e, st = parse_window(window)
            rows.append(Row(i + 1, county, 0, f"{county} County (general)", None, "", window, s, e, st))
            continue
        if county is None:
            continue
        wm = WRIA_RE.search(name_full)
        name = name_full[: wm.start()].strip() if wm else name_full
        qualifier = name_full[wm.end():].strip() if wm else ""
        q = re.search(r"\s(Mouth to .*|Upstream of .*)$", name)
        if q:  # e.g. "Snoqualmie River Mouth to Falls (07.0219)"
            name, qualifier = name[: q.start()].strip(), (q.group(1) + " " + qualifier).strip()
        depth = max(indent, 0) + 1
        while stack and stack[-1].depth >= depth:
            stack.pop()
        s, e, st = parse_window(window)
        row = Row(i + 1, county, depth, name, wm["wria"] if wm else None, qualifier, window, s, e, st,
                  parent_line=stack[-1].line if stack else None,
                  path=[r.name for r in stack] + [name])
        rows.append(row)
        stack.append(row)
    return rows


def write_csv(rows: list[Row], dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(asdict(rows[0]).keys()))
        w.writeheader()
        for r in rows:
            d = asdict(r)
            d["path"] = " > ".join(r.path)
            w.writerow(d)


if __name__ == "__main__":
    rows = parse(Path(sys.argv[1]).read_text())
    write_csv(rows, Path(sys.argv[2]))
    print(f"{len(rows)} rows")
