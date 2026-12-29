"""Rebuild app/data/oui.tsv.gz from the ``oui-data`` npm package (IEEE MA-L list, BSD-2-Clause).

npm pack oui-data && tar xzf oui-data-*.tgz
uv run python scripts/build_oui.py package/index.json
"""

from __future__ import annotations

import gzip
import json
import re
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "app" / "data" / "oui.tsv.gz"
_LEGAL = re.compile(
    r"[\s,.]+(co|corp|corporation|company|inc|incorporated|ltd|limited|llc|gmbh|ag|sa|s\.a|b\.?v|"
    r"pty|plc|technologies co|electronics co)\.?$",
    re.IGNORECASE,
)


def short(name: str) -> str:
    name = " ".join(name.replace("\t", " ").split()).strip(" ,.")
    while (cut := _LEGAL.sub("", name).strip(" ,.")) != name and len(cut) > 1:
        name = cut
    return (name.title() if name.isupper() and len(name) > 5 else name)[:64]


def main() -> None:
    data: dict[str, str] = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    rows = sorted((k.lower(), short(v.split("\n", 1)[0])) for k, v in data.items() if len(k) == 6)
    text = "".join(f"{k}\t{v}\n" for k, v in rows if v)
    OUT.write_bytes(gzip.compress(text.encode(), 9, mtime=0))
    print(len(rows), "prefixes,", OUT.stat().st_size, "bytes")  # noqa: T201


if __name__ == "__main__":
    main()
