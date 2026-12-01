"""Deterministic matplotlib figures for the seasonal forecast report."""

from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

LABEL_ORDER = ["unknown", "safe", "watch", "critical"]
LABEL_Y = {"unknown": 0, "safe": 1, "watch": 2, "critical": 3}
COLORS = {"safe": "#2a9d8f", "watch": "#e9c46a", "critical": "#e76f51", "unknown": "#999999"}


def _save(fig: plt.Figure, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)


def observed_vs_predicted(predictions: pd.DataFrame, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(6.5, 6.0))
    ax.scatter(predictions["target_depth_m"], predictions["q50"], s=28,
               alpha=0.8, color="#264653", label="Median forecast")
    lo = float(min(predictions["target_depth_m"].min(), predictions["q50"].min()))
    hi = float(max(predictions["target_depth_m"].max(), predictions["q50"].max()))
    ax.plot([lo, hi], [lo, hi], "--", color="#e76f51", label="1:1 line")
    ax.set_xlabel("Observed depth to water (m below ground)")
    ax.set_ylabel("Forecast median depth (m below ground)")
    ax.set_title("Seasonal groundwater: observed vs forecast")
    ax.legend(loc="best")
    _save(fig, path)


def interval_timeline(predictions: pd.DataFrame, path: Path) -> None:
    stations = sorted(predictions["station_name"].unique())
    n = len(stations)
    ncols = 2 if n > 1 else 1
    nrows = int(np.ceil(n / ncols))
    fig, axes = plt.subplots(nrows, ncols, figsize=(12, 3.2 * nrows), squeeze=False)
    for ax in axes.ravel()[n:]:
        ax.axis("off")
    for ax, station in zip(axes.ravel(), stations):
        g = predictions[predictions["station_name"] == station].sort_values("target_date")
        x = pd.to_datetime(g["target_date"])
        ax.fill_between(x, g["q10"], g["q90"], color="#a8dadc", alpha=0.45,
                        label="q10–q90 (80% nominal)")
        ax.plot(x, g["q50"], marker="o", ms=3, color="#1d3557", label="q50")
        ax.scatter(pd.to_datetime(g["target_date"]), g["target_depth_m"],
                   marker="x", s=35, color="#e76f51", label="Observed")
        ax.set_title(station)
        ax.set_ylabel("Depth (m)")
        ax.tick_params(axis="x", rotation=45)
    axes.ravel()[0].legend(loc="best", fontsize=7)
    fig.suptitle("Seasonal forecast intervals (higher depth = deeper water table)", y=1.01)
    _save(fig, path)


def persistence_comparison(per_station: pd.DataFrame, path: Path) -> None:
    df = per_station.sort_values("n", ascending=False).copy()
    x = np.arange(len(df))
    width = 0.36
    fig, ax = plt.subplots(figsize=(11, 4.8))
    ax.bar(x - width / 2, df["mae_m"], width, label="Model MAE", color="#457b9d")
    ax.bar(x + width / 2, df["persistence_mae_m"], width,
           label="Persistence MAE", color="#e9c46a")
    ax.set_xticks(x)
    ax.set_xticklabels([f"{r.station_name}\n(n={int(r.n)})" for r in df.itertuples()],
                       rotation=30, ha="right")
    ax.set_ylabel("MAE (m)")
    ax.set_title("Median forecast vs persistence by station")
    ax.legend()
    _save(fig, path)


def per_station_errors(per_station: pd.DataFrame, path: Path) -> None:
    df = per_station.sort_values("n", ascending=False).copy()
    x = np.arange(len(df))
    width = 0.36
    fig, ax = plt.subplots(figsize=(11, 4.8))
    ax.bar(x - width / 2, df["rmse_m"], width, label="Model RMSE", color="#2a9d8f")
    ax.bar(x + width / 2, df["persistence_rmse_m"], width,
           label="Persistence RMSE", color="#f4a261")
    ax.set_xticks(x)
    ax.set_xticklabels([f"{r.station_name}\n(n={int(r.n)})" for r in df.itertuples()],
                       rotation=30, ha="right")
    ax.set_ylabel("RMSE (m)")
    ax.set_title("Per-station RMSE: model vs persistence")
    ax.legend()
    _save(fig, path)


def stress_timeline(classified: pd.DataFrame, path: Path) -> None:
    stations = sorted(classified["station_name"].unique())
    n = len(stations)
    ncols = 2 if n > 1 else 1
    nrows = int(np.ceil(n / ncols))
    fig, axes = plt.subplots(nrows, ncols, figsize=(12, 2.8 * nrows), squeeze=False)
    for ax in axes.ravel()[n:]:
        ax.axis("off")
    for ax, station in zip(axes.ravel(), stations):
        g = classified[classified["station_name"] == station].sort_values("origin_date")
        x = pd.to_datetime(g["origin_date"])
        for label in LABEL_ORDER:
            mask = g["forecast_label"] == label
            if mask.any():
                ax.scatter(x[mask], [LABEL_Y[label]] * int(mask.sum()),
                           s=32, color=COLORS[label], label=label, zorder=3)
        # Hysteresis-adjusted labels are shown as short horizontal ticks.
        ax.scatter(x, [LABEL_Y[v] for v in g["forecast_label"]],
                   s=10, color="black", marker="_", zorder=4, label="hysteresis label")
        ax.set_yticks([LABEL_Y[l] for l in LABEL_ORDER])
        ax.set_yticklabels(LABEL_ORDER)
        ax.set_ylim(-0.4, 3.4)
        ax.set_title(station)
        ax.tick_params(axis="x", rotation=45)
    handles, labels = axes.ravel()[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=5, fontsize=8)
    fig.suptitle("Project-defined stress labels (not official CGWB categories)", y=1.02)
    _save(fig, path)


def calibration_plot(raw_cal_coverage: float, adj_cal_coverage: float,
                     test_coverage: float, nominal: float, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(6.0, 4.0))
    names = ["Calibration\n(raw)", "Calibration\n(conformal)", "Test\n(conformal)"]
    values = [raw_cal_coverage, adj_cal_coverage, test_coverage]
    colors = ["#adb5bd", "#457b9d", "#2a9d8f"]
    ax.bar(names, values, color=colors)
    ax.axhline(nominal, color="#e76f51", linestyle="--", label=f"Nominal {nominal:.0%}")
    for i, v in enumerate(values):
        ax.text(i, v + 0.02, f"{v:.1%}" if np.isfinite(v) else "n/a", ha="center")
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("Empirical q10–q90 coverage")
    ax.set_title("Interval coverage: calibration vs held-out test")
    ax.legend(loc="lower right")
    _save(fig, path)
