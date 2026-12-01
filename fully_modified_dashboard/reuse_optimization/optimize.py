"""Reference two-stage linear program for scenario-only circular water allocation.
Run this file directly to regenerate auditable scenario outputs (requires scipy).
"""
from pathlib import Path
import json,csv,math
import numpy as np
from scipy.optimize import linprog
P=Path(__file__).resolve().parent;ROOT=P.parent
def load():return json.loads((ROOT/'reuse_snapshot.js').read_text(encoding='utf-8').strip().split('=',1)[1].rstrip('; '))
def resolve_profile(data,options):
    o={**data['defaults'],**options}
    name=o.get('demand_profile','manual')
    o.pop('irrigated_share_by_watershed',None)
    if name=='manual':return o
    p=data['demand_profiles']
    if name=='pmksy_field_annual':
        o['irrigated_share']=p['annual_field_share']
    elif name=='pmksy_field_seasonal':
        season=next(s for s,months in p['season_month_mapping'].items() if o['month'] in months)
        o['irrigated_share']=p['seasonal_field_shares'][season]
    elif name=='pmksy_taluk':
        shares=p['taluk_share_by_watershed']
        assert set(shares)=={a['watershed_id'] for a in data['land']} and all(0<=v<=1 for v in shares.values())
        o['irrigated_share_by_watershed']=shares
        o['irrigated_share']=sum(a['cropland_ha']*shares[a['watershed_id']] for a in data['land'])/sum(a['cropland_ha'] for a in data['land'])
    else:raise ValueError('Unknown demand profile')
    o['effective_rain_fraction']=p['historical_effective_rain_fraction']
    return o
def demand_for(data,opts):
    groups={}
    for c in data['climate']:
        if int(c['month'][5:7])!=opts['month']:continue
        a=next(x for x in data['land'] if x['watershed_id']==c['watershed_id']); net=max(0,c['et0_mm']*opts['kc']-c['rain_mm']*opts['effective_rain_fraction']); area=a['cropland_ha']*opts.get('irrigated_share_by_watershed',{}).get(a['watershed_id'],opts['irrigated_share']); demand=area*net*10/(opts['efficiency']*c['days'])
        groups.setdefault(c['month'],[]).append({'watershed_id':a['watershed_id'],'cropland_ha':a['cropland_ha'],'irrigated_area_proxy_ha':area,'net_deficit_mm':net,'demand_m3_day':demand,'et0_mm':c['et0_mm'],'rain_mm':c['rain_mm'],'month':c['month']})
    order=sorted(groups,key=lambda k:(sum(a['demand_m3_day'] for a in groups[k]),k)); index={'wet':0,'typical':len(order)//2,'dry':len(order)-1}[opts['weather']]
    return order[index],groups[order[index]]
def solve(data,options=None):
    o={**data['defaults'],**(options or {})}; assert 1<=o['month']<=12 and o['weather'] in {'wet','typical','dry'} and o['mode'] in {'verified','conditional'}
    o=resolve_profile(data,o)
    assert 0<=o['irrigated_share']<=1 and 0<o['efficiency']<=1 and 0<=o['effective_rain_fraction']<=1 and 0<=o['diversion_fraction']<=1 and 0<=o['kc']<=2 and o['max_distance_km']>=0
    month,demand=demand_for(data,o); demands={a['watershed_id']:a['demand_m3_day'] for a in demand}; supply={p['id']:(p['screened_hydraulic_residual_mld']*1000*o['diversion_fraction'] if o['mode']=='conditional' else 0) for p in data['plants']}
    edges=data['edges']; n=len(edges); bounds=[(0,None if o['mode']=='conditional' and e['distance_km']<=o['max_distance_km'] else 0) for e in edges]
    A=[];b=[]
    for sid,s in supply.items():A.append([1 if e['stp_id']==sid else 0 for e in edges]);b.append(s)
    for wid,d in demands.items():A.append([1 if e['watershed_id']==wid else 0 for e in edges]);b.append(d)
    first=linprog(-np.ones(n),A_ub=A,b_ub=b,bounds=bounds,method='highs');assert first.success,first.message
    maximum=max(0,float(-first.fun)); costs=np.array([e['distance_km'] for e in edges]); second=linprog(costs,A_ub=A,b_ub=b,A_eq=[np.ones(n)],b_eq=[maximum],bounds=bounds,method='highs');assert second.success,second.message
    flows=[{**e,'allocated_m3_day':float(max(0,x))} for e,x in zip(edges,second.x)]
    assert all(sum(a['allocated_m3_day'] for a in flows if a['stp_id']==pid)<=s+1e-5 for pid,s in supply.items());assert all(sum(a['allocated_m3_day'] for a in flows if a['watershed_id']==wid)<=d+1e-5 for wid,d in demands.items())
    return {'options':o,'historical_weather_month':month,'demands':demand,'conditional_supply_m3_day':supply,'flows':flows,'total_demand_m3_day':sum(demands.values()),'total_allocated_m3_day':maximum,'unmet_m3_day':max(0,sum(demands.values())-maximum),'distance_proxy_m3_km_day':float(second.fun),'verified_allocation_m3_day':0}
if __name__=='__main__':
    data=load(); cases=[]
    for month in range(1,13):
        for weather in ['wet','typical','dry']:
            for mode in ['verified','conditional']:
                s=solve(data,{'month':month,'weather':weather,'mode':mode});cases.append({k:s[k] for k in ('historical_weather_month','total_demand_m3_day','total_allocated_m3_day','unmet_m3_day','distance_proxy_m3_km_day','verified_allocation_m3_day')}|{'month':month,'weather':weather,'mode':mode})
    with (P/'data/scenario_reference_results.csv').open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(cases[0]));w.writeheader();w.writerows(cases)
    (P/'data/default_scenario_reference.json').write_text(json.dumps({'verified':solve(data),'conditional':solve(data,{'mode':'conditional'})},indent=2),encoding='utf8')
    print(f'{len(cases)} LP scenarios validated; default verified/conditional results generated.')
