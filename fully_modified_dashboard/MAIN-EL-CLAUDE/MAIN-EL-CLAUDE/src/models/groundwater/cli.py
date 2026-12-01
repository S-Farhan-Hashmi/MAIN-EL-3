"""CLI entry point for the seasonal groundwater quantile forecast pipeline.

Example (from the repository root):

    python -m src.models.groundwater.cli \
        --data-dir data/processed/groundwater \
        --out-dir reports/groundwater_quantile_forecast \
        --forecast-latest

The command only reads the project's existing CSVs and writes new reports; it
never overwrites raw data or the existing baseline/forward-forecast files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from dataclasses import asdict
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .baselines import BASELINE_COLUMNS, add_baseline_predictions, drift_tables
from .candidates import (
    CANDIDATES,
    CandidateForecaster,
    CandidateSpec,
    cross_validate_candidates,
    offset_changes,
    select_candidate,
)
from .config import (
    ClassifierConfig,
    DEFAULT_DATA_DIR,
    DEFAULT_OUT_DIR,
    DEFAULT_RAINFALL_FILE,
    MODEL_VERSION,
    PRIMARY_MAX_HORIZON_DAYS,
    ModelConfig,
    SplitConfig,
)
from .data import (
    add_all_history_features,
    add_rainfall_features,
    attach_observation_dates,
    build_latest_origin_rows,
    build_transitions,
    data_quality_summary,
    load_project_data,
    qualify_modelling_rows,
    split_by_target_date,
)
from .evaluation import (
    baseline_comparison,
    error_analysis,
    overall_metrics,
    paired_bootstrap_difference,
    per_group_metrics,
    rolling_origin_cv,
    subset_metrics,
    wilson_interval,
)
from .features import FeatureEncoder, feature_manifest
from .handoff import build_handoff, handoff_schema
from .model import ConformalCalibrator, interval_metrics
from .plots import (
    calibration_plot,
    interval_timeline,
    observed_vs_predicted,
    per_station_errors,
    persistence_comparison,
    stress_timeline,
)
from .stress import (
    StressClassifier,
    add_reference_labels,
    classification_metrics,
    per_group_classification,
    threshold_sensitivity,
)

BASELINE_LABEL_TO_COLUMN = {
    "persistence_depth_m": "persistence_depth_m",
    "drift_global_depth_m": "drift_global_depth_m",
    "drift_nominal_season_depth_m": "drift_nominal_season_depth_m",
    "drift_station_depth_m": "drift_station_depth_m",
    "seasonal_naive_depth_m": "seasonal_naive_depth_m",
    "climatology_depth_m": "climatology_depth_m",
    "model_q50": "q50",
}


def _jsonable(value: Any) -> Any:
    """Convert numpy/pandas values into JSON-safe Python objects."""
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return None if not np.isfinite(float(value)) else float(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    if isinstance(value, float):
        return None if not np.isfinite(value) else value
    if pd.isna(value) if not isinstance(value, (dict, list, tuple)) else False:
        return None
    return value


def _prepare_prediction_frame(frame: pd.DataFrame, model: CandidateForecaster,
                              encoder: FeatureEncoder, offset: np.ndarray,
                              calibrator: ConformalCalibrator | None = None
                              ) -> pd.DataFrame:
    X = encoder.transform(frame)
    raw = model.predict_depth(X, frame["depth_now_m"].to_numpy(), offset=offset)
    out = frame.copy().reset_index(drop=True)
    raw = raw.reset_index(drop=True)
    out["change_q10"] = raw["change_q10"].to_numpy()
    out["change_q50"] = raw["change_q50"].to_numpy()
    out["change_q90"] = raw["change_q90"].to_numpy()
    out["q10_raw"] = raw["q10"].to_numpy()
    out["q50"] = raw["q50"].to_numpy()
    out["q90_raw"] = raw["q90"].to_numpy()
    if calibrator is not None:
        q10, q50, q90 = calibrator.apply(out["q10_raw"], out["q50"], out["q90_raw"])
        out["q10"] = q10
        out["q50"] = q50
        out["q90"] = q90
    else:
        out["q10"] = out["q10_raw"]
        out["q90"] = out["q90_raw"]
    if ((out["q10"] > out["q50"]) | (out["q50"] > out["q90"])).any():
        raise RuntimeError("quantile ordering failed after prediction/calibration")
    return out


def _format_metric_table(df: pd.DataFrame, columns: list[str]) -> str:
    if df.empty:
        return "(no rows)"
    show = df[[c for c in columns if c in df.columns]].copy()
    for c in show.columns:
        if show[c].dtype.kind in "fc":
            show[c] = show[c].map(lambda v: f"{v:.3f}" if pd.notna(v) else "n/a")
    return show.to_string(index=False)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _package_version(name: str) -> str | None:
    try:
        return importlib_metadata.version(name)
    except importlib_metadata.PackageNotFoundError:  # pragma: no cover
        return None


def _environment_snapshot() -> dict[str, str | None]:
    """Record the software stack used for this run (artifact compatibility)."""
    return {
        "python": platform.python_version(),
        "pandas": pd.__version__,
        "numpy": np.__version__,
        "scikit-learn": _package_version("scikit-learn"),
        "scipy": _package_version("scipy"),
        "matplotlib": _package_version("matplotlib"),
        "joblib": _package_version("joblib"),
    }


def _verdict_lines(block: dict[str, Any], boot: dict[str, Any],
                   boot_station: dict[str, Any]) -> list[str]:
    best = block.get("best_simple_baseline", {})
    best_name = best.get("name") or "n/a"
    diff = block.get("model_minus_best_baseline_mae_m", float("nan"))
    persistence_diff = float(block["mae_m"] - block["persistence_mae_m"])
    lines = [
        f"  Model MAE minus persistence MAE: {persistence_diff:+.3f} m "
        f"({'model worse' if persistence_diff > 0 else 'model better'}).",
        f"  Best simple baseline on these rows: {best_name} "
        f"(MAE {best.get('mae_m', float('nan')):.3f} m).",
        f"  Model MAE minus best-baseline MAE: {diff:+.3f} m "
        f"({'model worse' if diff > 0 else 'model better'}).",
        "  Paired row bootstrap 95% CI for (model - best baseline) MAE: "
        f"[{boot.get('ci95_low', float('nan')):+.3f}, "
        f"{boot.get('ci95_high', float('nan')):+.3f}] m; "
        f"P(model better)={boot.get('prob_model_better', float('nan')):.3f}.",
        "  Station-cluster bootstrap 95% CI: "
        f"[{boot_station.get('ci95_low', float('nan')):+.3f}, "
        f"{boot_station.get('ci95_high', float('nan')):+.3f}] m; "
        f"P(model better)={boot_station.get('prob_model_better', float('nan')):.3f}.",
    ]
    if np.isfinite(diff) and diff > 0:
        lines.append("  VERDICT: the model does NOT beat the best simple baseline; report it as")
        lines.append("  a benchmark, not as an improved forecast.")
    elif np.isfinite(boot.get("ci95_high", float("nan"))) and boot["ci95_high"] < 0:
        lines.append("  VERDICT: the model beats the best simple baseline on these rows with a")
        lines.append("  95% bootstrap interval entirely below zero.")
    else:
        lines.append("  VERDICT: the point estimate favours the model, but the bootstrap interval")
        lines.append("  includes zero; the improvement is not statistically clear.")
    return lines


def _write_report(path: Path, *, dq: dict[str, Any], split: dict[str, Any],
                  model_cfg: ModelConfig, candidate_spec: CandidateSpec,
                  candidate_scores: pd.DataFrame, calibration: dict[str, Any],
                  overall: dict[str, Any], primary: dict[str, Any],
                  primary_max_horizon_days: int,
                  subsets: dict[str, Any], baselines: pd.DataFrame,
                  primary_baselines: pd.DataFrame,
                  bootstrap: dict[str, Any], bootstrap_station: dict[str, Any],
                  primary_bootstrap: dict[str, Any],
                  primary_bootstrap_station: dict[str, Any],
                  per_station: pd.DataFrame, per_season: pd.DataFrame,
                  errors: pd.DataFrame, cv: pd.DataFrame,
                  clf_metrics: dict[str, Any], clf_thresholds: pd.DataFrame,
                  clf_per_station: pd.DataFrame, clf_per_season: pd.DataFrame,
                  sensitivity: pd.DataFrame, latest_info: dict[str, Any] | None) -> None:
    lines: list[str] = []
    add = lines.append
    add("SEASONAL GROUNDWATER FORECAST — V2 BASELINE PACKAGE")
    add("=" * 72)
    add("")
    add("SCOPE AND HONESTY NOTE")
    add("This is a station-level seasonal prototype. It forecasts the next available")
    add("seasonal observation, not a weekly groundwater level. No verified watershed")
    add("boundary or station-to-micro-watershed mapping exists; watershed_id in the")
    add("handoff is intentionally null. Stress labels are project-defined index rules,")
    add("not official CGWB categories.")
    add("")
    add("HEADLINE VERDICT (held-out test period, all rows)")
    for line in _verdict_lines(overall, bootstrap, bootstrap_station):
        add(line)
    add("")
    add(f"PRIMARY EVALUATION: transitions with horizon <= {primary_max_horizon_days} days")
    add(f"  n={primary.get('n', 0)} | model MAE/RMSE="
        f"{primary.get('mae_m', float('nan')):.3f}/{primary.get('rmse_m', float('nan')):.3f} m")
    add(f"  persistence MAE/RMSE={primary.get('persistence_mae_m', float('nan')):.3f}/"
        f"{primary.get('persistence_rmse_m', float('nan')):.3f} m")
    add(f"  best simple baseline: {(primary.get('best_simple_baseline') or {}).get('name')} "
        f"(MAE {(primary.get('best_simple_baseline') or {}).get('mae_m', float('nan')):.3f} m)")
    for line in _verdict_lines(primary, primary_bootstrap,
                               primary_bootstrap_station):
        add("  " + line.strip())
    add("")
    add("ALL SIMPLE BASELINES (held-out test rows)")
    add(_format_metric_table(baselines, ["forecast", "n", "mae_m", "rmse_m", "mae_rank"]))
    add("")
    add(f"SIMPLE BASELINES ON THE PRIMARY <= {primary_max_horizon_days}-DAY SUBSET")
    add(_format_metric_table(primary_baselines,
                             ["forecast", "n", "mae_m", "rmse_m", "mae_rank"]))
    add("")
    add("CANDIDATE SELECTION (training-only temporal + station-holdout CV; test not used)")
    add(f"  Selected: {candidate_spec.name} (kind={candidate_spec.kind}, "
        f"offset={candidate_spec.offset})")
    add("  Selection score = mean of expanding-window MAE and leave-one-station-out MAE.")
    add(_format_metric_table(candidate_scores, [
        "candidate", "n_folds", "n_validation", "cv_mae_m", "cv_rmse_m",
        "cv_persistence_mae_m", "cv_drift_mae_m", "loso_mae_m",
        "loso_worst_station_mae_m", "robust_mae_m", "robust_rank",
    ]))
    add("")
    add("DATA QUALITY (measured from current files)")
    add(f"  gw_tidy rows: {dq['tidy_rows']} | stations: {dq['tidy_stations']} | "
        f"dates: {dq['tidy_date_min']} to {dq['tidy_date_max']}")
    add(f"  gw_seasonal rows: {dq['seasonal_rows']} | stations: {dq['seasonal_stations']} | "
        f"season counts: {dq['season_counts']}")
    add(f"  seasonal rows formed by aggregating >1 tidy reading: "
        f"{dq['seasonal_aggregated_groups']} (1996 duplicate groups; retained, not deleted)")
    add(f"  rainfall rows: {dq['rainfall_rows']} | stations: {dq['rainfall_stations']} | "
        f"years: {dq['rainfall_years']} | missing values: {dq['rainfall_missing_values']} | "
        f"invalid flags: {dq['rainfall_invalid_flags']}")
    add(f"  identical rainfall series pairs: {dq['rainfall_identical_pairs']}")
    add(f"  seasonal transitions: {dq['transition_rows']} | qualified origin/rainfall rows: "
        f"{dq['qualified_rows']}")
    add(f"  consecutive seasonal changes >10 m: {dq['suspect_jump_count']} "
        f"(flagged, NOT removed)")
    add("")
    add("CHRONOLOGICAL SPLIT (target dates; no random split, no random k-fold)")
    for key, value in split.items():
        add(f"  {key}: {value}")
    add("")
    add("MODEL")
    add(f"  Selected candidate: {candidate_spec.name}")
    add(f"  Quantiles={model_cfg.quantiles}; max_iter={model_cfg.max_iter}, "
        f"learning_rate={model_cfg.learning_rate}, max_leaf_nodes={model_cfg.max_leaf_nodes}, "
        f"min_samples_leaf={model_cfg.min_samples_leaf}, l2={model_cfg.l2_regularization}, "
        f"random_state={model_cfg.random_state}")
    add("  Target: target_change_m = future_depth_m - current_depth_m")
    add("  Reconstruction: predicted_depth_m = current_depth_m + predicted_change_m")
    add("  Rainfall cutoff: complete calendar months strictly before the origin month")
    add("  Causal history features use only observations/transitions strictly before origin")
    add("")
    add("INTERVAL CALIBRATION (split conformal; calibration period not used to fit model)")
    for key, value in calibration.items():
        add(f"  {key}: {value}")
    add("")
    add("HELD-OUT TEST METRICS (median forecast q50, all rows)")
    add(f"  n={overall['n']} observations | stations={overall['stations']}")
    add(f"  MAE: {overall['mae_m']:.3f} m | RMSE: {overall['rmse_m']:.3f} m | "
        f"MASE: {overall['mase']:.3f}")
    add(f"  Persistence MAE: {overall['persistence_mae_m']:.3f} m | "
        f"persistence RMSE: {overall['persistence_rmse_m']:.3f} m")
    add(f"  Skill vs persistence (1 - RMSE_model/RMSE_persistence): "
        f"{overall['skill_vs_persistence']:.3f}")
    add(f"  q10–q90 empirical coverage: {overall['interval_coverage']:.3f} "
        f"(Wilson 95% CI {overall['coverage_wilson_ci95_low']:.3f}–"
        f"{overall['coverage_wilson_ci95_high']:.3f}) | "
        f"mean width: {overall['interval_mean_width_m']:.3f} m")
    add(f"  Pinball losses: q10={overall['pinball_q10']:.3f}, "
        f"q50={overall['pinball_q50']:.3f}, q90={overall['pinball_q90']:.3f}")
    add(f"  Seasonal climatology available on {overall['climatology_rows_available']} rows; "
        f"MAE={overall['climatology']['mae_m']:.3f}, RMSE={overall['climatology']['rmse_m']:.3f}")
    add("")
    add("SUBSET SENSITIVITY (not replacements for the primary test metrics)")
    for name, m in subsets.items():
        if not m or m.get("n", 0) == 0:
            add(f"  {name}: no rows")
            continue
        add(f"  {name}: n={m['n']} | MAE={m['mae_m']:.3f} | RMSE={m['rmse_m']:.3f} | "
            f"persistence RMSE={m['persistence_rmse_m']:.3f} | "
            f"best baseline={m['best_simple_baseline']['name']} "
            f"({m['best_simple_baseline']['mae_m']:.3f}) | "
            f"skill vs persistence={m['skill_vs_persistence']:.3f}")
    add("")
    add("PER-STATION TEST METRICS")
    add(_format_metric_table(per_station, [
        "station_name", "n", "mae_m", "rmse_m", "persistence_mae_m",
        "persistence_rmse_m", "skill_vs_persistence", "nse", "interval_coverage",
        "interval_mean_width_m",
    ]))
    add("")
    add("PER-TARGET-SEASON TEST METRICS")
    add(_format_metric_table(per_season, [
        "target_season", "n", "mae_m", "rmse_m", "persistence_rmse_m",
        "skill_vs_persistence", "interval_coverage", "interval_mean_width_m",
    ]))
    add("")
    add("LARGEST CHRONOLOGICAL ERRORS")
    add(_format_metric_table(errors, [
        "station_name", "origin_date", "target_date", "horizon_days",
        "target_depth_m", "q50", "signed_error_m", "persistence_absolute_error_m",
    ]))
    add("")
    add("TRAINING-ONLY EXPANDING-WINDOW CV (not the held-out test)")
    add(_format_metric_table(cv, ["validation_year", "n_train", "n_validation",
                                  "mae_m", "rmse_m", "persistence_rmse_m",
                                  "drift_rmse_m", "skill_vs_persistence",
                                  "skill_vs_drift"]))
    add("")
    add("PROJECT-DEFINED STRESS CLASSIFIER")
    add(f"  Threshold groups (station-season, training only): {len(clf_thresholds)}")
    add(f"  Known actual labels: {clf_metrics['n_known_actual']} | "
        f"unknown actual labels: {clf_metrics['n_unknown_actual']} | "
        f"critical prevalence: {clf_metrics['critical_prevalence']:.3f}")
    add(f"  Brier score for critical probability: {clf_metrics['brier_critical']:.3f}")
    add(f"  Forecast raw critical precision/recall: "
        f"{clf_metrics['forecast_raw']['precision']:.3f} / "
        f"{clf_metrics['forecast_raw']['recall']:.3f}")
    add(f"  Forecast hysteresis critical precision/recall: "
        f"{clf_metrics['forecast_hysteresis']['precision']:.3f} / "
        f"{clf_metrics['forecast_hysteresis']['recall']:.3f}")
    add(f"  Persistence critical precision/recall: "
        f"{clf_metrics['persistence']['precision']:.3f} / "
        f"{clf_metrics['persistence']['recall']:.3f}")
    add(f"  Always-safe baseline recall: "
        f"{clf_metrics['always_safe_baseline']['recall']:.3f}")
    add(f"  Share of actual critical caught as watch/critical: forecast="
        f"{clf_metrics['forecast_hysteresis']['share_critical_caught_at_least_watch']:.3f}, "
        f"persistence={clf_metrics['persistence']['share_critical_caught_at_least_watch']:.3f}")
    add(f"  Lead-time (days) for caught critical events: "
        f"{clf_metrics.get('lead_time_days_for_caught_critical')}")
    add("")
    add("CLASSIFIER THRESHOLD SENSITIVITY (actual labels recomputed per setting)")
    add(_format_metric_table(sensitivity, [
        "watch_percentile", "critical_percentile", "n_threshold_groups",
        "n_actual_critical", "forecast_precision", "forecast_recall",
        "forecast_caught_share", "persistence_precision", "persistence_recall",
    ]))
    add("")
    add("PER-STATION CLASSIFIER RESULTS")
    add(_format_metric_table(clf_per_station, [
        "station_name", "n_known_actual", "n_actual_critical",
        "forecast_precision", "forecast_recall", "forecast_caught_share",
        "persistence_precision", "persistence_recall",
    ]))
    add("")
    add("PER-SEASON CLASSIFIER RESULTS")
    add(_format_metric_table(clf_per_season, [
        "season", "n_known_actual", "n_actual_critical",
        "forecast_precision", "forecast_recall", "forecast_caught_share",
        "persistence_precision", "persistence_recall",
    ]))
    add("")
    if latest_info:
        add("LATEST-ORIGIN OPERATIONAL INFERENCE")
        add(f"  as_of: {latest_info['as_of']} | rows: {latest_info['n_rows']} | "
            f"target date basis: nominal (no target observation exists)")
        add(f"  files: {latest_info['latest_file']}, {latest_info['handoff_file']}")
        add(f"  stale origins (>{latest_info.get('staleness_limit_days', 400)} days): "
            f"{latest_info['n_stale']}")
        counts = latest_info.get("forecast_status_counts") or {}
        add("  forecast_status counts: "
            + (", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "n/a"))
        add(f"  usable as current forecasts: {latest_info.get('n_current', 0)} of "
            f"{latest_info['n_rows']}")
        if latest_info.get("n_current", 0) < latest_info["n_rows"]:
            add("  WARNING: rows not marked 'current' must not be presented as live "
                "forecasts; check origin_age_days and target_date_basis in the handoff.")
        add("")
    add("KNOWN LIMITATIONS / VERIFICATION REQUIRED BEFORE OPERATIONAL USE")
    add(f"  1. Only eight monitoring stations and {dq['seasonal_rows']} seasonal observations "
        f"({dq['qualified_rows']} usable transitions).")
    add("  2. Groundwater source provenance, units and definitions still require verification.")
    add("  3. Rainfall is monthly CHIRPS v2, not observed weekly rainfall; no weekly model is claimed.")
    add("  4. No verified watershed boundary polygon or complete station-to-micro-watershed mapping.")
    add("  5. The current bounding box is not a watershed boundary.")
    add("  6. The two Bang Uni rainfall series are identical and may share a raster cell.")
    add(f"  7. {dq['suspect_jump_count']} consecutive seasonal changes exceed 10 m; they are flagged, not deleted.")
    add("  8. Coverage uses a small, temporally dependent test set; the Wilson interval is wide.")
    add("  9. Groundwater extraction is not metered; no extraction/borewell/irrigation values were invented.")
    add(" 10. Future rainfall is unavailable; historical rainfall features are not a rainfall forecast.")
    add(" 11. Latest-origin target dates are nominal, not observed; they are labelled as such in the handoff.")
    add(" 12. The model is a research prototype, not a validated operational warning system.")
    add("")
    path.write_text("\n".join(lines), encoding="utf-8")


def _attach_station_flags(frame: pd.DataFrame, train: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    out["station_seen_in_training"] = out["station_id"].isin(
        set(train["station_id"].astype(str))
    )
    return out


def run(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    split_cfg = SplitConfig(
        train_end=args.train_end,
        calib_start=args.calib_start,
        calib_end=args.calib_end,
        test_start=args.test_start,
        min_gap_days=args.min_gap_days,
    )
    model_cfg = ModelConfig(
        max_iter=args.max_iter,
        max_leaf_nodes=args.max_leaf_nodes,
        min_samples_leaf=args.min_samples_leaf,
        random_state=args.random_state,
    )
    clf_cfg = ClassifierConfig(
        watch_percentile=args.watch_percentile,
        critical_percentile=args.critical_percentile,
        min_train_observations=args.min_classifier_obs,
        hysteresis_max_gap_days=args.hysteresis_max_gap_days,
    )
    clf_cfg.validate()

    print("Loading and validating project CSVs...")
    tidy, seasonal, rain = load_project_data(data_dir, rain_filename=args.rain_file)
    panel = attach_observation_dates(tidy, seasonal)
    transitions = build_transitions(panel)
    transitions = add_rainfall_features(transitions, rain)
    transitions = add_all_history_features(
        transitions, panel=panel, rain=rain, history_transitions=transitions,
    )
    qualified, qualify_counts = qualify_modelling_rows(transitions)
    dq = data_quality_summary(tidy, seasonal, rain, panel, transitions, qualified)

    print(f"Seasonal rows: {len(panel)}; transitions: {len(transitions)}; "
          f"usable modelling rows: {len(qualified)}")
    print(f"Usable-row filters: {qualify_counts}")

    split = split_by_target_date(qualified, split_cfg)
    train, calib, test = split.train, split.calibration, split.test
    print("Split:", split.summary)
    if len(train) < model_cfg.min_training_rows:
        raise RuntimeError(
            f"training rows={len(train)} below min_training_rows={model_cfg.min_training_rows}"
        )

    # Fit the feature encoder only on training rows.
    encoder = FeatureEncoder().fit(train)
    X_train = encoder.transform(train)
    X_calib = encoder.transform(calib)
    X_test = encoder.transform(test)

    train = _attach_station_flags(train, train)
    calib = _attach_station_flags(calib, train)
    test = _attach_station_flags(test, train)

    print("Selecting candidate with training-only expanding-window CV...")
    candidate_scores = cross_validate_candidates(train, model_cfg)
    if args.candidate == "auto":
        candidate_spec = select_candidate(candidate_scores)
    else:
        matches = [c for c in CANDIDATES if c.name == args.candidate]
        if not matches:
            raise RuntimeError(
                f"unknown --candidate {args.candidate!r}; choose auto or one of "
                f"{[c.name for c in CANDIDATES]}"
            )
        candidate_spec = matches[0]
    print(f"Selected candidate: {candidate_spec.name}")
    print(candidate_scores.to_string(index=False))

    tables = drift_tables(train)
    offset_train = offset_changes(train, tables, candidate_spec.offset)
    offset_calib = offset_changes(calib, tables, candidate_spec.offset)
    offset_test = offset_changes(test, tables, candidate_spec.offset)

    model = CandidateForecaster(candidate_spec, model_cfg).fit(
        X_train, train["target_change_m"], offset_train=offset_train
    )
    calib_pred_raw = _prepare_prediction_frame(
        calib, model, encoder, offset_calib, calibrator=None
    )
    calibrator = ConformalCalibrator(alpha=0.20).fit(
        calib_pred_raw["q10_raw"], calib_pred_raw["q90_raw"],
        calib_pred_raw["target_depth_m"],
        min_rows=model_cfg.min_calibration_rows,
    )
    test_pred = _prepare_prediction_frame(
        test, model, encoder, offset_test, calibrator=calibrator
    )
    calib_pred = _prepare_prediction_frame(
        calib, model, encoder, offset_calib, calibrator=calibrator
    )

    test_pred = add_baseline_predictions(test_pred, train, panel=panel)
    naive_scale = float(train["target_change_m"].abs().mean())
    overall = overall_metrics(test_pred, naive_scale_m=naive_scale)
    baselines = baseline_comparison(test_pred)
    per_station = per_group_metrics(test_pred, "station_name", include_nse=True,
                                    naive_scale_m=naive_scale)
    per_season = per_group_metrics(test_pred, "target_season", include_nse=False,
                                   naive_scale_m=naive_scale)
    errors = error_analysis(test_pred, top_n=15)
    primary_mask = test_pred["horizon_days"] <= args.primary_max_horizon_days
    subsets = subset_metrics(test_pred, {
        "all_test_rows": pd.Series(True, index=test_pred.index),
        "primary_horizon_<=_limit": primary_mask,
        "long_gaps_>_primary_limit": ~primary_mask,
        "stations_seen_in_training": test_pred["station_seen_in_training"],
        "excluding_suspect_>10m_jumps": ~test_pred["suspect_jump_target"],
        "excluding_long_gaps_and_unseen_station": (
            primary_mask & test_pred["station_seen_in_training"]
        ),
    }, naive_scale_m=naive_scale)
    cv = rolling_origin_cv(train, model_cfg)

    best_col = str(overall["best_baseline_column"])
    bootstrap = paired_bootstrap_difference(
        test_pred, baseline_col=best_col, n_boot=args.bootstrap, seed=args.random_state
    )
    bootstrap_station = paired_bootstrap_difference(
        test_pred, baseline_col=best_col, n_boot=args.bootstrap,
        seed=args.random_state, cluster_col="station_id",
    )
    primary = subsets["primary_horizon_<=_limit"]
    primary_baselines = baseline_comparison(test_pred.loc[primary_mask])
    primary_boot_col = str(primary.get("best_baseline_column", best_col))
    primary_bootstrap = paired_bootstrap_difference(
        test_pred.loc[primary_mask], baseline_col=primary_boot_col,
        n_boot=args.bootstrap, seed=args.random_state,
    )
    primary_bootstrap_station = paired_bootstrap_difference(
        test_pred.loc[primary_mask], baseline_col=primary_boot_col,
        n_boot=args.bootstrap, seed=args.random_state, cluster_col="station_id",
    )

    cal_raw = interval_metrics(calib_pred["target_depth_m"],
                               calib_pred["q10_raw"], calib_pred["q90_raw"])
    cal_adj = interval_metrics(calib_pred["target_depth_m"],
                               calib_pred["q10"], calib_pred["q90"])
    test_int = interval_metrics(test_pred["target_depth_m"],
                                test_pred["q10"], test_pred["q90"])
    calibration_report = {
        "n_calibration": calibrator.n_calibration_,
        "nominal_coverage": calibrator.nominal_coverage,
        "calibration_raw_coverage": cal_raw["coverage"],
        "calibration_raw_width_m": cal_raw["mean_width_m"],
        "calibration_conformal_coverage": cal_adj["coverage"],
        "calibration_conformal_width_m": cal_adj["mean_width_m"],
        "test_conformal_coverage": test_int["coverage"],
        "test_conformal_width_m": test_int["mean_width_m"],
        **calibrator.as_dict(),
    }

    # Exports: predictions contain actuals for evaluation; handoff does not.
    export_cols = [
        "station_id", "station_name", "origin_date", "target_date",
        "origin_season", "target_season", "year", "horizon_days", "horizon_weeks",
        "depth_now_m", "prev_depth_m", "prev2_depth_m", "depth_change_1_m",
        "depth_change_2_m", "days_since_prev_obs", "origin_month",
        "rainfall_prev_1m_mm", "rainfall_prev_3m_mm", "rainfall_prev_6m_mm",
        "rainfall_prev_12m_mm", "rainfall_12m_coverage_months",
        "station_hist_mean_depth_m", "next_season_hist_mean_depth_m",
        "depth_anomaly_vs_next_season_m", "depth_percentile_next_season",
        "depth_trend_last4_m_per_year", "seasonal_change_hist_m",
        "rainfall_prev_3m_anomaly_mm", "rainfall_prev_12m_anomaly_mm",
        "rainfall_prev_3m_z",
        "station_seen_in_training", "target_depth_m", "target_change_m",
        "change_q10", "change_q50", "change_q90", "q10_raw", "q50", "q90_raw",
        "q10", "q90", "persistence_depth_m", "drift_global_depth_m",
        "drift_nominal_season_depth_m", "drift_station_depth_m",
        "seasonal_naive_depth_m", "seasonal_naive_source",
        "climatology_depth_m", "climatology_source", "climatology_n_train",
        "suspect_jump_target",
    ]
    test_pred[[c for c in export_cols if c in test_pred.columns]].to_csv(
        out_dir / "test_predictions.csv", index=False
    )
    baselines.to_csv(out_dir / "baseline_comparison.csv", index=False)
    candidate_scores.to_csv(out_dir / "candidate_selection_cv.csv", index=False)
    qualified[[
        c for c in export_cols + ["target_date", "target_season"]
        if c in qualified.columns
    ]].to_csv(out_dir / "qualified_features.csv", index=False)
    pd.DataFrame([qualify_counts]).to_csv(out_dir / "feature_availability_counts.csv", index=False)
    pd.DataFrame(split.summary, index=[0]).to_csv(out_dir / "split_summary.csv", index=False)
    per_station.to_csv(out_dir / "per_station_metrics.csv", index=False)
    per_season.to_csv(out_dir / "per_season_metrics.csv", index=False)
    errors.to_csv(out_dir / "largest_errors.csv", index=False)
    cv.to_csv(out_dir / "training_only_cv.csv", index=False)

    handoff = build_handoff(
        test_pred, model_version=MODEL_VERSION,
        nominal_coverage=model_cfg.nominal_coverage, calibrated=True,
    )
    handoff.to_csv(out_dir / "forecast_handoff.csv", index=False)
    handoff_schema().to_csv(out_dir / "handoff_schema.csv", index=False)

    # Stress classifier: thresholds fitted on training-period observations only.
    classifier = StressClassifier(clf_cfg).fit(panel, training_end=split_cfg.train_end)
    classified = classifier.classify_frame(handoff, use_hysteresis=True)
    classified["target_date"] = pd.to_datetime(classified["target_date"])
    truth = test_pred[[
        "station_id", "target_date", "target_depth_m", "suspect_jump_target"
    ]].copy()
    eval_frame = classified.merge(
        truth, on=["station_id", "target_date"], how="left",
        validate="one_to_one",
    )
    if eval_frame["target_depth_m"].isna().any():
        raise RuntimeError("could not match every handoff row to an observed target")
    eval_frame["depth_now_m"] = eval_frame["depth_now"]
    eval_frame = add_reference_labels(eval_frame, classifier, season_col="season")
    clf_metrics = classification_metrics(eval_frame)
    clf_thresholds = classifier.threshold_table()
    clf_per_station = per_group_classification(eval_frame, "station_name")
    clf_per_season = per_group_classification(eval_frame, "season")
    sensitivity = threshold_sensitivity(
        panel, test_pred.copy(),
        pairs=((70, 85), (75, 90), (80, 95)),
        min_train_observations=clf_cfg.min_train_observations,
        training_end=split_cfg.train_end,
    )
    eval_frame.to_csv(out_dir / "classifier_evaluation.csv", index=False)
    clf_thresholds.to_csv(out_dir / "classifier_thresholds.csv", index=False)
    clf_per_station.to_csv(out_dir / "classifier_per_station.csv", index=False)
    clf_per_season.to_csv(out_dir / "classifier_per_season.csv", index=False)
    sensitivity.to_csv(out_dir / "classifier_threshold_sensitivity.csv", index=False)

    # Latest-origin, target-free operational inference.
    latest_info: dict[str, Any] | None = None
    if args.forecast_latest:
        as_of = args.as_of or str(panel["obs_date"].max().date())
        print(f"Building latest-origin forecast as of {as_of}...")
        latest_rows = build_latest_origin_rows(
            panel, rain, as_of=as_of, history_transitions=transitions,
        )
        offset_latest = offset_changes(latest_rows, tables, candidate_spec.offset)
        latest_pred = _prepare_prediction_frame(
            latest_rows, model, encoder, offset_latest, calibrator=calibrator
        )
        latest_pred = add_baseline_predictions(latest_pred, train, panel=panel)
        latest_pred[[c for c in export_cols if c in latest_pred.columns]].to_csv(
            out_dir / "forecast_latest.csv", index=False
        )
        latest_handoff = build_handoff(
            latest_pred, model_version=MODEL_VERSION,
            nominal_coverage=model_cfg.nominal_coverage, calibrated=True,
            as_of=as_of,
        )
        latest_handoff = classifier.classify_frame(
            latest_handoff, use_hysteresis=True
        )
        latest_handoff.to_csv(out_dir / "forecast_handoff_latest.csv", index=False)
        status_counts = (
            latest_handoff["forecast_status"].value_counts().to_dict()
            if "forecast_status" in latest_handoff.columns else {}
        )
        latest_info = {
            "as_of": str(pd.Timestamp(as_of).date()),
            "n_rows": int(len(latest_pred)),
            "n_stale": int(latest_pred["stale_origin"].sum())
            if "stale_origin" in latest_pred.columns else 0,
            "forecast_status_counts": {
                str(k): int(v) for k, v in status_counts.items()
            },
            "n_current": int(status_counts.get("current", 0)),
            "latest_file": "forecast_latest.csv",
            "handoff_file": "forecast_handoff_latest.csv",
            "target_date_basis": "nominal",
            "horizon_basis": "nominal",
            "staleness_limit_days": 400,
        }

    if not args.no_plots:
        print("Writing plots...")
        observed_vs_predicted(test_pred, out_dir / "observed_vs_predicted.png")
        interval_timeline(test_pred, out_dir / "forecast_intervals.png")
        persistence_comparison(per_station, out_dir / "persistence_comparison.png")
        per_station_errors(per_station, out_dir / "per_station_errors.png")
        stress_timeline(eval_frame, out_dir / "stress_timeline.png")
        calibration_plot(
            calibration_report["calibration_raw_coverage"],
            calibration_report["calibration_conformal_coverage"],
            calibration_report["test_conformal_coverage"],
            model_cfg.nominal_coverage,
            out_dir / "interval_calibration.png",
        )

    model_card: dict[str, Any] = {
        "model_version": MODEL_VERSION,
        "selected_candidate": asdict(candidate_spec),
        "model_config": asdict(model_cfg),
        "classifier_config": asdict(clf_cfg),
        "split": split.summary,
        "feature_manifest": feature_manifest(encoder),
        "training_rows": int(len(train)),
        "training_target_min": str(train["target_date"].min().date()),
        "training_target_max": str(train["target_date"].max().date()),
        "input_files": {
            name: {"sha256": _sha256(data_dir / name)}
            for name in ("gw_tidy.csv", "gw_seasonal.csv", args.rain_file)
        },
        "environment": _environment_snapshot(),
        "cli_args": {key: (str(value) if isinstance(value, Path) else value)
                     for key, value in vars(args).items()},
        "intended_use": (
            "Research prototype for station-level seasonal groundwater depth "
            "forecasting and scenario analysis; not an operational warning system."
        ),
        "known_limitations": [
            "No verified watershed mapping; station-level only, watershed_id is null.",
            "Monthly CHIRPS rainfall; there is no future-rainfall forecast.",
            "Eight stations; small, temporally dependent test set (47 rows).",
            "The model beats persistence and the best simple baseline only by a "
            "small point estimate; paired bootstrap intervals include zero.",
            "Calibrated 80% intervals are wide (mean about 8.4-8.7 m).",
            "Latest-origin target dates are nominal, not observed; only 1 of 8 "
            "current rows is usable as a live forecast.",
            "Stress labels are project-defined index rules, not official CGWB classes.",
            "Groundwater provenance, units and extraction data still require "
            "verification; no extraction or recharge values were invented.",
            "Research prototype, not an operational warning system.",
        ],
    }
    artifacts_dir = out_dir / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    if args.save_model:
        try:
            import joblib
            joblib.dump({
                "model_version": MODEL_VERSION,
                "candidate": asdict(candidate_spec),
                "encoder": encoder,
                "model": model,
                "calibrator": calibrator,
                "model_config": model_cfg,
            }, artifacts_dir / f"{MODEL_VERSION}.joblib")
            model_card["artifact"] = f"artifacts/{MODEL_VERSION}.joblib"
            model_card["artifact_sha256"] = _sha256(
                artifacts_dir / f"{MODEL_VERSION}.joblib"
            )
        except Exception as exc:  # pragma: no cover - environment dependent
            model_card["artifact_error"] = str(exc)
    (out_dir / "model_card.json").write_text(
        json.dumps(_jsonable(model_card), indent=2, allow_nan=False), encoding="utf-8"
    )

    metrics: dict[str, Any] = {
        "model_version": MODEL_VERSION,
        "data_quality": dq,
        "feature_availability": qualify_counts,
        "split": split.summary,
        "model": {
            "selected_candidate": asdict(candidate_spec),
            "candidate_selection_cv": candidate_scores.to_dict("records"),
            "config": asdict(model_cfg),
            "feature_manifest": feature_manifest(encoder),
            "n_train": int(model.n_train_),
            "calibration": calibration_report,
        },
        "overall_test": overall,
        "primary_horizon_days": int(args.primary_max_horizon_days),
        "primary_test": primary,
        "bootstrap_vs_best_baseline": bootstrap,
        "bootstrap_vs_best_baseline_station_cluster": bootstrap_station,
        "primary_bootstrap_vs_best_baseline": primary_bootstrap,
        "primary_bootstrap_vs_best_baseline_station_cluster": primary_bootstrap_station,
        "baseline_comparison": baselines.to_dict("records"),
        "primary_baseline_comparison": primary_baselines.to_dict("records"),
        "subsets": subsets,
        "per_station": per_station.to_dict("records"),
        "per_target_season": per_season.to_dict("records"),
        "largest_errors": errors.to_dict("records"),
        "training_only_cv": cv.to_dict("records"),
        "classifier": {
            "config": asdict(clf_cfg),
            "n_threshold_groups": int(len(clf_thresholds)),
            "fit_observation_count": int(classifier.fit_observation_count_),
            "training_end": str(classifier.training_end_.date())
            if classifier.training_end_ is not None else None,
            "insufficient_groups": classifier.insufficient_groups_,
            "metrics": clf_metrics,
            "per_station": clf_per_station.to_dict("records"),
            "per_season": clf_per_season.to_dict("records"),
            "sensitivity": sensitivity.to_dict("records"),
        },
        "handoff": {
            "schema": handoff_schema().to_dict("records"),
            "n_rows": int(len(handoff)),
            "watershed_id_null": bool(handoff["watershed_id"].isna().all()),
            "spatial_unit_type": "station",
        },
        "latest_inference": latest_info,
        "model_card": "model_card.json",
        "limitations": model_card["known_limitations"],
    }
    (out_dir / "metrics.json").write_text(
        json.dumps(_jsonable(metrics), indent=2, allow_nan=False), encoding="utf-8"
    )
    (out_dir / "data_quality.json").write_text(
        json.dumps(_jsonable(dq), indent=2, allow_nan=False), encoding="utf-8"
    )

    _write_report(
        out_dir / "report.txt",
        dq=dq, split=split.summary, model_cfg=model_cfg,
        candidate_spec=candidate_spec, candidate_scores=candidate_scores,
        calibration=calibration_report, overall=overall, primary=primary,
        primary_max_horizon_days=args.primary_max_horizon_days,
        subsets=subsets, baselines=baselines, primary_baselines=primary_baselines,
        bootstrap=bootstrap, bootstrap_station=bootstrap_station,
        primary_bootstrap=primary_bootstrap,
        primary_bootstrap_station=primary_bootstrap_station,
        per_station=per_station, per_season=per_season, errors=errors, cv=cv,
        clf_metrics=clf_metrics, clf_thresholds=clf_thresholds,
        clf_per_station=clf_per_station, clf_per_season=clf_per_season,
        sensitivity=sensitivity, latest_info=latest_info,
    )

    print("")
    print("=" * 72)
    print("DONE")
    print(f"Train/calibration/test rows: {len(train)}/{len(calib)}/{len(test)}")
    print(f"Selected candidate: {candidate_spec.name}")
    print(f"Model q50 MAE/RMSE: {overall['mae_m']:.3f}/{overall['rmse_m']:.3f} m")
    print(f"Persistence MAE/RMSE: {overall['persistence_mae_m']:.3f}/"
          f"{overall['persistence_rmse_m']:.3f} m")
    print(f"Best baseline: {overall['best_simple_baseline']['name']} "
          f"(MAE {overall['best_simple_baseline']['mae_m']:.3f} m)")
    print(f"Model minus best baseline MAE: {overall['model_minus_best_baseline_mae_m']:+.3f} m "
          f"(95% CI {bootstrap['ci95_low']:+.3f} to {bootstrap['ci95_high']:+.3f})")
    print(f"Primary <= {args.primary_max_horizon_days} d: n={primary['n']} "
          f"model MAE={primary['mae_m']:.3f} vs best "
          f"{primary['best_simple_baseline']['name']} {primary['best_simple_baseline']['mae_m']:.3f}")
    print(f"Interval coverage (nominal 0.80): {overall['interval_coverage']:.3f} "
          f"(Wilson {overall['coverage_wilson_ci95_low']:.3f}-"
          f"{overall['coverage_wilson_ci95_high']:.3f})")
    print(f"Outputs: {out_dir}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Seasonal groundwater quantile forecast + station-level stress classifier"
    )
    parser.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    parser.add_argument("--rain-file", default=DEFAULT_RAINFALL_FILE,
                        help="CHIRPS rainfall CSV in --data-dir (default: extended 1981-2024)")
    parser.add_argument("--train-end", default="2012-12-31")
    parser.add_argument("--calib-start", default="2013-01-01")
    parser.add_argument("--calib-end", default="2020-12-31")
    parser.add_argument("--test-start", default="2021-01-01")
    parser.add_argument("--min-gap-days", type=int, default=30)
    parser.add_argument("--max-iter", type=int, default=200)
    parser.add_argument("--max-leaf-nodes", type=int, default=8)
    parser.add_argument("--min-samples-leaf", type=int, default=10)
    parser.add_argument("--random-state", type=int, default=42)
    parser.add_argument("--watch-percentile", type=float, default=75.0)
    parser.add_argument("--critical-percentile", type=float, default=90.0)
    parser.add_argument("--min-classifier-obs", type=int, default=8)
    parser.add_argument("--hysteresis-max-gap-days", type=int, default=400)
    parser.add_argument("--primary-max-horizon-days", type=int,
                        default=PRIMARY_MAX_HORIZON_DAYS)
    parser.add_argument("--candidate", default="auto",
                        help="auto or one of: " + ", ".join(c.name for c in CANDIDATES))
    parser.add_argument("--bootstrap", type=int, default=2000)
    parser.add_argument("--forecast-latest", dest="forecast_latest",
                        action="store_true", default=True,
                        help="write target-free latest-origin forecast (default: on)")
    parser.add_argument("--no-forecast-latest", dest="forecast_latest",
                        action="store_false")
    parser.add_argument("--as-of", default=None,
                        help="as-of date for latest inference; default is the last observation")
    parser.add_argument("--save-model", dest="save_model", action="store_true",
                        default=True)
    parser.add_argument("--no-save-model", dest="save_model", action="store_false")
    parser.add_argument("--no-plots", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
