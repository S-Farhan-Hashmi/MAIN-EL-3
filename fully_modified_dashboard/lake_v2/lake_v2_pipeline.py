"""Reproducible lake BOD research baseline; never modifies the original inputs.

Forecasts use only observations through the preceding calendar month. Separate
known-lake temporal forecasting, spatial generalization and long-gap estimates.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor, HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge, LogisticRegression
from sklearn.metrics import (mean_absolute_error, mean_squared_error, r2_score,
                             f1_score, precision_score, recall_score, accuracy_score,
                             average_precision_score, brier_score_loss)
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parent
THRESHOLD = 10.0  # Project-defined BOD threshold, not a regulatory declaration.
CUT = pd.Timestamp("2025-07-01")
FINAL_DATE = pd.Timestamp("2026-07-01")
CHEM = ["log_cod_mgl", "do_mgl", "ph", "log_nitrate_n", "temperature_c", "log_conductivity"]
FEATURES = ["lag_bod", "hist_log_mean", "recent_log_mean", "recent_log_median", "hist_std",
            "hist_count", "recent_count", "hist_polluted_share", "recent_polluted_share",
            "lag2_bod", "lag3_bod", "lag_change", "seasonal_log_mean", "seasonal_count",
            "target_month_sin", "target_month_cos", "lag_rainfall", "lat", "lon"] + ["lag_"+c for c in CHEM]
HISTORY_BASELINES = ["persistence", "historical_mean", "recent_mean", "seasonal_shrink"]
REG_NAMES = HISTORY_BASELINES + ["ridge_residual", "hgb_residual"]
CLS_NAMES = ["persistence", "historical_share", "recent_share", "logistic", "hgb"]
COLD_NAMES = ["global_mean", "spatial_neighbor", "ridge", "hgb"]
STATIC = ["lat", "lon", "month_sin", "month_cos"]


def key(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def distance_km(lat1, lon1, lat2, lon2):
    a, b = np.radians([lat1, lat2])
    c = np.sin((b-a)/2)**2 + np.cos(a)*np.cos(b)*np.sin(np.radians(lon2-lon1)/2)**2
    return float(6371 * 2 * np.arcsin(np.sqrt(np.clip(c, 0, 1))))


def read_clean(path):
    d = pd.read_csv(path, parse_dates=["date"])
    assert not d.duplicated(["lake_id", "date"]).any(), f"duplicate lake-months: {path}"
    for col in CHEM:
        raw = col.removeprefix("log_")
        flag = raw + "_was_missing"
        if flag in d and col in d:
            d.loc[d[flag].eq(1), col] = np.nan
    d["bod_mgl"] = pd.to_numeric(d.bod_mgl, errors="coerce")
    d = d[d.bod_mgl.gt(0)].copy()
    d["log_bod_mgl"] = np.log10(d.bod_mgl)
    d["source"] = "original_cleaned"
    return d


def collect_history(train, external):
    """Conservative exact-name + <= 1 km coordinate join, no fuzzy invention."""
    coords = train.groupby("lake_id")[["lat", "lon"]].median()
    accepted, rejected, files = [], [], []
    for path in sorted(external.glob("*.csv")):
        d = pd.read_csv(path)
        record = {"file": path.name, "rows": len(d), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        if "Station" not in d:
            loc = d.get("DistrictName", pd.Series(dtype=str)).astype(str)
            record["local_district_rows"] = int(loc.str.contains("Bangalore|Bengaluru|Ramanagara", case=False).sum())
            record["use"] = "not merged: no verified Bengaluru station matches/coordinates"
            files.append(record)
            continue
        date = pd.to_datetime(d["Data Acquisition Time"], dayfirst=True, errors="coerce")
        record.update(date_min=str(date.min()), date_max=str(date.max()))
        local = d.District.astype(str).str.contains("Bangalore|Bengaluru|Ramanagara", case=False)
        record["local_district_rows"] = int(local.sum())
        for ix, row in d[local].iterrows():
            sid = key(row.Station)
            dt = date.loc[ix]
            bod = pd.to_numeric(row["Biochemical Oxygen Demand (mg/L)"], errors="coerce")
            why = None
            dist = None
            if sid not in coords.index:
                why = "no exact normalized lake match"
            elif pd.isna(dt) or dt >= train.date.min():
                why = "missing date or not strictly before original training period"
            elif pd.isna(bod) or bod <= 0:
                why = "missing/nonpositive BOD"
            else:
                la, lo = pd.to_numeric(row.Latitude, errors="coerce"), pd.to_numeric(row.Longitude, errors="coerce")
                ref = coords.loc[sid]
                if pd.isna(la) or pd.isna(lo):
                    why = "missing coordinates"
                else:
                    dist = distance_km(la, lo, ref.lat, ref.lon)
                    if dist > 1.0:
                        why = "coordinates differ by more than 1 km"
            audit = {"file": path.name, "station": row.Station, "lake_id": sid,
                     "sample_date": str(dt), "distance_km": dist, "BOD_mg_L": bod}
            if why:
                rejected.append(dict(audit, reason=why))
                continue
            cod = pd.to_numeric(row["Chemical Oxygen Demand (mg/L)"], errors="coerce")
            accepted.append(dict(audit, date=dt.to_period("M").to_timestamp(), bod_mgl=float(bod),
                                 log_cod_mgl=np.log10(cod) if pd.notna(cod) and cod>0 else np.nan,
                                 lat=float(ref.lat), lon=float(ref.lon)))
        files.append(record)
    a = pd.DataFrame(accepted)
    if a.empty:
        return pd.DataFrame(columns=train.columns), a, pd.DataFrame(rejected), files
    # Multiple samples in a single month are not extra monthly targets.
    h = a.groupby(["lake_id", "date"], as_index=False).agg(
        bod_mgl=("bod_mgl", "median"), log_cod_mgl=("log_cod_mgl", "median"),
        lat=("lat", "median"), lon=("lon", "median"), sample_count=("bod_mgl", "size"))
    h["log_bod_mgl"] = np.log10(h.bod_mgl)
    h["source"] = "CPCB_historical"
    return h, a, pd.DataFrame(rejected), files


def features(history, target_date):
    """history is restricted by issue date; target_date only supplies season."""
    if history.empty:
        raise ValueError("history required")
    origin = target_date - pd.offsets.MonthBegin(1)
    assert history.date.max() <= origin
    last = history.iloc[-1]
    recent = history[history.date >= origin - pd.DateOffset(months=5)]
    if recent.empty:
        recent = history.tail(3)
    seasonal = history[history.date.dt.month.eq(target_date.month)]
    month = history.set_index("date").log_bod_mgl
    lags = [month.get(origin - pd.DateOffset(months=i), np.nan) for i in range(3)]
    f = {"lag_bod": lags[0], "hist_log_mean": history.log_bod_mgl.mean(),
         "recent_log_mean": recent.log_bod_mgl.mean(), "recent_log_median": recent.log_bod_mgl.median(),
         "hist_std": history.log_bod_mgl.std(ddof=0), "hist_count": len(history), "recent_count": len(recent),
         "hist_polluted_share": history.bod_mgl.ge(THRESHOLD).mean(),
         "recent_polluted_share": recent.bod_mgl.ge(THRESHOLD).mean(),
         "lag2_bod": lags[1], "lag3_bod": lags[2], "lag_change": lags[0]-lags[1],
         "seasonal_log_mean": seasonal.log_bod_mgl.mean() if len(seasonal) else history.log_bod_mgl.mean(), "seasonal_count": len(seasonal),
         "target_month_sin": np.sin(2*np.pi*target_date.month/12),
         "target_month_cos": np.cos(2*np.pi*target_date.month/12),
         "lag_rainfall": last.get("log_rainfall_mm", np.nan) if last.date == origin else np.nan,
         "lat": last.lat, "lon": last.lon}
    f.update({"lag_"+c: last.get(c, np.nan) if last.date==origin else np.nan for c in CHEM})
    return f


def make_pairs(data):
    result = []
    for lake, g in data.sort_values("date").groupby("lake_id"):
        g = g.reset_index(drop=True)
        for i in range(1, len(g)):
            row, prev = g.iloc[i], g.iloc[i-1]
            if prev.date != row.date - pd.offsets.MonthBegin(1):
                continue
            f = features(g.iloc[:i], row.date)
            result.append(dict(f, lake_id=lake, date=row.date, origin_date=prev.date,
                               actual_bod_mgl=row.bod_mgl, target_log=row.log_bod_mgl,
                               source=row.source))
    return pd.DataFrame(result).sort_values(["date", "lake_id"]).reset_index(drop=True)


def reg_model(name):
    if name == "ridge_residual":
        return make_pipeline(SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True), StandardScaler(), Ridge(alpha=12.0))
    return make_pipeline(SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
                         HistGradientBoostingRegressor(max_iter=110, max_leaf_nodes=8, min_samples_leaf=20,
                                         learning_rate=.055, l2_regularization=2, random_state=42))


def reg_fit(name, d):
    if name in HISTORY_BASELINES:
        return None
    m = reg_model(name)
    m.fit(d[FEATURES], d.target_log - d.recent_log_mean)
    return m


def reg_predict(name, m, d):
    if name == "persistence":
        return d.lag_bod.to_numpy()
    if name == "historical_mean":
        return d.hist_log_mean.to_numpy()
    if name == "recent_mean":
        return d.recent_log_mean.to_numpy()
    if name == "seasonal_shrink":
        n = d.seasonal_count.to_numpy()
        return (n*d.seasonal_log_mean.fillna(d.hist_log_mean)+3*d.recent_log_mean)/(n+3)
    return d.recent_log_mean.to_numpy() + m.predict(d[FEATURES])


def cls_fit(name, d):
    if name in CLS_NAMES[:3]:
        return None
    if name == "logistic":
        m = make_pipeline(SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True), StandardScaler(),
                          LogisticRegression(C=.25, max_iter=1500, class_weight="balanced"))
    else:
        m = make_pipeline(SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
                          HistGradientBoostingClassifier(max_iter=90, max_leaf_nodes=7, min_samples_leaf=24,
                                         learning_rate=.055, l2_regularization=3, class_weight="balanced", random_state=42))
    m.fit(d[FEATURES], d.actual_bod_mgl.ge(THRESHOLD))
    return m


def cls_predict(name, m, d):
    if name == "persistence":
        return (d.lag_bod >= np.log10(THRESHOLD)).astype(float).to_numpy()
    if name == "historical_share":
        return d.hist_polluted_share.to_numpy()
    if name == "recent_share":
        return d.recent_polluted_share.to_numpy()
    return m.predict_proba(d[FEATURES])[:, 1]


def reg_metrics(actual, log_prediction):
    log_prediction = np.asarray(log_prediction).clip(-3, 3.5)
    y = np.asarray(actual)
    p = 10**log_prediction
    return {"n": len(y), "mae_mgl": mean_absolute_error(y,p),
            "rmse_log10": mean_squared_error(np.log10(y),log_prediction)**.5,
            "mae_log10": mean_absolute_error(np.log10(y),log_prediction),
            "r2_log10": r2_score(np.log10(y),log_prediction)}


def cls_metrics(actual, prob, threshold):
    y = np.asarray(actual) >= THRESHOLD
    p = np.asarray(prob) >= threshold
    return {"n": len(y), "threshold": float(threshold), "accuracy": accuracy_score(y,p),
            "precision": precision_score(y,p,zero_division=0), "recall": recall_score(y,p,zero_division=0),
            "f1": f1_score(y,p,zero_division=0), "average_precision": average_precision_score(y,prob),
            "brier": brier_score_loss(y,prob)}


def validation_folds(pairs):
    for start, end in [("2024-10-01","2025-01-01"),("2025-01-01","2025-04-01"),("2025-04-01","2025-07-01")]:
        tr = pairs[pairs.date < start]
        va = pairs[(pairs.date >= start)&(pairs.date < end)&pairs.source.eq("original_cleaned")]
        if len(tr) and len(va):
            yield tr, va


def temporal_evaluation(pairs, variant):
    test = pairs[(pairs.date >= CUT)&pairs.source.eq("original_cleaned")]
    train = pairs[pairs.date < CUT]
    scores = []
    val_actual = np.concatenate([v.actual_bod_mgl for _,v in validation_folds(pairs)])
    for name in REG_NAMES:
        vals = np.concatenate([reg_predict(name,reg_fit(name,t),v) for t,v in validation_folds(pairs)])
        scores.append(dict(task="regression",variant=variant,model=name,**reg_metrics(val_actual,vals)))
    for name in CLS_NAMES:
        vals = np.concatenate([cls_predict(name,cls_fit(name,t),v) for t,v in validation_folds(pairs)])
        thresh = max(np.arange(.25,.76,.05),key=lambda u: cls_metrics(val_actual,vals,u)["f1"])
        scores.append(dict(task="classification",variant=variant,model=name,**cls_metrics(val_actual,vals,thresh)))
    return train,test,scores


def cold_predict(name, train, test):
    if name == "global_mean":
        return np.full(len(test), train.log_bod_mgl.mean())
    if name == "spatial_neighbor":
        lake = train.groupby("lake_id").agg(lat=("lat","median"),lon=("lon","median"),
                                           y=("log_bod_mgl","mean"))
        out=[]
        for row in test.itertuples():
            ds=np.sqrt((lake.lat-row.lat)**2+((lake.lon-row.lon)*np.cos(np.radians(row.lat)))**2)
            i=ds.nsmallest(8).index
            w=1/(ds.loc[i].to_numpy()+.015)
            out.append(float(np.average(lake.loc[i,"y"],weights=w)))
        return np.array(out)
    m = make_pipeline(StandardScaler(),Ridge(alpha=20)) if name=="ridge" else HistGradientBoostingRegressor(
        max_iter=100, max_leaf_nodes=7, min_samples_leaf=35, l2_regularization=3, random_state=42)
    m.fit(train[STATIC],train.log_bod_mgl)
    return m.predict(test[STATIC])


def cold_evaluation(d):
    """Grouped lake holdout; simultaneous spatial, not time-forward evaluation."""
    d=d.reset_index(drop=True)
    result=[]
    for name in COLD_NAMES:
        p=np.zeros(len(d))
        for train,test in GroupKFold(n_splits=5).split(d,groups=d.lake_id):
            p[test]=cold_predict(name,d.iloc[train],d.iloc[test])
        result.append(dict(task="unseen_lake_group_cv",model=name,**reg_metrics(d.bod_mgl,p)))
    return result


def long_gap_estimates(history, target, cold_name):
    """Not a next-month forecast: no intervening observations available."""
    prior=history[history.date<target.date.min()]
    # Only original era for cold model (independent spatial validation).
    source=prior[prior.source.eq("original_cleaned")]
    cold=cold_predict(cold_name,source,target)
    global_mean=source.log_bod_mgl.mean()
    records=[]
    for i,row in enumerate(target.itertuples()):
        h=prior[prior.lake_id.eq(row.lake_id)].sort_values("date")
        orig=h[h.source.eq("original_cleaned")]
        if h.empty:
            hist=recent=seasonal=cold[i]
            last_date=pd.NaT
        else:
            hist=orig.log_bod_mgl.mean() if len(orig) else h.log_bod_mgl.mean()
            recent=h.tail(6).log_bod_mgl.mean()
            same=h[h.date.dt.month.eq(row.date.month)]
            seasonal=(same.log_bod_mgl.sum()+3*hist)/(len(same)+3)
            last_date=h.date.max()
        records.append({"lake_id":row.lake_id,"date":row.date,"last_observed_date":last_date,
                        "actual_bod_mgl":row.bod_mgl,"history_mean":hist,"recent_mean":recent,
                        "seasonal_shrink":seasonal,"cold_spatial":cold[i],"global_mean":global_mean})
    return pd.DataFrame(records)


def present_latest(history, model_pair, as_of):
    name, reg, cname, clf, threshold = model_pair
    rows=[]
    for lake,g in history.sort_values("date").groupby("lake_id"):
        last=g.iloc[-1]
        date=last.date+pd.offsets.MonthBegin(1)
        f=pd.DataFrame([features(g,date)])
        p=float(10**np.asarray(reg_predict(name,reg,f))[0].clip(-3,3.5))
        prob=float(cls_predict(cname,clf,f)[0])
        status="historical_or_expired" if date<=as_of else "future_target_verify_input_freshness"
        rows.append({"lake_id":lake,"latest_month":last.date.strftime("%Y-%m"),
                     "forecast_month":date.strftime("%Y-%m"),"pred_bod_mgl":round(p,3),
                     "prob_polluted":round(prob,4),"pred_polluted":int(prob>=threshold),
                     "forecast_status":status,"model_version":"lake_v2_research","as_of":str(as_of.date())})
    return pd.DataFrame(rows)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--inputs",type=Path,default=ROOT/"inputs")
    ap.add_argument("--external",type=Path,default=ROOT/"external")
    ap.add_argument("--out",type=Path,default=ROOT/"results")
    ap.add_argument("--as-of",default=pd.Timestamp.today().strftime("%Y-%m-%d"))
    args=ap.parse_args(); out=args.out; out.mkdir(parents=True,exist_ok=True)
    train=read_clean(args.inputs/"lake_clean_train.csv")
    final=read_clean(args.inputs/"lake_clean_test.csv")
    assert train.date.max()<final.date.min(), "final test overlaps training"
    historical, accepted, rejected, source_files=collect_history(train,args.external)
    merged=pd.concat([historical,train],ignore_index=True).sort_values(["lake_id","date"])
    assert not merged.duplicated(["lake_id","date"]).any()
    accepted.to_csv(out/"accepted_external_records.csv",index=False)
    rejected.to_csv(out/"rejected_external_records.csv",index=False)
    historical.to_csv(out/"matched_historical_lake_months.csv",index=False)
    plain=make_pairs(train); augmented=make_pairs(merged)
    variants={"original_only":plain,"with_historical":augmented}
    validation=[]
    for name,pairs in variants.items():
        _,_,rows=temporal_evaluation(pairs,name); validation+=rows
    scores=pd.DataFrame(validation)
    scores.to_csv(out/"validation_model_selection.csv",index=False)
    selected_reg=scores[scores.task.eq("regression")].sort_values(["mae_mgl","mae_log10"]).iloc[0]
    selected_cls=scores[scores.task.eq("classification")].sort_values(["f1","average_precision"],ascending=False).iloc[0]
    # Report the ML-only challenger selected without using held-out metrics.
    challenger=scores[(scores.task=="regression")&scores.model.str.endswith("_residual")].sort_values(["mae_mgl","mae_log10"]).iloc[0]
    primary=[]; predictions=[]
    # Exact legacy reference: per-lake means/prevalences fitted to pre-cut pairs.
    fixed_tr=plain[plain.date<CUT]; fixed_te=plain[plain.date>=CUT]
    fixed_mean=fixed_tr.groupby("lake_id").target_log.mean()
    fixed_share=fixed_tr.assign(polluted=fixed_tr.actual_bod_mgl.ge(THRESHOLD)).groupby("lake_id").polluted.mean()
    p=fixed_te.lake_id.map(fixed_mean).fillna(fixed_tr.target_log.mean())
    q=fixed_te.lake_id.map(fixed_share).fillna(fixed_tr.actual_bod_mgl.ge(THRESHOLD).mean())
    primary.extend([dict(task="regression",variant="legacy_comparable",model="fixed_lake_mean",**reg_metrics(fixed_te.actual_bod_mgl,p)),
                    dict(task="classification",variant="legacy_comparable",model="fixed_lake_share",**cls_metrics(fixed_te.actual_bod_mgl,q,.5))])
    for variant,pairs in variants.items():
        tr=pairs[pairs.date<CUT]; te=pairs[(pairs.date>=CUT)&pairs.source.eq("original_cleaned")]
        for name in REG_NAMES:
            p=reg_predict(name,reg_fit(name,tr),te)
            primary.append(dict(task="regression",variant=variant,model=name,**reg_metrics(te.actual_bod_mgl,p)))
            if variant==selected_reg.variant and name==selected_reg.model:
                predictions.append(te[["lake_id","date","origin_date","actual_bod_mgl"]].assign(pred_bod_mgl=10**np.asarray(p)))
            if variant==challenger.variant and name==challenger.model:
                te[["lake_id","date","origin_date","actual_bod_mgl"]].assign(pred_bod_mgl=10**np.asarray(p)).to_csv(out/"validation_selected_ml_challenger_predictions.csv",index=False)
        for name in CLS_NAMES:
            p=cls_predict(name,cls_fit(name,tr),te)
            threshold=float(scores[(scores.task=="classification")&(scores.variant==variant)&(scores.model==name)].threshold.iloc[0])
            primary.append(dict(task="classification",variant=variant,model=name,**cls_metrics(te.actual_bod_mgl,p,threshold)))
            if variant==selected_cls.variant and name==selected_cls.model:
                te[["lake_id","date","origin_date","actual_bod_mgl"]].assign(prob_polluted=p,pred_polluted=(p>=threshold).astype(int)).to_csv(out/"selected_classification_predictions.csv",index=False)
    pd.DataFrame(primary).to_csv(out/"temporal_holdout_metrics.csv",index=False)
    predictions[0].to_csv(out/"selected_regression_predictions.csv",index=False)
    cold=pd.DataFrame(cold_evaluation(train)); cold.to_csv(out/"unseen_lake_metrics.csv",index=False)
    # July 2026 evaluation is descriptive; do not choose models from this test.
    # Choose a cold candidate by grouped CV only; history baseline is always exported too.
    cold_name=cold.sort_values("mae_mgl").iloc[0].model
    train[["lake_id","date","bod_mgl","log_bod_mgl",*STATIC]].to_csv(out/"cold_start_reference.csv",index=False)
    lg=long_gap_estimates(merged,final,cold_name)
    long_metrics=[dict(task="long_gap_July_2026",model=n,**reg_metrics(lg.actual_bod_mgl,lg[n]))
                  for n in ["history_mean","recent_mean","seasonal_shrink","cold_spatial","global_mean"]]
    pd.DataFrame(long_metrics).to_csv(out/"july_2026_long_gap_metrics.csv",index=False)
    lg.to_csv(out/"july_2026_long_gap_predictions.csv",index=False)
    # Final fit includes every original training month, but not July 2026 targets.
    rname=selected_reg.model; cname=selected_cls.model; threshold=float(selected_cls.threshold)
    reg=reg_fit(rname,variants[selected_reg.variant]); clf=cls_fit(cname,variants[selected_cls.variant])
    ml=reg_fit(challenger.model,variants[challenger.variant])
    joblib.dump({"regression":reg,"regression_name":rname,"regression_variant":selected_reg.variant,
                 "classification":clf,"classification_name":cname,"classification_variant":selected_cls.variant,
                 "ml_challenger":ml,"ml_challenger_name":challenger.model,"ml_challenger_variant":challenger.variant,
                 "cold_start_name":cold_name,
                 "threshold":threshold,"features":FEATURES,"bod_threshold_mgl":THRESHOLD,
                 "training_last_target":str(train.date.max().date())},out/"lake_v2_model.joblib")
    # If one task chooses original-only, compute its inference features with that same history policy.
    reg_history=pd.concat([train if selected_reg.variant=="original_only" else merged,final],ignore_index=True)
    cls_history=pd.concat([train if selected_cls.variant=="original_only" else merged,final],ignore_index=True)
    latest=present_latest(reg_history,(rname,reg,cname,clf,threshold),pd.Timestamp(args.as_of))
    cls_latest=present_latest(cls_history,(rname,reg,cname,clf,threshold),pd.Timestamp(args.as_of))
    latest=latest.merge(cls_latest[["lake_id","prob_polluted","pred_polluted"]],on="lake_id",suffixes=("","_cls"))
    latest["prob_polluted"]=latest.pop("prob_polluted_cls");latest["pred_polluted"]=latest.pop("pred_polluted_cls")
    latest.to_csv(out/"next_month_forecast_v2.csv",index=False)
    audit={"original_train_rows":len(train),"original_train_lakes":train.lake_id.nunique(),"original_final_rows":len(final),
           "external_accepted_samples":len(accepted),"external_months_added":len(historical),
           "external_matched_lakes":historical.lake_id.nunique(),"external_date_min":str(historical.date.min()),
           "external_date_max":str(historical.date.max()),"original_pairs":len(plain),"augmented_pairs":len(augmented),
           "primary_test_rows":int(((plain.date>=CUT)&plain.source.eq("original_cleaned")).sum()),
           "selected_regression":rname,"regression_variant":selected_reg.variant,"selected_classifier":cname,
           "validation_selected_ml_challenger":challenger.model,"ml_challenger_variant":challenger.variant,
           "classification_variant":selected_cls.variant,"classifier_decision_threshold":threshold,
           "cold_cv_best_descriptive":cold_name,"sources":source_files,
           "limitations":["Legacy BOD missingness flag absent; some supplied BOD targets may be previously imputed.",
                          "Original cleaned input rainfall lacks a missingness flag; only origin rainfall is used.",
                          "CPCB station match uses exact normalized name and <=1km distance; not proof of identical sampling protocol.",
                          "No June 2026 observation in original input: July test is a long-gap estimate, not next-month validation.",
                          "As-of timestamp is not observation freshness; expired outputs are labeled.",
                          "Thresholds and model selection use only pre-July-2025 rolling validation."]}
    (out/"data_and_model_audit.json").write_text(json.dumps(audit,indent=2),encoding="utf-8")
    print(json.dumps(audit,indent=2)); print(pd.DataFrame(primary).to_string(index=False)); print(cold.to_string(index=False)); print(pd.DataFrame(long_metrics).to_string(index=False))


if __name__=="__main__":
    main()
