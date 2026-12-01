"""Project-defined groundwater stress index and classifier evaluation.

These are project rules, not official CGWB stress categories.  Thresholds are
station-and-season specific and are fitted only on observations whose dates are
inside the training period.  Unknown stations, seasons or insufficient history
return ``unknown`` rather than a guessed label.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping

import numpy as np
import pandas as pd

from .config import ClassifierConfig, VALID_SEASONS

LABELS: tuple[str, ...] = ("safe", "watch", "critical", "unknown")
SEVERITY: Mapping[str, int] = {"unknown": -1, "safe": 0, "watch": 1, "critical": 2}


class ClassifierContractError(ValueError):
    """Raised when classifier inputs violate the documented contract."""


@dataclass(frozen=True)
class StressThreshold:
    watch_m: float
    critical_m: float
    n_train: int


@dataclass(frozen=True)
class Classification:
    label: str
    p_watch: float
    p_critical: float
    reason: str
    watch_threshold_m: float | None = None
    critical_threshold_m: float | None = None
    rate_change_m_per_30d: float | None = None
    hysteresis_applied: bool = False


def _safe_quantiles(q10: float, q50: float, q90: float) -> tuple[float, float, float] | None:
    vals = [q10, q50, q90]
    if any(not np.isfinite(v) for v in vals):
        return None
    q10, q50, q90 = sorted(float(v) for v in vals)
    eps = 1e-6
    if q50 - q10 < eps:
        q10 = q50 - eps
    if q90 - q50 < eps:
        q90 = q50 + eps
    return q10, q50, q90


def predictive_cdf(depth: float, q10: float, q50: float, q90: float) -> float:
    """Piecewise-linear approximate CDF through (q10,0.1), (q50,0.5), (q90,0.9).

    The tails are linearly extended and clipped to [0,1].  This is an
    approximation to a predictive distribution, not a claim that the three
    quantiles identify a true parametric distribution.
    """
    q = _safe_quantiles(q10, q50, q90)
    if q is None:
        return float("nan")
    lo, mid, hi = q
    if depth <= lo:
        left = 2.0 * lo - mid
        if mid <= lo:
            return 0.1
        return float(np.clip(0.1 * (depth - left) / (mid - lo), 0.0, 0.1))
    if depth <= mid:
        return float(0.1 + 0.4 * (depth - lo) / (mid - lo))
    if depth <= hi:
        return float(0.5 + 0.4 * (depth - mid) / (hi - mid))
    right = 2.0 * hi - mid
    if hi <= mid:
        return 0.9
    return float(np.clip(0.9 + 0.1 * (depth - hi) / (right - hi), 0.9, 1.0))


@dataclass
class HysteresisState:
    label: str | None = None
    pending: str | None = None
    pending_count: int = 0

    def update(self, new_label: str, promote_steps: int = 1,
               demote_steps: int = 2) -> str:
        if new_label not in SEVERITY:
            raise ClassifierContractError(f"unsupported label: {new_label!r}")
        if new_label == "unknown":
            # Unknown means the threshold/key is unsupported; do not reuse a
            # previous label as if it were a valid current classification.
            self.label = "unknown"
            self.pending = None
            self.pending_count = 0
            return "unknown"
        if self.label is None or self.label == "unknown":
            self.label = new_label
            self.pending = None
            self.pending_count = 0
            return self.label
        if new_label == self.label:
            self.pending = None
            self.pending_count = 0
            return self.label

        old_sev = SEVERITY[self.label]
        new_sev = SEVERITY[new_label]
        required = promote_steps if new_sev > old_sev else demote_steps
        if required <= 1:
            self.label = new_label
            self.pending = None
            self.pending_count = 0
            return self.label
        if self.pending == new_label:
            self.pending_count += 1
        else:
            self.pending = new_label
            self.pending_count = 1
        if self.pending_count >= required:
            self.label = new_label
            self.pending = None
            self.pending_count = 0
        return self.label


@dataclass
class StressClassifier:
    """Station/season threshold classifier with optional hysteresis/modifiers."""

    config: ClassifierConfig = field(default_factory=ClassifierConfig)
    thresholds_: dict[tuple[str, str], StressThreshold] = field(default_factory=dict, init=False)
    training_end_: pd.Timestamp | None = field(default=None, init=False)
    fit_observation_count_: int = 0
    insufficient_groups_: list[dict[str, object]] = field(default_factory=list, init=False)

    def fit(self, training_observations: pd.DataFrame,
            training_end: str | pd.Timestamp | None = None) -> "StressClassifier":
        """Fit thresholds using training-period observations only."""
        self.config.validate()
        required = {"station_id", "season", "depth_to_water_m", "obs_date"}
        missing = sorted(required - set(training_observations.columns))
        if missing:
            raise ClassifierContractError(
                f"training observations missing columns: {missing}"
            )
        df = training_observations.copy()
        df["obs_date"] = pd.to_datetime(df["obs_date"], errors="coerce")
        if df["obs_date"].isna().any():
            raise ClassifierContractError("training observations contain invalid dates")
        if training_end is not None:
            self.training_end_ = pd.Timestamp(training_end)
            df = df[df["obs_date"] <= self.training_end_].copy()
        else:
            self.training_end_ = df["obs_date"].max()
        if df.empty:
            raise ClassifierContractError("no training observations remain after cutoff")
        bad = sorted(set(df["season"].astype(str)) - set(VALID_SEASONS))
        if bad:
            raise ClassifierContractError(f"unsupported seasons in training data: {bad}")
        df["depth_to_water_m"] = pd.to_numeric(df["depth_to_water_m"], errors="coerce")
        if df["depth_to_water_m"].isna().any():
            raise ClassifierContractError("training observations contain missing depths")

        self.thresholds_ = {}
        self.insufficient_groups_ = []
        for (sid, season), group in df.groupby(["station_id", "season"], sort=True):
            n = int(len(group))
            if n < self.config.min_train_observations:
                self.insufficient_groups_.append({
                    "station_id": str(sid), "season": str(season), "n_train": n,
                })
                continue
            watch = float(np.percentile(group["depth_to_water_m"],
                                        self.config.watch_percentile))
            critical = float(np.percentile(group["depth_to_water_m"],
                                           self.config.critical_percentile))
            # Percentiles can tie in very small groups; keep the ordering.
            if critical < watch:
                critical = watch
            self.thresholds_[(str(sid), str(season))] = StressThreshold(
                watch_m=watch, critical_m=critical, n_train=n
            )
        self.fit_observation_count_ = int(len(df))
        return self

    def _classify_raw(self, station_id: str, season: str, q10: float, q50: float,
                      q90: float, depth_now: float, horizon_days: float | None,
                      recharge_class: str | None) -> Classification:
        key = (str(station_id), str(season))
        threshold = self.thresholds_.get(key)
        if threshold is None:
            return Classification(
                label="unknown", p_watch=float("nan"), p_critical=float("nan"),
                reason="no_threshold_for_station_season",
            )
        q = _safe_quantiles(q10, q50, q90)
        if q is None:
            return Classification(
                label="unknown", p_watch=float("nan"), p_critical=float("nan"),
                reason="invalid_quantiles",
                watch_threshold_m=threshold.watch_m,
                critical_threshold_m=threshold.critical_m,
            )
        q10s, q50s, q90s = q
        p_watch = 1.0 - predictive_cdf(threshold.watch_m, q10s, q50s, q90s)
        p_critical = 1.0 - predictive_cdf(threshold.critical_m, q10s, q50s, q90s)
        reasons: list[str] = []
        if p_critical >= self.config.critical_probability:
            label = "critical"
            reasons.append("p_critical>=threshold")
        elif (p_watch >= self.config.watch_probability
              or p_critical >= self.config.watch_if_critical_probability):
            label = "watch"
            reasons.append("p_watch>=threshold_or_p_critical>=watch_floor")
        else:
            label = "safe"
            reasons.append("below_watch_probability")

        rate_change: float | None = None
        if (self.config.max_change_m_per_30d is not None and horizon_days is not None
                and np.isfinite(horizon_days) and horizon_days > 0):
            rate_change = float((q50s - depth_now) / horizon_days * 30.0)
            if rate_change >= self.config.max_change_m_per_30d:
                if label == "safe":
                    label = "watch"
                elif label == "watch":
                    label = "critical"
                reasons.append("rate_of_change_escalation")

        if (self.config.absolute_critical_depth_m is not None
                and q50s >= self.config.absolute_critical_depth_m):
            label = "critical"
            reasons.append("absolute_depth_cap")

        if self.config.recharge_escalation and recharge_class in self.config.recharge_escalation:
            target = self.config.recharge_escalation[recharge_class]
            if SEVERITY.get(target, -1) > SEVERITY[label]:
                label = target
                reasons.append("recharge_modifier")

        return Classification(
            label=label, p_watch=float(p_watch), p_critical=float(p_critical),
            reason=";".join(reasons),
            watch_threshold_m=threshold.watch_m,
            critical_threshold_m=threshold.critical_m,
            rate_change_m_per_30d=rate_change,
        )

    def classify(self, station_id: str, season: str, q10: float, q50: float,
                 q90: float, depth_now: float, horizon_days: float | None = None,
                 recharge_class: str | None = None) -> Classification:
        """Classify one forecast.  Unknown keys return ``unknown``."""
        return self._classify_raw(
            station_id, season, q10, q50, q90, depth_now, horizon_days, recharge_class
        )

    def label_for_depth(self, station_id: str, season: str, depth: float) -> str:
        """Observed/reference label using the same training thresholds."""
        threshold = self.thresholds_.get((str(station_id), str(season)))
        if threshold is None or not np.isfinite(depth):
            return "unknown"
        if depth >= threshold.critical_m:
            return "critical"
        if depth >= threshold.watch_m:
            return "watch"
        return "safe"

    def classify_frame(self, frame: pd.DataFrame, use_hysteresis: bool = True,
                       station_col: str = "station_id",
                       season_col: str = "season",
                       date_col: str = "origin_date") -> pd.DataFrame:
        """Classify a handoff frame, preserving raw and hysteresis labels."""
        required = {station_col, season_col, "q10", "q50", "q90"}
        missing = sorted(required - set(frame.columns))
        if missing:
            raise ClassifierContractError(f"handoff frame missing columns: {missing}")
        if "depth_now" in frame.columns:
            depth_col = "depth_now"
        elif "depth_now_m" in frame.columns:
            depth_col = "depth_now_m"
        else:
            raise ClassifierContractError("handoff frame needs depth_now or depth_now_m")
        out = frame.copy()
        dates: pd.Series | None = None
        if date_col in out.columns:
            out = out.sort_values([station_col, date_col]).reset_index(drop=True)
            dates = pd.to_datetime(out[date_col], errors="coerce")
        else:
            out = out.reset_index(drop=True)
        raws: list[Classification] = []
        finals: list[Classification] = []
        states: dict[str, HysteresisState] = {}
        last_dates: dict[str, pd.Timestamp] = {}
        for position, (_, row) in enumerate(out.iterrows()):
            sid = str(row[station_col])
            season = str(row[season_col])
            horizon = row.get("forecast_horizon_days", row.get("horizon_days", None))
            recharge = row.get("recharge_class", None)
            if pd.isna(recharge):
                recharge = None
            raw = self._classify_raw(
                sid, season, float(row["q10"]), float(row["q50"]), float(row["q90"]),
                float(row[depth_col]),
                float(horizon) if horizon is not None and pd.notna(horizon) else None,
                str(recharge) if recharge is not None else None,
            )
            if use_hysteresis:
                state = states.setdefault(sid, HysteresisState())
                if dates is not None:
                    current_date = dates.iloc[position]
                    if pd.notna(current_date):
                        previous = last_dates.get(sid)
                        max_gap = self.config.hysteresis_max_gap_days
                        if (previous is not None and max_gap is not None
                                and (current_date - previous).days > max_gap):
                            # A long observation gap makes the previous label
                            # stale; do not carry hysteresis across it.
                            state = HysteresisState()
                            states[sid] = state
                        last_dates[sid] = current_date
                final_label = state.update(
                    raw.label, promote_steps=self.config.promote_steps,
                    demote_steps=self.config.demote_steps,
                )
                final = Classification(
                    label=final_label, p_watch=raw.p_watch, p_critical=raw.p_critical,
                    reason=raw.reason + ";hysteresis",
                    watch_threshold_m=raw.watch_threshold_m,
                    critical_threshold_m=raw.critical_threshold_m,
                    rate_change_m_per_30d=raw.rate_change_m_per_30d,
                    hysteresis_applied=(final_label != raw.label),
                )
            else:
                final = raw
            raws.append(raw)
            finals.append(final)
        out["forecast_label_raw"] = [r.label for r in raws]
        out["forecast_label"] = [r.label for r in finals]
        out["p_watch"] = [r.p_watch for r in finals]
        out["p_critical"] = [r.p_critical for r in finals]
        out["classification_reason"] = [r.reason for r in finals]
        out["watch_threshold_m"] = [r.watch_threshold_m for r in finals]
        out["critical_threshold_m"] = [r.critical_threshold_m for r in finals]
        out["rate_change_m_per_30d"] = [r.rate_change_m_per_30d for r in finals]
        out["hysteresis_applied"] = [r.hysteresis_applied for r in finals]
        return out

    def threshold_table(self) -> pd.DataFrame:
        rows = [
            {
                "station_id": sid,
                "season": season,
                "watch_threshold_m": t.watch_m,
                "critical_threshold_m": t.critical_m,
                "n_train": t.n_train,
            }
            for (sid, season), t in sorted(self.thresholds_.items())
        ]
        return pd.DataFrame(rows)


def add_reference_labels(frame: pd.DataFrame, classifier: StressClassifier,
                         station_col: str = "station_id",
                         season_col: str = "target_season") -> pd.DataFrame:
    """Add actual and persistence labels from the same training thresholds."""
    out = frame.copy()
    out["actual_label"] = [
        classifier.label_for_depth(sid, season, depth)
        for sid, season, depth in zip(out[station_col], out[season_col],
                                      out["target_depth_m"])
    ]
    out["persistence_label"] = [
        classifier.label_for_depth(sid, season, depth)
        for sid, season, depth in zip(out[station_col], out[season_col],
                                      out["depth_now_m"])
    ]
    return out


def confusion_matrix(labels_actual: Iterable[str], labels_predicted: Iterable[str]) -> pd.DataFrame:
    return pd.crosstab(
        pd.Series(list(labels_actual), name="actual"),
        pd.Series(list(labels_predicted), name="predicted"),
        dropna=False,
    ).reindex(index=list(LABELS), columns=list(LABELS), fill_value=0)


def _critical_metrics(actual: pd.Series, predicted: pd.Series) -> dict[str, object]:
    a = actual.astype(str)
    p = predicted.astype(str)
    actual_critical = a == "critical"
    predicted_critical = p == "critical"
    tp = int((actual_critical & predicted_critical).sum())
    fp = int((~actual_critical & predicted_critical).sum())
    fn = int((actual_critical & ~predicted_critical).sum())
    caught = int((actual_critical & p.isin(["watch", "critical"])).sum())
    n_actual = int(actual_critical.sum())
    return {
        "n_actual_critical": n_actual,
        "true_positive": tp,
        "false_positive": fp,
        "false_negative": fn,
        "precision": float(tp / (tp + fp)) if tp + fp else float("nan"),
        "recall": float(tp / (tp + fn)) if tp + fn else float("nan"),
        "caught_as_watch_or_critical": caught,
        "share_critical_caught_at_least_watch": (
            float(caught / n_actual) if n_actual else float("nan")
        ),
    }


def classification_metrics(frame: pd.DataFrame) -> dict[str, object]:
    """Confusion matrix and critical-event metrics for forecasts/persistence."""
    required = {
        "actual_label", "forecast_label", "forecast_label_raw",
        "persistence_label", "target_depth_m", "q10", "q90",
    }
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ClassifierContractError(f"evaluation frame missing columns: {missing}")
    known = frame[frame["actual_label"].isin(["safe", "watch", "critical"])].copy()
    actual_critical = known["actual_label"].eq("critical")
    prevalence = float(actual_critical.mean()) if len(known) else float("nan")
    brier = (
        float(np.mean((known["p_critical"].to_numpy(dtype=float)
                       - actual_critical.to_numpy(dtype=float)) ** 2))
        if len(known) and "p_critical" in known.columns else float("nan")
    )
    always_safe = pd.Series("safe", index=known.index)
    result: dict[str, object] = {
        "n_rows": int(len(frame)),
        "n_known_actual": int(len(known)),
        "n_unknown_actual": int(len(frame) - len(known)),
        "critical_prevalence": prevalence,
        "brier_critical": brier,
        "confusion_forecast": confusion_matrix(known["actual_label"],
                                               known["forecast_label"]).to_dict(),
        "confusion_forecast_raw": confusion_matrix(known["actual_label"],
                                                   known["forecast_label_raw"]).to_dict(),
        "confusion_persistence": confusion_matrix(known["actual_label"],
                                                  known["persistence_label"]).to_dict(),
        "forecast_raw": _critical_metrics(known["actual_label"], known["forecast_label_raw"]),
        "forecast_hysteresis": _critical_metrics(known["actual_label"], known["forecast_label"]),
        "persistence": _critical_metrics(known["actual_label"], known["persistence_label"]),
        "always_safe_baseline": _critical_metrics(known["actual_label"], always_safe),
        "interval_contains_actual_critical": float(
            np.mean((known.loc[known["actual_label"] == "critical", "q10"]
                     <= known.loc[known["actual_label"] == "critical", "target_depth_m"])
                    & (known.loc[known["actual_label"] == "critical", "target_depth_m"]
                       <= known.loc[known["actual_label"] == "critical", "q90"]))
        ) if (known["actual_label"] == "critical").any() else float("nan"),
    }
    # Descriptive lead time for correctly flagged critical events only.
    tp = known[(known["actual_label"] == "critical")
               & (known["forecast_label"].isin(["watch", "critical"]))]
    if len(tp) and "forecast_horizon_days" in tp.columns:
        result["lead_time_days_for_caught_critical"] = {
            "n": int(len(tp)),
            "min": float(tp["forecast_horizon_days"].min()),
            "median": float(tp["forecast_horizon_days"].median()),
            "max": float(tp["forecast_horizon_days"].max()),
        }
    else:
        result["lead_time_days_for_caught_critical"] = {"n": 0}
    return result


def per_group_classification(frame: pd.DataFrame, by: str) -> pd.DataFrame:
    """Critical-event metrics by station or target season."""
    if by not in frame.columns:
        raise ClassifierContractError(f"grouping column {by!r} not found")
    rows: list[dict[str, object]] = []
    for key, group in frame.groupby(by, dropna=False, sort=True):
        known = group[group["actual_label"].isin(["safe", "watch", "critical"])]
        m = _critical_metrics(known["actual_label"], known["forecast_label"])
        p = _critical_metrics(known["actual_label"], known["persistence_label"])
        rows.append({
            by: key,
            "n_rows": int(len(group)),
            "n_known_actual": int(len(known)),
            "n_actual_critical": m["n_actual_critical"],
            "forecast_precision": m["precision"],
            "forecast_recall": m["recall"],
            "forecast_caught_share": m["share_critical_caught_at_least_watch"],
            "persistence_precision": p["precision"],
            "persistence_recall": p["recall"],
            "persistence_caught_share": p["share_critical_caught_at_least_watch"],
        })
    return pd.DataFrame(rows)


def threshold_sensitivity(
    training_observations: pd.DataFrame,
    evaluation_frame: pd.DataFrame,
    pairs: Iterable[tuple[float, float]] = ((70, 85), (75, 90), (80, 95)),
    min_train_observations: int = 8,
    training_end: str | pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Refit thresholds on training data for alternative percentile pairs.

    Actual labels are recomputed under each threshold setting, so this is a
    sensitivity analysis rather than a like-for-like comparison of one fixed
    ground truth.
    """
    rows: list[dict[str, object]] = []
    for watch, critical in pairs:
        cfg = ClassifierConfig(
            watch_percentile=float(watch),
            critical_percentile=float(critical),
            min_train_observations=min_train_observations,
        )
        clf = StressClassifier(cfg).fit(training_observations, training_end=training_end)
        frame = evaluation_frame.copy()
        frame = clf.classify_frame(frame, use_hysteresis=False,
                                   season_col="target_season")
        frame = add_reference_labels(frame, clf, season_col="target_season")
        known = frame[frame["actual_label"].isin(["safe", "watch", "critical"])]
        m = _critical_metrics(known["actual_label"], known["forecast_label"])
        p = _critical_metrics(known["actual_label"], known["persistence_label"])
        rows.append({
            "watch_percentile": float(watch),
            "critical_percentile": float(critical),
            "n_threshold_groups": int(len(clf.thresholds_)),
            "n_known_actual": int(len(known)),
            "n_actual_critical": int(m["n_actual_critical"]),
            "forecast_precision": m["precision"],
            "forecast_recall": m["recall"],
            "forecast_caught_share": m["share_critical_caught_at_least_watch"],
            "persistence_precision": p["precision"],
            "persistence_recall": p["recall"],
            "persistence_caught_share": p["share_critical_caught_at_least_watch"],
        })
    return pd.DataFrame(rows)
