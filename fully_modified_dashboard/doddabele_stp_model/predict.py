#!/usr/bin/env python3
"""
Interactive & Frontend-Ready STP Inflow & Overflow Risk Predictor
(Linear Ridge Regression + Calibrated 98.0% Overflow Threshold)

Scoped strictly to the 2 Doddabele STPs:
  1. BWSSB-VV-DOD-20 (20 MLD STP Doddabele)
  2. BWSSB-VV-DOD-40 (40 MLD STP Doddabele)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np
import pandas as pd

BUNDLE_DIR = Path(__file__).resolve().parent


def load_model() -> Dict[str, Any]:
    with open(BUNDLE_DIR / "model_weights.json") as f:
        return json.load(f)


def lookup_rainfall_for_date(date: str, stp_id: Optional[str] = None) -> Optional[Tuple[float, float, str]]:
    """
    Checks `doddabele_master_stp_training.csv` for `date`.
    Returns `(rainfall_mm, rain_3d_sum_mm, rainfall_source)` if found, else `None`.
    """
    csv_path = BUNDLE_DIR / "doddabele_master_stp_training.csv"
    if not csv_path.exists():
        return None

    target_date = pd.Timestamp(date).strftime("%Y-%m-%d")
    df = pd.read_csv(csv_path, usecols=["stp_id", "date", "rainfall_mm", "rain_3d_sum_mm", "rainfall_source"])

    if stp_id:
        match = df[(df["date"] == target_date) & (df["stp_id"] == stp_id)]
        if not match.empty:
            row = match.iloc[0]
            return float(row["rainfall_mm"]), float(row["rain_3d_sum_mm"]), str(row["rainfall_source"])

    match_any = df[df["date"] == target_date]
    if not match_any.empty:
        row = match_any.iloc[0]
        return float(row["rainfall_mm"]), float(row["rain_3d_sum_mm"]), str(row["rainfall_source"])

    return None


def predict_for_stp(
    stp_id: str,
    date: str,
    rainfall_mm: Optional[float] = None,
    rain_3d_sum_mm: Optional[float] = None,
    prev_day_inflow_mld: float = 0.0,
    power_failure_flag: int = 0,
    maintenance_flag: int = 0,
) -> Dict[str, Any]:
    """
    Frontend-friendly prediction function.
    If `rainfall_mm` or `rain_3d_sum_mm` is None, attempts to auto-load from
    `doddabele_master_stp_training.csv` for `date`.
    """
    model = load_model()
    registry = model["stp_registry"]
    if stp_id not in registry:
        raise ValueError(f"Invalid stp_id '{stp_id}'. Choose from: {list(registry.keys())}")

    rainfall_source = "user_input"
    if rainfall_mm is None or rain_3d_sum_mm is None:
        found = lookup_rainfall_for_date(date, stp_id=stp_id)
        if found is None:
            raise ValueError(
                f"Date '{date}' is not in the dataset; please provide rainfall_mm and rain_3d_sum_mm."
            )
        db_rain, db_rain3d, db_src = found
        if rainfall_mm is None:
            rainfall_mm = db_rain
        if rain_3d_sum_mm is None:
            rain_3d_sum_mm = db_rain3d
        rainfall_source = f"dataset ({db_src})"

    stp_info = registry[stp_id]
    cap = float(stp_info["design_capacity_mld"])
    stp_is_40 = float(stp_info["stp_is_40mld"])

    dt = pd.Timestamp(date)
    doy = dt.day_of_year
    is_monsoon = 1.0 if dt.month in (6, 7, 8, 9, 10, 11) else 0.0
    is_weekend = 1.0 if dt.day_of_week >= 5 else 0.0
    sin_doy = float(np.sin(2.0 * np.pi * doy / 365.25))
    cos_doy = float(np.cos(2.0 * np.pi * doy / 365.25))
    prev_day_util_ratio = float(prev_day_inflow_mld) / cap

    feature_vector = np.array([
        stp_is_40,
        float(rainfall_mm),
        float(rain_3d_sum_mm),
        prev_day_util_ratio,
        is_monsoon,
        is_weekend,
        sin_doy,
        cos_doy,
        float(power_failure_flag),
        float(maintenance_flag),
    ], dtype=float)

    mu = np.array(model["scaler_mean"], dtype=float)
    sigma = np.array(model["scaler_std"], dtype=float)
    weights = np.array(model["weights"], dtype=float)
    ovf_thresh = float(model.get("overflow_threshold_ratio", 0.98))

    x_std = np.concatenate(([1.0], (feature_vector - mu) / sigma))
    pred_ratio = float(np.clip(x_std @ weights, 0.05, 1.35))
    pred_inflow = round(pred_ratio * cap, 3)
    pred_util = round((pred_inflow / cap) * 100.0, 2)
    overflow_flag = int(pred_ratio >= ovf_thresh)
    overflow_excess = round(max(0.0, pred_inflow - cap), 3)
    reusable_water = round(min(pred_inflow, cap) * 0.97, 3)

    if pred_util > 100.0:
        alert_tier = "Critical_Overflow"
    elif overflow_flag == 1 or pred_util >= 85.0:
        alert_tier = "Watch_HighLoad"
    else:
        alert_tier = "Safe_Normal"

    return {
        "model_type": model.get("model_type", "LinearRidgeRegression"),
        "overflow_threshold_pct": round(ovf_thresh * 100.0, 1),
        "stp_id": stp_id,
        "stp_name": stp_info["stp_name"],
        "date": dt.strftime("%Y-%m-%d"),
        "design_capacity_mld": cap,
        "rainfall_source": rainfall_source,
        "inputs": {
            "rainfall_mm": float(rainfall_mm),
            "rain_3d_sum_mm": float(rain_3d_sum_mm),
            "prev_day_inflow_mld": float(prev_day_inflow_mld),
            "power_failure_flag": int(power_failure_flag),
            "maintenance_flag": int(maintenance_flag),
        },
        "predicted_inflow_mld": pred_inflow,
        "predicted_utilization_pct": pred_util,
        "predicted_overflow_risk_flag": overflow_flag,
        "predicted_overflow_excess_mld": overflow_excess,
        "predicted_reusable_water_mld": reusable_water,
        "dss_alert_tier": alert_tier,
    }


def run_interactive_cli() -> None:
    print("=== Doddabele STP Inflow & Overflow Risk Predictor (Linear Ridge) ===")
    print("Select STP:")
    print("  1. BWSSB-VV-DOD-20 (20 MLD STP Doddabele)")
    print("  2. BWSSB-VV-DOD-40 (40 MLD STP Doddabele)")

    choice = input("Enter choice (1 or 2): ").strip()
    if choice == "1":
        stp_id = "BWSSB-VV-DOD-20"
    elif choice == "2":
        stp_id = "BWSSB-VV-DOD-40"
    else:
        raise ValueError("Invalid choice. Please enter 1 or 2.")

    date_str = input("Enter target date (YYYY-MM-DD): ").strip()
    found_rain = lookup_rainfall_for_date(date_str, stp_id=stp_id)

    if found_rain is not None:
        rainfall_mm, rain_3d_sum_mm, _ = found_rain
        print(
            f"[Auto-loaded rainfall from dataset for {date_str}: "
            f"rainfall_mm={rainfall_mm} mm, rain_3d_sum_mm={rain_3d_sum_mm} mm]"
        )
    else:
        print(f"[Date {date_str} not found in dataset — please enter rainfall values]")
        rainfall_mm = float(input("Enter today's rainfall (mm): ").strip())
        rain_3d_sum_mm = float(input("Enter 3-day cumulative rainfall (mm): ").strip())

    prev_day_inflow_mld = float(input("Enter previous day's inlet flow (MLD): ").strip())
    power_failure = int(input("Power failure today? (0 = No, 1 = Yes) [0]: ").strip() or "0")
    maintenance = int(input("Maintenance / line work today? (0 = No, 1 = Yes) [0]: ").strip() or "0")

    result = predict_for_stp(
        stp_id=stp_id,
        date=date_str,
        rainfall_mm=rainfall_mm,
        rain_3d_sum_mm=rain_3d_sum_mm,
        prev_day_inflow_mld=prev_day_inflow_mld,
        power_failure_flag=power_failure,
        maintenance_flag=maintenance,
    )

    print("\n--- Prediction Result ---")
    print(f"Model:                {result['model_type']} (Overflow >= {result['overflow_threshold_pct']}%)")
    print(f"STP:                  {result['stp_name']} ({result['stp_id']})")
    print(f"Date:                 {result['date']}")
    print(f"Rainfall Used:        {result['inputs']['rainfall_mm']} mm (3d: {result['inputs']['rain_3d_sum_mm']} mm) [{result['rainfall_source']}]")
    print(f"Design Capacity:      {result['design_capacity_mld']} MLD")
    print(f"Predicted Inflow:     {result['predicted_inflow_mld']} MLD")
    print(f"Capacity Utilization: {result['predicted_utilization_pct']}%")
    print(f"Overflow Risk Flag:   {result['predicted_overflow_risk_flag']} ({result['dss_alert_tier']})")
    print(f"Overflow Excess:      {result['predicted_overflow_excess_mld']} MLD")
    print(f"Reusable Water Est.:  {result['predicted_reusable_water_mld']} MLD")


if __name__ == "__main__":
    run_interactive_cli()
