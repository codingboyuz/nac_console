"""Manufacturer lookup in the bundled IEEE MA-L list (40 000 prefixes, loaded on first use)."""

from __future__ import annotations

import gzip
from functools import lru_cache
from pathlib import Path

from app.domain.mac import is_locally_administered, normalize_mac

_FILE = Path(__file__).resolve().parents[2] / "data" / "oui.tsv.gz"


@lru_cache(maxsize=1)
def _table() -> dict[str, str]:
    text = gzip.decompress(_FILE.read_bytes()).decode("utf-8")
    return dict(line.split("\t", 1) for line in text.splitlines() if "\t" in line)


def vendor_of(mac: str) -> str | None:
    """None for randomized addresses: their first digits say nothing about the maker."""
    if is_locally_administered(mac):
        return None
    return _table().get(normalize_mac(mac).replace(":", "")[:6])
