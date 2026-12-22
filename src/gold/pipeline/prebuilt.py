"""Download the built layers (data/build/) from a GitHub Release instead of fetching and building.

The layers are too big for git (three are over GitHub's 100 MB file limit), so each snapshot is
published as one tar file on a release of this repo. Raw sources (data/raw/) are only needed to
rebuild from scratch.
"""

from __future__ import annotations

import hashlib
import tarfile

from gold.config import BUILD, ROOT
from gold.fetch import download

REPO = "Maixy/goldinthemhills"
# The current snapshot. To publish a new one: tar -C data -cf data-build.tar build, create a
# release with that file attached, then update TAG and SHA256 here.
TAG = "data-2026-12-21"
ASSET = "data-build.tar"
SHA256 = "b443d5a1db986b9dd6049cfc632c2458be146db98a05f70f689b05cbc278092f"


def fetch_prebuilt(tag: str = TAG, sha256: str | None = SHA256, force: bool = False) -> None:
    if BUILD.exists() and any(BUILD.glob("*.parquet")) and not force:
        print(f"{BUILD} already has layers; use --force to replace them")
        return
    dest = ROOT / "data" / ASSET
    url = f"https://github.com/{REPO}/releases/download/{tag}/{ASSET}"
    print(f"downloading {url}")
    download(url, dest, force=True)
    if sha256 and tag == TAG:
        h = hashlib.sha256()
        with open(dest, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != sha256:
            dest.unlink()
            raise SystemExit(f"checksum mismatch for {ASSET}; download removed")
    with tarfile.open(dest) as t:
        t.extractall(ROOT / "data", filter="data")
    dest.unlink()
    print(f"layers restored to {BUILD}")
