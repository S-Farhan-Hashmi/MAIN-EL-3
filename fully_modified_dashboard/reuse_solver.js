'use strict';
/* Offline two-stage equivalent: maximum feasible flow, then minimum distance proxy.
   All allocations are research scenarios; a verified route must never be inferred. */
window.REUSE_SOLVER=(()=>{
  const finite=x=>typeof x==='number'&&Number.isFinite(x);
  function resolveProfile(data,patch){
    const o={...data.defaults,...patch},name=o.demand_profile||'manual';delete o.irrigated_share_by_watershed;
    if(name==='manual')return o;
    const p=data.demand_profiles;
    if(!p)throw Error('Demand profile data unavailable');
    if(name==='pmksy_field_annual')o.irrigated_share=p.annual_field_share;
    else if(name==='pmksy_field_seasonal'){const season=Object.keys(p.season_month_mapping).find(s=>p.season_month_mapping[s].includes(o.month));if(!season)throw Error('Invalid month');o.irrigated_share=p.seasonal_field_shares[season];}
    else if(name==='pmksy_taluk'){const shares=p.taluk_share_by_watershed;if(!data.land.every(a=>finite(shares[a.watershed_id])&&shares[a.watershed_id]>=0&&shares[a.watershed_id]<=1))throw Error('Missing taluk irrigation proxy');o.irrigated_share_by_watershed=shares;o.irrigated_share=data.land.reduce((s,a)=>s+a.cropland_ha*shares[a.watershed_id],0)/data.land.reduce((s,a)=>s+a.cropland_ha,0);}
    else throw Error('Unknown demand profile');
    o.effective_rain_fraction=p.historical_effective_rain_fraction;return o;
  }
  function demand(data,o){
    const months=new Map();
    for(const c of data.climate){if(+c.month.slice(5,7)!==o.month)continue;const a=data.land.find(r=>r.watershed_id===c.watershed_id),net=Math.max(0,c.et0_mm*o.kc-c.rain_mm*o.effective_rain_fraction),area=a.cropland_ha*(o.irrigated_share_by_watershed?.[a.watershed_id]??o.irrigated_share),row={...c,cropland_ha:a.cropland_ha,irrigated_area_proxy_ha:area,net_deficit_mm:net,demand_m3_day:area*net*10/(o.efficiency*c.days)};if(!months.has(c.month))months.set(c.month,[]);months.get(c.month).push(row)}
    const order=[...months.keys()].sort((a,b)=>months.get(a).reduce((s,x)=>s+x.demand_m3_day,0)-months.get(b).reduce((s,x)=>s+x.demand_m3_day,0)||a.localeCompare(b));const chosen=order[o.weather==='wet'?0:o.weather==='dry'?order.length-1:Math.floor(order.length/2)];return {historical_weather_month:chosen,demands:months.get(chosen)};
  }
  function solve(data,patch={}){
    const o=resolveProfile(data,patch);if(![o.month,o.kc,o.irrigated_share,o.efficiency,o.effective_rain_fraction,o.diversion_fraction,o.max_distance_km].every(finite)||!Number.isInteger(o.month)||o.month<1||o.month>12||!['wet','typical','dry'].includes(o.weather)||!['verified','conditional'].includes(o.mode)||o.kc<0||o.kc>2||o.irrigated_share<0||o.irrigated_share>1||o.efficiency<=0||o.efficiency>1||o.effective_rain_fraction<0||o.effective_rain_fraction>1||o.diversion_fraction<0||o.diversion_fraction>1||o.max_distance_km<0)throw Error('Invalid scenario parameters');
    const d=demand(data,o),supply=Object.fromEntries(data.plants.map(p=>[p.id,o.mode==='conditional'?p.screened_hydraulic_residual_mld*1000*o.diversion_fraction:0])),demandBy=Object.fromEntries(d.demands.map(r=>[r.watershed_id,r.demand_m3_day]));
    const nodes=2+data.plants.length+data.land.length,source=0,sink=nodes-1,adj=Array.from({length:nodes},()=>[]),eps=1e-7;
    function add(i,j,cap,cost){const f={to:j,rev:adj[j].length,cap,cost,initial:cap},b={to:i,rev:adj[i].length,cap:0,cost:-cost};adj[i].push(f);adj[j].push(b);return f}
    const pn=Object.fromEntries(data.plants.map((p,i)=>[p.id,1+i])),dn=Object.fromEntries(data.land.map((a,i)=>[a.watershed_id,1+data.plants.length+i]));
    for(const p of data.plants)add(source,pn[p.id],supply[p.id],0);for(const a of data.land)add(dn[a.watershed_id],sink,demandBy[a.watershed_id],0);
    const records=data.edges.map(e=>({e,arc:add(pn[e.stp_id],dn[e.watershed_id],o.mode==='conditional'&&e.distance_km<=o.max_distance_km?Math.min(supply[e.stp_id],demandBy[e.watershed_id]):0,e.distance_km)}));
    let iterations=0;
    while(iterations++<1000){const distance=Array(nodes).fill(Infinity),prev=Array(nodes).fill(null);distance[source]=0;for(let k=0;k<nodes-1;k++){let changed=false;for(let i=0;i<nodes;i++)if(Number.isFinite(distance[i]))for(let j=0;j<adj[i].length;j++){const a=adj[i][j];if(a.cap>eps&&distance[i]+a.cost<distance[a.to]-1e-9){distance[a.to]=distance[i]+a.cost;prev[a.to]=[i,j];changed=true}}if(!changed)break}if(!prev[sink])break;let path=[],k=sink,guard=0;while(k!==source&&guard++<nodes){const p=prev[k];if(!p)throw Error('Residual path incomplete');path.push(p);k=p[0]}if(k!==source)throw Error('Residual path cycle');const val=Math.min(...path.map(([i,j])=>adj[i][j].cap));if(val<=eps)break;for(const [i,j] of path){const a=adj[i][j];a.cap-=val;adj[a.to][a.rev].cap+=val}}
    if(iterations>=1000)throw Error('Flow solver did not converge');
    const flows=records.map(({e,arc})=>({...e,allocated_m3_day:Math.max(0,arc.initial-arc.cap)})),totalDemand=Object.values(demandBy).reduce((a,b)=>a+b,0),totalAllocated=flows.reduce((s,r)=>s+r.allocated_m3_day,0),proxy=flows.reduce((s,r)=>s+r.allocated_m3_day*r.distance_km,0);
    for(const [id,cap] of Object.entries(supply))if(flows.filter(r=>r.stp_id===id).reduce((s,r)=>s+r.allocated_m3_day,0)>cap+1e-5)throw Error('Supply violation');for(const [id,cap] of Object.entries(demandBy))if(flows.filter(r=>r.watershed_id===id).reduce((s,r)=>s+r.allocated_m3_day,0)>cap+1e-5)throw Error('Demand violation');
    return {...d,options:o,conditional_supply_m3_day:supply,flows,total_demand_m3_day:totalDemand,total_allocated_m3_day:totalAllocated,unmet_m3_day:Math.max(0,totalDemand-totalAllocated),distance_proxy_m3_km_day:proxy,verified_allocation_m3_day:0};
  }
  return {solve,demand};
})();
