#!/usr/bin/env python3
"""
Build the lake-model tables from KSPCB monthly lake PDFs with Population, STP, and Rainfall features.

Steps:
  1. Extract tables from monthly PDFs (training months + test month)
  2. Clean: coordinates, BDL/NA values, month/year, lake_id
  3. Canonicalize lake names and resolve spatial duplicates
  4. Add population within 1 km and 2 km of each lake from WorldPop raster
  5. Add STP spatial drivers (distance to nearest STP, capacity within 3km/5km, count)
  6. Add monthly Rainfall driver from ERA5 / CHIRPS reanalysis
  7. Output lake_training.csv and lake_test.csv

Usage:
  python build_lake_tables.py --train_dir pdfs_train --test_pdf "Bengaluru Lakes July -2026.pdf" \
      --pop_raster ind_ppp_2020_constrained.tif --stp_csv data/stp_master_dataset.csv \
      --rainfall_csv data/lake_monthly_rainfall.csv --out_dir out
"""
import argparse
import concurrent.futures
import difflib
import glob
import os
import re
import sys

import numpy as np
import pandas as pd
import pdfplumber

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

KEY_COLS = {
    "temperature_c": r"^temperat|traetmupree|tetmurpeera",
    "do_mgl": r"^dissolved o2|doi2s|od2is",
    "ph": r"^ph$",
    "conductivity": r"^conductivity|cmoincdrou|cmoicnrdou",
    "bod_mgl": r"^bod|bmog/dl|\(bmog",
    "nitrate_n": r"^nitrate|nimtragt|n\(imtragt",
    "nitrite_n": r"^nitrite",
    "fecal_coliform": r"^fecal coliform|f\(emcappl|f\(e.*coliform",
    "total_coliform": r"^total coliform|t\(omtalpl|t\(o.*coliform",
    "turbidity_ntu": r"^turbidity",
    "cod_mgl": r"^cod",
    "tkn": r"^total kjeldahl|ntiotragle|totalkjeldahl",
    "ammonia_n": r"^ammonic",
    "chloride": r"^chlorides?",
    "tds": r"^total dissolved|tostoalli dds|tostoalli.*dissolved",
    "tss": r"^total suspended|tostoalli dssu|tostoalli.*suspended",
    "total_phosphate": r"^(total )?phosphate",
    "ortho_phosphate": r"^ortho phosphate|ortho\( m|ortho.*phosphate",
}

DETECTION_LIMIT = {
    "do_mgl": 0.3, "nitrite_n": 0.02, "tkn": 1.5, "ammonia_n": 0.4,
    "tss": 10.0, "total_phosphate": 0.2, "ortho_phosphate": 0.05,
}

LAT_RANGE = (12.60, 13.25)
LON_RANGE = (77.25, 77.90)


def clean_header(h):
    return re.sub(r"\s+", " ", str(h or "").replace("\n", " ")).strip().lower()


def clean_text(s):
    return re.sub(r"\s+", " ", str(s or "").replace("\n", " ")).strip()


def to_float_coord(s):
    s = str(s or "").replace('"', "").replace(" ", "").replace("\n", "")
    try:
        return float(s)
    except ValueError:
        return np.nan


def find_col(header, pattern):
    return next((i for i, h in enumerate(header) if re.search(pattern, h)), None)


def parse_fname_month(fname):
    m = re.search(r"(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)", fname.lower())
    if m:
        w = m.group(1)[:3]
        if w in MONTHS:
            return w
    return None


def parse_year(fname):
    m = re.search(r"(20\d\d)", fname)
    if m:
        return int(m.group(1))
    m = re.search(r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*[-_ .]*(\d{2})(?!\d)", fname.lower())
    if m:
        return 2000 + int(m.group(1))
    return np.nan


def is_header_row(cells):
    c_str = " ".join(cells)
    has_use = "use" in c_str and ("class" in c_str or "based" in c_str or "lbaasssed" in c_str)
    has_chem = ("ph" in cells) or any("dissolved" in c or "doi2s" in c or "od2is" in c for c in cells)
    return has_use or (has_chem and ("stn" in c_str or "csotdne" in c_str or "cstodne" in c_str or "monitoring" in c_str or "name" in c_str))


def extract_pdf(path):
    fname = os.path.basename(path)
    def_month = parse_fname_month(fname)
    year = parse_year(fname)
    if np.isnan(year):
        print(f"  WARNING: no year in filename {fname}", file=sys.stderr)

    header, raw_rows = None, []
    with pdfplumber.open(path) as pdf:
        for pno, page in enumerate(pdf.pages):
            tables = page.extract_tables()
            for table in tables:
                for r in table:
                    if not r or not any(r):
                        continue
                    cells = [clean_header(c) for c in r]
                    if header is None and is_header_row(cells):
                        header = cells
                        continue
                    if header is not None and len(r) >= 6:
                        if is_header_row(cells):
                            continue
                        raw_rows.append(r)

    if header is None:
        raise RuntimeError(f"No header row found in {fname}")

    id_is_stn = any("stn" in h or "cstodne" in h or "csotdne" in h for h in header[:3])
    i_month = next((i for i, h in enumerate(header)
                    if "samplingmonth" in re.sub(r"\s", "", h) or "samplin" in h or "smamopnltihng" in h or "sammopnltinhg" in h), None)
    i_name = find_col(header, r"name of monitoring|^location|^station name|monitnoraimnge|name olof")
    if i_name is None and i_month is not None:
        i_name = i_month + 1
    elif i_name is None:
        i_name = 1

    i_lat = find_col(header, r"^latitude")
    i_lon = find_col(header, r"^longitude")
    i_use = find_col(header, r"^use based|usec lbaasssed")

    def get(r, i):
        return clean_text(r[i]) if i is not None and i < len(r) else ""

    out = []
    for r in raw_rows:
        if i_month is not None:
            month_txt = get(r, i_month)[:3].lower()
            if month_txt not in MONTHS:
                month_txt = def_month
        else:
            month_txt = def_month

        lake_name = get(r, i_name)
        if not lake_name or lake_name.lower().startswith("water quality") or "table" in lake_name.lower():
            continue
        first_cell = str(r[0] or "").strip()
        first = int(first_cell) if first_cell.isdigit() else np.nan

        rec = {
            "source_file": fname,
            "year": year,
            "stn_code": first if id_is_stn else np.nan,
            "sl_no": np.nan if id_is_stn else first,
            "month_name": month_txt,
            "lake_name": lake_name,
            "lat": to_float_coord(get(r, i_lat)),
            "lon": to_float_coord(get(r, i_lon)),
            "use_class": get(r, i_use),
        }
        for out_name, pattern in KEY_COLS.items():
            col_idx = find_col(header, pattern)
            rec[out_name + "_raw"] = get(r, col_idx)
        out.append(rec)

    df = pd.DataFrame(out)
    if df.empty:
        raise RuntimeError(f"Header found but no data rows matched in {fname}")
    df["month"] = df["month_name"].map(MONTHS)
    has_coords = "yes" if i_lat is not None else "NO (will be filled from other files)"
    print(f"  {fname}: {len(df)} rows, id column = "
          f"{'STN code' if id_is_stn else 'Sl.No'}, coordinates in PDF: {has_coords}")
    return df


def clean_values(df):
    for col in KEY_COLS:
        raw = df[col + "_raw"].str.upper()
        bdl = raw.eq("BDL")
        vals = pd.to_numeric(df[col + "_raw"], errors="coerce")
        if col in DETECTION_LIMIT:
            vals = vals.where(~bdl, DETECTION_LIMIT[col] / 2)
        df[col] = vals
        df[col + "_bdl"] = bdl
        df = df.drop(columns=[col + "_raw"])
    return df


def name_key(name):
    s = re.sub(r"\(.*?\)", " ", name)
    s = s.split(",")[0]
    return re.sub(r"[^a-z0-9]", "", s.lower())


MERGE_LOG = []


def canonicalize_keys(df, threshold=0.85):
    has = df["lat"].notna() & df["lon"].notna()
    files = df.groupby("lake_key")["source_file"].agg(set).to_dict()
    ref = set(df.loc[has, "lake_key"])
    canon = set(ref)
    mapping = {}
    others = sorted((k for k in files if k not in ref and k), key=lambda k: -len(files[k]))
    for k in others:
        best, best_r = None, 0.0
        for c in canon:
            if files[c] & files[k]:
                continue
            r = difflib.SequenceMatcher(None, k, c).ratio()
            if r > best_r:
                best, best_r = c, r
        if best is not None and best_r >= threshold:
            mapping[k] = best
            files[best] = files[best] | files[k]
            MERGE_LOG.append({"variant": k, "merged_into": best,
                              "similarity": round(best_r, 3), "n_files": len(files[k])})
        else:
            canon.add(k)
    df = df.copy()
    df["lake_key"] = df["lake_key"].map(lambda k: mapping.get(k, k))
    return df


def assign_lake_ids(df):
    df = df.copy()
    df["lake_key"] = df["lake_name"].map(name_key)
    df = canonicalize_keys(df)
    df["lake_id"] = df["lake_key"]
    has = df["lat"].notna() & df["lon"].notna()
    df["coord_source"] = np.where(has, "pdf", "")

    centroids_by_key = {}
    for key, g in df[has].groupby("lake_key"):
        cents, assigned = [], {}
        for idx, row in g.iterrows():
            k = next((i for i, (a, b) in enumerate(cents)
                      if abs(row["lat"] - a) < 0.03 and abs(row["lon"] - b) < 0.03), None)
            if k is None:
                cents.append((row["lat"], row["lon"]))
                k = len(cents) - 1
            assigned[idx] = k
        if len(cents) > 1:
            for idx, k in assigned.items():
                df.at[idx, "lake_id"] = f"{key}_{k + 1}"
        centroids_by_key[key] = cents

    for idx in df.index[~has]:
        key = df.at[idx, "lake_key"]
        cents = centroids_by_key.get(key, [])
        if len(cents) == 1:
            df.at[idx, "lat"], df.at[idx, "lon"] = cents[0]
            df.at[idx, "coord_source"] = "lookup"
        elif len(cents) > 1:
            df.at[idx, "lake_id"] = key + "_ambiguous"
            df.at[idx, "coord_source"] = "ambiguous"
        else:
            df.at[idx, "coord_source"] = "missing"
    return df.drop(columns="lake_key")


def haversine_km(lon1, lat1, lon2, lat2):
    lon1, lat1, lon2, lat2 = map(np.radians, [lon1, lat1, lon2, lat2])
    dlon = lon2 - lon1
    dlat = lat2 - lat1
    a = np.sin(dlat / 2.0) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2.0) ** 2
    c = 2 * np.arcsin(np.sqrt(a))
    return 6367.0 * c


def buffer_population(raster_path, lats, lons, radius_m):
    import rasterio
    from rasterio.windows import Window

    out = []
    with rasterio.open(raster_path) as src:
        nod = src.nodata
        for la, lo in zip(lats, lons):
            if np.isnan(la) or np.isnan(lo):
                out.append(np.nan)
                continue
            dlat = radius_m / 111320.0
            dlon = radius_m / (111320.0 * np.cos(np.radians(la)))
            win = src.window(lo - dlon, la - dlat, lo + dlon, la + dlat)
            win = Window(int(np.floor(win.col_off)), int(np.floor(win.row_off)),
                         int(np.ceil(win.width)) + 1, int(np.ceil(win.height)) + 1)
            arr = src.read(1, window=win, boundless=True, fill_value=nod if nod is not None else 0)
            tr = src.window_transform(win)
            rows, cols = np.indices(arr.shape)
            xs, ys = tr * (cols + 0.5, rows + 0.5)
            dx = (xs - lo) * 111320.0 * np.cos(np.radians(la))
            dy = (ys - la) * 111320.0
            inside = (dx ** 2 + dy ** 2) <= radius_m ** 2
            valid = (arr >= 0) if nod is None else ((arr != nod) & (arr >= 0))
            out.append(float(arr[inside & valid].sum()))
    return out


def add_population(df, raster_path):
    lakes = df.groupby("lake_id")[["lat", "lon"]].median()
    for r in (1000, 2000):
        lakes[f"pop_{r // 1000}km"] = buffer_population(raster_path, lakes["lat"], lakes["lon"], r)
    return df.merge(lakes[["pop_1km", "pop_2km"]], left_on="lake_id", right_index=True, how="left")


def add_stp_features(df, stp_csv):
    if not stp_csv or not os.path.exists(stp_csv):
        print("  Skipping STP features (file not found)")
        for col in ["stp_nearest_dist_km", "stp_nearest_capacity_mld", "stp_capacity_3km", "stp_capacity_5km", "stp_count_5km"]:
            df[col] = np.nan
        return df

    stp_df = pd.read_csv(stp_csv, skiprows=1)
    stps = stp_df[stp_df["record_type"] == "STP_PLANT"].dropna(subset=["latitude", "longitude"]).copy()
    stps["capacity_mld"] = pd.to_numeric(stps["capacity_mld"], errors="coerce").fillna(0)

    lakes = df.groupby("lake_id")[["lat", "lon"]].median()
    features = {}
    for lid, row in lakes.iterrows():
        la, lo = row["lat"], row["lon"]
        if np.isnan(la) or np.isnan(lo):
            features[lid] = {
                "stp_nearest_dist_km": np.nan, "stp_nearest_capacity_mld": np.nan,
                "stp_capacity_3km": 0.0, "stp_capacity_5km": 0.0, "stp_count_5km": 0
            }
            continue
        dists = haversine_km(lo, la, stps["longitude"].values, stps["latitude"].values)
        min_idx = np.argmin(dists)
        features[lid] = {
            "stp_nearest_dist_km": round(float(dists[min_idx]), 2),
            "stp_nearest_capacity_mld": round(float(stps.iloc[min_idx]["capacity_mld"]), 1),
            "stp_capacity_3km": round(float(stps["capacity_mld"][dists <= 3.0].sum()), 1),
            "stp_capacity_5km": round(float(stps["capacity_mld"][dists <= 5.0].sum()), 1),
            "stp_count_5km": int((dists <= 5.0).sum())
        }
    f_df = pd.DataFrame.from_dict(features, orient="index")
    print(f"  Added STP spatial features from {os.path.basename(stp_csv)} ({len(stps)} STPs mapped)")
    return df.merge(f_df, left_on="lake_id", right_index=True, how="left")


def add_rainfall(df, rainfall_csv):
    if not rainfall_csv or not os.path.exists(rainfall_csv):
        print("  Skipping Rainfall features (file not found)")
        df["rainfall_mm"] = np.nan
        return df

    rf = pd.read_csv(rainfall_csv)
    df = df.copy()
    df["grid_lat"] = df["lat"].round(2)
    df["grid_lon"] = df["lon"].round(2)

    merged = df.merge(rf[["grid_lat", "grid_lon", "year", "month", "rainfall_mm"]],
                      on=["grid_lat", "grid_lon", "year", "month"], how="left")

    month_means = rf.groupby(["year", "month"])["rainfall_mm"].mean().to_dict()
    key = list(zip(merged["year"], merged["month"]))
    fallback = pd.Series([month_means.get(k, np.nan) for k in key], index=merged.index)
    merged["rainfall_mm"] = merged["rainfall_mm"].fillna(fallback)
    print(f"  Added monthly Rainfall features from {os.path.basename(rainfall_csv)}")
    return merged.drop(columns=["grid_lat", "grid_lon"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train_dir", required=True)
    ap.add_argument("--test_pdf", required=True)
    ap.add_argument("--pop_raster")
    ap.add_argument("--stp_csv", default="data/stp_master_dataset.csv")
    ap.add_argument("--rainfall_csv", default="data/lake_monthly_rainfall.csv")
    ap.add_argument("--coord_overrides")
    ap.add_argument("--out_dir", default="out")
    a = ap.parse_args()

    if not os.path.isdir(a.train_dir):
        sys.exit(f"--train_dir folder not found: {a.train_dir}")
    if not os.path.isfile(a.test_pdf):
        sys.exit(f"--test_pdf file not found: {a.test_pdf}")
    os.makedirs(a.out_dir, exist_ok=True)

    print("Extracting training PDFs (parallel pool)")
    train_files = sorted(glob.glob(os.path.join(a.train_dir, "*.pdf")))
    if not train_files:
        sys.exit("No PDFs found in --train_dir")

    parts, failed = [], []
    workers = min(os.cpu_count() or 4, 8)
    with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as executor:
        future_to_file = {executor.submit(extract_pdf, f): f for f in train_files}
        for future in concurrent.futures.as_completed(future_to_file):
            f = future_to_file[future]
            try:
                parts.append(future.result())
            except Exception as e:
                failed.append((os.path.basename(f), str(e)))
                print(f"  FAILED: {os.path.basename(f)}: {e}", file=sys.stderr)

    if failed:
        print("\n*** These files were SKIPPED: ***")
        for name, why in failed:
            print(f"  - {name}: {why}")
        print()
    if not parts:
        sys.exit("No training PDFs could be read")

    train = pd.concat(parts, ignore_index=True)
    train["split"] = "train"
    print("\nExtracting test PDF")
    test = extract_pdf(a.test_pdf)
    test["split"] = "test"

    df = pd.concat([train, test], ignore_index=True)
    df = clean_values(df)
    df["date"] = pd.to_datetime(dict(year=df["year"], month=df["month"], day=1), errors="coerce")
    df = assign_lake_ids(df)

    if a.coord_overrides and os.path.exists(a.coord_overrides):
        ov = pd.read_csv(a.coord_overrides).dropna(subset=["lake_id", "lat", "lon"])
        ov = ov.drop_duplicates("lake_id").set_index("lake_id")
        m = df["lake_id"].isin(ov.index) & ~df["lake_id"].str.endswith("_ambiguous")
        df.loc[m, "lat"] = df.loc[m, "lake_id"].map(ov["lat"]).astype(float)
        df.loc[m, "lon"] = df.loc[m, "lake_id"].map(ov["lon"]).astype(float)
        df.loc[m, "coord_source"] = "manual"
        print(f"  manual coordinates applied to {int(m.sum())} rows")

    df["coord_flag"] = ~(df["lat"].between(*LAT_RANGE) & df["lon"].between(*LON_RANGE))

    if a.pop_raster and os.path.exists(a.pop_raster):
        print("Computing buffer population")
        df = add_population(df, a.pop_raster)

    print("Computing STP spatial features")
    df = add_stp_features(df, a.stp_csv)

    print("Integrating monthly Rainfall data")
    df = add_rainfall(df, a.rainfall_csv)

    first = ["split", "date", "year", "month", "stn_code", "lake_id", "lake_name", "lat", "lon",
             "coord_source", "use_class", "coord_flag"]
    driver_cols = ["pop_1km", "pop_2km", "stp_nearest_dist_km", "stp_nearest_capacity_mld",
                   "stp_capacity_3km", "stp_capacity_5km", "stp_count_5km", "rainfall_mm"]
    other_cols = [c for c in df.columns if c not in first and c not in driver_cols]
    df = df[first + driver_cols + other_cols]

    train_out = df[df.split == "train"].drop(columns="split")
    test_out = df[df.split == "test"].drop(columns="split")

    train_out.to_csv(os.path.join(a.out_dir, "lake_training.csv"), index=False)
    test_out.to_csv(os.path.join(a.out_dir, "lake_test.csv"), index=False)

    main_el_data = "MAIN-EL/lake_quality/data"
    if os.path.isdir(main_el_data):
        train_out.to_csv(os.path.join(main_el_data, "lake_training.csv"), index=False)
        test_out.to_csv(os.path.join(main_el_data, "lake_test.csv"), index=False)

    print("\n=== Dataset Build Summary ===")
    print(f"  Training rows: {(df.split == 'train').sum()} | Test rows: {(df.split == 'test').sum()}")
    print(f"  Distinct lake_ids: {df.lake_id.nunique()}")
    print(f"  Training months ({len(sorted(train_out.date.dropna().dt.strftime('%Y-%m').unique()))}): "
          f"{sorted(train_out.date.dropna().dt.strftime('%Y-%m').unique())}")
    print(f"  Years present in training: {train_out.year.value_counts().to_dict()}")
    print(f"  STP nearest distance mean: {train_out.stp_nearest_dist_km.mean():.2f} km")
    print(f"  Rainfall monthly mean: {train_out.rainfall_mm.mean():.1f} mm")

    need = (df[df.coord_source == "missing"].groupby("lake_id")
            .agg(lake_name=("lake_name", "first"), n_rows=("lake_name", "size")).reset_index())
    need["lat"] = ""
    need["lon"] = ""
    need.to_csv(os.path.join(a.out_dir, "coords_needed.csv"), index=False)
    pd.DataFrame(MERGE_LOG, columns=["variant", "merged_into", "similarity", "n_files"]).to_csv(
        os.path.join(a.out_dir, "lake_id_merges.csv"), index=False)


if __name__ == "__main__":
    main()
