/* Unit tests for the FAO-56 crop-specific irrigation recommendation engine. */
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const ROOT = path.resolve(__dirname, "..");
const read=f=>fs.readFileSync(path.join(ROOT,f),'utf8');
const window={};
const context=vm.createContext({window,console,Intl,Math,Number,Date});
vm.runInContext(read('farmer_reuse_snapshot.js'),context);
vm.runInContext(read('irrigation_recommender.js'),context);
vm.runInContext(read('irrigation_ui.js'),context);

const R=window.IRRIGATION_RECOMMENDER;
const reuseData=window.FARMER_REUSE_DATA;

// 1. Verify crop & soil databases
assert(Object.keys(R.CROPS).length>=7,'Expected at least 7 regional crops');
assert(Object.keys(R.SOILS).length>=4,'Expected at least 4 soil profiles');
assert.equal(R.CROPS.finger_millet.kc.mid,1.00);
assert.equal(R.CROPS.maize.kc.mid,1.20);
assert.equal(R.CROPS.rice.kc.mid,1.20);
assert.equal(R.CROPS.pulses.kc.mid,1.15);

// 2. Growth stage progression check for Finger millet (20/30/40/25 = 115 days)
const stIni=R.cropStage(R.CROPS.finger_millet,10);
assert.equal(stIni.name,'Initial');
assert.equal(stIni.kc,0.35);
const stMid=R.cropStage(R.CROPS.finger_millet,60);
assert.equal(stMid.name,'Mid-season');
assert.equal(stMid.kc,1.00);
assert.equal(stMid.zr_m,0.90);
const stPost=R.cropStage(R.CROPS.finger_millet,130);
assert.equal(stPost.name,'Harvest / Post-maturity');

// 3. Dry scenario with low soil moisture triggers immediate irrigation
const dryNow=R.recommend({
  watershed_id:'05-ARK-AGR-03',
  crop_id:'maize',
  area_acres:2,
  sowing_date:'2026-10-01',
  reference_date:'2026-11-28',
  irrigation_method:'drip',
  soil_moisture_pct:25,
  weather_mode:'dry'
},{reuseData});
assert.equal(dryNow.recommendation.status,'irrigate_now');
assert.equal(dryNow.recommendation.days_until_irrigation,0);
assert(dryNow.recommendation.volume_m3>0);
assert.equal(dryNow.schedule.length,7);
assert.equal(dryNow.groundwater_advisory.historical_reference_label,'critical');

// 4. Forecast rainfall postpones irrigation and reduces volume
const dryForecast=Array.from({length:7},(_,i)=>({date:`2026-11-${28+i}`,et0_mm:4.5,rain_mm:0}));
const rainyForecast=Array.from({length:7},(_,i)=>({date:`2026-11-${28+i}`,et0_mm:4.5,rain_mm:i===0?30:i===2?20:0}));
const noRainRec=R.recommend({
  watershed_id:'05-ARK-AGR-01',
  crop_id:'finger_millet',
  area_acres:1,
  sowing_date:'2026-10-15',
  reference_date:'2026-11-28',
  irrigation_method:'furrow',
  soil_moisture_pct:55,
  forecast_days:dryForecast
},{reuseData});
const withRainRec=R.recommend({
  watershed_id:'05-ARK-AGR-01',
  crop_id:'finger_millet',
  area_acres:1,
  sowing_date:'2026-10-15',
  reference_date:'2026-11-28',
  irrigation_method:'furrow',
  soil_moisture_pct:55,
  forecast_days:rainyForecast
},{reuseData});
assert(withRainRec.rainfall_adjustment.effective_rain_mm>0);
assert(withRainRec.rainfall_adjustment.gross_saved_m3>0);
assert(withRainRec.rainfall_adjustment.days_postponed>0||withRainRec.recommendation.status==='wait');

// 5. Drip wetted-zone scheduling triggers lighter, more realistic applications than flood
const dripRec=R.recommend({watershed_id:'05-ARK-AGR-01',crop_id:'tomato',area_acres:1,sowing_date:'2026-10-15',reference_date:'2026-11-28',irrigation_method:'drip',soil_moisture_pct:50,weather_mode:'dry'},{reuseData});
const floodRec=R.recommend({watershed_id:'05-ARK-AGR-01',crop_id:'tomato',area_acres:1,sowing_date:'2026-10-15',reference_date:'2026-11-28',irrigation_method:'flood',soil_moisture_pct:50,weather_mode:'dry'},{reuseData});
assert(dripRec.soil_state.taw_mm<floodRec.soil_state.taw_mm,'Drip wets a smaller root-zone fraction than flood');
assert(dripRec.recommendation.weekly_volume_m3<floodRec.recommendation.weekly_volume_m3,'Drip uses less gross water than flood');

// 6. Invalid area throws
assert.throws(()=>R.recommend({watershed_id:'05-ARK-AGR-01',crop_id:'maize',area_acres:0,sowing_date:'2026-10-01',reference_date:'2026-11-28'},{reuseData}));

// Farmer-first inputs accept local land units, fractions and safe date ranges.
const UI=window.IRRIGATION_UI;
vm.runInContext(read('farmer_snapshot.js'),context);
const features=window.FARMER_DATA.features;
for(const zone of reuseData.land){
  const match=UI.locateWatershed(features,zone.cropland_reference_lat,zone.cropland_reference_lon);
  assert.equal(match.status,'match');assert.equal(match.id,zone.watershed_id);
}
assert.equal(UI.locateWatershed(features,0,0).status,'outside');
assert.equal(UI.locateWatershed(features,12.8,77.4,3000).status,'inaccurate');
assert.equal(UI.locateWatershed(features,NaN,77.4).status,'invalid');
const synthetic=[{id:'zone',rings:[[[77,12],[78,12],[78,13],[77,13]],[[77.4,12.4],[77.6,12.4],[77.6,12.6],[77.4,12.6]]]}];
assert.equal(UI.locateWatershed(synthetic,12.5,77.5).status,'outside');
assert.equal(UI.locateWatershed(synthetic,12.0001,77.2,100).status,'near_boundary');
assert.equal(UI.locateWatershed([...synthetic,...synthetic],12.1,77.1).status,'ambiguous');
assert.equal(UI.areaToAcres('40','gunta'),1);
assert.equal(UI.areaToAcres('0.05','acre'),0.05);
assert(Math.abs(UI.areaToAcres('1','hectare')-2.4710538)<1e-6);
assert(Math.abs(UI.areaToAcres('4046.8564224','sqm')-1)<1e-9);
for(const value of ['','0','-1','abc'])assert.equal(UI.areaToAcres(value,'acre'),null);
const valid={watershed_id:'05-ARK-AGR-03',crop_id:'finger_millet',area_acres:1.1,sowing_date:'2026-11-29',reference_date:'2026-11-29',last_irrigation_date:null,soil_moisture_pct:null};
assert.equal(UI.inputError(valid),null);
assert.equal(UI.inputError({...valid,last_irrigation_date:'2026-12-01'})[0],'irrLastIrr');
assert.equal(UI.inputError({...valid,sowing_date:'2026-02-30'})[0],'irrSowingDate');
assert.equal(UI.inputError({...valid,soil_moisture_pct:101})[0],'irrSoilMoisture');
const sevenDays=Array.from({length:7},(_,i)=>{const d=new Date('2026-11-29T00:00:00Z');d.setUTCDate(d.getUTCDate()+i);return {date:d.toISOString().slice(0,10),et0_mm:4,rain_mm:0};});
assert(UI.forecastCovers(sevenDays,'2026-11-29'));assert(!UI.forecastCovers(sevenDays,'2026-11-30'));assert(!UI.forecastCovers(sevenDays.slice(0,6),'2026-11-29'));
const simple=UI.renderSimpleSchedule(dryNow);
assert.equal((simple.match(/class="farmer-day /g)||[]).length,7);
assert.match(simple,/About .* L/);assert.match(simple,/Water/);
const uiSource=read('irrigation_ui.js');
assert.match(uiSource,/id="farmerPlanForm" novalidate/);assert.match(uiSource,/id="irrAreaUnit"/);assert.match(uiSource,/Get my watering plan/);
assert.match(uiSource,/id="irrLocate"/);
assert.match(uiSource,/<details class="portal-disclosure section farmer-settings" id="irrAdvanced">/);
assert.match(read('gis_ui.js'),/<details class="portal-disclosure section farmer-area" id="farmerAreaDetails">/);

console.log('PASS: FAO-56 crop stages, soil-water balance, rainfall postponement, groundwater advisory, and farmer-friendly unit, input, forecast and schedule checks.');
