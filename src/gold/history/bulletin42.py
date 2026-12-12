"""Huntting (1955), *Gold in Washington*, WA Division of Mines and Geology Bulletin 42.

The bulletin lists every known lode and placer gold occurrence in the state, county by county,
with location (township-range-section), deposit, assays (often dollars per cubic yard for
placers), production and references. Its OCR text layer is good enough to parse entry by entry.

Output rows: section (lode/placer), county, name, map_no, text, plus the labelled fields
(loc, ore, deposit, assays, prod, dev) pulled out of the text.
"""

from __future__ import annotations

import difflib
import re
import subprocess
from pathlib import Path

import pandas as pd

COUNTIES = [
    "Adams", "Asotin", "Benton", "Chelan", "Clallam", "Clark", "Columbia", "Cowlitz", "Douglas", "Ferry",
    "Franklin", "Garfield", "Grant", "Grays Harbor", "Island", "Jefferson", "King", "Kitsap", "Kittitas",
    "Klickitat", "Lewis", "Lincoln", "Mason", "Okanogan", "Pacific", "Pend Oreille", "Pierce", "San Juan",
    "Skagit", "Skamania", "Snohomish", "Spokane", "Stevens", "Thurston", "Wahkiakum", "Walla Walla",
    "Whatcom", "Whitman", "Yakima",
]
_HEADING = re.compile(r"^\s*([A-Za-z0-9;:'.!\\/]+(?: [A-Za-z0-9;:'.!\\/]+)?)\s+C\S{4,6}\s*$")
_PAGE_HEADER = re.compile(r"(Lode|Placer)\s+Go\S*\s+Occurrences\s*[-–]\s*(.+?)\s+C\S{4,6}\s+\d+\s*$", re.I)
_RUNNING_HEAD = re.compile(r"^\s*\d*\s*Gold in Washington\s*\d*\s*$|Occurrences\s*[-–].*\d+\s*$")
_LOC = re.compile(r"^\s*L[o0][ec][.:,]")
_SEE = re.compile(r"^\s*\(See ")
_NAME = re.compile(r"^\s*(?P<name>[A-Z0-9][^:]{1,70}?)\s*(?:\(\s*(?P<no>\d+)\s*\))?\s*$")
_FIELDS = ["Loc", "Elev", "Access", "Prop", "Owner", "Ore min", "Ore", "Gangue", "Deposit", "Dev", "Improv",
           "Assays", "Prod", "Ref"]

# Common OCR confusions in this scan.
_OCR = [
    (re.compile(r"l\\!I|l\\/I|1\\/1|lVI|l\\!\\I|::\\!T|:'\.\\/l|\]\\f|1\\/I|JVI"), "M"),
    (re.compile(r"\bLo[ec][.:,]"), "Loc:"),
    (re.compile(r"(?<=\d)l(?=\d|E\b|W\b)|(?<=\()l(?=\d)|(?<=-)l(?=\d)"), "1"),
    (re.compile(r"(?<=\d)O(?=\d)"), "0"),
    (re.compile(r"\bvV"), "W"),
    (re.compile(r"cla?i1ns?"), "claims"),
]


def _county(raw: str) -> str | None:
    s = re.sub(r"[^A-Za-z ]", "", raw).strip().title()
    best = difflib.get_close_matches(s, COUNTIES, n=1, cutoff=0.6)
    return best[0] if best else None


def _clean(text: str) -> str:
    for rx, rep in _OCR:
        text = rx.sub(rep, text)
    text = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text)
    text = re.sub(r"\s*\n\s*", " ", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def _fields(text: str) -> dict[str, str]:
    pat = re.compile(r"\b(" + "|".join(re.escape(f) for f in _FIELDS) + r"):")
    out: dict[str, str] = {}
    marks = list(pat.finditer(text))
    for k, m in enumerate(marks):
        end = marks[k + 1].start() if k + 1 < len(marks) else len(text)
        key = m.group(1).lower().replace(" ", "_")
        out.setdefault(key, text[m.end():end].strip(" ."))
    return out


def text_from_pdf(pdf: Path) -> str:
    return subprocess.run(["pdftotext", "-layout", str(pdf), "-"], check=True, capture_output=True,
                          text=True).stdout


def parse(text: str) -> pd.DataFrame:
    lines = text.replace("\f", "\n").split("\n")
    start = next(i for i, l in enumerate(lines) if l.strip() == "LODE GOLD OCCURRENCES")
    end = next(i for i, l in enumerate(lines) if l.strip() == "BIBLIOGRAPHY FOR OCCURRENCES")
    section, county = "lode", None
    order = {c: k for k, c in enumerate(COUNTIES)}
    rows: list[dict] = []
    cur: dict | None = None
    last_key = ""  # entries are alphabetical within a county; a reset means a lost heading
    PENDING = "?"

    def set_county(c: str) -> None:
        nonlocal county, last_key
        for r in rows:
            if r["county"] == PENDING:
                r["county"] = c
        if cur and cur["county"] == PENDING:
            cur["county"] = c
        county, last_key = c, ""

    def flush():
        nonlocal cur
        if cur and cur["county"]:
            body = _clean("\n".join(cur.pop("lines")))
            cur["text"] = body
            cur.update({f"f_{k}": v for k, v in _fields(body).items() if k in
                        ("loc", "ore", "deposit", "assays", "prod", "dev", "elev")})
            rows.append(cur)
        cur = None

    i = start
    while i < end:
        line = lines[i]
        s = line.strip()
        if s == "PLACER GOLD OCCURRENCES":
            flush(); section, county = "placer", None; i += 1; continue
        m = _PAGE_HEADER.search(line)
        if m:
            c = _county(m.group(2))
            # A running head naming a later county means its heading was lost to OCR.
            if c and county == PENDING:
                set_county(c)
            elif c and county and c != county and order[c] > order[county]:
                flush(); set_county(c)
            i += 1; continue
        if _RUNNING_HEAD.search(line) or not s:
            i += 1; continue
        m = _HEADING.match(line)
        if m and s.upper() == s.replace("l", "L").replace("1", "I").upper() and _county(m.group(1)):
            c = _county(m.group(1))
            if c and (county in (None, PENDING) or order[c] >= order[county]):
                flush(); set_county(c); i += 1; continue
        nxt = next((lines[j] for j in range(i + 1, min(i + 4, end)) if lines[j].strip()
                    and not _RUNNING_HEAD.search(lines[j])), "")
        nm = _NAME.match(line)
        if nm and (_LOC.match(nxt) or _SEE.match(nxt)) and not _LOC.match(line):
            flush()
            name = _clean(nm.group("name"))
            key = re.sub(r"[^a-z]", "", name.lower())[:4]
            if county not in (None, PENDING) and last_key and key and key < last_key[:len(key)] \
                    and key[0] < last_key[0]:
                county = PENDING
            last_key = key or last_key
            cur = {"section": section, "county": county, "name": name,
                   "map_no": int(nm.group("no")) if nm.group("no") else None, "lines": []}
            i += 1; continue
        if cur is not None:
            cur["lines"].append(line)
        i += 1
    flush()
    df = pd.DataFrame([r for r in rows if r["county"] != PENDING])
    df = df[df.text.str.contains("Loc:")].reset_index(drop=True)
    df["text"] = df.text.str.replace(r"^\(See also [^)]*\)\s*", "", regex=True)
    return df
