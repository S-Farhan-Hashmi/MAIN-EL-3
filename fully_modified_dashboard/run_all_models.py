#!/usr/bin/env python3
"""
run_all_models.py
Unified runner for the Vrishabhavathi Water Intelligence integrated project:
  1. Groundwater Forecasting Models (MAIN-EL-CLAUDE)
  2. Lake Water Quality Models (LAKE MODEL AND CSV)
  3. Doddabele STP Inflow, Overflow Risk & Reuse Model (doddabele_stp_model)

Refreshes the original 7 dashboard JSON feeds in ./data/ via export_dashboard_data.py,
rebuilds the integrated offline snapshot, and prints the original benchmark summary.

Usage:
  python3 run_all_models.py          # Export JSONs & print unified summary
  python3 run_all_models.py --serve  # Also start dashboard at http://localhost:8000
"""

from __future__ import annotations

import argparse
import http.server
import json
import socketserver
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser(description="Run unified Vrishabhavathi model export and optional dashboard server.")
    parser.add_argument("--serve", action="store_true", help="Start local HTTP server on port 8000 after export")
    parser.add_argument("--port", type=int, default=8000, help="HTTP port when using --serve (default: 8000)")
    args = parser.parse_args()

    print("=== Step 1: Refreshing Unified Dashboard Data (Groundwater + Lake + STP) ===")
    subprocess.run([sys.executable, str(ROOT / "export_dashboard_data.py")], cwd=str(ROOT), check=True)
    subprocess.run([sys.executable, str(ROOT / "build_dashboard.py")], cwd=str(ROOT), check=True)

    print("\n=== Step 2: Unified Model Benchmark Summary (data/models.json) ===")
    models = json.loads((ROOT / "data" / "models.json").read_text(encoding="utf-8"))
    for m in models:
        print(
            f"  - [{m['domain']}] {m['name']}: "
            f"MAE={m['mae']} {m.get('unit','')}, RMSE={m['rmse']}, "
            f"n={m['n_test']} | {m['skill_vs_persistence']}"
        )

    print("\n=== Step 3: Doddabele STP Live Inference Check (doddabele_stp_model/predict.py) ===")
    sys.path.insert(0, str(ROOT / "doddabele_stp_model"))
    from predict import predict_for_stp  # type: ignore

    sample = predict_for_stp(
        stp_id="BWSSB-VV-DOD-40",
        date="2022-09-05",
        prev_day_inflow_mld=41.5,
    )
    print(
        f"  - {sample['stp_id']} ({sample['date']}): "
        f"Predicted={sample['predicted_inflow_mld']} MLD "
        f"({sample['predicted_utilization_pct']}% util), "
        f"Overflow={sample['predicted_overflow_risk_flag']} ({sample['dss_alert_tier']}), "
        f"Reusable={sample['predicted_reusable_water_mld']} MLD"
    )

    if args.serve:
        print(f"\n=== Launching Dashboard at http://localhost:{args.port} (Ctrl+C to stop) ===")
        from functools import partial
        handler = partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT))
        with socketserver.TCPServer(("127.0.0.1", args.port), handler) as httpd:
            httpd.serve_forever()
    else:
        print("\nReady! To view the interactive dashboard, run:")
        print(f"  python3 -m http.server {args.port}")
        print(f"  Then open http://localhost:{args.port} in your browser.")


if __name__ == "__main__":
    main()
