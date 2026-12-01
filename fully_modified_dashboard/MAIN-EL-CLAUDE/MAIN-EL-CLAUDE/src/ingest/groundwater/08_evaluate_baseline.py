from pathlib import Path
import re
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from sklearn.metrics import mean_absolute_error, mean_squared_error

DATA = Path("data/processed/groundwater/baseline_predictions.csv")
OUT = Path("reports/groundwater_baseline")
OUT.mkdir(parents=True, exist_ok=True)

df = pd.read_csv(DATA, dtype={"station_id": str})
df["prediction_error_m"] = (
    df["predicted_depth_m"] - df["depth_to_water_m"]
)
order = {"Jan": 1, "May": 2, "Aug": 3, "Nov": 4}
df["season_order"] = df["season"].map(order)
df = df.sort_values(["year", "season_order"])

# Overall observed vs predicted
plt.figure(figsize=(7, 6))
plt.scatter(df["depth_to_water_m"], df["predicted_depth_m"])
lo = min(df["depth_to_water_m"].min(), df["predicted_depth_m"].min())
hi = max(df["depth_to_water_m"].max(), df["predicted_depth_m"].max())
plt.plot([lo, hi], [lo, hi], "--")
plt.xlabel("Observed depth to water (m)")
plt.ylabel("Predicted depth to water (m)")
plt.title("Groundwater baseline: observed vs predicted")
plt.tight_layout()
plt.savefig(OUT / "observed_vs_predicted.png", dpi=180)
plt.close()

# Per-well plots and metrics
metrics = []
for name, g in df.groupby("station_name"):
    g = g.sort_values(["year", "season_order"])
    actual = g["depth_to_water_m"]
    pred = g["predicted_depth_m"]

    metrics.append({
        "station_name": name,
        "test_rows": len(g),
        "MAE_m": round(mean_absolute_error(actual, pred), 3),
        "RMSE_m": round(np.sqrt(mean_squared_error(actual, pred)), 3),
        "mean_signed_error_m": round((pred - actual).mean(), 3),
    })

    plt.figure(figsize=(9, 4.5))
    x = np.arange(len(g))
    plt.plot(x, actual, marker="o", label="Observed")
    plt.plot(x, pred, marker="o", label="Predicted")
    plt.xticks(x, [f"{int(y)} {s}" for y, s in
                   zip(g["year"], g["season"])],
               rotation=55, ha="right")
    plt.ylabel("Depth to water (m)")
    plt.title(f"Observed vs predicted — {name}")
    plt.legend()
    plt.tight_layout()
    safe = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    plt.savefig(OUT / f"{safe}.png", dpi=180)
    plt.close()

metrics = pd.DataFrame(metrics).sort_values("test_rows", ascending=False)
metrics.to_csv(OUT / "per_well_metrics.csv", index=False)

mae = mean_absolute_error(df["depth_to_water_m"], df["predicted_depth_m"])
rmse = np.sqrt(mean_squared_error(
    df["depth_to_water_m"], df["predicted_depth_m"]
))

print(f"Test observations: {len(df)}")
print(f"Wells represented: {df['station_name'].nunique()}")
print(f"Overall MAE: {mae:.3f} m")
print(f"Overall RMSE: {rmse:.3f} m")
print("\nPer-well metrics:")
print(metrics.to_string(index=False))
print(f"\nPlots and metrics saved in: {OUT}")
