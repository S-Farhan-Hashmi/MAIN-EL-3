"""Extend monthly CHIRPS rainfall back to 1981 via NOAA ERDDAP.

The project's existing ``chirps_monthly_2010_2024.csv`` is preserved.  This
script writes a separate, longer series so the original benchmark remains
reproducible.

Source
------
NOAA ERDDAP griddap dataset ``chirps20GlobalMonthlyP05``
https://coastwatch.pfeg.noaa.gov/erddap/griddap/chirps20GlobalMonthlyP05
Coverage verified at runtime (currently 1981-01 to 2025-02), units mm/month.

Each station is sampled at the nearest 0.05-degree CHIRPS grid cell.  ERDDAP
returns the actual grid-cell coordinates in the response; those are recorded so
the shared-cell issue can be audited.
"""

from __future__ import annotations

import argparse
import io
import time
from pathlib import Path

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE = "https://coastwatch.pfeg.noaa.gov/erddap/griddap/chirps20GlobalMonthlyP05"
DEFAULT_START = "1981-01-01"
DEFAULT_END = "2024-12-31"
REQUIRED = {"station_id", "station_name", "lat", "lon"}


def _session() -> requests.Session:
    retry = Retry(
        total=5, connect=5, read=5, backoff_factor=2,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def _request_station(session: requests.Session, lat: float, lon: float,
                     start: str, end: str, timeout: int = 180) -> pd.DataFrame:
    """Request one station in ~10-year chunks.

    A single 44-year request intermittently returns HTTP 503 from ERDDAP, while
    10-year chunks are reliable.
    """
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    chunks: list[pd.DataFrame] = []
    cursor = start_ts
    while cursor <= end_ts:
        chunk_end = min(cursor + pd.DateOffset(years=10) - pd.Timedelta(days=1), end_ts)
        query = (
            f".csv?precip[({cursor.strftime('%Y-%m-%d')}):1:"
            f"({chunk_end.strftime('%Y-%m-%d')})][({lat})][({lon})]"
        )
        response = session.get(BASE + query, timeout=timeout)
        response.raise_for_status()
        text = response.text
        if not text.strip() or "time,latitude,longitude,precip" not in text:
            raise RuntimeError(f"unexpected ERDDAP response: {text[:300]!r}")
        # Row 1 is the units row.
        df = pd.read_csv(io.StringIO(text), skiprows=[1])
        df.columns = [c.strip() for c in df.columns]
        chunks.append(df)
        cursor = chunk_end + pd.Timedelta(days=1)
        time.sleep(0.3)
    out = pd.concat(chunks, ignore_index=True)
    out = out.drop_duplicates(subset=["time"]).sort_values("time").reset_index(drop=True)
    return out


def fetch(start: str, end: str, stations: pd.DataFrame,
          pause: float = 0.5) -> pd.DataFrame:
    session = _session()
    frames: list[pd.DataFrame] = []
    for row in stations.itertuples(index=False):
        print(f"  fetching {row.station_name} ({row.station_id}) ...", flush=True)
        raw = _request_station(session, float(row.lat), float(row.lon), start, end)
        raw["time"] = pd.to_datetime(raw["time"], errors="coerce", utc=True)
        raw["precip"] = pd.to_numeric(raw["precip"], errors="coerce")
        raw["station_id"] = str(row.station_id)
        raw["station_name"] = row.station_name
        raw["lat"] = float(row.lat)
        raw["lon"] = float(row.lon)
        raw["grid_lat"] = pd.to_numeric(raw["latitude"], errors="coerce")
        raw["grid_lon"] = pd.to_numeric(raw["longitude"], errors="coerce")
        raw["year"] = raw["time"].dt.year
        raw["month"] = raw["time"].dt.month
        # ERDDAP may include the first month after the requested end date.
        start_period = pd.Period(start, freq="M")
        end_period = pd.Period(end, freq="M")
        period = pd.PeriodIndex(
            pd.to_datetime(dict(year=raw["year"], month=raw["month"], day=1)),
            freq="M",
        )
        raw = raw[(period >= start_period) & (period <= end_period)].copy()
        # CHIRPS uses -9999 for missing; ERDDAP may also return NaN.
        raw.loc[raw["precip"] <= -9998, "precip"] = float("nan")
        raw.loc[raw["precip"] < 0, "precip"] = float("nan")
        frames.append(raw[[
            "station_id", "station_name", "lat", "lon", "grid_lat", "grid_lon",
            "year", "month", "precip",
        ]])
        time.sleep(pause)
    session.close()
    out = pd.concat(frames, ignore_index=True)
    out["is_valid"] = out["precip"].notna()
    out["is_imputed"] = False
    out["rainfall_mm"] = out["precip"]
    out["source"] = "CHIRPS v2.0 monthly via NOAA ERDDAP (nearest 0.05 deg cell)"
    out["year"] = out["year"].astype(int)
    out["month"] = out["month"].astype(int)
    return out[[
        "station_id", "station_name", "lat", "lon", "grid_lat", "grid_lon",
        "year", "month", "rainfall_mm", "source", "is_imputed", "is_valid",
    ]].sort_values(["station_id", "year", "month"]).reset_index(drop=True)


def validate(df: pd.DataFrame, start_year: int, end_year: int,
             stations: pd.DataFrame) -> None:
    expected_years = end_year - start_year + 1
    expected_rows = len(stations) * expected_years * 12
    if len(df) != expected_rows:
        raise ValueError(f"expected {expected_rows} rows, got {len(df)}")
    if df.duplicated(["station_id", "year", "month"]).any():
        raise ValueError("duplicate station/month rows")
    if set(df["station_id"].astype(str)) != set(stations["station_id"].astype(str)):
        raise ValueError("station coverage mismatch")
    counts = df.groupby("station_id").size()
    if not (counts == expected_years * 12).all():
        raise ValueError(f"incomplete station coverage:\n{counts.to_string()}")
    months = df.groupby(["station_id", "year"])["month"].nunique()
    if not (months == 12).all():
        raise ValueError("some station-years do not have 12 months")
    if (df["rainfall_mm"].dropna() < 0).any():
        raise ValueError("negative rainfall values")
    print(f"  rows={len(df)} stations={df.station_id.nunique()} "
          f"years={df.year.min()}-{df.year.max()} "
          f"missing={df.rainfall_mm.isna().sum()}")


def compare_overlap(new: pd.DataFrame, old_path: Path) -> None:
    if not old_path.exists():
        print("No existing 2010-2024 file to compare.")
        return
    old = pd.read_csv(old_path, dtype={"station_id": str})
    old = old[["station_id", "year", "month", "rainfall_mm"]].rename(
        columns={"rainfall_mm": "old_mm"}
    )
    merged = new.merge(old, on=["station_id", "year", "month"], how="inner")
    if merged.empty:
        print("No overlapping rows to compare.")
        return
    both = merged.dropna(subset=["rainfall_mm", "old_mm"])
    diff = (both["rainfall_mm"] - both["old_mm"]).abs()
    print("\nOverlap with existing file:")
    print(f"  overlapping rows: {len(merged)} (both values: {len(both)})")
    print(f"  max abs difference: {diff.max():.6f} mm")
    print(f"  mean abs difference: {diff.mean():.6f} mm")
    print(f"  correlation: {both['rainfall_mm'].corr(both['old_mm']):.6f}")
    print("  largest differences:")
    print(both.assign(abs_diff=diff).sort_values("abs_diff", ascending=False)
          .head(5)[["station_id", "year", "month", "rainfall_mm", "old_mm", "abs_diff"]]
          .to_string(index=False))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tidy", default="data/processed/groundwater/gw_tidy.csv")
    parser.add_argument("--out",
                        default="data/processed/groundwater/chirps_monthly_1981_2024.csv")
    parser.add_argument("--existing",
                        default="data/processed/groundwater/chirps_monthly_2010_2024.csv")
    parser.add_argument("--start", default=DEFAULT_START)
    parser.add_argument("--end", default=DEFAULT_END)
    args = parser.parse_args()

    tidy = pd.read_csv(args.tidy, dtype={"station_id": str})
    missing = REQUIRED - set(tidy.columns)
    if missing:
        raise ValueError(f"station file missing columns: {sorted(missing)}")
    stations = (tidy[["station_id", "station_name", "lat", "lon"]]
                .drop_duplicates("station_id").reset_index(drop=True))
    if stations.empty:
        raise ValueError("no stations found")
    print(f"Stations: {len(stations)}")
    print(f"Requesting {args.start} to {args.end}")

    new = fetch(args.start, args.end, stations)
    start_year, end_year = int(args.start[:4]), int(args.end[:4])
    validate(new, start_year, end_year, stations)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    new.to_csv(out, index=False)
    print(f"\nWrote {out}")
    compare_overlap(new, Path(args.existing))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
