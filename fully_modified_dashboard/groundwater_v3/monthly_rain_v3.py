"""Add verified CHIRPS v3 rainfall to the existing monthly-network pilot."""
import json
import joblib
import numpy as np
import pandas as pd
import monthly_pilot as m
from seasonal_v3 import rain_table,RAIN_FEATURES

OUT=m.ROOT/'monthly_rain_results'


def main():
    OUT.mkdir(exist_ok=True)
    p=pd.read_csv(m.OUT/'monthly_forecast_pairs.csv',dtype={'station_id':str},parse_dates=['date','origin_date'],float_precision='round_trip')
    rain=pd.read_csv(m.DATA/'chirps_v3_monthly.csv',dtype={'station_id':str},parse_dates=['date']);tables=rain_table(rain)
    p['rainfall_latest_month']=p.origin_date.dt.to_period('M').dt.start_time-pd.DateOffset(months=2)
    f=[tables[row.station_id].loc[row.rainfall_latest_month,RAIN_FEATURES].to_dict() if row.station_id in tables and row.rainfall_latest_month in tables[row.station_id].index else dict.fromkeys(RAIN_FEATURES,np.nan) for row in p.itertuples()]
    p=pd.concat([p,pd.DataFrame(f)],axis=1);p.to_csv(OUT/'monthly_pairs_with_rain.csv',index=False)
    tr=p[p.date.lt('2023-01-01')];v=p[p.date.between('2023-01-01','2023-12-31')];cal=p[p.date.between('2024-01-01','2024-12-31')];te=p[p.date.ge('2025-01-01')]
    configs={'history':m.FEATURES,'rain':m.FEATURES+RAIN_FEATURES}
    reg=[];cl=[]
    for typ,cols in configs.items():
        for name in m.REG:
            if typ=='rain' and name in m.REG[:3]:continue
            pr=m.predict_reg(name,m.fit_reg(name,tr,cols),v,cols)
            for frac in ([1.,.75,.5] if name=='hgb_residual' else [1.]):
                q=frac*pr+(1-frac)*v.depth_now.to_numpy();reg.append(dict(features=typ,model=name,model_weight=frac,**m.scores_reg(v,q)))
        for name in m.CLS:
            if typ=='rain' and name in m.CLS[:2]:continue
            pr=m.predict_cls(name,m.fit_cls(name,tr,cols),v,cols)
            for threshold in ([.5] if name=='persistence' else np.arange(.2,.81,.05)):
                cl.append(dict(features=typ,model=name,**m.scores_cls(v,pr,threshold)))
    r=min(reg,key=lambda x:x['mae_m']);c=max(cl,key=lambda x:(x['f1'],x['recall']));pd.DataFrame(reg).to_csv(OUT/'regression_selection.csv',index=False);pd.DataFrame(cl).to_csv(OUT/'stress_selection.csv',index=False)
    fit=pd.concat([tr,v]);met=[];pred=te[['station_id','date','origin_date','actual_depth_m','actual_critical']].copy()
    for typ,cols in configs.items():
        for name in m.REG:
            if typ=='rain' and name in m.REG[:3]:continue
            fitted=m.fit_reg(name,fit,cols);pr=m.predict_reg(name,fitted,te,cols)
            for frac in ([1.,.75,.5] if name=='hgb_residual' else [1.]):
                q=frac*pr+(1-frac)*te.depth_now.to_numpy();chosen=(typ==r['features'] and name==r['model'] and frac==r['model_weight'])
                met.append(dict(task='regression',features=typ,model=name,model_weight=frac,chosen=chosen,**m.scores_reg(te,q)))
                if chosen:
                    qcal=frac*m.predict_reg(name,fitted,cal,cols)+(1-frac)*cal.depth_now.to_numpy();res=abs(cal.actual_depth_m-qcal);rad=float(np.quantile(res,min(1,np.ceil((len(cal)+1)*.8)/len(cal)),method='higher'))
                    pred['selected_depth_m']=q;pred['q10']=np.maximum(q-rad,0);pred['q90']=q+rad
                    rmodel=fitted;rcols=cols;interval=dict(coverage=float(te.actual_depth_m.between(pred.q10,pred.q90).mean()),mean_width_m=float((pred.q90-pred.q10).mean()))
        for name in m.CLS:
            if typ=='rain' and name in m.CLS[:2]:continue
            selected=max((x for x in cl if x['features']==typ and x['model']==name),key=lambda x:(x['f1'],x['recall']));t=selected['threshold']
            fitted=m.fit_cls(name,fit,cols);pr=m.predict_cls(name,fitted,te,cols);chosen=(typ==c['features'] and name==c['model'])
            met.append(dict(task='stress',features=typ,model=name,chosen=chosen,**m.scores_cls(te,pr,t)))
            if chosen:
                pred['selected_p_critical']=np.where(te.actual_critical.notna(),pr,np.nan);cmodel=fitted;ccols=cols
    old=pd.read_csv(m.OUT/'test_predictions_2025_2026.csv',dtype={'station_id':str},parse_dates=['date','origin_date'])
    pred=pred.merge(old[['station_id','date','origin_date','actual_depth_m','q50','p_critical']],on=['station_id','date','origin_date','actual_depth_m'],validate='one_to_one')
    assert len(pred)==252
    pred.to_csv(OUT/'same_row_predictions.csv',index=False);metrics=pd.DataFrame(met);metrics.to_csv(OUT/'test_metrics.csv',index=False)
    joblib.dump(dict(regression=rmodel,regression_policy=r,regression_features=rcols,classification=cmodel,classification_policy=c,classification_features=ccols,interval_radius_m=rad),OUT/'monthly_rain_research.joblib')
    a=dict(rain12_available=int(p.rain12.notna().sum()),total_pairs=len(p),selection_r=r,selection_c=c,interval=interval,test_n=len(te),note='Previously evaluated 2025–26 rows reused; model selection restricted to 2023, not independent prospective validation.')
    (OUT/'audit.json').write_text(json.dumps(a,indent=2),encoding='utf-8');print(json.dumps(a,indent=2));print(metrics[metrics.chosen|metrics.model.eq('persistence')].to_string(index=False))


if __name__=='__main__':main()
