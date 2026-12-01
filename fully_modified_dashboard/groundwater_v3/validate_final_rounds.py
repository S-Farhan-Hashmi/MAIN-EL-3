"""Use source-qualified new GIS rounds for an external retrospective check.

Do not retrain on these provisional rows or revise the original 47-row test.
The frozen user-owned V2 artifact is verified against its own archived
prediction file before being used on separate round-level references.
"""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import zipfile
import numpy as np
import pandas as pd
import joblib
import seasonal_v3 as sv
import refine_seasonal_v3 as rv
from stress_fallback_v3 import tail_prob,label
from prepare_groundwater import PREFIX

ROOT=Path(__file__).resolve().parent;DATA=ROOT/'data';OUT=ROOT/'final_sources';REF=OUT/'v2_reference'


def read_reference_code(archive):
    # Exact components of the user's original local model archive; never load
    # model pickles obtained from the third-party data source.
    names=['src/__init__.py','src/models/__init__.py']+['src/models/groundwater/'+n+'.py' for n in ('__init__','config','data','model','stress','features','candidates','baselines')]
    artifact='reports/groundwater_quantile_forecast/artifacts/seasonal_groundwater_v2.joblib'
    with zipfile.ZipFile(archive) as z:
        card=json.loads(z.read(PREFIX+'reports/groundwater_quantile_forecast/model_card.json'))
        b=z.read(PREFIX+artifact);h=hashlib.sha256(b).hexdigest()
        if h!=card['artifact_sha256']:raise ValueError('Original model artifact hash does not match its model card')
        for name in names:
            p=REF/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(z.read(PREFIX+name))
        for name in ('gw_tidy.csv','gw_seasonal.csv','chirps_monthly_1981_2024.csv'):
            p=REF/'data'/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(z.read(PREFIX+'data/processed/groundwater/'+name))
        # The saved artifact cannot be loaded in this installed sklearn version
        # (its serializer references a version-specific _loss module). Rebuild
        # from checked source/config instead of patching a pickle or bypassing
        # compatibility, and require reproduction of the archived predictions.
        (REF/'original_model_card.json').write_text(json.dumps(card,indent=2),encoding='utf-8')
    sys.path.insert(0,str(REF));return h,card


def v2_predict(b,frame):
    x=b['encoder'].transform(frame);p=b['model'].predict_depth(x,frame.depth_now_m)
    lo,mid,hi=b['calibrator'].apply(p.q10,p.q50,p.q90)
    return np.array([lo,mid,hi]).T


def original_panel(raw):
    d=raw.copy();d['year']=d.date.dt.year;d['season']=d.date.dt.month.map(sv.SEASON)
    return d.groupby(['station_id','year','season'],as_index=False).agg(station_name=('station_name','first'),well_type=('well_type','first'),lat=('lat','median'),lon=('lon','median'),scope=('scope','first'),
               depth_to_water_m=('depth_to_water_m','mean'),obs_date=('date','min'),obs_date_max=('date','max'),n_readings_in_season=('date','size'))


def legacy_transitions(raw,rain,old,panel=None):
    if panel is None:panel=original_panel(raw)
    panel=panel.assign(origin_season=panel.season,origin_season_group=panel.season.map({'Jan':'winter','May':'pre_monsoon','Aug':'southwest_monsoon','Nov':'post_monsoon'}))
    p=old.build_transitions(panel);p=old.add_rainfall_features(p,rain);return old.add_all_history_features(p,panel,rain,history_transitions=p)


def reconstruct_v2(orig,rain,card,old,panel):
    from src.models.groundwater.features import FeatureEncoder
    from src.models.groundwater.candidates import CandidateForecaster,CandidateSpec
    from src.models.groundwater.config import ModelConfig,SplitConfig
    from src.models.groundwater.model import ConformalCalibrator
    p=legacy_transitions(orig,rain,old,panel);p,_=old.qualify_modelling_rows(p);splits=old.split_by_target_date(p,SplitConfig())
    assert len(splits.train)==272 and len(splits.calibration)==96 and len(splits.test)==47
    cfg=ModelConfig(**card['model_config']);spec=CandidateSpec(**card['selected_candidate']);enc=FeatureEncoder().fit(splits.train)
    m=CandidateForecaster(spec,cfg).fit(enc.transform(splits.train),splits.train.target_change_m)
    cp=m.predict_depth(enc.transform(splits.calibration),splits.calibration.depth_now_m)
    cal=ConformalCalibrator().fit(cp.q10,cp.q90,splits.calibration.target_depth_m)
    return dict(model=m,encoder=enc,calibrator=cal,model_version='reconstructed_v2')


def new_history(orig):
    new=pd.read_csv(OUT/'atlas_new_round_candidates.csv',dtype={'station_id':str},parse_dates=['round_date'])
    new=new[(new.disposition.eq('source_qualified_provisional_seasonal_reference'))&new.station_id.isin(orig.station_id)].copy()
    # New rounds since 2021 are held back as additional provisional references.
    # Historical missing rounds are not inserted for the frozen test.
    test=new[new.round_date.ge('2021-01-01')].sort_values(['round_date','station_id'])
    def add_rounds(rows):
        meta=orig.drop_duplicates('station_id')[['station_id','station_name','well_type','lat','lon','scope','network']]
        z=rows[['station_id','round_date','atlas_depth_m','objectid']].merge(meta,on='station_id',validate='many_to_one')
        return z.rename(columns={'round_date':'date','atlas_depth_m':'depth_to_water_m'}).assign(source='CGWB_republished_atlas_provisional_round',file='living_atlas_coordinate_box_raw.csv')
    extra=add_rounds(test);combined=pd.concat([orig,extra],ignore_index=True)
    assert not combined.assign(year=combined.date.dt.year,season=combined.date.dt.month.map(sv.SEASON)).groupby(['station_id','year','season']).source.apply(lambda g:g.str.contains('atlas_provisional').any() and len(g)>1).any()
    return test,extra,combined


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--original-zip',type=Path);ap.add_argument('--stage',choices=['v2','compare','challenger'],default='compare');a=ap.parse_args();REF.mkdir(exist_ok=True)
    if a.stage=='v2':
        if not a.original_zip:raise ValueError('Original zip is required to reproduce V2')
        sha,card=read_reference_code(a.original_zip)
        from src.models.groundwater import data as old
        orig,seasonal,rain=old.load_project_data(REF/'data');panel=old.attach_observation_dates(orig,seasonal)
        orig['scope']='original_8_wells';orig['network']='cgwb_quarterly';orig['file']='original_archive'
        b=reconstruct_v2(orig,rain,card,old,panel)
        stored=pd.read_csv(DATA/'original_v2_regression_test.csv',dtype={'station_id':str},parse_dates=['origin_date','target_date'])
        stored['well_type']=stored.station_id.map(orig.drop_duplicates('station_id').set_index('station_id').well_type)
        stored['nominal_next_season']=stored.origin_season.map(sv.NEXT)
        expected=stored[['q10','q50','q90']].to_numpy();check=v2_predict(b,stored)
        diffs=np.max(np.abs(check-expected),axis=0);err=float(np.max(diffs));print('Reproduction max abs differences [q10,q50,q90]',diffs,flush=True)
        (OUT/'v2_reconstruction_check.json').write_text(json.dumps(dict(original_artifact_sha256=sha,max_abs_difference=err,per_quantile_max_abs_difference=diffs.tolist(),verified=err<=1e-6),indent=2),encoding='utf-8')
        if err>1e-6:raise ValueError(f'Reconstructed model failed archived test forecast verification: {err}')
        print('Reconstructed V2 reproduced original 47 archived predictions; max abs diff',err,flush=True)
        test,extra,combined=new_history(orig);newpanel=pd.concat([panel,original_panel(extra)],ignore_index=True)
        trans=legacy_transitions(combined,rain,old,newpanel)
        rows=trans.merge(test[['station_id','round_date','atlas_depth_m','objectid']],left_on=['station_id','target_date'],right_on=['station_id','round_date'],validate='one_to_one')
        if len(rows)!=len(test):raise ValueError('Could not match each additional round to a previous observed origin')
        assert rows.origin_date.lt(rows.target_date).all()
        pred=v2_predict(b,rows);rows[['v2_q10','v2_q50','v2_q90']]=pred
        rows.to_csv(OUT/'new_round_verified_v2_predictions.csv',index=False);return
    v2check=json.loads((OUT/'v2_reconstruction_check.json').read_text());include_v2=a.stage=='compare'
    if include_v2 and not v2check['verified']:raise ValueError('V2 reconstruction verification required before model comparison')
    sha=v2check['original_artifact_sha256'];err=v2check['max_abs_difference']
    orig=pd.read_csv(DATA/'original_groundwater_observations.csv',dtype={'station_id':str},parse_dates=['date']);orig['scope']='original_8_wells';orig['network']='cgwb_quarterly';orig['file']='original_archive'
    test,extra,combined=new_history(orig)
    # Compare previously frozen V3 challenger under the same causal history.
    rain3=pd.read_csv(DATA/'chirps_v3_monthly.csv',dtype={'station_id':str},parse_dates=['date'])
    p3=sv.panel(combined);pairs=sv.make_pairs(p3,sv.rain_table(rain3));features=rv.add_legacy_features(pairs,p3,combined)
    if include_v2:
        rows=pd.read_csv(OUT/'new_round_verified_v2_predictions.csv',dtype={'station_id':str},parse_dates=['origin_date','target_date','round_date'])
    else:
        rows=features.merge(test[['station_id','round_date','atlas_depth_m','objectid']],left_on=['station_id','target_date'],right_on=['station_id','round_date'],validate='one_to_one')
        rows['station_name']=rows.station_id.map(orig.drop_duplicates('station_id').set_index('station_id').station_name);rows['depth_now_m']=rows.depth_now
    f=rows[['station_id','origin_date','target_date']].merge(features,on=['station_id','origin_date','target_date'],validate='one_to_one')
    b3=joblib.load(rv.OUT/'refined_retrospective.joblib');q10,q50,q90=rv.predict(b3,f)
    rows['v3_q10']=q10;rows['v3_q50']=q50;rows['v3_q90']=q90
    th=pd.read_csv(ROOT/'stress_fallback_results/thresholds_frozen_pre2021_extended.csv',dtype={'station_id':str})
    rows=rows.merge(th,left_on=['station_id','target_season'],right_on=['station_id','season'],how='left',validate='many_to_one',suffixes=('','_threshold'))
    # Threshold applies to the published target round (retrospective). This is
    # not an assertion that an unscheduled missed season was known in advance.
    rows['actual_proxy_label']=[label(r.target_depth_m,r.watch_v3,r.critical_v3) for r in rows.itertuples()]
    if include_v2:
        rows['p_critical_v3_extension']=[tail_prob(r.critical_v3,r.v2_q10,r.v2_q50,r.v2_q90) for r in rows.itertuples()]
        rows['p_watch_v3_extension']=[tail_prob(r.watch_v3,r.v2_q10,r.v2_q50,r.v2_q90) for r in rows.itertuples()]
        rows['v3_extension_label']=np.where(rows.p_critical_v3_extension.isna(),'unknown',np.where(rows.p_critical_v3_extension.ge(.5),'critical',np.where(rows.p_watch_v3_extension.ge(.5)|rows.p_critical_v3_extension.ge(.2),'watch','safe')))
    rows['target_date_basis']='published_season_round_not_exact_acquisition_day';rows['nominal_target_season_aligned']=rows.target_season.eq(rows.nominal_next_season)
    rows.to_csv(OUT/'new_round_frozen_evaluation.csv',index=False)
    metrics=[]
    for scope,m in [('all_new_2024_2025_rounds',np.ones(len(rows),dtype=bool)),('2025_only',rows.target_date.dt.year.eq(2025)),('nominal_aligned',rows.nominal_target_season_aligned)]:
        z=rows[m]
        if not len(z):continue
        comparators=[('v3_refined_frozen','v3_q50'),('persistence','depth_now_m')]
        if include_v2:comparators.insert(0,('v2_reconstructed_verified','v2_q50'))
        for model,c in comparators:
            p=z[c];y=z.target_depth_m;metrics.append(dict(scope=scope,model=model,n=len(z),mae_m=float((p-y).abs().mean()),rmse_m=float(np.sqrt(((p-y)**2).mean()))))
    scores=pd.DataFrame(metrics);scores.to_csv(OUT/'new_round_evaluation_metrics.csv',index=False)
    if include_v2:
        z=rows[rows.actual_proxy_label.ne('unknown')&rows.v3_extension_label.ne('unknown')]
        actual=z.actual_proxy_label.eq('critical');predicted=z.v3_extension_label.eq('critical')
        tp=int((actual&predicted).sum());fp=int((~actual&predicted).sum());fn=int((actual&~predicted).sum())
        pd.DataFrame([dict(n=len(z),actual_critical=int(actual.sum()),tp=tp,fp=fp,fn=fn,precision=tp/(tp+fp) if tp+fp else np.nan,
                           recall=tp/(tp+fn) if tp+fn else np.nan,f1=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else np.nan,
                           critical_caught_as_watch_or_critical=int((actual&z.v3_extension_label.isin(['watch','critical'])).sum()),
                           note='Reference proxy labels and provisional round dates, very small sample.')]).to_csv(OUT/'new_round_stress_metrics.csv',index=False)
    summary=dict(original_artifact_sha256=sha,v2_reconstruction_note='Rebuilt from verified original source/config and original data; archived forecast equality checked.' if include_v2 else 'Original V2 artifact not compatible with installed runtime; numerical reproduction not verified, excluded from new comparison.',original_47_reproduction_max_abs_difference_m=err,new_provisional_evaluation_rounds=len(rows),years=sorted(rows.target_date.dt.year.unique().tolist()),
                 origins_before_targets=bool(rows.origin_date.lt(rows.target_date).all()),proxy_critical_targets=int(rows.actual_proxy_label.eq('critical').sum()),
                 notes=['Republished round dates rather than exact acquisition days. Not used in fitting, selection, or old benchmark.', 'Earlier accepted 2024/25 rounds are available as prior history only in this retrospective sequential check.', 'Original V2 rainfall input uses the preceding complete month convention; no target observation enters the model.', 'Too few independently source-verified new outcomes for model promotion.'])
    display=['station_name','origin_date','target_date','target_depth_m','v3_q50','depth_now_m','nominal_target_season_aligned']
    if include_v2:display.insert(4,'v2_q50')
    (OUT/'validation_audit.json').write_text(json.dumps(summary,indent=2),encoding='utf-8');print(rows[display].to_string(index=False));print(scores.to_string(index=False));print(json.dumps(summary,indent=2))


if __name__=='__main__':main()
