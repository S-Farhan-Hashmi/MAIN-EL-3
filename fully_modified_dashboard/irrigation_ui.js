'use strict';
/* Enhanced Farmer portal UI for crop-specific FAO-56 irrigation recommendations.
   Includes action banner, crop stage timeline, soil-moisture gauge, 7-day SVG water-balance chart,
   weekly totals, groundwater advisory, and STP crop-suitability guidance. */
window.IRRIGATION_UI=(()=>{
  const esc=v=>String(v??'—').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt=(v,n=1)=>v==null||!Number.isFinite(Number(v))?'—':Number(v).toLocaleString('en-IN',{maximumFractionDigits:n});
  const opts=(items,cur)=>items.map(([k,t])=>`<option value="${esc(k)}"${String(k)===String(cur)?' selected':''}>${esc(t)}</option>`).join('');
  const areaUnits=[['acre','Acres'],['gunta','Guntas'],['hectare','Hectares'],['sqm','Square metres']];
  const areaFactors={acre:1,gunta:1/40,hectare:10000/4046.8564224,sqm:1/4046.8564224};
  function areaToAcres(value,unit){
    const n=Number(value),factor=areaFactors[unit];
    return String(value).trim()!==''&&Number.isFinite(n)&&n>0&&Number.isFinite(factor)?n*factor:null;
  }
  function dayLabel(date,weekday=false){
    if(!date)return 'Not needed';
    const d=new Date(date+'T00:00:00Z');
    return Number.isFinite(d.getTime())?d.toLocaleDateString('en-GB',{day:'numeric',month:'short',...(weekday?{weekday:'short'}:{year:'numeric'}),timeZone:'UTC'}):String(date);
  }
  function validDate(value){return /^\d{4}-\d{2}-\d{2}$/.test(value)&&Number.isFinite(Date.parse(value+'T00:00:00Z'))&&new Date(value+'T00:00:00Z').toISOString().slice(0,10)===value;}
  function inputError(p){
    if(!p.watershed_id)return ['irrWatershed','Choose one of the four agricultural zones.'];
    if(!p.crop_id)return ['irrCrop','Choose the crop you are growing.'];
    if(p.area_acres==null||!Number.isFinite(p.area_acres)||p.area_acres<=0)return ['irrAcres','Enter a land area greater than zero.'];
    if(!validDate(p.sowing_date))return ['irrSowingDate','Enter the date you planted the crop.'];
    if(!validDate(p.reference_date))return ['irrRefDate','Enter a valid date to start the plan.'];
    if(p.last_irrigation_date&&(!validDate(p.last_irrigation_date)||p.last_irrigation_date>p.reference_date))return ['irrLastIrr','Last watering must be on or before the planning date.'];
    if(p.soil_moisture_pct!=null&&(!Number.isFinite(p.soil_moisture_pct)||p.soil_moisture_pct<0||p.soil_moisture_pct>100))return ['irrSoilMoisture','Enter soil water from 0 to 100%, or leave it blank.'];
    return null;
  }
  function forecastCovers(days,referenceDate){return Array.isArray(days)&&days.length>=7&&days.slice(0,7).every((d,i)=>{const expected=new Date(referenceDate+'T00:00:00Z');expected.setUTCDate(expected.getUTCDate()+i);return d.date===expected.toISOString().slice(0,10)&&Number.isFinite(d.et0_mm)&&d.et0_mm>=0&&Number.isFinite(d.rain_mm)&&d.rain_mm>=0;});}
  // Coordinates are matched locally against the supplied geographic boundaries.
  // Ring parity follows the same even-odd rule as the rendered watershed map.
  function locateWatershed(features,lat,lon,accuracy=0){
    if(!Number.isFinite(lat)||!Number.isFinite(lon)||Math.abs(lat)>90||Math.abs(lon)>180)return {status:'invalid'};
    if(Number.isFinite(accuracy)&&accuracy>2000)return {status:'inaccurate'};
    const mx=111320*Math.cos(lat*Math.PI/180),my=110540;
    const matches=[];
    for(const feature of features||[]){
      let inside=false,minEdge=Infinity;
      for(const ring of feature.rings||[]){
        for(let i=0,j=ring.length-1;i<ring.length;j=i++){
          const [a,b]=ring[i],[c,d]=ring[j];
          if((b>lat)!==(d>lat)&&lon<(c-a)*(lat-b)/(d-b)+a)inside=!inside;
          const ax=(a-lon)*mx,ay=(b-lat)*my,cx=(c-lon)*mx,cy=(d-lat)*my,dx=cx-ax,dy=cy-ay;
          const length=dx*dx+dy*dy,t=length?Math.max(0,Math.min(1,-(ax*dx+ay*dy)/length)):0;
          minEdge=Math.min(minEdge,Math.hypot(ax+t*dx,ay+t*dy));
        }
      }
      if(inside||minEdge<0.05)matches.push({id:feature.id,minEdge});
    }
    if(matches.length!==1)return {status:matches.length?'ambiguous':'outside'};
    const {id,minEdge}=matches[0];
    if(Number.isFinite(accuracy)&&accuracy>0&&minEdge<accuracy)return {status:'near_boundary',id};
    return {status:'match',id};
  }

  function isoDaysAgo(n){
    const d=new Date(Date.now()-n*86400000);
    const parts=new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(d);
    const part=k=>parts.find(p=>p.type===k)?.value;
    return `${part('year')}-${part('month')}-${part('day')}`;
  }

  function statusBadge(status){
    if(status==='irrigate_now')return '<span class="badge bad">Irrigate today</span>';
    if(status==='irrigate_soon')return '<span class="badge warn">Due soon</span>';
    if(status==='wait')return '<span class="badge good">Adequate moisture</span>';
    return '<span class="badge info">Outside active cycle</span>';
  }

  function actionBadge(action){
    if(action==='Irrigate')return '<span class="badge bad">Irrigate</span>';
    if(action==='Approaching threshold')return '<span class="badge warn">Watch</span>';
    if(action==='Rain-fed / hold')return '<span class="badge info">Rain hold</span>';
    return '<span class="badge">Monitor</span>';
  }

  async function fetchLiveForecast(lat,lon){
    const url=`https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}&daily=et0_fao_evapotranspiration,precipitation_sum&forecast_days=7&timezone=Asia%2FKolkata`;
    const ctrl=typeof AbortController!=='undefined'?new AbortController():null;
    const timer=ctrl?setTimeout(()=>ctrl.abort(),4500):null;
    try{
      const res=await fetch(url,ctrl?{signal:ctrl.signal}:undefined);
      if(!res.ok)throw Error('HTTP '+res.status);
      const data=await res.json();
      const d=data?.daily;
      if(!d||!Array.isArray(d.time)||d.time.length<7)throw Error('Incomplete forecast');
      return {
        days:d.time.slice(0,7).map((date,i)=>({
          date,
          et0_mm:Number(d.et0_fao_evapotranspiration?.[i]??4.2),
          rain_mm:Number(d.precipitation_sum?.[i]??0)
        })),
        source:'Live Open-Meteo 7-day forecast (ET0 & precipitation)'
      };
    }finally{
      if(timer)clearTimeout(timer);
    }
  }

  function renderStageTimeline(crop,stage){
    const names=['Initial','Development','Mid-season','Late-season'];
    const total=crop.stages.reduce((a,b)=>a+b,0);
    return `
      <div class="irr-stage-wrap">
        <div class="irr-stage-head">
          <span>Crop growth cycle: <strong>${esc(stage.name)}</strong> (Day ${stage.dap} of ${total})</span>
          <span>Root depth: <strong>${fmt(stage.zr_m,2)} m</strong> · Kc <strong>${fmt(stage.kc,2)}</strong></span>
        </div>
        <div class="irr-stage-bar" role="img" aria-label="Crop growth stage progress">
          ${crop.stages.map((days,i)=>{
            const w=(100*days/total).toFixed(1);
            const active=stage.index===i+1?'active':stage.index>i+1?'done':'';
            return `<div class="irr-stage-seg ${active}" style="width:${w}%"><span>${names[i]} (${days}d)</span></div>`;
          }).join('')}
        </div>
      </div>
    `;
  }

  function renderScheduleChart(schedule){
    const W=680,H=165,padL=36,padR=16,padT=16,padB=28;
    const plotW=W-padL-padR,plotH=H-padT-padB;
    const maxVal=Math.max(10,...schedule.map(d=>Math.max(d.depletion_end_mm,d.raw_mm,d.etc_mm,d.rain_mm)));
    const y=v=>padT+plotH-(Math.min(maxVal,Math.max(0,v))/maxVal)*plotH;
    const step=plotW/schedule.length;

    const bars=schedule.map((d,i)=>{
      const x0=padL+i*step+step*0.18;
      const bw=step*0.26;
      const hEtc=Math.max(1,plotH*(d.etc_mm/maxVal));
      const hRain=Math.max(0,plotH*(d.eff_rain_mm/maxVal));
      const irrMark=d.irr_gross_mm>0?`<circle cx="${(padL+(i+0.5)*step).toFixed(1)}" cy="${y(d.raw_mm).toFixed(1)}" r="4.5" fill="#a84138" stroke="#fff" stroke-width="1.5"/>`:'';
      return `
        <rect x="${x0.toFixed(1)}" y="${(padT+plotH-hEtc).toFixed(1)}" width="${bw.toFixed(1)}" height="${hEtc.toFixed(1)}" rx="2" fill="#427bac" opacity="0.85"><title>${esc(d.date)}: ETc ${fmt(d.etc_mm,1)} mm</title></rect>
        ${hRain>0?`<rect x="${(x0+bw+2).toFixed(1)}" y="${(padT+plotH-hRain).toFixed(1)}" width="${bw.toFixed(1)}" height="${hRain.toFixed(1)}" rx="2" fill="#176d66" opacity="0.85"><title>${esc(d.date)}: Eff. rain ${fmt(d.eff_rain_mm,1)} mm</title></rect>`:''}
        ${irrMark}
        <text x="${(padL+(i+0.5)*step).toFixed(1)}" y="${H-8}" text-anchor="middle">${esc(d.date.slice(5))}</text>
      `;
    }).join('');

    const depPts=schedule.map((d,i)=>`${(padL+(i+0.5)*step).toFixed(1)},${y(d.depletion_end_mm).toFixed(1)}`).join(' ');
    const rawPts=schedule.map((d,i)=>`${(padL+(i+0.5)*step).toFixed(1)},${y(d.raw_mm).toFixed(1)}`).join(' ');

    return `
      <div class="chart irr-chart">
        <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="7-day ETc, effective rainfall, and soil depletion vs refill threshold">
          <line class="gridline" x1="${padL}" y1="${padT}" x2="${padL}" y2="${padT+plotH}"/>
          <line class="gridline" x1="${padL}" y1="${padT+plotH}" x2="${W-padR}" y2="${padT+plotH}"/>
          <text x="${padL-6}" y="${padT+4}" text-anchor="end">${fmt(maxVal,0)}</text>
          <text x="${padL-6}" y="${padT+plotH}" text-anchor="end">0</text>
          ${bars}
          <polyline fill="none" stroke="#c49651" stroke-width="1.8" stroke-dasharray="4 3" points="${rawPts}"/>
          <polyline fill="none" stroke="#17252d" stroke-width="2" points="${depPts}"/>
        </svg>
        <div class="legend">
          <span style="color:#427bac"><i></i>Crop ETc (mm)</span>
          <span style="color:#176d66"><i></i>Effective rain (mm)</span>
          <span style="color:#17252d"><i></i>Soil depletion (mm)</span>
          <span style="color:#c49651"><i></i>Refill threshold (RAW)</span>
          <span style="color:#a84138"><i></i>Watering day (red dot)</span>
        </div>
      </div>
    `;
  }

  function renderSimpleSchedule(res){
    const rec=res.recommendation;
    return '<div class="farmer-week" aria-label="Daily watering plan">'+res.schedule.map(row=>{
      const watering=row.irr_gross_mm>0;
      const litres=row.date===rec.next_irrigation_date?rec.volume_litres:Math.round(row.irr_m3*1000);
      const action=watering?'Water':row.action==='Rain-fed / hold'?'Rain expected':row.action==='Approaching threshold'?'Check soil':row.action==='Pre-sowing'||row.action==='Post-maturity'?'Outside crop season':'No watering planned';
      return '<article class="farmer-day '+(watering?'watering':'')+'"><span>'+esc(dayLabel(row.date,true))+'</span><strong>'+esc(action)+'</strong><small>'+esc(watering?'About '+fmt(litres,0)+' L':row.rain_mm>0?fmt(row.rain_mm,1)+' mm rain':'Check moisture as needed')+'</small></article>';
    }).join('')+'</div>';
  }

  function renderPlants(farmerData,watershedId,crop){
    const assets=(farmerData?.assets||[]).filter(a=>a.watershed_id===watershedId&&a.asset_type!=='stp');
    const stps=(farmerData?.assets||[]).filter(a=>a.asset_type==='stp');
    let rows=[];
    if(assets.length&&farmerData?.distances?.length){
      const refId=assets[0].asset_id;
      rows=farmerData.distances
        .filter(d=>d.to===refId&&stps.some(s=>s.asset_id===d.from))
        .sort((a,b)=>a.km-b.km)
        .slice(0,4)
        .map(d=>{
          const p=stps.find(s=>s.asset_id===d.from);
          return `<tr><td>${esc(p.asset_name)}</td><td>${fmt(d.km,2)} km</td><td>${fmt(p.capacity_mld,0)} MLD</td><td><span class="badge warn">Unverified quality / route</span></td></tr>`;
        });
    }else if(stps.length){
      rows=stps.map(p=>`<tr><td>${esc(p.asset_name)}</td><td>—</td><td>${fmt(p.capacity_mld,0)} MLD</td><td><span class="badge warn">Unverified quality / route</span></td></tr>`);
    }
    const tableHtml=rows.length
      ?`<div class="table-wrap"><table><thead><tr><th>Facility</th><th>Distance (from ref.)</th><th>Design capacity</th><th>Verification</th></tr></thead><tbody>${rows.join('')}</tbody></table></div>`
      :'<p class="subtle">No treatment facility distance record linked to this watershed.</p>';
    return `${tableHtml}<div class="note section"><strong>Crop-specific STP suitability (${esc(crop.name)}):</strong> ${esc(crop.stp_suitability)}<br>For STP water, crop suitability, current effluent quality and authorized delivery must be verified before recommending actual use (<a href="https://www.fao.org/4/T0551E/t0551e07.htm" target="_blank" rel="noopener">FAO wastewater irrigation guidance</a>).</div>`;
  }

  function renderGroundwater(farmerData,res){
    const score=(farmerData?.scores||[]).find(s=>s.watershed_id===res.watershed_id);
    const gw=res.groundwater_advisory||{};
    const riskClass=score?.risk_class||'Unknown';
    const rechargeClass=score?.recharge_class||'Unknown';
    const badgeCls=riskClass==='High'?'bad':riskClass==='Moderate'?'warn':'good';
    return `
      <div class="details">
        <div class="detail">AHP risk class<strong><span class="badge ${badgeCls}">${esc(riskClass)}</span></strong></div>
        <div class="detail">AHP recharge class<strong>${esc(rechargeClass)}</strong></div>
        <div class="detail">Current stress label<strong>${esc(gw.current_stress||'unknown')}</strong></div>
        <div class="detail">Archived reference<strong>${gw.historical_reference_label?esc(`${gw.historical_reference_label} (${gw.historical_reference_depth_m} m bgl · ${gw.historical_reference_date})`):'None'}</strong></div>
      </div>
      <p class="subtle section">${esc(gw.reason||'No local stress record.')}${gw.sensor_evidence?' Sensor evidence: '+esc(gw.sensor_evidence)+'.':''}</p>
      <div class="note neutral section">Unknown stress does not mean safe groundwater. Prioritize efficient scheduling and rainfall harvesting where local wells show seasonal drawdown.</div>
    `;
  }

  function mount(farmerData,reuseData){
    const root=document.getElementById('farmerContent');
    const farmWs=document.getElementById('farmWatershed');
    if(!root||!window.IRRIGATION_RECOMMENDER)return;
    const R=window.IRRIGATION_RECOMMENDER;

    const zoneNames={'05-ARK-AGR-01':'AGR-01 · South-east','05-ARK-AGR-02':'AGR-02 · South','05-ARK-AGR-03':'AGR-03 · Suggaunahalli area (west)','05-ARK-AGR-04':'AGR-04 · South-west'};
    const agWatersheds=(reuseData?.land||[]).map(l=>[l.watershed_id,zoneNames[l.watershed_id]||l.watershed_id]);
    const fallbackWs=(farmerData?.scores||[]).filter(s=>s.zone_type==='agricultural').map(s=>[s.watershed_id,zoneNames[s.watershed_id]||s.watershed_id]);
    const wsChoices=agWatersheds.length?agWatersheds:fallbackWs;
    const initialWs=wsChoices.some(([id])=>id===farmWs?.value)?farmWs.value:(wsChoices[0]?.[0]||'05-ARK-AGR-03');

    const section=document.createElement('section');
    section.className='panel section farmer-plan';
    section.id='farmerIrrigationAdvisor';
    section.innerHTML=`
      <div class="panel-head farmer-plan-heading">
        <div>
          <div class="eyebrow">STEP 1 · YOUR FARM</div>
          <h2>Make a watering plan</h2>
          <p>Change the example values to match your own farm. We will estimate when and how much to water.</p>
        </div>
        <button class="button outline small" id="irrResetBtn" type="button">Reset inputs</button>
      </div>
      <form id="farmerPlanForm" novalidate>
        <div class="farmer-form-grid">
          <div class="field"><label for="irrWatershed">Where is your farm?</label><select id="irrWatershed">${opts([['','Choose a farm zone'],...wsChoices],initialWs)}</select><div class="farmer-location-actions"><button class="button outline small" id="irrLocate" type="button">Use my location</button><button class="farmer-link" id="irrFindArea" type="button">Find area on map</button></div><small id="irrLocationStatus" role="status" aria-live="polite">Location matching stays on this device.</small></div>
          <div class="field"><label for="irrCrop">What are you growing?</label><select id="irrCrop">${opts(Object.values(R.CROPS).map(c=>[c.id,c.name]),'finger_millet')}</select><small>Choose the crop you want to water.</small></div>
          <div class="field"><label for="irrAcres">How large is your farm?</label><div class="farmer-unit-field"><input id="irrAcres" inputmode="decimal" type="number" min="0" step="any" value="1"><select id="irrAreaUnit" aria-label="Land area unit">${opts(areaUnits,'acre')}</select></div><small>Enter any positive size, including decimals.</small></div>
          <div class="field"><label for="irrSowingDate">When did you plant the crop?</label><input id="irrSowingDate" type="date" value="${isoDaysAgo(45)}"><small>Used to estimate the crop's growth stage.</small></div>
          <div class="field"><label for="irrMethod">How do you water the crop?</label><select id="irrMethod">${opts(Object.values(R.METHODS).map(m=>[m.id,m.name]),'drip')}</select><small>Choose your usual watering method.</small></div>
          <div class="field"><label for="irrLastIrr">When did you last water? <span class="farmer-optional">Optional</span></label><input id="irrLastIrr" type="date" value="${isoDaysAgo(5)}"><small>Change the example date, or leave blank if unknown.</small></div>
        </div>
        <div class="farmer-form-actions"><button class="button farmer-submit" id="irrCalculate" type="submit">Get my watering plan</button><span>Uses your crop, farm size and weather.</span></div>
        <p id="irrInputError" class="farmer-input-error" role="alert" hidden></p>
        <details class="portal-disclosure section farmer-settings" id="irrAdvanced"><summary>More settings (optional)</summary><div class="farmer-settings-body">
          <p class="subtle">The app chooses defaults for your area. Change these only if you have more information.</p>
          <div class="farmer-form-grid">
            <div class="field"><label for="irrSoil">Soil type</label><select id="irrSoil">${opts(Object.values(R.SOILS).map(s=>[s.id,s.name]),R.WATERSHED_SOIL_DEFAULTS[initialWs]||'red_sandy_loam')}</select><small>Estimated from the selected zone.</small></div>
            <div class="field"><label for="irrSoilMoisture">Available soil water (%)</label><input id="irrSoilMoisture" type="number" inputmode="decimal" min="0" max="100" step="any" placeholder="Estimate automatically"><small>0 = depleted, 100 = full available water. Leave blank if unknown.</small></div>
            <div class="field"><label for="irrWeather">Weather to use</label><select id="irrWeather">${opts([['live','Latest weather forecast (recommended)'],['typical','Typical historical weather'],['dry','Dry historical weather'],['wet','Wet historical weather']],'live')}</select><small>Historical weather is an estimate, not a live forecast.</small></div>
            <div class="field"><label for="irrRefDate">Start the plan on</label><input id="irrRefDate" type="date" value="${isoDaysAgo(0)}"><small>Today is selected by default.</small></div>
          </div>
        </div></details>
      </form>
      <div id="irrStatusMsg" class="subtle section" role="status" aria-live="polite"></div>
      <div id="irrOutput" class="section farmer-plan-output" aria-live="polite"><div class="farmer-placeholder"><strong>Your watering plan will appear here.</strong><p>When you are ready, select “Get my watering plan”.</p></div></div>
    `;

    const areaDetails=document.getElementById('farmerAreaDetails');
    if(areaDetails&&areaDetails.parentNode===root)root.insertBefore(section,areaDetails);else root.appendChild(section);

    const $=id=>document.getElementById(id);
    const forecastCache=new Map();
    let requestId=0;
    let hasPlan=false;

    function invalidate(message='Details changed. Select “Get my watering plan” to update.'){
      requestId++;
      $('irrCalculate').disabled=false;
      $('irrCalculate').textContent='Get my watering plan';
      $('irrInputError').hidden=true;
      $('irrStatusMsg').textContent='';
      if(hasPlan)$('irrOutput').innerHTML='<div class="farmer-placeholder"><strong>'+esc(message)+'</strong><p>Review your farm details before calculating again.</p></div>';
    }

    function openFarmMap(){
      if(!areaDetails)return;
      areaDetails.open=true;
      areaDetails.scrollIntoView({block:'start',behavior:'smooth'});
      farmWs?.focus({preventScroll:true});
    }

    function detectLocation(){
      const button=$('irrLocate'),status=$('irrLocationStatus'),geo=window.navigator?.geolocation;
      if(!geo){status.textContent='Location is unavailable on this device. Choose your zone manually.';return;}
      button.disabled=true;status.textContent='Requesting device location…';
      const finish=message=>{button.disabled=false;status.textContent=message;};
      geo.getCurrentPosition(position=>{
        const {latitude,longitude,accuracy}=position.coords;
        const result=locateWatershed(farmerData?.features,latitude,longitude,accuracy);
        if(result.status==='outside'){finish('Your location is outside the mapped corridor. Choose a zone manually if your farm is inside it.');return;}
        if(result.status!=='match'){
          finish(result.status==='near_boundary'?'Your location is close to a watershed boundary. Please confirm the zone on the map.':'The location is not accurate enough to select a zone. Try again or choose manually.');
          return;
        }
        const zone=result.id,eligible=wsChoices.some(([id])=>id===zone);
        if(farmWs&&[...farmWs.options].some(o=>o.value===zone)){farmWs.value=zone;farmWs.dispatchEvent(new Event('change',{bubbles:true}));}
        if(eligible){
          $('irrWatershed').value=zone;
          $('irrWatershed').dispatchEvent(new Event('change',{bubbles:true}));
          finish('Selected '+(zoneNames[zone]||zone)+'. Confirm that this is your farm area.');
        }else{
          $('irrWatershed').value='';invalidate();
          finish('Detected '+zone.replace('05-ARK-','')+'. This is not one of the four agricultural model zones. Choose your farm zone manually.');
        }
      },error=>{
        finish(error.code===1?'Location permission was not granted. You can choose your zone manually.':'Unable to determine location. Try again or choose your zone manually.');
      },{enableHighAccuracy:true,timeout:12000,maximumAge:60000});
    }

    function readInputs(){
      return {watershed_id:$('irrWatershed').value,crop_id:$('irrCrop').value,area_acres:areaToAcres($('irrAcres').value,$('irrAreaUnit').value),sowing_date:$('irrSowingDate').value,reference_date:$('irrRefDate').value,irrigation_method:$('irrMethod').value,last_irrigation_date:$('irrLastIrr').value||null,soil_moisture_pct:$('irrSoilMoisture').value===''?null:Number($('irrSoilMoisture').value),soil_id:$('irrSoil').value,weather_mode:$('irrWeather').value==='live'?'typical':$('irrWeather').value,area_display:$('irrAcres').value+' '+$('irrAreaUnit').selectedOptions[0].textContent.toLowerCase()};
    }

    async function update(){
      const params=readInputs();
      const error=inputError(params);
      if(error){
        invalidate();
        $('irrInputError').hidden=false;
        $('irrInputError').textContent=error[1];
        if(['irrRefDate','irrSoilMoisture'].includes(error[0]))$('irrAdvanced').open=true;
        $(error[0]).focus();
        return;
      }
      const currentRequest=++requestId;
      hasPlan=true;
      $('irrInputError').hidden=true;
      $('irrCalculate').disabled=true;
      $('irrCalculate').textContent='Calculating…';
      $('irrOutput').innerHTML='<div class="farmer-placeholder"><strong>Preparing your watering plan…</strong><p>Checking the weather and estimated crop water needs.</p></div>';
      const wsId=params.watershed_id;
      const weatherMode=$('irrWeather').value;
      let forecastDays=null;
      let forecastSource=null;
      let fallbackReason='';

      if(weatherMode==='live'){
        const land=(reuseData?.land||[]).find(l=>l.watershed_id===wsId);
        const lat=land?.cropland_reference_lat||12.8249;
        const lon=land?.cropland_reference_lon||77.3099;
        const key=`${wsId}:${params.reference_date}`;
        if(forecastCache.get(key)){
          const cached=forecastCache.get(key);
          forecastDays=cached?.days||null;
          forecastSource=cached?.source||null;
        }else{
          $('irrStatusMsg').textContent='Checking the latest rainfall forecast…';
          try{
            const live=await fetchLiveForecast(lat,lon);
            forecastCache.set(key,live);
            forecastDays=live.days;
            forecastSource=live.source;
          }catch(_err){
            forecastCache.set(key,null);
          }
        }
        if(!forecastCovers(forecastDays,params.reference_date)){
          fallbackReason=forecastDays?'Live forecast does not cover all seven selected dates.':'Live weather is unavailable.';
          forecastDays=null;forecastSource=null;
        }
      }

      if(currentRequest!==requestId)return;
      try{
        const res=R.recommend({
          ...params,
          forecast_days:forecastDays,
          forecast_source:forecastSource
        },{reuseData});

        $('irrStatusMsg').textContent=res.is_live_weather?'Weather: latest 7-day forecast.':`Weather: ${fallbackReason?fallbackReason+' ':''}Using historical weather estimates, not a live forecast.`;

        const rec=res.recommendation;
        const st=res.stage;
        const rain=res.rainfall_adjustment;
        const soilState=res.soil_state;
        const bannerCls=rec.status==='irrigate_now'?'bad':rec.status==='irrigate_soon'?'warn':rec.status==='wait'?'good':'info';

        $('irrOutput').innerHTML=`
          <div class="farmer-result-head"><div class="eyebrow">STEP 2 · YOUR WATERING PLAN</div><h2>Your estimated watering plan</h2><p>${esc(res.crop.name)} · ${esc(params.area_display)} · ${esc(res.method.name)}</p></div>
          <div class="irr-banner ${bannerCls}">
            <div>
              <strong>${esc(rec.status==='irrigate_now'?'Water today':rec.status==='irrigate_soon'?'Water in '+rec.days_until_irrigation+' day(s) — '+dayLabel(rec.next_irrigation_date):rec.status==='wait'?'No watering planned in the next 7 days':rec.headline)}</strong>
              <p>${rec.next_irrigation_date?'The estimated amount for this watering is '+fmt(rec.volume_litres,0)+' litres.':'Check the daily plan below.'}</p>
            </div>
            ${statusBadge(rec.status)}
          </div>

          <div class="metrics section farmer-plan-metrics">
            <div class="metric">
              <div class="metric-label">Next watering</div>
              <div class="metric-value">${esc(rec.next_irrigation_date?dayLabel(rec.next_irrigation_date):'Not needed')}</div>
              <div class="metric-note">${rec.days_until_irrigation===0?'Today':rec.days_until_irrigation!=null?`In ${rec.days_until_irrigation} day(s)`:'Within the next 7 days'}</div>
            </div>
            <div class="metric">
              <div class="metric-label">Water to apply next</div>
              <div class="metric-value">${fmt(rec.volume_litres,0)} <small>L</small></div>
              <div class="metric-note">About ${fmt(rec.volume_m3,1)} cubic metres</div>
            </div>
            <div class="metric">
              <div class="metric-label">Estimated soil water now</div>
              <div class="metric-value">${fmt(soilState.current_moisture_pct,0)}%</div>
              <div class="metric-note">Of water available to the crop; not a live sensor reading</div>
            </div>
            <div class="metric">
              <div class="metric-label">Expected rain in 7 days</div>
              <div class="metric-value">${fmt(rain.total_forecast_rain_mm,1)} <small>mm</small></div>
              <div class="metric-note">${rain.gross_saved_m3>0?'May save about '+fmt(rain.gross_saved_m3*1000,0)+' litres of irrigation water':'No estimated irrigation saving'}</div>
            </div>
          </div>

          <div class="note neutral section">This is an estimate based on your inputs and weather. Check your field's moisture and local conditions before watering.${!params.last_irrigation_date&&params.soil_moisture_pct==null?' Since no last watering date or soil water was entered, the model estimates depletion from planting and may overestimate water needs. Enter either value if known for a better estimate.':''}</div>
          <div class="farmer-week-head"><div><h3>What to do over the next 7 days</h3><p>Estimated total: about ${fmt(rec.weekly_volume_m3*1000,0)} litres. Daily values are rounded.</p></div></div>
          ${renderSimpleSchedule(res)}

          <details class="portal-disclosure section farmer-technical"><summary>See the calculation, graph &amp; detailed schedule</summary><div class="farmer-settings-body">
          <p>Soil water is used by the crop each day and replenished by rain or irrigation. The plan uses FAO-56 crop-water calculations and assumed soil properties.</p>
          ${renderStageTimeline(res.crop,st)}
          <div class="details section">
            <div class="detail">Water needed at the roots<strong>${fmt(rec.net_depth_mm,1)} mm</strong></div>
            <div class="detail">Water applied including losses<strong>${fmt(rec.gross_depth_mm,1)} mm</strong></div>
            <div class="detail">Total available soil water (TAW)<strong>${fmt(soilState.taw_mm,1)} mm</strong></div>
            <div class="detail">Refill threshold (RAW)<strong>${fmt(soilState.raw_mm,1)} mm</strong></div>
            <div class="detail">Starting depletion<strong>${fmt(soilState.initial_depletion_mm,1)} mm</strong></div>
            <div class="detail">Effective rainfall<strong>${fmt(rain.effective_rain_mm,1)} mm</strong></div>
          </div>
          <div class="note neutral section">${esc(rain.summary)} Weather source: ${esc(res.weather_source)}.</div>
          <h3 class="section">7-day water balance &amp; irrigation schedule</h3>
          <p class="subtle">The black line shows soil water used up by the end of each day. A red dot marks a watering day; watering resets the modeled deficit. Blue bars are crop water use and green bars are effective rain.</p>
          ${renderScheduleChart(res.schedule)}
          <div class="table-wrap section">
            <table>
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Stage (DAP)</th>
                  <th>Kc</th>
                  <th>ETc (mm)</th>
                  <th>Rain / Eff. (mm)</th>
                  <th>Depletion / RAW (mm)</th>
                  <th>Irrigation (mm · m³)</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                ${res.schedule.map(row=>`
                  <tr>
                    <td>${esc(row.date)}</td>
                    <td>${esc(row.stage_name)} (${row.dap})</td>
                    <td>${fmt(row.kc,2)}</td>
                    <td>${fmt(row.etc_mm,2)}</td>
                    <td>${fmt(row.rain_mm,1)} / ${fmt(row.eff_rain_mm,1)}</td>
                    <td>${fmt(row.depletion_end_mm,1)} / ${fmt(row.raw_mm,1)}</td>
                    <td>${row.irr_gross_mm>0?`<strong>${fmt(row.irr_gross_mm,1)} mm · ${fmt(row.irr_m3,1)} m³</strong>`:'0 mm'}</td>
                    <td>${actionBadge(row.action)}</td>
                  </tr>
                `).join('')}
              </tbody>
              <tfoot>
                <tr>
                  <th colspan="3">7-day totals</th>
                  <th>${fmt(rec.weekly_etc_mm,1)} mm</th>
                  <th>${fmt(rain.total_forecast_rain_mm,1)} / ${fmt(rain.effective_rain_mm,1)} mm</th>
                  <th>—</th>
                  <th><strong>${fmt(rec.weekly_gross_mm,1)} mm · ${fmt(rec.weekly_volume_m3,1)} m³</strong></th>
                  <th>${fmt(Math.round(rec.weekly_volume_m3*1000),0)} L</th>
                </tr>
              </tfoot>
            </table>
          </div>
          <details class="section">
            <summary class="subtle" style="cursor:pointer;font-weight:600">Model assumptions &amp; data provenance (${res.assumptions.length} items)</summary>
            <ul class="subtle" style="margin-top:8px;padding-left:20px">
              ${res.assumptions.map(a=>`<li>${esc(a)}</li>`).join('')}
            </ul>
          </details>
          </div></details>

          <details class="portal-disclosure section"><summary>Local groundwater conditions</summary><div class="farmer-settings-body">
              <p class="subtle">Local groundwater evidence for ${esc(res.watershed_id)}.</p>
              ${renderGroundwater(farmerData,res)}
          </div></details>
          <details class="portal-disclosure section"><summary>Other water sources (treatment plants)</summary><div class="farmer-settings-body">
              <p class="subtle">Nearby treatment facilities and crop suitability. No delivery or suitability is verified.</p>
              ${renderPlants(farmerData,res.watershed_id,res.crop)}
          </div></details>
        `;
      }catch(err){
        $('irrOutput').innerHTML=`<div class="note">${esc(err.message)}</div>`;
      }finally{
        if(currentRequest===requestId){
          $('irrCalculate').disabled=false;
          $('irrCalculate').textContent='Get my watering plan';
          $('irrOutput').scrollIntoView({block:'start',behavior:'smooth'});
        }
      }
    }

    ['irrWatershed','irrCrop','irrAcres','irrAreaUnit','irrSowingDate','irrMethod','irrLastIrr','irrSoilMoisture','irrSoil','irrWeather','irrRefDate'].forEach(id=>{
      const el=$(id);
      if(el)el.addEventListener(el.tagName==='INPUT'?'input':'change',()=>invalidate());
    });
    $('farmerPlanForm').addEventListener('submit',e=>{e.preventDefault();update();});
    $('irrFindArea').addEventListener('click',openFarmMap);
    $('irrLocate').addEventListener('click',detectLocation);
    $('farmOpenArea')?.addEventListener('click',openFarmMap);

    $('irrWatershed').addEventListener('change',()=>{
      const defSoil=R.WATERSHED_SOIL_DEFAULTS[$('irrWatershed').value];
      if(defSoil)$('irrSoil').value=defSoil;
      if(farmWs&&farmWs.value!==$('irrWatershed').value&&[...farmWs.options].some(o=>o.value===$('irrWatershed').value)){
        farmWs.value=$('irrWatershed').value;
        farmWs.dispatchEvent(new Event('change'));
      }
    });

    $('irrResetBtn').addEventListener('click',()=>{
      $('irrCrop').value='finger_millet';
      $('irrAcres').value='1';
      $('irrAreaUnit').value='acre';
      $('irrSowingDate').value=isoDaysAgo(45);
      $('irrMethod').value='drip';
      $('irrLastIrr').value=isoDaysAgo(5);
      $('irrSoilMoisture').value='';
      $('irrSoil').value=R.WATERSHED_SOIL_DEFAULTS[$('irrWatershed').value]||'red_sandy_loam';
      $('irrWeather').value='live';
      $('irrRefDate').value=isoDaysAgo(0);
      hasPlan=false;invalidate();
      $('irrOutput').innerHTML='<div class="farmer-placeholder"><strong>Your watering plan will appear here.</strong><p>Review the example values and calculate when ready.</p></div>';
    });

    if(farmWs){
      farmWs.addEventListener('change',()=>{
        const valid=[...$('irrWatershed').options].some(o=>o.value===farmWs.value);
        if($('irrWatershed').value!==farmWs.value){
          $('irrWatershed').value=valid?farmWs.value:'';
          if(valid)$('irrSoil').value=R.WATERSHED_SOIL_DEFAULTS[farmWs.value]||'red_sandy_loam';
          invalidate(valid?'Farm zone changed. Calculate a new plan.':'Choose one of the four agricultural zones to calculate a plan.');
          if(!valid){$('irrInputError').textContent='Watering plans are available for the four agricultural zones. Choose one in the form.';$('irrInputError').hidden=false;}
        }
      });
    }
  }

  return {mount,areaToAcres,inputError,forecastCovers,renderSimpleSchedule,locateWatershed};
})();
