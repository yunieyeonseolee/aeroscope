"""Render the standalone research report: reports/web/index.html (no external dependencies).

  python -m aeroscope.report.build            # uses reports/web/report_data.json
  python -m aeroscope.report.build --refresh  # recompute the data first (about 1 minute)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from aeroscope.config import ROOT

TEMPLATE = Path(__file__).with_name("template.html")
OUT = ROOT / "reports" / "web" / "index.html"


def main(argv: list[str] | None = None) -> Path:
    argv = sys.argv[1:] if argv is None else argv
    data_path = ROOT / "reports" / "web" / "report_data.json"
    if "--refresh" in argv or not data_path.exists():
        from aeroscope.report.data import build

        build()
    data = json.loads(data_path.read_text())
    if not data.get("ml"):
        raise SystemExit("run `python -m aeroscope.ml.train` first (report needs reports/ml/duration_metrics.json)")
    payload = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    html = TEMPLATE.read_text().replace("/*__DATA__*/null", payload)
    OUT.write_text(html)
    print(f"wrote {OUT} ({len(html) / 1024:.0f} KB)")
    return OUT


if __name__ == "__main__":
    main()
