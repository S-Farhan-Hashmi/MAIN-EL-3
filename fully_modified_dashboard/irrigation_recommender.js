'use strict';
/* Daily FAO-56 crop-specific soil-water balance and irrigation recommendation engine.
   Models wetted-zone fraction (drip/furrow), paddy percolation, realistic rain events,
   and 7-day forecast vs zero-rain comparison. No live farm sensor or verified STP delivery is assumed. */
window.IRRIGATION_RECOMMENDER=(()=>{
  const ACRE_TO_M2=4046.8564224;
  const MS_PER_DAY=86400000;

  const SOILS={
    red_sandy_loam:{
      id:'red_sandy_loam',
      name:'Red Sandy Loam (corridor upland baseline)',
      fc:0.21,
      pwp:0.09,
      awc_mm_m:120,
      infiltration_mm_day:45,
      source:'FAO-56 Table 19 (Sandy Loam); Ramanagara upland baseline (replace with SoilGrids 250m / Soil Health Card when measured)'
    },
    red_clay_loam:{
      id:'red_clay_loam',
      name:'Red Clay Loam',
      fc:0.32,
      pwp:0.17,
      awc_mm_m:150,
      infiltration_mm_day:25,
      source:'FAO-56 Table 19 (Clay Loam)'
    },
    alluvial_valley_loam:{
      id:'alluvial_valley_loam',
      name:'Valley Alluvial Loam',
      fc:0.27,
      pwp:0.13,
      awc_mm_m:140,
      infiltration_mm_day:35,
      source:'FAO-56 Table 19 (Loam)'
    },
    heavy_clay_loam:{
      id:'heavy_clay_loam',
      name:'Heavy Clay / Black Cotton Soil',
      fc:0.38,
      pwp:0.23,
      awc_mm_m:150,
      infiltration_mm_day:15,
      source:'FAO-56 Table 19 (Silty Clay / Clay)'
    }
  };

  const WATERSHED_SOIL_DEFAULTS={
    '05-ARK-AGR-01':'red_sandy_loam',
    '05-ARK-AGR-02':'red_sandy_loam',
    '05-ARK-AGR-03':'red_clay_loam',
    '05-ARK-AGR-04':'red_sandy_loam'
  };

  const CROPS={
    finger_millet:{
      id:'finger_millet',
      name:'Finger millet (Ragi)',
      source:'NABARD Ramanagara PLP 2025-26 + FAO-56 Tables 12 & 22 (Millet)',
      stages:[20,30,40,25],
      kc:{ini:0.35,mid:1.00,end:0.30},
      zr:{min:0.20,max:0.90},
      p:0.55,
      paddy:false,
      stp_suitability:'Moderate: suitable for treated effluent with secondary treatment and salinity (EC) check; avoid overhead spray near harvest.'
    },
    maize:{
      id:'maize',
      name:'Maize (Field)',
      source:'NABARD Ramanagara PLP 2025-26 + FAO-56 Tables 12 & 22 (Maize)',
      stages:[20,35,40,30],
      kc:{ini:0.30,mid:1.20,end:0.35},
      zr:{min:0.25,max:1.20},
      p:0.55,
      paddy:false,
      stp_suitability:'Moderate to High: grain crop with lower pathogen contact than raw vegetables; verify effluent EC/TDS and authorized delivery.'
    },
    pulses:{
      id:'pulses',
      name:'Pulses / Dry beans',
      source:'NABARD Ramanagara PLP 2025-26 + FAO-56 Tables 12 & 22 (Dry beans / pulses)',
      stages:[15,25,35,20],
      kc:{ini:0.40,mid:1.15,end:0.35},
      zr:{min:0.20,max:0.70},
      p:0.45,
      paddy:false,
      stp_suitability:'Moderate: sensitive to waterlogging and elevated salinity; drip or controlled furrow preferred after quality verification.'
    },
    rice:{
      id:'rice',
      name:'Rice / Paddy',
      source:'NABARD Ramanagara PLP 2025-26 + FAO-56 Tables 12 & 22 (Rice)',
      stages:[30,30,60,30],
      kc:{ini:1.05,mid:1.20,end:0.90},
      zr:{min:0.15,max:0.50},
      p:0.20,
      paddy:true,
      paddy_percolation_mm_day:2.0,
      stp_suitability:'Restricted: ponded paddy with unverified STP effluent risks salt and pathogen accumulation; requires formal water-quality clearance.'
    },
    tomato:{
      id:'tomato',
      name:'Tomato / Vegetables',
      source:'PMKSY Ramanagara Horticulture + FAO-56 Tables 12 & 22 (Tomato)',
      stages:[30,40,45,30],
      kc:{ini:0.60,mid:1.15,end:0.80},
      zr:{min:0.20,max:0.80},
      p:0.40,
      paddy:false,
      stp_suitability:'Strict caution (FAO wastewater guidance): fresh/raw-eaten produce requires verified pathogen, helminth and heavy-metal compliance before STP reuse.'
    },
    sugarcane:{
      id:'sugarcane',
      name:'Sugarcane',
      source:'PMKSY Ramanagara + FAO-56 Tables 12 & 22 (Sugarcane)',
      stages:[35,60,190,80],
      kc:{ini:0.40,mid:1.25,end:0.75},
      zr:{min:0.30,max:1.50},
      p:0.65,
      paddy:false,
      stp_suitability:'High (industrial/processed crop): suitable for drip-irrigated treated effluent once salinity (EC/SAR) and delivery permits are verified.'
    },
    mulberry:{
      id:'mulberry',
      name:'Mulberry (Sericulture)',
      source:'PMKSY Ramanagara Sericulture + FAO-56 perennial leaf crop analogue',
      stages:[15,25,35,15],
      kc:{ini:0.50,mid:1.05,end:0.85},
      zr:{min:0.30,max:1.20},
      p:0.50,
      paddy:false,
      stp_suitability:'High (non-food crop): suitable for treated effluent via drip or furrow if salinity and boron remain within safe agronomic limits.'
    }
  };

  const METHODS={
    drip:{id:'drip',name:'Drip irrigation',efficiency:0.90,wetted_fraction:0.55,raw_factor:0.40,note:'90% efficiency; wets ~55% of root zone with frequent light applications.'},
    sprinkler:{id:'sprinkler',name:'Sprinkler irrigation',efficiency:0.75,wetted_fraction:1.00,raw_factor:1.00,note:'75% efficiency; full-area wetting. Avoid overhead spray with unverified reclaimed water.'},
    furrow:{id:'furrow',name:'Furrow irrigation',efficiency:0.60,wetted_fraction:0.80,raw_factor:1.00,note:'60% efficiency; ~80% wetted root zone along crop rows.'},
    flood:{id:'flood',name:'Surface / flood irrigation',efficiency:0.50,wetted_fraction:1.00,raw_factor:1.00,note:'50% efficiency; higher deep percolation and conveyance loss.'}
  };

  const GROUNDWATER_EVIDENCE={
    '05-ARK-AGR-01':{current_stress:'unknown',historical_reference_label:null,station_id:'kgwa_manual_011111',sensor_evidence:'011111 (2025-12-01, 1.45 m bgl; unclassified)',reason:'No current validated stress label; archived sensor reading only.'},
    '05-ARK-AGR-02':{current_stress:'unknown',historical_reference_label:null,station_id:null,sensor_evidence:null,reason:'No linked groundwater well or current validated stress label.'},
    '05-ARK-AGR-03':{current_stress:'unknown',historical_reference_label:'critical',historical_reference_date:'2024-01-05',historical_reference_depth_m:9.2,station_id:'124800077192001',station_name:'Suggaunahalli',sensor_evidence:null,reason:'Archived observed/reference critical label (9.2 m bgl on 2024-01-05); current status unverified.'},
    '05-ARK-AGR-04':{current_stress:'unknown',historical_reference_label:null,station_id:'kgwa_manual_011118',sensor_evidence:'011118 (2026-10-21, 13.253 m bgl; unclassified)',reason:'No current validated stress label; deep archived reading (13.253 m bgl) warrants caution.'}
  };

  function parseDateUTC(str){
    if(!str||!/^\d{4}-\d{2}-\d{2}$/.test(str))return null;
    const [y,m,d]=str.split('-').map(Number);
    const dt=new Date(Date.UTC(y,m-1,d));
    return Number.isFinite(dt.getTime())?dt:null;
  }

  function formatDateUTC(dt){
    return dt.toISOString().slice(0,10);
  }

  function addDays(dt,n){
    return new Date(dt.getTime()+n*MS_PER_DAY);
  }

  function daysBetween(a,b){
    return Math.round((b.getTime()-a.getTime())/MS_PER_DAY);
  }

  function cropStage(crop,dap){
    const [l1,l2,l3,l4]=crop.stages;
    const total=l1+l2+l3+l4;
    if(dap<0)return {name:'Pre-sowing',index:0,dap,total_days:total,kc:crop.kc.ini,zr_m:crop.zr.min,progress_pct:0};
    if(dap<=l1)return {name:'Initial',index:1,dap,total_days:total,kc:crop.kc.ini,zr_m:crop.zr.min,progress_pct:Math.min(100,100*dap/total)};
    if(dap<=l1+l2){
      const f=(dap-l1)/l2;
      return {
        name:'Development',
        index:2,
        dap,
        total_days:total,
        kc:crop.kc.ini+f*(crop.kc.mid-crop.kc.ini),
        zr_m:crop.zr.min+f*(crop.zr.max-crop.zr.min),
        progress_pct:Math.min(100,100*dap/total)
      };
    }
    if(dap<=l1+l2+l3){
      return {name:'Mid-season',index:3,dap,total_days:total,kc:crop.kc.mid,zr_m:crop.zr.max,progress_pct:Math.min(100,100*dap/total)};
    }
    if(dap<=total){
      const f=(dap-l1-l2-l3)/l4;
      return {
        name:'Late-season',
        index:4,
        dap,
        total_days:total,
        kc:crop.kc.mid+f*(crop.kc.end-crop.kc.mid),
        zr_m:crop.zr.max,
        progress_pct:Math.min(100,100*dap/total)
      };
    }
    return {name:'Harvest / Post-maturity',index:5,dap,total_days:total,kc:crop.kc.end,zr_m:crop.zr.max,progress_pct:100};
  }

  function effectiveRain(rainMm,infiltrationCap=45){
    if(!Number.isFinite(rainMm)||rainMm<=2)return 0;
    const usable=Math.min(rainMm-2,infiltrationCap);
    return usable<=35?usable*0.85:29.75+(usable-35)*0.60;
  }

  function adjustedDepletionFraction(baseP,etcMm){
    return Math.min(0.80,Math.max(0.10,baseP+0.04*(5-etcMm)));
  }

  function buildHistoricalWeather(reuseData,watershedId,refDate,weatherMode='typical',days=7){
    const monthNum=refDate.getUTCMonth()+1;
    const climate=(reuseData?.climate||[]).filter(c=>c.watershed_id===watershedId&&Number(c.month.slice(5,7))===monthNum);
    let et0Day=4.2,rainWeek=0,sourceLabel='Regional fallback (ERA5/CHIRPS unavailable)';
    if(climate.length){
      const sorted=[...climate].sort((a,b)=>(a.et0_mm-a.rain_mm*0.7)-(b.et0_mm-b.rain_mm*0.7));
      const idx=weatherMode==='wet'?0:weatherMode==='dry'?sorted.length-1:Math.floor(sorted.length/2);
      const chosen=sorted[idx];
      et0Day=chosen.et0_mm/chosen.days;
      rainWeek=(chosen.rain_mm/chosen.days)*days;
      sourceLabel=`${chosen.month} ${weatherMode} historical analogue (ERA5 ET0 + CHIRPS)`;
    }
    // Distribute weekly historical rainfall into realistic discrete shower days rather than uniform daily drizzle
    const rainPattern=Array(days).fill(0);
    if(rainWeek>=2&&rainWeek<10){
      rainPattern[Math.min(2,days-1)]=rainWeek;
    }else if(rainWeek>=10&&rainWeek<35){
      rainPattern[1]=rainWeek*0.55;
      rainPattern[4]=rainWeek*0.45;
    }else if(rainWeek>=35){
      rainPattern[0]=rainWeek*0.30;
      rainPattern[2]=rainWeek*0.40;
      rainPattern[5]=rainWeek*0.30;
    }
    const out=[];
    for(let i=0;i<days;i++){
      out.push({
        date:formatDateUTC(addDays(refDate,i)),
        et0_mm:Number(et0Day.toFixed(2)),
        rain_mm:Number(rainPattern[i].toFixed(2))
      });
    }
    return {days:out,source:sourceLabel,is_live:false};
  }

  function simulateWaterBalance({crop,soil,method,sowingDate,refDate,lastIrrDate,soilMoisturePct,weatherDays}){
    const refDap=daysBetween(sowingDate,refDate);
    const refStage=cropStage(crop,refDap);
    const fw=crop.paddy?1.0:method.wetted_fraction;
    const tawRef=(soil.fc-soil.pwp)*refStage.zr_m*1000*fw;

    let initDepletion;
    let moistureSource;
    if(soilMoisturePct!==null&&soilMoisturePct!==''&&Number.isFinite(Number(soilMoisturePct))){
      const pct=Math.min(100,Math.max(0,Number(soilMoisturePct)));
      initDepletion=tawRef*(1-pct/100);
      moistureSource='Farmer-entered soil moisture';
    }else{
      const anchorDate=lastIrrDate&&lastIrrDate<=refDate?lastIrrDate:sowingDate;
      const elapsed=Math.max(0,Math.min(45,daysBetween(anchorDate,refDate)));
      const avgEt0=weatherDays.length?weatherDays.reduce((s,d)=>s+d.et0_mm,0)/weatherDays.length:4.2;
      let dep=0;
      for(let k=elapsed;k>=1;k--){
        const d=addDays(refDate,-k);
        const st=cropStage(crop,daysBetween(sowingDate,d));
        const tawD=(soil.fc-soil.pwp)*st.zr_m*1000*fw;
        const perc=crop.paddy?(crop.paddy_percolation_mm_day||2.0):0;
        dep=Math.min(tawD,Math.max(0,dep+st.kc*avgEt0+perc));
      }
      initDepletion=dep;
      moistureSource=lastIrrDate?'Estimated from last irrigation date (assuming field capacity after irrigation)':'Estimated from sowing date (no last irrigation date provided)';
    }

    let dep=Math.min(tawRef,Math.max(0,initDepletion));
    const schedule=[];
    let firstIrrDay=null;
    let firstIrrNetMm=0;

    for(let i=0;i<weatherDays.length;i++){
      const w=weatherDays[i];
      const dt=parseDateUTC(w.date);
      const dap=daysBetween(sowingDate,dt);
      const st=cropStage(crop,dap);
      const taw=(soil.fc-soil.pwp)*st.zr_m*1000*fw;
      const etc=st.kc*w.et0_mm;
      const perc=crop.paddy?(crop.paddy_percolation_mm_day||2.0):0;
      const pAdj=adjustedDepletionFraction(crop.p,etc);
      const raw=Math.max(3.0,pAdj*taw*(crop.paddy?1.0:method.raw_factor));
      const effRain=effectiveRain(w.rain_mm,soil.infiltration_mm_day);

      const depStart=dep;
      const rawBalance=depStart+etc+perc-effRain;
      const deepPerc=rawBalance<0?Math.abs(rawBalance):0;
      let depAfterEt=Math.max(0,rawBalance);
      let irrNet=0;
      let action='Monitor';

      if(dap>=0&&dap<=st.total_days){
        if(depAfterEt>=raw){
          irrNet=depAfterEt;
          depAfterEt=0;
          action='Irrigate';
          if(firstIrrDay===null){
            firstIrrDay={index:i,date:w.date,net_mm:irrNet};
            firstIrrNetMm=irrNet;
          }
        }else if(depAfterEt>=raw*0.82){
          action='Approaching threshold';
        }else if(effRain>2){
          action='Rain-fed / hold';
        }
      }else{
        action=dap<0?'Pre-sowing':'Post-maturity';
      }

      const depEnd=Math.min(taw,depAfterEt);
      dep=depEnd;

      const irrGross=irrNet/method.efficiency;
      schedule.push({
        date:w.date,
        dap,
        stage_name:st.name,
        kc:Number(st.kc.toFixed(2)),
        et0_mm:Number(w.et0_mm.toFixed(2)),
        etc_mm:Number(etc.toFixed(2)),
        rain_mm:Number(w.rain_mm.toFixed(2)),
        eff_rain_mm:Number(effRain.toFixed(2)),
        deep_perc_mm:Number(deepPerc.toFixed(1)),
        depletion_start_mm:Number(depStart.toFixed(1)),
        depletion_end_mm:Number(depEnd.toFixed(1)),
        raw_mm:Number(raw.toFixed(1)),
        taw_mm:Number(taw.toFixed(1)),
        irr_net_mm:Number(irrNet.toFixed(1)),
        irr_gross_mm:Number(irrGross.toFixed(1)),
        action
      });
    }

    return {
      refStage,
      tawRef,
      initDepletion,
      moistureSource,
      firstIrrDay,
      firstIrrNetMm,
      schedule
    };
  }

  function recommend(params,context={}){
    const watershedId=params.watershed_id||'05-ARK-AGR-03';
    const crop=CROPS[params.crop_id]||CROPS.finger_millet;
    const soilId=params.soil_id||WATERSHED_SOIL_DEFAULTS[watershedId]||'red_sandy_loam';
    const soil=SOILS[soilId]||SOILS.red_sandy_loam;
    const method=METHODS[params.irrigation_method]||METHODS.drip;
    const areaAcres=Number(params.area_acres);
    if(!Number.isFinite(areaAcres)||areaAcres<=0)throw Error('Enter a land area greater than 0 acres.');

    const refDate=parseDateUTC(params.reference_date)||parseDateUTC(new Date().toISOString().slice(0,10));
    const sowingDate=parseDateUTC(params.sowing_date);
    if(!sowingDate)throw Error('Enter a valid sowing date (YYYY-MM-DD).');
    const lastIrrDate=params.last_irrigation_date?parseDateUTC(params.last_irrigation_date):null;

    const areaM2=areaAcres*ACRE_TO_M2;
    const weatherPack=params.forecast_days&&params.forecast_days.length>=7
      ?{days:params.forecast_days.slice(0,7),source:params.forecast_source||'Live 7-day forecast',is_live:true}
      :buildHistoricalWeather(context.reuseData,watershedId,refDate,params.weather_mode||'typical',7);

    const withRain=simulateWaterBalance({
      crop,soil,method,sowingDate,refDate,lastIrrDate,
      soilMoisturePct:params.soil_moisture_pct,
      weatherDays:weatherPack.days
    });

    const dryDays=weatherPack.days.map(d=>({...d,rain_mm:0}));
    const withoutRain=simulateWaterBalance({
      crop,soil,method,sowingDate,refDate,lastIrrDate,
      soilMoisturePct:params.soil_moisture_pct,
      weatherDays:dryDays
    });

    const schedule=withRain.schedule.map(row=>({
      ...row,
      irr_m3:Number((row.irr_gross_mm*areaM2/1000).toFixed(1))
    }));

    const weeklyGrossMm=schedule.reduce((s,r)=>s+r.irr_gross_mm,0);
    const weeklyVolumeM3=schedule.reduce((s,r)=>s+r.irr_m3,0);
    const weeklyEtcMm=schedule.reduce((s,r)=>s+r.etc_mm,0);

    const totalNetWithRain=withRain.schedule.reduce((s,r)=>s+r.irr_net_mm,0);
    const totalNetNoRain=withoutRain.schedule.reduce((s,r)=>s+r.irr_net_mm,0);
    const netSavedMm=Math.max(0,totalNetNoRain-totalNetWithRain);
    const grossSavedM3=(netSavedMm/method.efficiency)*areaM2/1000;
    const totalForecastRain=weatherPack.days.reduce((s,d)=>s+d.rain_mm,0);
    const totalEffRain=withRain.schedule.reduce((s,r)=>s+r.eff_rain_mm,0);

    let daysPostponed=0;
    if(withoutRain.firstIrrDay&&withRain.firstIrrDay){
      daysPostponed=Math.max(0,withRain.firstIrrDay.index-withoutRain.firstIrrDay.index);
    }else if(withoutRain.firstIrrDay&&!withRain.firstIrrDay){
      daysPostponed=7-withoutRain.firstIrrDay.index;
    }

    let status='wait';
    let headline='Adequate soil moisture — no irrigation needed in the next 7 days';
    let nextDate=null;
    let daysUntil=null;
    let netDepthMm=0;
    if(withRain.refStage.dap<0){
      status='pre_sowing';
      headline='Crop not yet sown on planning start date';
    }else if(withRain.refStage.dap>withRain.refStage.total_days){
      status='post_harvest';
      headline='Crop past maturity cycle — irrigation not scheduled';
    }else if(withRain.firstIrrDay){
      daysUntil=withRain.firstIrrDay.index;
      nextDate=withRain.firstIrrDay.date;
      netDepthMm=withRain.firstIrrNetMm;
      status=daysUntil===0?'irrigate_now':'irrigate_soon';
      headline=daysUntil===0
        ?`Irrigate today — apply ${(netDepthMm/method.efficiency).toFixed(1)} mm (${((netDepthMm/method.efficiency)*areaM2/1000).toFixed(1)} m³)`
        :`Next irrigation in ${daysUntil} day${daysUntil===1?'':'s'} (${nextDate})`;
    }

    const grossDepthMm=netDepthMm/method.efficiency;
    const volumeM3=grossDepthMm*areaM2/1000;
    const volumeLitres=volumeM3*1000;
    const currentMoisturePct=withRain.tawRef>0
      ?Math.max(0,Math.min(100,100*(1-withRain.initDepletion/withRain.tawRef)))
      :100;
    const refRawMm=schedule[0]?.raw_mm??0;

    let rainSummary='No significant rainfall in the 7-day window; schedule is driven by crop ETc.';
    if(totalEffRain>0.5){
      if(daysPostponed>0&&netSavedMm>0.5){
        rainSummary=`Forecast rain (${totalForecastRain.toFixed(1)} mm) postpones irrigation by ${daysPostponed} day(s) and reduces 7-day demand by ${netSavedMm.toFixed(1)} mm (${grossSavedM3.toFixed(1)} m³).`;
      }else if(netSavedMm>0.5){
        rainSummary=`Forecast rain (${totalForecastRain.toFixed(1)} mm) reduces 7-day net irrigation by ${netSavedMm.toFixed(1)} mm (${grossSavedM3.toFixed(1)} m³).`;
      }else{
        rainSummary=`Light rainfall (${totalForecastRain.toFixed(1)} mm) partially offsets ETc without changing irrigation timing.`;
      }
    }

    const gw=(context.reuseData?.priority_evidence||[]).find(p=>p.watershed_id===watershedId)||GROUNDWATER_EVIDENCE[watershedId]||{
      current_stress:'unknown',
      reason:'No linked groundwater stress record for this watershed.'
    };

    return {
      watershed_id:watershedId,
      area_acres:areaAcres,
      area_m2:areaM2,
      reference_date:formatDateUTC(refDate),
      sowing_date:formatDateUTC(sowingDate),
      crop,
      soil,
      method,
      weather_source:weatherPack.source,
      is_live_weather:weatherPack.is_live,
      stage:withRain.refStage,
      soil_state:{
        taw_mm:Number(withRain.tawRef.toFixed(1)),
        raw_mm:Number(refRawMm.toFixed(1)),
        initial_depletion_mm:Number(withRain.initDepletion.toFixed(1)),
        current_moisture_pct:Number(currentMoisturePct.toFixed(1)),
        moisture_source:withRain.moistureSource
      },
      recommendation:{
        status,
        headline,
        next_irrigation_date:nextDate,
        days_until_irrigation:daysUntil,
        net_depth_mm:Number(netDepthMm.toFixed(1)),
        gross_depth_mm:Number(grossDepthMm.toFixed(1)),
        volume_m3:Number(volumeM3.toFixed(1)),
        volume_litres:Math.round(volumeLitres),
        weekly_gross_mm:Number(weeklyGrossMm.toFixed(1)),
        weekly_volume_m3:Number(weeklyVolumeM3.toFixed(1)),
        weekly_etc_mm:Number(weeklyEtcMm.toFixed(1)),
        efficiency_pct:Math.round(method.efficiency*100)
      },
      rainfall_adjustment:{
        total_forecast_rain_mm:Number(totalForecastRain.toFixed(1)),
        effective_rain_mm:Number(totalEffRain.toFixed(1)),
        net_saved_mm:Number(netSavedMm.toFixed(1)),
        gross_saved_m3:Number(grossSavedM3.toFixed(1)),
        days_postponed:daysPostponed,
        summary:rainSummary
      },
      groundwater_advisory:gw,
      schedule,
      assumptions:[
        `Soil profile: ${soil.name} (FC ${(soil.fc*100).toFixed(0)}%, PWP ${(soil.pwp*100).toFixed(0)}%, AWC ${soil.awc_mm_m} mm/m). ${soil.source}.`,
        `Crop parameters: ${crop.name} — stages ${crop.stages.join('/')} days, Kc ${crop.kc.ini}/${crop.kc.mid}/${crop.kc.end}, root depth ${crop.zr.min}–${crop.zr.max} m, base MAD p=${crop.p}${crop.paddy?' (paddy percolation '+crop.paddy_percolation_mm_day+' mm/day)':''}.`,
        `Application method: ${method.name} (${Math.round(method.efficiency*100)}% efficiency, ${Math.round((crop.paddy?1:method.wetted_fraction)*100)}% wetted root zone).`,
        `Soil moisture initialization: ${withRain.moistureSource}.`,
        `Weather basis: ${weatherPack.source}.`
      ]
    };
  }

  return {SOILS,CROPS,METHODS,WATERSHED_SOIL_DEFAULTS,GROUNDWATER_EVIDENCE,cropStage,effectiveRain,recommend};
})();
