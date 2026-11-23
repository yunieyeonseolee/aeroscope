"""Build the interactive case-study site into reports/site/ (static files: deploy the folder as-is).

  python -m aeroscope.site.build            # copy web assets; build data if missing
  python -m aeroscope.site.build --refresh  # also recompute data/*.json from PostgreSQL (about 1 minute)
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from aeroscope.config import ROOT

WEB = Path(__file__).with_name("web")
OUT = ROOT / "reports" / "site"


def main(argv: list[str] | None = None) -> Path:
    argv = sys.argv[1:] if argv is None else argv
    OUT.mkdir(parents=True, exist_ok=True)
    if "--refresh" in argv or not (OUT / "data" / "meta.json").exists():
        from aeroscope.site.data import build

        build()
    for f in WEB.iterdir():
        if f.is_file():
            shutil.copy2(f, OUT / f.name)
    total = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    print(f"site ready in {OUT} ({total / 1e6:.1f} MB); preview: python -m http.server -d {OUT} 8000")
    return OUT


if __name__ == "__main__":
    main()
