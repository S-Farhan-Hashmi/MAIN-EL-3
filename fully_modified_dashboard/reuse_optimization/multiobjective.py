"""Independent LP oracle for V2 volume, max-min coverage, and distance optimization.
All allocations are conditional research scenarios, not verified deliveries.
"""
from pathlib import Path
import csv, json, math
import numpy as np
from scipy.optimize import linprog
from optimize import load, solve as solve_v1
P=Path(__file__).resolve().parent
EPS=1e-6
POLICIES=('distance','balanced','historical_stress')

def weights_for(data,o):
    archived={r['watershed_id']:r['historical_priority_eligible'] for r in data['priority_evidence']}
    return {a['watershed_id']:o['historical_stress_multiplier'] if o['policy']=='historical_stress' and archived.get(a['watershed_id']) else 1.0 for a in data['land']}

def summarize(data,base,flows,o,weights,reachable,tmax,floor):
    delivered={r['watershed_id']:sum(e['allocated_m3_day'] for e in flows if e['watershed_id']==r['watershed_id']) for r in base['demands']}
    demand={r['watershed_id']:r['demand_m3_day'] for r in base['demands']}
    quotas={id:floor*weights[id]*demand[id] if id in reachable and floor is not None else 0.0 for id in demand}
    coverage={id:(delivered[id]/v if v>EPS else None) for id,v in demand.items()}
    positive=[v for v in coverage.values() if v is not None]; eligible=[coverage[id] for id in reachable]
    total=sum(delivered.values()); cost=sum(e['allocated_m3_day']*e['distance_km'] for e in flows)
    assert abs(total-base['total_allocated_m3_day'])<1e-4
    for id,v in demand.items():assert -EPS<=delivered[id]<=v+1e-5 and delivered[id]+1e-4>=quotas[id]
    for id,v in base['conditional_supply_m3_day'].items():assert sum(e['allocated_m3_day'] for e in flows if e['stp_id']==id)<=v+1e-5
    return {**base,'options':o,'flows':flows,'total_allocated_m3_day':total,'unmet_m3_day':max(0,base['total_demand_m3_day']-total),'distance_proxy_m3_km_day':cost,'distance_baseline_m3_km_day':base['distance_proxy_m3_km_day'],'priority_weights':weights,'reachable_watersheds':list(reachable),'unreachable_positive_watersheds':[id for id,v in demand.items() if v>EPS and id not in reachable],'max_normalized_floor':tmax,'applied_normalized_floor':floor,'coverage_by_watershed':coverage,'quota_m3_day':quotas,'minimum_coverage_all':min(positive) if positive else None,'minimum_coverage_reachable':min(eligible) if eligible else None,'watersheds_served':sum(v>EPS for v in delivered.values()),'verified_allocation_m3_day':0}

def solve(data,options=None):
    o={**data['defaults'],**(options or {})};assert o['policy'] in POLICIES and 0<=o['fairness_strength']<=1 and 1<=o['historical_stress_multiplier']<=2
    base=solve_v1(data,o);o=base['options'];weights=weights_for(data,o);supply=base['conditional_supply_m3_day'];demand={r['watershed_id']:r['demand_m3_day'] for r in base['demands']};edges=data['edges'];n=len(edges);M=base['total_allocated_m3_day']
    allowed=[o['mode']=='conditional' and e['distance_km']<=o['max_distance_km'] and supply[e['stp_id']]>EPS and demand[e['watershed_id']]>EPS for e in edges]
    reachable=[id for id,v in demand.items() if v>EPS and any(ok and e['watershed_id']==id for e,ok in zip(edges,allowed))]
    if o['policy']=='distance' or M<=EPS or not reachable:return summarize(data,base,base['flows'],o,weights,reachable,None,None)
    A=[];b=[]
    for sid,s in supply.items():A.append([int(e['stp_id']==sid) for e in edges]);b.append(s)
    for wid,d in demand.items():A.append([int(e['watershed_id']==wid) for e in edges]);b.append(d)
    bounds=[(0,None if ok else 0) for ok in allowed]
    # Max normalized coverage t, while retaining the exact baseline maximum flow M.
    ta=[r+[0] for r in A];tb=list(b)
    for wid in reachable:ta.append([-int(e['watershed_id']==wid) for e in edges]+[weights[wid]*demand[wid]]);tb.append(0)
    mid=linprog([0]*n+[-1],A_ub=ta,b_ub=tb,A_eq=[[1]*n+[0]],b_eq=[M],bounds=bounds+[(0,1/max(weights[id] for id in reachable))],method='highs');assert mid.success,mid.message
    tmax=max(0,float(mid.x[-1]));floor=tmax*o['fairness_strength']
    for wid in reachable:A.append([-int(e['watershed_id']==wid) for e in edges]);b.append(-floor*weights[wid]*demand[wid])
    final=linprog([e['distance_km'] for e in edges],A_ub=A,b_ub=b,A_eq=[[1]*n],b_eq=[M],bounds=bounds,method='highs');assert final.success,final.message
    flows=[{**e,'allocated_m3_day':max(0,float(v))} for e,v in zip(edges,final.x)]
    return summarize(data,base,flows,o,weights,reachable,tmax,floor)

if __name__=='__main__':
    data=load();case_opts=[]
    for month in range(1,13):
        for weather in ('wet','typical','dry'):
            for mode in ('verified','conditional'):
                for policy in POLICIES:case_opts.append(dict(month=month,weather=weather,mode=mode,policy=policy))
    # Additional constraints: disconnected zones, partial fairness, altered stress multipliers,
    # supply and zero demand. No claim of field validation is made.
    for distance in (0,14,20,21,23):
        for policy in ('balanced','historical_stress'):
            for strength in (0,.5,1):case_opts.append(dict(mode='conditional',month=3,policy=policy,max_distance_km=distance,fairness_strength=strength,historical_stress_multiplier=1.5))
    for fraction in (0,.05,.5,1):
        for policy in ('balanced','historical_stress'):case_opts.append(dict(mode='conditional',month=3,policy=policy,diversion_fraction=fraction))
    case_opts.append(dict(mode='conditional',policy='balanced',irrigated_share=0))
    for profile in ('pmksy_field_annual','pmksy_field_seasonal','pmksy_taluk'):
        for month in range(1,13):
            for weather in ('wet','typical','dry'):
                for mode in ('verified','conditional'):
                    case_opts.append(dict(demand_profile=profile,month=month,weather=weather,mode=mode,policy='balanced'))
    results=[]
    for i,opts in enumerate(case_opts):
        r=solve(data,opts);results.append({'case':i+1,'options':r['options'],'historical_weather_month':r['historical_weather_month'],'total_demand_m3_day':r['total_demand_m3_day'],'total_allocated_m3_day':r['total_allocated_m3_day'],'distance_proxy_m3_km_day':r['distance_proxy_m3_km_day'],'max_normalized_floor':r['max_normalized_floor'],'minimum_coverage_all':r['minimum_coverage_all'],'minimum_coverage_reachable':r['minimum_coverage_reachable'],'coverage_by_watershed':r['coverage_by_watershed'],'watersheds_served':r['watersheds_served']})
    (P/'data/v2_reference_cases.json').write_text(json.dumps(results,separators=(',',':')),encoding='utf8')
    comp={policy:solve(data,{'mode':'conditional','policy':policy}) for policy in POLICIES}
    (P/'data/v2_default_comparison.json').write_text(json.dumps(comp,indent=2),encoding='utf8')
    with (P/'data/v2_default_comparison.csv').open('w',encoding='utf8',newline='') as f:
        wr=csv.writer(f);wr.writerow(['policy','watershed_id','demand_m3_day','allocated_m3_day','coverage_pct','priority_weight','normalized_floor','total_transport_proxy_m3_km_day','total_allocation_m3_day','verified_allocation_m3_day'])
        for policy,r in comp.items():
            for d in r['demands']:
                id=d['watershed_id'];a=sum(e['allocated_m3_day'] for e in r['flows'] if e['watershed_id']==id);wr.writerow([policy,id,d['demand_m3_day'],a,100*r['coverage_by_watershed'][id] if r['coverage_by_watershed'][id] is not None else '',r['priority_weights'][id],r['applied_normalized_floor'],r['distance_proxy_m3_km_day'],r['total_allocated_m3_day'],0])
    print(f'{len(results)} independent LP cases generated. Default:')
    for policy,r in comp.items(): print(policy,'coverage',r['coverage_by_watershed'],'total MLD',r['total_allocated_m3_day']/1000,'distance',r['distance_proxy_m3_km_day'])
    profiles=[]
    for profile in ('manual','pmksy_field_annual','pmksy_field_seasonal','pmksy_taluk'):
        r=solve(data,{'demand_profile':profile,'mode':'conditional','policy':'balanced'})
        profiles.append(dict(profile=profile,month=r['options']['month'],historical_weather_month=r['historical_weather_month'],irrigated_share=r['options']['irrigated_share'],effective_rain_fraction=r['options']['effective_rain_fraction'],demand_mld=r['total_demand_m3_day']/1000,allocated_mld=r['total_allocated_m3_day']/1000,minimum_coverage=r['minimum_coverage_all'],verified_allocated_mld=0))
    with (P/'data/supplementary/pmksy_profile_comparison.csv').open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(profiles[0]));w.writeheader();w.writerows(profiles)
