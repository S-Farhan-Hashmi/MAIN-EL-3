/**
 * Vrishabhavathi Water Intelligence Dashboard
 * app.js - Application State, ECharts Visualizations, Leaflet GIS Map, and Data Wiring
 *
 * Implements:
 * 1. Multi-lake selector with dynamic charts, diagnostics, and real August 2026 forecast injection.
 * 2. Proper Q10–Q90 uncertainty band on groundwater hydrograph.
 * 3. Expired groundwater forecast auditing (targets 2013–2024 past relative to Oct 2026).
 * 4. Honest stress summary distinguishing active vs discontinued wells and historical models.
 * 5. Functional empirical scenario simulator (rainfall multiplier, horizon, percentile recalibration)
 *    with complete state reset on Reset Baseline.
 * 6. Interactive CHIRPS rainfall recharge buffer layer on Leaflet GIS map.
 * 7. Side-by-side presentation of lake model evaluation experiments (Holdout n=618 vs Final July 2026 n=131).
 */

// Global State
const state = {
  metadata: null,
  wells: [],
  timeSeries: {},
  rainfall: {},
  models: [],
  lakeQuality: null,
  stpData: null,
  selectedStationId: null,
  selectedLakeId: 'kengeritank',
  selectedStpId: 'BWSSB-VV-DOD-40',
  stpChartMode: 'history', // 'history' | 'test'
  latestStpPrediction: null,
  dateFilter: 'all', // 'all', 'last5', '2010_2024'
  selectedLakeParam: 'bod',
  activeLayers: {
    wells: true,
    watersheds: false,
    recharge: false,
    stps: true
  },
  scenario: {
    rainfallMult: 1.0,
    horizon: 'next',
    percentiles: '75_90',
    isSimulated: false,
    simulatedResult: null
  },
  map: null,
  mapMarkers: {},
  rechargeLayers: [],
  stpMarkers: [],
  echartsInstances: {
    hydrograph: null,
    lake: null,
    stp: null
  }
};

// Fixed Semantic Project Color Tokens
const COLORS = {
  safe: '#0D8267',         // Emerald
  watch: '#D97706',        // Amber
  critical: '#DC2626',     // Crimson
  unknown: '#64748B',      // Slate
  observed: '#0F172A',     // Obsidian Navy
  forecast: '#0E7490',     // Oceanic Teal
  forecastBand: 'rgba(14, 116, 144, 0.18)',
  scenarioForecast: '#D97706', // Amber Gold for simulated scenario
  persistence: '#94A3B8',  // Slate Gray
  recharge: '#06B6D4',     // Cyan
  cardBorder: '#E2E8F0',
  insetWell: '#F1F5F9'
};

/**
 * Initialize application on DOM ready
 */
document.addEventListener('DOMContentLoaded', async () => {
  setupEventListeners();
  await loadDashboardData();
  initMap();
  renderAll();
  window.addEventListener('resize', handleResize);
});

/**
 * Load JSON data files with comprehensive error and empty state handling
 */
async function loadDashboardData() {
  showLoading(true);
  try {
    const fetchJson = async (filename) => {
      try {
        const res = await fetch(`./data/${filename}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return await res.json();
      } catch (err) {
        console.warn(`Could not load ./data/${filename}:`, err);
        return null;
      }
    };

    const [metadata, wells, timeSeries, rainfall, models, lakeQuality, stpData] = await Promise.all([
      fetchJson('metadata.json'),
      fetchJson('wells.json'),
      fetchJson('time_series.json'),
      fetchJson('rainfall.json'),
      fetchJson('models.json'),
      fetchJson('lake_quality.json'),
      fetchJson('stp_data.json')
    ]);

    state.metadata = metadata;
    state.wells = wells || [];
    state.timeSeries = timeSeries || {};
    state.rainfall = rainfall || {};
    state.models = models || [];
    state.lakeQuality = lakeQuality;
    state.stpData = stpData;

    if (!wells || wells.length === 0) {
      renderEmptyState('wellsTableContainer', 'gw_tidy.csv / wells.json', 'No groundwater station records found. Verify that export_dashboard_data.py has generated data/wells.json.');
    }

    // Default selection: Prefer active well with 2024 readings
    if (state.wells.length > 0) {
      const activeWell = state.wells.find(w => !w.is_stale) || state.wells[0];
      state.selectedStationId = activeWell.station_id;
    }

    // Default lake selection
    if (state.lakeQuality && state.lakeQuality.lake_id) {
      state.selectedLakeId = state.lakeQuality.lake_id;
    }
  } catch (globalErr) {
    console.error('Fatal data loading error:', globalErr);
  } finally {
    showLoading(false);
  }
}

/**
 * Setup UI Event Listeners
 */
function setupEventListeners() {
  // Date range selector for groundwater
  const dateFilterSelect = document.getElementById('dateFilterSelect');
  if (dateFilterSelect) {
    dateFilterSelect.addEventListener('change', (e) => {
      state.dateFilter = e.target.value;
      renderHydrograph();
    });
  }

  // Lake parameter selector
  const lakeParamSelect = document.getElementById('lakeParamSelect');
  if (lakeParamSelect) {
    lakeParamSelect.addEventListener('change', (e) => {
      state.selectedLakeParam = e.target.value;
      renderLakeQualityCard();
      renderKpiCards();
    });
  }

  // Multi-lake selector
  const lakeSelect = document.getElementById('lakeSelect');
  if (lakeSelect) {
    lakeSelect.addEventListener('change', (e) => {
      state.selectedLakeId = e.target.value;
      renderLakeQualityCard();
      renderKpiCards();
    });
  }

  // Export CSV buttons
  const btnExport = document.getElementById('btnExportWellCsv');
  if (btnExport) btnExport.addEventListener('click', exportSelectedWellCsv);

  const btnHeaderExport = document.getElementById('btnHeaderExport');
  if (btnHeaderExport) btnHeaderExport.addEventListener('click', exportSelectedWellCsv);

  // Search input
  const searchInput = document.getElementById('dashboardSearchInput');
  if (searchInput) {
    searchInput.addEventListener('input', (e) => {
      filterWellsTable(e.target.value.toLowerCase().trim());
    });
  }

  // Scenario Slider: Rainfall Multiplier
  const sliderRainfall = document.getElementById('sliderRainfall');
  const valRainfall = document.getElementById('valRainfall');
  if (sliderRainfall && valRainfall) {
    sliderRainfall.addEventListener('input', (e) => {
      const mult = (e.target.value / 100).toFixed(2);
      const pct = Math.round((mult - 1.0) * 100);
      valRainfall.textContent = `${mult}× (${pct >= 0 ? '+' : ''}${pct}%)`;
      state.scenario.rainfallMult = parseFloat(mult);
    });
  }

  // Scenario Dropdown: Forecast Horizon
  const horizonSelect = document.getElementById('scenarioHorizonSelect');
  if (horizonSelect) {
    horizonSelect.addEventListener('change', (e) => {
      state.scenario.horizon = e.target.value;
    });
  }

  // Scenario Dropdown: Threshold Percentiles
  const thresholdSelect = document.getElementById('scenarioThresholdSelect');
  if (thresholdSelect) {
    thresholdSelect.addEventListener('change', (e) => {
      state.scenario.percentiles = e.target.value;
    });
  }

  // Reset Scenario Button (Completely resets JS state variables and UI controls)
  const btnResetScenario = document.getElementById('btnResetScenario');
  if (btnResetScenario) {
    btnResetScenario.addEventListener('click', resetScenarioSimulation);
  }

  // Trigger Scenario Simulation Button
  const btnRunScenario = document.getElementById('btnRunScenario');
  if (btnRunScenario) {
    btnRunScenario.addEventListener('click', runScenarioSimulation);
  }

  // Map layer toggle buttons
  const toggleWells = document.getElementById('toggleLayerWells');
  if (toggleWells) {
    toggleWells.addEventListener('click', () => {
      state.activeLayers.wells = !state.activeLayers.wells;
      toggleLayerState(toggleWells, state.activeLayers.wells);
      updateMapLayers();
    });
  }

  const toggleWatersheds = document.getElementById('toggleLayerWatersheds');
  if (toggleWatersheds) {
    toggleWatersheds.addEventListener('click', () => {
      state.activeLayers.watersheds = !state.activeLayers.watersheds;
      toggleLayerState(toggleWatersheds, state.activeLayers.watersheds);
      updateMapLayers();
    });
  }

  const toggleRecharge = document.getElementById('toggleLayerRecharge');
  if (toggleRecharge) {
    toggleRecharge.addEventListener('click', () => {
      state.activeLayers.recharge = !state.activeLayers.recharge;
      toggleLayerState(toggleRecharge, state.activeLayers.recharge);
      updateMapLayers();
    });
  }

  const toggleStps = document.getElementById('toggleLayerStps');
  if (toggleStps) {
    toggleStps.addEventListener('click', () => {
      state.activeLayers.stps = !state.activeLayers.stps;
      toggleLayerState(toggleStps, state.activeLayers.stps);
      updateMapLayers();
    });
  }

  // Doddabele STP Interactive Predictor controls
  const stpSelect = document.getElementById('stpSelect');
  if (stpSelect) {
    stpSelect.addEventListener('change', (e) => {
      state.selectedStpId = e.target.value;
      syncStpDefaultsForPlant();
      runLiveStpPrediction();
      renderStpChart();
    });
  }

  const stpDateInput = document.getElementById('stpDateInput');
  if (stpDateInput) {
    stpDateInput.addEventListener('change', () => {
      autoLookupStpRainfall();
      runLiveStpPrediction();
    });
  }

  ['stpPrevInflow', 'stpRainfallMm', 'stpRain3dMm', 'stpPowerFlag', 'stpMaintFlag'].forEach(id => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener('input', runLiveStpPrediction);
      el.addEventListener('change', runLiveStpPrediction);
    }
  });

  const btnStpPresetLatest = document.getElementById('btnStpPresetLatest');
  if (btnStpPresetLatest) {
    btnStpPresetLatest.addEventListener('click', () => {
      const plant = state.stpData?.plants?.find(p => p.stp_id === state.selectedStpId);
      if (plant && plant.latest) {
        document.getElementById('stpDateInput').value = plant.latest.date;
        document.getElementById('stpPrevInflow').value = plant.latest.inlet_flow_mld ?? (plant.design_capacity_mld * 0.9);
        document.getElementById('stpPowerFlag').checked = false;
        document.getElementById('stpMaintFlag').checked = false;
        autoLookupStpRainfall();
        runLiveStpPrediction();
      }
    });
  }

  const btnStpPresetStorm = document.getElementById('btnStpPresetStorm');
  if (btnStpPresetStorm) {
    btnStpPresetStorm.addEventListener('click', () => {
      const cap = state.selectedStpId === 'BWSSB-VV-DOD-40' ? 40.0 : 20.0;
      document.getElementById('stpDateInput').value = '2026-09-15';
      autoLookupStpRainfall();
      document.getElementById('stpPrevInflow').value = (cap * 1.03).toFixed(1);
      document.getElementById('stpRainfallMm').value = '85.0';
      document.getElementById('stpRain3dMm').value = '165.0';
      document.getElementById('stpPowerFlag').checked = false;
      document.getElementById('stpMaintFlag').checked = false;
      runLiveStpPrediction();
    });
  }

  const btnStpChartHistory = document.getElementById('btnStpChartHistory');
  const btnStpChartTest = document.getElementById('btnStpChartTest');
  if (btnStpChartHistory && btnStpChartTest) {
    btnStpChartHistory.addEventListener('click', () => {
      state.stpChartMode = 'history';
      toggleLayerState(btnStpChartHistory, true);
      toggleLayerState(btnStpChartTest, false);
      renderStpChart();
    });
    btnStpChartTest.addEventListener('click', () => {
      state.stpChartMode = 'test';
      toggleLayerState(btnStpChartTest, true);
      toggleLayerState(btnStpChartHistory, false);
      renderStpChart();
    });
  }

  const btnExportStpCsv = document.getElementById('btnExportStpCsv');
  if (btnExportStpCsv) {
    btnExportStpCsv.addEventListener('click', exportStpTestCsv);
  }
}

function toggleLayerState(btn, isActive) {
  if (isActive) {
    btn.classList.add('bg-primary-container', 'text-on-primary-container');
    btn.classList.remove('bg-surface-container-lowest', 'text-on-surface-variant');
  } else {
    btn.classList.remove('bg-primary-container', 'text-on-primary-container');
    btn.classList.add('bg-surface-container-lowest', 'text-on-surface-variant');
  }
}

/**
 * Functional Hydrological Sensitivity Simulation Engine
 * Uses rainfall multiplier, forecast horizon, and station quantile thresholds
 */
function runScenarioSimulation() {
  const btn = document.getElementById('btnRunScenario');
  const notice = document.getElementById('scenarioNotice');
  if (!btn) return;

  const well = state.wells.find(w => w.station_id === state.selectedStationId) || state.wells[0];
  if (!well) return;

  const originalContent = btn.innerHTML;
  btn.innerHTML = `<span class="material-symbols-outlined text-[18px] animate-spin">sync</span><span>Calculating...</span>`;
  btn.disabled = true;

  try {
    const rfMult = state.scenario.rainfallMult;
    const rfDiff = rfMult - 1.0;
    const horizon = state.scenario.horizon;
    const percentiles = state.scenario.percentiles;

    // Empirical sensitivity: In Vrishabhavathi corridor, higher rainfall recharge raises water table (- depth)
    // Deep bore wells (~15-35m): sensitivity ~ -2.0m per +1.0x rainfall delta
    // Shallow dug wells (~2-12m): sensitivity ~ -3.5m per +1.0x rainfall delta
    const elasticity = (well.well_type === 'Dug Well' ? -3.5 : -2.0);
    const depthShift = elasticity * rfDiff;

    // Forecast Horizon expansion
    const isTwoAhead = (horizon === 'two_ahead');
    const bandMultiplier = isTwoAhead ? 1.45 : 1.0;
    const horizonDays = isTwoAhead ? 260 : (well.forecast?.horizon_days || 131);
    const horizonWeeks = (horizonDays / 7).toFixed(1);

    // Baseline forecast values
    const baseQ50 = well.forecast?.q50 || well.latest_reading?.depth_m || 20.0;
    const baseQ10 = well.forecast?.q10 || (baseQ50 - 3.5);
    const baseQ90 = well.forecast?.q90 || (baseQ50 + 5.0);

    // Simulated Q50
    const q50Sim = Math.max(0.4, Math.round((baseQ50 + depthShift) * 100) / 100);
    const spreadLow = (baseQ50 - baseQ10) * bandMultiplier;
    const spreadHigh = (baseQ90 - baseQ50) * bandMultiplier;
    const q10Sim = Math.max(0.2, Math.round((q50Sim - spreadLow) * 100) / 100);
    const q90Sim = Math.round((q50Sim + spreadHigh) * 100) / 100;

    // Compute station historical thresholds based on selected percentile rule
    const readings = state.timeSeries[well.station_id] || [];
    const depths = readings.map(r => r.depth_to_water_m).filter(d => d !== null && d !== undefined).sort((a, b) => a - b);
    
    let pWatchVal = 0.75;
    let pCritVal = 0.90;
    if (percentiles === '70_85') { pWatchVal = 0.70; pCritVal = 0.85; }
    else if (percentiles === '80_95') { pWatchVal = 0.80; pCritVal = 0.95; }

    const getPct = (arr, p) => arr.length ? arr[Math.min(arr.length - 1, Math.floor(arr.length * p))] : 20.0;
    const thrWatchSim = Math.round(getPct(depths, pWatchVal) * 10) / 10;
    const thrCritSim = Math.round(getPct(depths, pCritVal) * 10) / 10;

    // Simulated stress classification
    let levelSim = 'safe';
    if (q50Sim >= thrCritSim) levelSim = 'critical';
    else if (q50Sim >= thrWatchSim) levelSim = 'watch';

    state.scenario.isSimulated = true;
    state.scenario.simulatedResult = {
      rfMult,
      horizon,
      percentiles,
      depthShift,
      q50Sim,
      q10Sim,
      q90Sim,
      thrWatchSim,
      thrCritSim,
      levelSim,
      horizonDays,
      horizonWeeks,
      targetDate: well.forecast?.target_date || '2024-05-15'
    };

    // Update UI alert notice with detailed transparent simulation summary
    if (notice) {
      notice.classList.remove('hidden');
      notice.innerHTML = `
        <div class="flex items-start gap-3">
          <span class="material-symbols-outlined text-[22px] text-amber-700 mt-0.5">tune</span>
          <div class="flex-1">
            <div class="flex items-center gap-2">
              <strong class="text-amber-900 font-semibold text-[13px]">Hydrological Sensitivity Simulation Active</strong>
              <span class="px-2 py-0.5 bg-amber-200 text-amber-900 font-mono text-[10px] rounded font-semibold">Simulated Run</span>
            </div>
            <p class="text-[12px] text-amber-800 mt-1">
              • <strong>Rainfall Anomaly:</strong> ${rfMult}× (${rfDiff >= 0 ? '+' : ''}${Math.round(rfDiff * 100)}%) shifts estimated water depth by <strong>${depthShift >= 0 ? '+' : ''}${depthShift.toFixed(2)} m</strong>.<br/>
              • <strong>Forecast Horizon:</strong> ${isTwoAhead ? 'Two seasons ahead (~260 days, uncertainty band expands 1.45×)' : 'Nominal next season (~131 days)'}.<br/>
              • <strong>Calibrated Percentiles:</strong> Watch = P${Math.round(pWatchVal*100)} (${thrWatchSim}m), Critical = P${Math.round(pCritVal*100)} (${thrCritSim}m).<br/>
              • <strong>Simulated Water Depth:</strong> <strong class="font-mono text-amber-950">${q50Sim.toFixed(2)} m q50</strong> (10-90%: [${q10Sim.toFixed(1)} – ${q90Sim.toFixed(1)} m]) → Simulated Stress Level: <strong class="uppercase font-mono font-bold ${levelSim === 'critical' ? 'text-red-700' : (levelSim === 'watch' ? 'text-amber-700' : 'text-emerald-700')}">${levelSim}</strong>.
            </p>
            <span class="block text-[10px] text-amber-700/80 mt-1 italic">Note: Empirical sensitivity calculation for scenario exploration; does not replace calibrated field readings.</span>
          </div>
        </div>
      `;
    }

    // Update charts and KPIs
    renderHydrograph();
    renderKpiCards();
  } catch (err) {
    console.error('Scenario calculation error:', err);
  } finally {
    btn.innerHTML = originalContent;
    btn.disabled = false;
  }
}

/**
 * Reset Scenario Simulation completely
 */
function resetScenarioSimulation() {
  state.scenario.rainfallMult = 1.0;
  state.scenario.horizon = 'next';
  state.scenario.percentiles = '75_90';
  state.scenario.isSimulated = false;
  state.scenario.simulatedResult = null;

  const sliderRainfall = document.getElementById('sliderRainfall');
  const valRainfall = document.getElementById('valRainfall');
  if (sliderRainfall && valRainfall) {
    sliderRainfall.value = 100;
    valRainfall.textContent = '1.00× (Normal)';
  }

  const horizonSelect = document.getElementById('scenarioHorizonSelect');
  if (horizonSelect) horizonSelect.value = 'next';

  const thresholdSelect = document.getElementById('scenarioThresholdSelect');
  if (thresholdSelect) thresholdSelect.value = '75_90';

  const notice = document.getElementById('scenarioNotice');
  if (notice) notice.classList.add('hidden');

  renderHydrograph();
  renderKpiCards();
}

/**
 * Main render function
 */
function renderAll() {
  renderHeaderMeta();
  renderStressSummaryBar();
  renderKpiCards();
  renderModelCards();
  renderHydrograph();
  renderMapMarkers();
  renderLakeQualityCard();
  renderStpModule();
  renderWellsTable();
  renderSubBasinTable();
}

/**
 * Render Header and Meta Info
 */
function renderHeaderMeta() {
  const asOfChip = document.getElementById('headerDataAsOf');
  if (asOfChip) {
    asOfChip.textContent = 'GW: Aug 2024 • Lake: Jul 2026 • STP: Jan 2023';
  }

  const metaSpan = document.getElementById('metaRecordSpan');
  if (metaSpan) {
    metaSpan.textContent = state.metadata?.record_span || '1987-2024 (37 yrs)';
  }

  const metaCount = document.getElementById('metaWellCount');
  if (metaCount) {
    metaCount.textContent = `${state.wells.length} Wells`;
  }
}

/**
 * Render Sidebar Stress Summary Bar (Honest Historical Archive View)
 */
function renderStressSummaryBar() {
  const counts = state.metadata?.stress_counts || { safe: 1, watch: 0, critical: 3, unknown: 4 };
  const total = Math.max(1, (counts.safe + counts.watch + counts.critical + counts.unknown));

  const pctSafe = ((counts.safe / total) * 100).toFixed(0);
  const pctWatch = ((counts.watch / total) * 100).toFixed(0);
  const pctCrit = ((counts.critical / total) * 100).toFixed(0);
  const pctUnk = ((counts.unknown / total) * 100).toFixed(0);

  const barContainer = document.getElementById('sidebarStressBar');
  if (barContainer) {
    barContainer.innerHTML = `
      <div class="flex items-center justify-between mb-1.5 font-label-sm text-label-sm">
        <span class="text-outline font-medium">Historical Model Stress Archive</span>
        <span class="font-code-sm text-code-sm text-amber-700 font-semibold">Expired (Oct 2026)</span>
      </div>
      <div class="w-full bg-surface-container-highest h-2.5 rounded-full overflow-hidden flex shadow-inner">
        <div style="width: ${pctSafe}%; background-color: ${COLORS.safe}; opacity: 0.75;" title="Historical Safe: ${counts.safe}"></div>
        <div style="width: ${pctWatch}%; background-color: ${COLORS.watch}; opacity: 0.75;" title="Historical Watch: ${counts.watch}"></div>
        <div style="width: ${pctCrit}%; background-color: ${COLORS.critical}; opacity: 0.75;" title="Historical Critical: ${counts.critical}"></div>
        <div style="width: ${pctUnk}%; background-color: ${COLORS.unknown}; opacity: 0.75;" title="Unknown / Discontinued: ${counts.unknown}"></div>
      </div>
      <div class="grid grid-cols-4 gap-1 mt-2 text-center font-code-sm text-[10px]">
        <div class="flex items-center justify-center gap-1 text-[#0D8267]">
          <span class="w-1.5 h-1.5 rounded-full bg-[#0D8267]"></span>
          <span>${counts.safe} Safe</span>
        </div>
        <div class="flex items-center justify-center gap-1 text-[#B45309]">
          <span class="w-1.5 h-1.5 rounded-full bg-[#D97706]"></span>
          <span>${counts.watch} Watch</span>
        </div>
        <div class="flex items-center justify-center gap-1 text-[#DC2626]">
          <span class="w-1.5 h-1.5 rounded-full bg-[#DC2626]"></span>
          <span>${counts.critical} Crit</span>
        </div>
        <div class="flex items-center justify-center gap-1 text-[#64748B]">
          <span class="w-1.5 h-1.5 rounded-full bg-[#64748B]"></span>
          <span>${counts.unknown} Unk</span>
        </div>
      </div>
      <span class="block text-[10px] text-amber-700/80 mt-2 font-mono leading-tight">⚠️ All 8 forecasts expired. 5 active in 2024, 3 discontinued (2013–2016).</span>
    `;
  }
}

/**
 * Render 5 KPI Cards
 */
function renderKpiCards() {
  const well = state.wells.find(w => w.station_id === state.selectedStationId) || state.wells[0];
  if (!well) return;

  // KPI 1: Latest Depth
  const kpi1Val = document.getElementById('kpi1Val');
  const kpi1Station = document.getElementById('kpi1Station');
  const kpi1Delta = document.getElementById('kpi1Delta');
  const kpi1Sparkline = document.getElementById('kpi1Sparkline');

  if (kpi1Val) kpi1Val.textContent = well.latest_reading?.depth_m?.toFixed(2) || '—';
  if (kpi1Station) {
    kpi1Station.textContent = well.station_name;
    kpi1Station.title = `${well.station_name} • ${well.latest_reading?.date || ''}`;
  }

  if (kpi1Delta) {
    const chg = well.latest_reading?.depth_change_m;
    if (chg !== null && chg !== undefined) {
      const sign = chg > 0 ? '+' : '';
      const colorCls = chg > 0 ? 'text-crimson bg-error-container/40' : 'text-emerald-800 bg-on-primary-container';
      kpi1Delta.className = `text-[10px] leading-none px-1.5 py-1 rounded font-mono font-medium whitespace-nowrap shrink-0 ${colorCls}`;
      kpi1Delta.textContent = `${sign}${chg.toFixed(2)}m`;
      kpi1Delta.title = `${sign}${chg.toFixed(2)}m vs previous reading`;
    } else {
      kpi1Delta.className = 'text-[10px] leading-none px-1.5 py-1 rounded font-mono font-medium whitespace-nowrap shrink-0 bg-surface-container-low text-outline';
      kpi1Delta.textContent = 'Initial';
      kpi1Delta.title = 'Initial reading';
    }
  }

  if (kpi1Sparkline && well.sparkline_12 && well.sparkline_12.length > 1) {
    renderSvgSparkline(kpi1Sparkline, well.sparkline_12, COLORS.observed);
  }

  // KPI 2: Stress Summary Counts (Honest Historical Status)
  const counts = state.metadata?.stress_counts || { safe: 1, watch: 0, critical: 3, unknown: 4 };
  const total = Math.max(1, counts.safe + counts.watch + counts.critical + counts.unknown);
  const kpi2Bar = document.getElementById('kpi2StackedBar');
  if (kpi2Bar) {
    kpi2Bar.innerHTML = `
      <div style="width: ${(counts.safe/total)*100}%; background-color: ${COLORS.safe}; opacity: 0.75;" title="Historical Safe: ${counts.safe}"></div>
      <div style="width: ${(counts.watch/total)*100}%; background-color: ${COLORS.watch}; opacity: 0.75;" title="Historical Watch: ${counts.watch}"></div>
      <div style="width: ${(counts.critical/total)*100}%; background-color: ${COLORS.critical}; opacity: 0.75;" title="Historical Critical: ${counts.critical}"></div>
      <div style="width: ${(counts.unknown/total)*100}%; background-color: ${COLORS.unknown}; opacity: 0.75;" title="Unknown: ${counts.unknown}"></div>
    `;
  }
  const kpi2SafeCount = document.getElementById('kpi2SafeCount');
  if (kpi2SafeCount) {
    kpi2SafeCount.textContent = '1 Safe';
    kpi2SafeCount.title = '1 Safe (stale 2016)';
  }
  const kpi2CritCount = document.getElementById('kpi2CritCount');
  if (kpi2CritCount) {
    kpi2CritCount.textContent = '3 Critical';
    kpi2CritCount.title = '3 Critical (historical)';
  }

  // KPI 3: Next-Season Forecast (Historical / Expired or Simulated)
  const fc = well.forecast;
  const kpi3Val = document.getElementById('kpi3Val');
  const kpi3Band = document.getElementById('kpi3Band');
  const kpi3Chip = document.getElementById('kpi3Chip');
  const kpi3TargetDate = document.getElementById('kpi3TargetDate');

  if (state.scenario.isSimulated && state.scenario.simulatedResult) {
    const sim = state.scenario.simulatedResult;
    if (kpi3Val) kpi3Val.textContent = sim.q50Sim.toFixed(2);
    if (kpi3Chip) {
      kpi3Chip.className = 'bg-amber-200 text-amber-900 text-[10px] leading-none px-1.5 py-1 rounded font-mono font-bold border border-amber-300 whitespace-nowrap shrink-0';
      kpi3Chip.textContent = `Sim (${sim.rfMult}×)`;
    }
    if (kpi3Band) {
      kpi3Band.textContent = `10-90%: ${sim.q10Sim.toFixed(1)}–${sim.q90Sim.toFixed(1)} m`;
    }
    if (kpi3TargetDate) {
      kpi3TargetDate.textContent = `Shift: ${sim.depthShift >= 0 ? '+' : ''}${sim.depthShift.toFixed(2)}m`;
      kpi3TargetDate.title = `Sim Shift: ${sim.depthShift >= 0 ? '+' : ''}${sim.depthShift.toFixed(2)}m (Q50: ${sim.q50Sim}m)`;
      kpi3TargetDate.className = 'truncate font-mono text-amber-800 font-semibold';
    }
  } else {
    if (kpi3Val) {
      kpi3Val.textContent = fc?.q50 ? fc.q50.toFixed(2) : '—';
    }
    if (kpi3Chip) {
      kpi3Chip.className = 'bg-amber-100 text-amber-800 text-[10px] leading-none px-1.5 py-1 rounded font-mono font-medium border border-amber-200 whitespace-nowrap shrink-0';
      kpi3Chip.textContent = 'Elapsed';
      kpi3Chip.title = 'Target Elapsed';
    }
    if (kpi3Band) {
      if (fc?.q10 && fc?.q90) {
        kpi3Band.textContent = `10-90%: ${fc.q10.toFixed(1)}–${fc.q90.toFixed(1)} m`;
      } else {
        kpi3Band.textContent = 'Range unavailable';
      }
    }
    if (kpi3TargetDate) {
      kpi3TargetDate.textContent = `${fc?.target_date || 'May 2024'}`;
      kpi3TargetDate.title = `Target: ${fc?.target_date || 'May 2024'} (Expired)`;
      kpi3TargetDate.className = 'truncate font-mono text-amber-700 font-medium';
    }
  }

  // KPI 4: 12-Month Rainfall vs Long-Run Mean
  const rfData = state.rainfall[well.station_id];
  const kpi4Val = document.getElementById('kpi4Val');
  const kpi4Ratio = document.getElementById('kpi4Ratio');
  const kpi4Bars = document.getElementById('kpi4Bars');

  if (rfData) {
    if (kpi4Val) kpi4Val.textContent = rfData.latest_12m_mm.toFixed(0);
    if (kpi4Ratio) {
      const pctDiff = ((rfData.ratio_vs_mean - 1.0) * 100).toFixed(0);
      kpi4Ratio.textContent = `${pctDiff >= 0 ? '+' : ''}${pctDiff}% vs mean`;
      kpi4Ratio.title = `${pctDiff >= 0 ? '+' : ''}${pctDiff}% vs mean (${rfData.long_run_mean_12m_mm.toFixed(0)}mm)`;
    }
    if (kpi4Bars && rfData.monthly && rfData.monthly.length >= 12) {
      const recent12 = rfData.monthly.slice(-12);
      const maxRf = Math.max(...recent12.map(m => m.rainfall_mm), 250);
      kpi4Bars.innerHTML = recent12.map(m => {
        const heightPct = Math.max(4, Math.min(100, (m.rainfall_mm / maxRf) * 100));
        return `<span style="height: ${heightPct}%; background-color: ${COLORS.recharge};" class="rounded-t w-1.5 opacity-80" title="${m.date}: ${m.rainfall_mm.toFixed(1)}mm"></span>`;
      }).join('');
    }
  }

  // KPI 5: Lake Quality (Dynamic to selected lake and parameter)
  const lakeData = state.lakeQuality?.lakes?.[state.selectedLakeId] || state.lakeQuality;
  const lqParam = lakeData?.parameters?.[state.selectedLakeParam];
  const kpi5Val = document.getElementById('kpi5Val');
  const kpi5Unit = document.getElementById('kpi5Unit');
  const kpi5Label = document.getElementById('kpi5Label');
  const kpi5Trend = document.getElementById('kpi5Trend');

  if (lakeData && lqParam && lqParam.series && lqParam.series.length > 0) {
    const obs = lqParam.series.filter(s => !s.is_forecast);
    const latest = obs.length > 0 ? obs[obs.length - 1] : lqParam.series[0];
    const prev = obs.length > 1 ? obs[obs.length - 2] : null;

    if (kpi5Val) kpi5Val.textContent = latest.value.toFixed(1);
    if (kpi5Unit) kpi5Unit.textContent = lqParam.unit;
    if (kpi5Label) {
      const lakeShort = lakeData.lake_name.split('(')[0].trim().replace(/\s*Lake$/i, '');
      const paramShort = state.selectedLakeParam === 'turbidity' ? 'Turbidity' : state.selectedLakeParam.toUpperCase();
      kpi5Label.textContent = `${paramShort} · ${lakeShort}`;
      kpi5Label.title = `${lqParam.name} (${lakeData.lake_name.split('(')[0].trim()})`;
    }

    if (kpi5Trend && prev) {
      const diff = latest.value - prev.value;
      const isAdverse = (state.selectedLakeParam === 'do') ? (diff < 0) : (diff > 0);
      const badgeCls = isAdverse
        ? 'bg-red-50 text-crimson border border-red-200'
        : 'bg-emerald-50 text-emerald-700 border border-emerald-200';
      const arrow = diff > 0 ? '↑' : '↓';
      kpi5Trend.textContent = `${arrow} ${Math.abs(diff).toFixed(1)}`;
      kpi5Trend.title = `${arrow} ${Math.abs(diff).toFixed(1)} vs prev (Jul 2026 Obs)`;
      kpi5Trend.className = `text-[10px] leading-none px-1.5 py-1 rounded font-mono font-semibold whitespace-nowrap shrink-0 ${badgeCls}`;
    }
  }
}

/**
 * Render Mini SVG Sparkline
 */
function renderSvgSparkline(container, values, strokeColor) {
  if (!container || values.length < 2) return;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = (max - min) || 1;
  const w = 140;
  const h = 32;

  const points = values.map((v, i) => {
    const x = (i / (values.length - 1)) * w;
    const y = ((v - min) / range) * (h - 8) + 4;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });

  const pathD = `M${points.join(' L')}`;
  const lastPt = points[points.length - 1].split(',');

  container.innerHTML = `
    <svg class="w-full h-8 overflow-visible" viewBox="0 0 ${w} ${h}">
      <path d="${pathD}" fill="none" stroke="${strokeColor}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
      <circle cx="${lastPt[0]}" cy="${lastPt[1]}" r="3" fill="${strokeColor}" />
    </svg>
  `;
}

/**
 * Render Forecast Models Showcase Cards
 * Displays Groundwater models AND both Lake holdout experiments (General Holdout vs July 2026 Test)
 */
function renderModelCards() {
  const container = document.getElementById('forecastModelsGrid');
  if (!container) return;

  if (!state.models || state.models.length === 0) {
    container.innerHTML = `<div class="col-span-full p-4 text-center text-outline font-label-md">Model comparison metrics unavailable.</div>`;
    return;
  }

  container.innerHTML = state.models.map(m => {
    let chipClass = 'bg-surface-container-high text-on-surface-variant';
    if (m.status_chip === 'Baseline') {
      chipClass = 'bg-surface-container-low text-outline border border-slate-300';
    } else if (m.status_chip.includes('Gain')) {
      chipClass = 'bg-on-primary-container text-primary-container font-semibold';
    } else if (m.status_chip.includes('Baseline Outperforms') || m.status_chip.includes('Baseline Wins')) {
      chipClass = 'bg-amber-100 text-amber-900 border border-amber-300 font-semibold';
    } else if (m.status_chip.includes('Does not beat')) {
      chipClass = 'bg-slate-200 text-slate-700 border border-slate-300';
    }

    return `
      <div class="bg-surface-container-lowest p-space-md rounded-xl border border-slate-200 shadow-sm flex flex-col justify-between hover:shadow-md transition-shadow">
        <div>
          <div class="flex items-start justify-between gap-1 mb-2">
            <div>
              <span class="font-title-md text-title-md font-semibold text-on-surface block">${m.name}</span>
              <span class="font-label-sm text-[11px] text-outline">${m.domain} • ${m.type}</span>
            </div>
            <span class="font-label-sm text-[11px] px-2 py-0.5 rounded-full ${chipClass} shrink-0 text-right">${m.status_chip}</span>
          </div>
          <p class="font-body-sm text-[12px] text-on-surface-variant line-clamp-3 mb-3">${m.description}</p>
        </div>

        <div class="bg-surface-container-low p-2 rounded-lg flex flex-col gap-1.5 font-code-sm text-[12px]">
          <div class="flex justify-between">
            <span class="text-outline">MAE:</span>
            <strong class="font-semibold text-on-surface">${m.mae} ${m.unit || 'm'}</strong>
          </div>
          <div class="flex justify-between">
            <span class="text-outline">RMSE:</span>
            <strong class="font-semibold text-on-surface">${m.rmse} ${m.unit ? m.unit.split(' ')[0] : 'm'}</strong>
          </div>
          <div class="flex justify-between border-t border-slate-200 pt-1">
            <span class="text-outline">Benchmark Result:</span>
            <strong class="${m.beats_persistence ? 'text-primary' : 'text-amber-700'}">${m.skill_vs_persistence}</strong>
          </div>
          <div class="flex justify-between text-[10px] text-outline">
            <span>Evaluation Horizon:</span>
            <span>n = ${m.n_test} (${m.period})</span>
          </div>
        </div>
      </div>
    `;
  }).join('');
}

/**
 * Render Main Groundwater Hydrograph with Q10–Q90 Uncertainty Band & Expired Target Annotation
 */
function renderHydrograph() {
  const chartDom = document.getElementById('mainHydrographCanvas');
  if (!chartDom) return;

  if (!state.echartsInstances.hydrograph) {
    state.echartsInstances.hydrograph = echarts.init(chartDom);
  }
  const chart = state.echartsInstances.hydrograph;

  const well = state.wells.find(w => w.station_id === state.selectedStationId) || state.wells[0];
  if (!well) {
    chart.clear();
    return;
  }

  const titleEl = document.getElementById('chartWellTitle');
  if (titleEl) titleEl.textContent = `${well.station_name} — Groundwater Hydrograph & Quantile Forecast`;
  const typeEl = document.getElementById('chartWellType');
  if (typeEl) typeEl.textContent = `${well.well_type} • ID #${well.station_id} ${well.is_stale ? '• [Discontinued Origin]' : '• [Historical Series]'}`;

  const allReadings = state.timeSeries[well.station_id] || [];

  let filteredReadings = [...allReadings];
  if (state.dateFilter === 'last5') {
    filteredReadings = filteredReadings.slice(-20);
  } else if (state.dateFilter === '2010_2024') {
    filteredReadings = filteredReadings.filter(r => r.year >= 2010);
  }

  const observedData = [];
  const suspectJumpData = [];
  const persistenceData = [];

  filteredReadings.forEach(r => {
    observedData.push([r.date, r.depth_to_water_m]);
    if (r.suspect_jump) {
      suspectJumpData.push([r.date, r.depth_to_water_m]);
    }
  });

  const fc = well.forecast;
  const forecastMedianData = [];
  const latestDate = well.latest_reading?.date;
  const latestDepth = well.latest_reading?.depth_m;
  const targetDate = fc?.target_date;

  if (fc && targetDate && fc.q50 !== null) {
    forecastMedianData.push([targetDate, fc.q50]);
    if (latestDepth !== null && latestDepth !== undefined) {
      persistenceData.push([targetDate, latestDepth]);
    }
  }

  // Y-axis range calculation (reversed: min depth at top, max depth at bottom)
  let allYValues = filteredReadings.map(r => r.depth_to_water_m);
  if (fc && fc.q50) allYValues.push(fc.q50);
  if (fc && fc.q90) allYValues.push(fc.q90);
  if (fc && fc.thr_critical) allYValues.push(fc.thr_critical);

  if (state.scenario.isSimulated && state.scenario.simulatedResult) {
    allYValues.push(state.scenario.simulatedResult.q90Sim);
    allYValues.push(state.scenario.simulatedResult.thrCritSim);
  }

  const minDepth = Math.max(0, Math.floor(Math.min(...(allYValues.length ? allYValues : [0])) - 1));
  const maxDepth = Math.ceil(Math.max(...(allYValues.length ? allYValues : [30])) + 3);

  // Threshold markLines
  const markLines = [];
  const watchVal = state.scenario.isSimulated ? state.scenario.simulatedResult.thrWatchSim : fc?.thr_watch;
  const critVal = state.scenario.isSimulated ? state.scenario.simulatedResult.thrCritSim : fc?.thr_critical;

  if (watchVal) {
    markLines.push({
      yAxis: watchVal,
      lineStyle: { color: COLORS.watch, type: 'dashed', width: 1.5 },
      label: { formatter: `Watch (${watchVal.toFixed(1)}m)`, position: 'end', color: COLORS.watch, fontSize: 11, fontFamily: 'JetBrains Mono' }
    });
  }
  if (critVal) {
    markLines.push({
      yAxis: critVal,
      lineStyle: { color: COLORS.critical, type: 'dashed', width: 1.5 },
      label: { formatter: `Critical (${critVal.toFixed(1)}m)`, position: 'end', color: COLORS.critical, fontSize: 11, fontFamily: 'JetBrains Mono' }
    });
  }

  // Mark latest reading vertical line
  if (latestDate) {
    markLines.push({
      xAxis: latestDate,
      lineStyle: { color: COLORS.observed, type: 'solid', width: 1.5 },
      label: { formatter: 'Latest Obs', position: 'start', color: COLORS.observed, fontSize: 10, fontFamily: 'JetBrains Mono' }
    });
  }

  // Mark target date with historical expiration label
  if (targetDate) {
    markLines.push({
      xAxis: targetDate,
      lineStyle: { color: '#B45309', type: 'dotted', width: 1.5 },
      label: { formatter: `Target (${targetDate} — Expired)`, position: 'middle', color: '#B45309', fontSize: 10, fontFamily: 'JetBrains Mono' }
    });
  }

  // Build Series array
  const series = [
    // 1. Observed Depth Navy Line
    {
      name: 'Observed Depth',
      type: 'line',
      data: observedData,
      lineStyle: { color: COLORS.observed, width: 2.5 },
      itemStyle: { color: COLORS.observed },
      symbol: 'circle',
      symbolSize: 5,
      markLine: { silent: true, data: markLines }
    },
    // 2. Suspect Jumps (>10m) Dotted Diamond Markers
    {
      name: 'Flagged Suspect Jump (>10m)',
      type: 'scatter',
      data: suspectJumpData,
      symbol: 'diamond',
      symbolSize: 11,
      itemStyle: { color: COLORS.critical, borderColor: '#FFFFFF', borderWidth: 1.5 }
    }
  ];

  // 3. PROPER Q10–Q90 UNCERTAINTY BAND: Rendered as shaded confidence polygon & bound lines
  if (fc && fc.q10 !== null && fc.q90 !== null && latestDate && targetDate && latestDepth !== null) {
    // Custom Shaded Uncertainty Band Polygon
    series.push({
      name: '10–90% Ensemble Uncertainty Band',
      type: 'custom',
      renderItem: function (params, api) {
        const p0 = api.coord([latestDate, latestDepth]);
        const pTop = api.coord([targetDate, fc.q10]);
        const pBottom = api.coord([targetDate, fc.q90]);
        if (!p0 || !pTop || !pBottom) return;
        return {
          type: 'polygon',
          shape: {
            points: [p0, pTop, pBottom]
          },
          style: api.style({
            fill: 'rgba(14, 116, 144, 0.18)',
            stroke: 'rgba(14, 116, 144, 0.45)',
            lineWidth: 1,
            lineDash: [3, 3]
          })
        };
      },
      data: [[latestDate, latestDepth]]
    });

    // Q10 Bound Line
    series.push({
      name: '10% Bound (Optimistic)',
      type: 'line',
      data: [[latestDate, latestDepth], [targetDate, fc.q10]],
      lineStyle: { color: COLORS.forecast, type: 'dashed', width: 1.5 },
      symbol: 'circle',
      symbolSize: 4,
      itemStyle: { color: COLORS.forecast }
    });

    // Q90 Bound Line
    series.push({
      name: '90% Bound (Pessimistic)',
      type: 'line',
      data: [[latestDate, latestDepth], [targetDate, fc.q90]],
      lineStyle: { color: COLORS.forecast, type: 'dashed', width: 1.5 },
      symbol: 'circle',
      symbolSize: 4,
      itemStyle: { color: COLORS.forecast }
    });
  }

  // 4. Forecast Median (q50) Point
  series.push({
    name: 'Quantile Forecast q50 (Historical Expired)',
    type: 'scatter',
    data: forecastMedianData,
    symbol: 'circle',
    symbolSize: 9,
    itemStyle: { color: COLORS.forecast, borderColor: '#FFFFFF', borderWidth: 2 }
  });

  // 5. Persistence Baseline Cross
  series.push({
    name: 'Persistence Baseline',
    type: 'scatter',
    data: persistenceData,
    symbol: 'pin',
    symbolSize: 10,
    itemStyle: { color: COLORS.persistence }
  });

  // 6. If Scenario Simulation is Active, add simulated forecast point & uncertainty band
  if (state.scenario.isSimulated && state.scenario.simulatedResult && latestDate) {
    const sim = state.scenario.simulatedResult;
    
    // Simulated shaded cone
    series.push({
      name: 'Simulated Scenario 10-90% Band',
      type: 'custom',
      renderItem: function (params, api) {
        const p0 = api.coord([latestDate, latestDepth]);
        const pTop = api.coord([sim.targetDate, sim.q10Sim]);
        const pBottom = api.coord([sim.targetDate, sim.q90Sim]);
        if (!p0 || !pTop || !pBottom) return;
        return {
          type: 'polygon',
          shape: { points: [p0, pTop, pBottom] },
          style: api.style({
            fill: 'rgba(217, 119, 6, 0.22)',
            stroke: 'rgba(217, 119, 6, 0.65)',
            lineWidth: 1.5,
            lineDash: [4, 4]
          })
        };
      },
      data: [[latestDate, latestDepth]]
    });

    // Simulated Q50 Marker
    series.push({
      name: `Simulated Forecast (${sim.rfMult}×)`,
      type: 'scatter',
      data: [[sim.targetDate, sim.q50Sim]],
      symbol: 'diamond',
      symbolSize: 12,
      itemStyle: { color: '#D97706', borderColor: '#FFFFFF', borderWidth: 2 }
    });
  }

  const option = {
    tooltip: {
      trigger: 'axis',
      backgroundColor: 'rgba(15, 23, 42, 0.95)',
      borderColor: '#334155',
      textStyle: { color: '#F8FAFC', fontFamily: 'JetBrains Mono', fontSize: 12 },
      formatter: function (params) {
        if (!params || !params.length) return '';
        let header = `<div class="font-sans font-medium text-slate-300 pb-1 mb-1 border-b border-slate-700">${params[0].axisValue}</div>`;
        let body = params.map(p => {
          let val = Array.isArray(p.value) ? p.value[1] : p.value;
          return `<div class="flex items-center justify-between gap-4 py-0.5">
            <span class="flex items-center gap-1.5"><span class="w-2 h-2 rounded-full" style="background:${p.color}"></span>${p.seriesName}:</span>
            <strong class="font-mono text-white">${typeof val === 'number' ? val.toFixed(2) + ' m' : val}</strong>
          </div>`;
        }).join('');
        return header + body;
      }
    },
    grid: {
      left: '4%',
      right: '6%',
      bottom: '10%',
      top: '8%',
      containLabel: true
    },
    xAxis: {
      type: 'time',
      axisLine: { lineStyle: { color: '#CBD5E1' } },
      axisLabel: { color: '#64748B', fontFamily: 'JetBrains Mono', fontSize: 11 },
      splitLine: { show: true, lineStyle: { color: '#F1F5F9' } }
    },
    yAxis: {
      type: 'value',
      name: 'Depth to water (m below ground level)',
      nameLocation: 'middle',
      nameGap: 38,
      nameTextStyle: { color: '#64748B', fontFamily: 'Geist', fontSize: 12 },
      inverse: true, // Higher depth = deeper water table = lower on hydrograph
      min: minDepth,
      max: maxDepth,
      axisLine: { lineStyle: { color: '#CBD5E1' } },
      axisLabel: {
        color: '#64748B',
        fontFamily: 'JetBrains Mono',
        fontSize: 11,
        formatter: '{value} m'
      },
      splitLine: { lineStyle: { color: '#E2E8F0', type: 'dashed' } }
    },
    series: series
  };

  chart.setOption(option, true);
  renderHydrographTiles(well);
}

/**
 * Render 4 Diagnostic Summary Tiles below Hydrograph
 */
function renderHydrographTiles(well) {
  const fc = well.forecast;

  const tile1 = document.getElementById('tileForecastDepth');
  if (tile1) {
    if (state.scenario.isSimulated && state.scenario.simulatedResult) {
      const sim = state.scenario.simulatedResult;
      tile1.innerHTML = `
        <span class="text-amber-800 font-label-sm text-label-sm block font-semibold">Simulated Depth (q50)</span>
        <div class="flex items-baseline gap-1 mt-0.5">
          <span class="font-metric-val-md text-metric-val-md font-bold text-amber-900">${sim.q50Sim.toFixed(2)}</span>
          <span class="font-label-sm text-outline">m bgl</span>
        </div>
        <span class="text-[11px] font-code-sm text-amber-800 block mt-0.5">10-90%: [${sim.q10Sim.toFixed(1)} – ${sim.q90Sim.toFixed(1)} m]</span>
      `;
    } else if (fc && fc.q50 !== null) {
      tile1.innerHTML = `
        <span class="text-outline font-label-sm text-label-sm block">Forecast Depth (q50)</span>
        <div class="flex items-baseline gap-1 mt-0.5">
          <span class="font-metric-val-md text-metric-val-md font-semibold text-primary">${fc.q50.toFixed(2)}</span>
          <span class="font-label-sm text-outline">m bgl</span>
        </div>
        <span class="text-[11px] font-code-sm text-outline block mt-0.5">10-90%: [${fc.q10 ? fc.q10.toFixed(1) : '—'} – ${fc.q90 ? fc.q90.toFixed(1) : '—'} m]</span>
      `;
    } else {
      tile1.innerHTML = `<span class="text-outline font-label-sm text-label-sm block">Forecast Depth</span><span class="font-metric-val-md text-outline">No forecast</span>`;
    }
  }

  const tile2 = document.getElementById('tileCriticalRisk');
  if (tile2) {
    if (state.scenario.isSimulated && state.scenario.simulatedResult) {
      const sim = state.scenario.simulatedResult;
      const colorCls = sim.levelSim === 'critical' ? 'text-crimson' : (sim.levelSim === 'safe' ? 'text-emerald-700' : 'text-amber-700');
      tile2.innerHTML = `
        <span class="text-amber-800 font-label-sm text-label-sm block font-semibold">Simulated Stress Risk</span>
        <div class="flex items-baseline gap-1 mt-0.5">
          <span class="font-metric-val-md text-metric-val-md font-bold uppercase ${colorCls}">${sim.levelSim}</span>
        </div>
        <span class="text-[11px] font-code-sm text-outline block mt-0.5">Watch: ${sim.thrWatchSim}m • Crit: ${sim.thrCritSim}m</span>
      `;
    } else {
      const isCrit = fc?.level === 'critical';
      const colorCls = isCrit ? 'text-crimson' : (fc?.level === 'safe' ? 'text-emerald-700' : 'text-outline');
      tile2.innerHTML = `
        <span class="text-outline font-label-sm text-label-sm block">Historical Exceedance Risk</span>
        <div class="flex items-baseline gap-1 mt-0.5">
          <span class="font-metric-val-md text-metric-val-md font-semibold ${colorCls}">${fc?.p_critical !== null && fc?.p_critical !== undefined ? (fc.p_critical * 100).toFixed(0) + '%' : (isCrit ? 'Elevated' : 'Low')}</span>
        </div>
        <span class="text-[11px] font-code-sm text-outline block mt-0.5">Historical Level: <strong class="uppercase ${colorCls}">${fc?.level || 'unknown'}</strong></span>
      `;
    }
  }

  const tile3 = document.getElementById('tileHorizon');
  if (tile3) {
    tile3.innerHTML = `
      <span class="text-outline font-label-sm text-label-sm block">Forecast Horizon & Target</span>
      <div class="flex items-baseline gap-1 mt-0.5">
        <span class="font-metric-val-md text-metric-val-md font-semibold text-on-surface">${fc?.horizon_days || 0}</span>
        <span class="font-label-sm text-outline">days (${fc?.horizon_weeks ? fc.horizon_weeks.toFixed(1) : '0'} wks)</span>
      </div>
      <span class="text-[11px] font-code-sm text-amber-800 block mt-0.5 font-medium">Target: <strong>${fc?.target_date || 'Nominal'} (Expired)</strong></span>
    `;
  }

  const tile4 = document.getElementById('tileConfidence');
  if (tile4) {
    tile4.innerHTML = `
      <span class="text-outline font-label-sm text-label-sm block">Forecast Verification Status</span>
      <div class="mt-0.5">
        <span class="font-label-sm text-[11px] font-semibold text-amber-800 block truncate" title="Target date in past">Historical (Elapsed Target)</span>
      </div>
      <span class="text-[11px] font-body-sm text-outline block mt-0.5 truncate" title="No live sensor telemetry">${well.is_stale ? 'Discontinued origin' : 'Observation ends Aug 2024'}</span>
    `;
  }
}

/**
 * Initialize Leaflet Map
 */
function initMap() {
  const mapDom = document.getElementById('leafletMapContainer');
  if (!mapDom) return;

  state.map = L.map('leafletMapContainer', {
    zoomControl: true,
    attributionControl: false
  }).setView([12.87, 77.46], 11);

  L.tileLayer('https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png', {
    maxZoom: 18,
    subdomains: 'abcd'
  }).addTo(state.map);
}

/**
 * Render Wells and Map Layers on Leaflet GIS
 */
function renderMapMarkers() {
  if (!state.map) return;

  // Clear existing station markers
  Object.values(state.mapMarkers).forEach(m => state.map.removeLayer(m));
  state.mapMarkers = {};

  // Clear existing recharge layers
  if (state.rechargeLayers) {
    state.rechargeLayers.forEach(l => state.map.removeLayer(l));
    state.rechargeLayers = [];
  }
  // Clear existing STP markers
  if (state.stpMarkers) {
    state.stpMarkers.forEach(m => state.map.removeLayer(m));
    state.stpMarkers = [];
  }

  // 1. Recharge Intensity Buffer Rings Layer
  if (state.activeLayers.recharge) {
    state.wells.forEach(well => {
      if (!well.lat || !well.lon) return;
      const rf = state.rainfall[well.station_id];
      const ratio = rf ? rf.ratio_vs_mean : 1.0;
      const radiusMeters = Math.max(900, Math.min(3200, 1600 * ratio));
      const ringColor = ratio >= 1.0 ? '#06B6D4' : '#D97706';

      const circle = L.circle([well.lat, well.lon], {
        radius: radiusMeters,
        color: ringColor,
        fillColor: ringColor,
        fillOpacity: 0.18,
        weight: 1.5,
        dashArray: '4, 4'
      }).addTo(state.map);

      circle.bindTooltip(`
        <div class="font-sans text-[11px] p-0.5">
          <strong class="font-semibold text-cyan-900">${well.station_name} Recharge Zone</strong><br/>
          <span>12-Month Rainfall: <strong>${rf?.latest_12m_mm || '—'} mm</strong></span><br/>
          <span class="text-[10px] text-slate-600">Recharge Departure: ${Math.round((ratio - 1.0)*100)}% vs mean</span>
        </div>
      `, { sticky: true });

      state.rechargeLayers.push(circle);
    });
  }

  // 2. Monitoring Well Point Markers
  if (!state.activeLayers.wells) return;

  state.wells.forEach(well => {
    if (!well.lat || !well.lon) return;

    const isSelected = well.station_id === state.selectedStationId;
    const level = well.forecast?.level || 'unknown';
    const isStale = well.is_stale;

    let color = COLORS.unknown;
    if (level === 'safe') color = COLORS.safe;
    else if (level === 'watch') color = COLORS.watch;
    else if (level === 'critical') color = COLORS.critical;

    const marker = L.circleMarker([well.lat, well.lon], {
      radius: isSelected ? 9.5 : 6.5,
      fillColor: color,
      fillOpacity: isStale ? 0.35 : 0.85,
      color: isSelected ? '#0F172A' : (isStale ? '#94A3B8' : '#FFFFFF'),
      weight: isSelected ? 2.5 : 1.5,
      dashArray: isStale ? '2, 3' : null
    }).addTo(state.map);

    marker.bindPopup(`
      <div class="font-sans text-[13px] p-1">
        <strong class="font-semibold text-on-surface block mb-0.5">${well.station_name}</strong>
        <div class="font-mono text-[11px] text-slate-500 mb-1.5">ID: ${well.station_id} • ${well.well_type}</div>
        <div class="flex items-center justify-between gap-3 text-[12px] py-0.5 border-t border-slate-100">
          <span>Latest Depth:</span>
          <strong class="font-mono">${well.latest_reading?.depth_m?.toFixed(2) || '—'} m</strong>
        </div>
        <div class="flex items-center justify-between gap-3 text-[12px] py-0.5">
          <span>Historical Level:</span>
          <strong class="font-mono uppercase" style="color: ${color}">${level} (Expired)</strong>
        </div>
        <div class="flex items-center justify-between gap-3 text-[12px] py-0.5">
          <span>Model Forecast (q50):</span>
          <strong class="font-mono text-cyan-800">${well.forecast?.q50 ? well.forecast.q50.toFixed(2) + ' m' : '—'}</strong>
        </div>
        <div class="mt-2 text-right">
          <button onclick="selectWell('${well.station_id}')" class="px-2 py-1 bg-emerald-800 text-white text-[11px] font-medium rounded shadow-sm hover:opacity-90">Select Well</button>
        </div>
      </div>
    `);

    marker.on('click', () => {
      selectWell(well.station_id);
    });

    state.mapMarkers[well.station_id] = marker;
  });

  // 3. Doddabele STP Facility Markers
  if (state.activeLayers.stps && state.stpData?.plants) {
    state.stpData.plants.forEach(plant => {
      if (!plant.lat || !plant.lon) return;
      const isSelected = plant.stp_id === state.selectedStpId;
      const stpMarker = L.circleMarker([plant.lat, plant.lon], {
        radius: isSelected ? 10 : 8,
        fillColor: '#7C3AED',
        fillOpacity: 0.9,
        color: isSelected ? '#0F172A' : '#FFFFFF',
        weight: isSelected ? 2.5 : 2
      }).addTo(state.map);

      const ovfAcc = plant.test_metrics?.overflow_accuracy ? (plant.test_metrics.overflow_accuracy * 100).toFixed(1) + '%' : '—';
      const infAcc = plant.test_metrics?.mean_accuracy_pct ? plant.test_metrics.mean_accuracy_pct.toFixed(1) + '%' : '—';

      stpMarker.bindPopup(`
        <div class="font-sans text-[13px] p-1">
          <strong class="font-semibold text-purple-900 block mb-0.5">${plant.stp_name}</strong>
          <div class="font-mono text-[11px] text-slate-500 mb-1.5">${plant.stp_id} • Capacity: ${plant.design_capacity_mld} MLD</div>
          <div class="flex items-center justify-between gap-3 text-[12px] py-0.5 border-t border-slate-100">
            <span>Mean Inflow / Reuse:</span>
            <strong class="font-mono">${plant.mean_inflow_mld} / ${plant.mean_reusable_mld} MLD</strong>
          </div>
          <div class="flex items-center justify-between gap-3 text-[12px] py-0.5">
            <span>Model Accuracy (Inflow / Ovf):</span>
            <strong class="font-mono text-emerald-700">${infAcc} / ${ovfAcc}</strong>
          </div>
          <div class="mt-2 text-right">
            <button onclick="selectStpFromMap('${plant.stp_id}')" class="px-2 py-1 bg-purple-700 text-white text-[11px] font-medium rounded shadow-sm hover:opacity-90">Open STP Predictor</button>
          </div>
        </div>
      `);
      state.stpMarkers.push(stpMarker);
    });
  }
}

function updateMapLayers() {
  renderMapMarkers();
  const wsNotice = document.getElementById('watershedNoticeBadge');
  if (wsNotice) {
    wsNotice.classList.toggle('hidden', !state.activeLayers.watersheds);
  }
}

/**
 * Render Lake Quality Card with Multi-Lake Selection & Real Forecasts
 */
function renderLakeQualityCard() {
  const chartDom = document.getElementById('lakeQualityCanvas');
  const emptyStateDom = document.getElementById('lakeQualityEmptyState');
  if (!chartDom) return;

  const lakeSelect = document.getElementById('lakeSelect');
  const lakesCatalogue = state.lakeQuality?.lakes || {};

  // Populate Lake Selector options if not populated
  if (lakeSelect && lakeSelect.options.length <= 1 && state.lakeQuality?.lake_list) {
    lakeSelect.innerHTML = state.lakeQuality.lake_list.map(l => {
      const tag = l.is_corridor ? ' [Corridor]' : '';
      return `<option value="${l.lake_id}">${l.lake_name}${tag}</option>`;
    }).join('');
    lakeSelect.value = state.selectedLakeId;
  }

  // Get current lake data
  const lakeData = lakesCatalogue[state.selectedLakeId] || state.lakeQuality;
  const paramKey = state.selectedLakeParam;
  const param = lakeData?.parameters?.[paramKey];

  if (!param || !param.series || param.series.length === 0) {
    if (chartDom) chartDom.classList.add('hidden');
    if (emptyStateDom) {
      emptyStateDom.classList.remove('hidden');
      emptyStateDom.innerHTML = `
        <div class="p-6 text-center text-outline">
          <span class="material-symbols-outlined text-[32px] mb-2 text-slate-400">water_loss</span>
          <p class="font-medium text-on-surface">No lake observations available for ${paramKey.toUpperCase()}</p>
        </div>
      `;
    }
    return;
  }

  if (chartDom) chartDom.classList.remove('hidden');
  if (emptyStateDom) emptyStateDom.classList.add('hidden');

  // Update Lake Diagnostic Strip below canvas
  const diagName = document.getElementById('lakeDiagName');
  if (diagName) diagName.textContent = lakeData.lake_name;

  const diagCorridor = document.getElementById('lakeDiagCorridor');
  if (diagCorridor) diagCorridor.textContent = lakeData.corridor_zone;

  const diagTestActual = document.getElementById('lakeDiagTestActual');
  const diagTestPred = document.getElementById('lakeDiagTestPred');
  if (lakeData.july_2026_test_evaluation) {
    const te = lakeData.july_2026_test_evaluation;
    if (diagTestActual) diagTestActual.textContent = `Obs: ${te.actual_bod_mgl !== null ? te.actual_bod_mgl + ' mg/L' : '—'}`;
    if (diagTestPred) diagTestPred.textContent = `ML: ${te.pred_typical_bod_mgl !== null ? te.pred_typical_bod_mgl + ' mg/L' : '—'}`;
  }

  const diagFcVal = document.getElementById('lakeDiagFcVal');
  const diagFcProb = document.getElementById('lakeDiagFcProb');
  if (lakeData.forecast) {
    if (diagFcVal) diagFcVal.textContent = `Aug 2026: ${lakeData.forecast.pred_bod_mgl !== null ? lakeData.forecast.pred_bod_mgl + ' mg/L' : '—'}`;
    if (diagFcProb) diagFcProb.textContent = `p_polluted: ${lakeData.forecast.prob_polluted ?? '—'}`;
  }

  if (!state.echartsInstances.lake) {
    state.echartsInstances.lake = echarts.init(chartDom);
  }
  const chart = state.echartsInstances.lake;

  const obsData = [];
  const testObsData = [];
  const fcData = [];

  param.series.forEach(pt => {
    if (pt.is_forecast) {
      fcData.push([pt.date, pt.value]);
    } else if (pt.is_test_actual) {
      testObsData.push([pt.date, pt.value]);
      obsData.push([pt.date, pt.value]);
    } else {
      obsData.push([pt.date, pt.value]);
    }
  });

  // Mark line for water quality limit with proper direction
  const markLines = [];
  if (param.limit !== null && param.limit !== undefined) {
    let limitLabel = param.limit_label || `Limit: ${param.limit} ${param.unit}`;
    if (param.direction === 'min') {
      limitLabel = `Min DO (${param.limit} ${param.unit}) — Lower is Hypoxic`;
    } else if (param.direction === 'max') {
      limitLabel = `Max (${param.limit} ${param.unit}) — Higher is Polluted`;
    }

    markLines.push({
      yAxis: param.limit,
      lineStyle: { color: COLORS.critical, type: 'dashed', width: 1.5 },
      label: {
        formatter: limitLabel,
        position: 'end',
        fontSize: 10,
        fontFamily: 'JetBrains Mono',
        color: COLORS.critical
      }
    });
  }

  const option = {
    tooltip: {
      trigger: 'axis',
      backgroundColor: 'rgba(15, 23, 42, 0.95)',
      textStyle: { color: '#F8FAFC', fontFamily: 'JetBrains Mono', fontSize: 12 },
      formatter: function (params) {
        if (!params || !params.length) return '';
        let header = `<div class="font-sans font-medium text-slate-300 pb-1 mb-1 border-b border-slate-700">${params[0].axisValue} • ${lakeData.lake_name}</div>`;
        let body = params.map(p => {
          let val = Array.isArray(p.value) ? p.value[1] : p.value;
          return `<div class="flex items-center justify-between gap-4 py-0.5">
            <span class="flex items-center gap-1.5"><span class="w-2 h-2 rounded-full" style="background:${p.color}"></span>${p.seriesName}:</span>
            <strong class="font-mono text-white">${val} ${param.unit}</strong>
          </div>`;
        }).join('');
        return header + body;
      }
    },
    grid: {
      left: '4%',
      right: '6%',
      bottom: '12%',
      top: '12%',
      containLabel: true
    },
    xAxis: {
      type: 'time',
      axisLine: { lineStyle: { color: '#CBD5E1' } },
      axisLabel: { color: '#64748B', fontFamily: 'JetBrains Mono', fontSize: 11 },
      splitLine: { show: true, lineStyle: { color: '#F1F5F9' } }
    },
    yAxis: {
      type: 'value',
      name: `${param.name} (${param.unit})`,
      nameLocation: 'middle',
      nameGap: 38,
      nameTextStyle: { color: '#64748B', fontFamily: 'Geist', fontSize: 11 },
      axisLine: { lineStyle: { color: '#CBD5E1' } },
      axisLabel: { color: '#64748B', fontFamily: 'JetBrains Mono', fontSize: 11 },
      splitLine: { lineStyle: { color: '#E2E8F0', type: 'dashed' } }
    },
    series: [
      {
        name: 'Observed Monitoring History',
        type: 'line',
        data: obsData,
        lineStyle: { color: COLORS.forecast, width: 2.2 },
        itemStyle: { color: COLORS.forecast },
        symbol: 'circle',
        symbolSize: 5,
        markLine: { silent: true, data: markLines }
      },
      {
        name: 'Final July 2026 Test Observation',
        type: 'scatter',
        data: testObsData,
        symbol: 'diamond',
        symbolSize: 10,
        itemStyle: { color: '#0F172A', borderColor: '#FFFFFF', borderWidth: 1.5 }
      },
      {
        name: 'Gradient Boosting Model Forecast (Aug 2026 — Historical)',
        type: 'scatter',
        data: fcData,
        symbol: 'pin',
        symbolSize: 14,
        itemStyle: { color: '#D97706', borderColor: '#FFFFFF', borderWidth: 1.5 }
      }
    ]
  };

  chart.setOption(option, true);
}

/**
 * Render Full Wells Table (Stations Table)
 */
function renderWellsTable(filteredWells = null) {
  const tbody = document.getElementById('wellsTableBody');
  if (!tbody) return;

  const wells = filteredWells || state.wells;
  if (!wells || wells.length === 0) {
    tbody.innerHTML = `<tr><td colspan="8" class="py-6 text-center text-outline">No monitoring wells matching query.</td></tr>`;
    return;
  }

  tbody.innerHTML = wells.map(w => {
    const isSelected = w.station_id === state.selectedStationId;
    const fc = w.forecast;
    const level = fc?.level || 'unknown';

    let stressChip = `<span class="bg-surface-container-high text-outline font-label-sm text-[11px] px-2 py-0.5 rounded-full inline-flex items-center gap-1 font-medium"><span class="w-1.5 h-1.5 rounded-full bg-slate-400"></span>Unknown</span>`;
    if (level === 'safe') {
      stressChip = `<span class="bg-on-primary-container text-primary-container font-label-sm text-[11px] px-2 py-0.5 rounded-full inline-flex items-center gap-1 font-medium" title="Historical classification"><span class="w-1.5 h-1.5 rounded-full bg-primary-container"></span>Safe (Hist)</span>`;
    } else if (level === 'watch') {
      stressChip = `<span class="bg-amber-100 text-amber-800 font-label-sm text-[11px] px-2 py-0.5 rounded-full inline-flex items-center gap-1 font-medium" title="Historical classification"><span class="w-1.5 h-1.5 rounded-full bg-amber-600"></span>Watch (Hist)</span>`;
    } else if (level === 'critical') {
      stressChip = `<span class="bg-red-100 text-red-800 font-label-sm text-[11px] px-2 py-0.5 rounded-full inline-flex items-center gap-1 font-medium" title="Historical classification"><span class="w-1.5 h-1.5 rounded-full bg-red-600"></span>Critical (Hist)</span>`;
    }

    const chg = w.latest_reading?.depth_change_m;
    let chgHtml = `<span class="text-outline font-normal">—</span>`;
    if (chg !== null && chg !== undefined) {
      const color = chg > 0 ? 'text-red-700' : 'text-emerald-700';
      chgHtml = `<span class="${color} font-mono font-medium">${chg > 0 ? '+' : ''}${chg.toFixed(2)}m</span>`;
    }

    return `
      <tr class="${isSelected ? 'bg-surface-container-low font-medium border-l-4 border-primary-container' : 'hover:bg-surface-container-low/60'} transition-colors cursor-pointer" onclick="selectWell('${w.station_id}')">
        <td class="py-2.5 px-space-md">
          <div class="flex items-center gap-2">
            <span class="w-2 h-2 rounded-full ${level === 'safe' ? 'bg-[#0D8267]' : (level === 'watch' ? 'bg-[#D97706]' : (level === 'critical' ? 'bg-[#DC2626]' : 'bg-[#64748B]'))}"></span>
            <div>
              <span class="font-medium text-on-surface block">${w.station_name}</span>
              <span class="font-code-sm text-[11px] text-outline">#${w.station_id} • (${w.lat.toFixed(3)}, ${w.lon.toFixed(3)})</span>
            </div>
          </div>
        </td>
        <td class="py-2.5 px-space-md font-label-sm text-outline">
          ${w.well_type}
        </td>
        <td class="py-2.5 px-space-md text-right font-code-sm text-on-surface font-semibold">
          ${w.latest_reading?.depth_m?.toFixed(2) || '—'} m
          <span class="text-outline font-normal text-[11px] block">${w.latest_reading?.date || '—'}</span>
        </td>
        <td class="py-2.5 px-space-md text-right">
          ${chgHtml}
        </td>
        <td class="py-2.5 px-space-md text-right font-code-sm text-primary font-semibold">
          ${fc?.q50 ? fc.q50.toFixed(2) + ' m' : '—'}
          <span class="text-[10px] text-amber-700 block font-normal">[Expired]</span>
        </td>
        <td class="py-2.5 px-space-md text-center">
          ${stressChip}
        </td>
        <td class="py-2.5 px-space-md">
          <span class="font-label-sm text-[11px] px-2 py-0.5 rounded-full ${w.is_stale ? 'bg-amber-50 text-amber-800 border border-amber-200' : 'bg-surface-container-low text-outline'}">
            ${w.data_quality_chip}
          </span>
        </td>
        <td class="py-2.5 px-space-md text-right" onclick="event.stopPropagation();">
          <div class="flex items-center justify-end gap-1">
            <button class="p-1 text-on-surface-variant hover:text-primary hover:bg-surface-container rounded transition-colors" title="Inspect Hydrograph" onclick="selectWell('${w.station_id}'); scrollToHydrograph();">
              <span class="material-symbols-outlined text-[18px]">query_stats</span>
            </button>
            <button class="p-1 text-on-surface-variant hover:text-primary hover:bg-surface-container rounded transition-colors" title="Center on Map" onclick="centerMapOnWell('${w.station_id}')">
              <span class="material-symbols-outlined text-[18px]">location_on</span>
            </button>
            <button class="p-1 text-on-surface-variant hover:text-primary hover:bg-surface-container rounded transition-colors" title="Download Well CSV" onclick="downloadSingleWellCsv('${w.station_id}')">
              <span class="material-symbols-outlined text-[18px]">download</span>
            </button>
          </div>
        </td>
      </tr>
    `;
  }).join('');
}

/**
 * Render Sub-basin table under map
 */
function renderSubBasinTable() {
  const container = document.getElementById('subBasinTableList');
  if (!container) return;

  container.innerHTML = state.wells.slice(0, 5).map(w => {
    const isSelected = w.station_id === state.selectedStationId;
    const fc = w.forecast;
    const level = fc?.level || 'unknown';

    let dotColor = '#64748B';
    if (level === 'safe') dotColor = '#0D8267';
    else if (level === 'watch') dotColor = '#D97706';
    else if (level === 'critical') dotColor = '#DC2626';

    return `
      <div class="p-2 rounded-lg flex items-center justify-between ${isSelected ? 'bg-surface-container-high border-l-2 border-primary-container' : 'bg-surface-container-low hover:bg-surface-container'} transition-colors cursor-pointer" onclick="selectWell('${w.station_id}')">
        <div class="flex items-center gap-2">
          <span class="w-2 h-2 rounded-full" style="background-color: ${dotColor}"></span>
          <span class="font-medium text-on-surface text-[12px] truncate max-w-[140px]">${w.station_name}</span>
        </div>
        <div class="flex items-center gap-2.5 font-code-sm text-[11px]">
          <span class="text-outline uppercase text-[10px]">${level}</span>
          <strong class="text-primary font-semibold">${fc?.q50 ? fc.q50.toFixed(1) + 'm' : '—'}</strong>
        </div>
      </div>
    `;
  }).join('');
}

/**
 * Filter wells in table by search string
 */
function filterWellsTable(query) {
  if (!query) {
    renderWellsTable();
    return;
  }
  const filtered = state.wells.filter(w =>
    w.station_name.toLowerCase().includes(query) ||
    w.station_id.includes(query) ||
    w.well_type.toLowerCase().includes(query)
  );
  renderWellsTable(filtered);
}

/**
 * Shared Selection handler
 */
window.selectWell = function(stationId) {
  state.selectedStationId = stationId;
  renderKpiCards();
  renderHydrograph();
  renderWellsTable();
  renderSubBasinTable();
  renderMapMarkers();

  const marker = state.mapMarkers[stationId];
  if (marker && state.map) {
    marker.openPopup();
  }
};

window.centerMapOnWell = function(stationId) {
  selectWell(stationId);
  const well = state.wells.find(w => w.station_id === stationId);
  if (well && state.map && well.lat && well.lon) {
    state.map.setView([well.lat, well.lon], 13, { animate: true });
  }
};

window.scrollToHydrograph = function() {
  const el = document.getElementById('hydrograph') || document.getElementById('mainHydrographCard');
  if (el) el.scrollIntoView({ behavior: 'smooth' });
};

/**
 * CSV Exporters
 */
function exportSelectedWellCsv() {
  const sid = state.selectedStationId || state.wells[0]?.station_id;
  if (!sid) return;
  downloadSingleWellCsv(sid);
}

window.downloadSingleWellCsv = function(stationId) {
  const well = state.wells.find(w => w.station_id === stationId);
  const readings = state.timeSeries[stationId] || [];
  if (!well || !readings.length) {
    alert('No readings found for this station.');
    return;
  }

  const headers = ['station_id', 'station_name', 'well_type', 'date', 'year', 'month', 'depth_to_water_m', 'previous_depth_m', 'depth_change_m', 'suspect_jump', 'rainfall_lag_1m_mm', 'rainfall_prev_12m_sum_mm'];
  const rows = readings.map(r => [
    r.station_id,
    `"${r.station_name}"`,
    r.well_type,
    r.date,
    r.year,
    r.month,
    r.depth_to_water_m,
    r.previous_depth_m ?? '',
    r.depth_change_m ?? '',
    r.suspect_jump,
    r.rainfall_lag_1m_mm ?? '',
    r.rainfall_prev_12m_sum_mm ?? ''
  ]);

  const csvContent = [headers.join(','), ...rows.map(e => e.join(','))].join('\n');
  const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.setAttribute('href', url);
  link.setAttribute('download', `${well.station_name.replace(/\s+/g, '_')}_${stationId}_readings.csv`);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
};

function renderEmptyState(containerId, missingFileName, customMsg) {
  const container = document.getElementById(containerId);
  if (!container) return;
  container.innerHTML = `
    <div class="p-8 text-center bg-surface-container-low rounded-xl border border-dashed border-slate-300">
      <span class="material-symbols-outlined text-[36px] text-slate-400 mb-2">folder_off</span>
      <h4 class="font-title-md font-semibold text-on-surface">Data file missing: ${missingFileName}</h4>
      <p class="font-body-sm text-outline mt-1 max-w-md mx-auto">${customMsg || 'Verify that the input dataset is present and run export_dashboard_data.py to build the feed.'}</p>
    </div>
  `;
}

function showLoading(isLoading) {
  const loader = document.getElementById('globalLoader');
  if (loader) {
    loader.classList.toggle('hidden', !isLoading);
  }
}

function handleResize() {
  if (state.echartsInstances.hydrograph) {
    state.echartsInstances.hydrograph.resize();
  }
  if (state.echartsInstances.lake) {
    state.echartsInstances.lake.resize();
  }
  if (state.echartsInstances.stp) {
    state.echartsInstances.stp.resize();
  }
  if (state.map) {
    state.map.invalidateSize();
  }
}


// =============================================================================
// DODDABELE STP MODEL INTEGRATION (Exact Linear Ridge JS Inference + ECharts)
// =============================================================================

function getDayOfYearUTC(dateStr) {
  const parts = dateStr.split('-').map(Number);
  if (parts.length !== 3 || parts.some(isNaN)) return { doy: 1, month: 1, dayOfWeek: 0 };
  const [y, m, d] = parts;
  const utcDate = new Date(Date.UTC(y, m - 1, d));
  const startOfYear = new Date(Date.UTC(y, 0, 1));
  const doy = Math.floor((utcDate - startOfYear) / 86400000) + 1;
  // Convert JS getUTCDay() (0=Sun..6=Sat) to Python/Pandas day_of_week (0=Mon..6=Sun)
  const pyDow = (utcDate.getUTCDay() + 6) % 7;
  return { doy, month: m, dayOfWeek: pyDow };
}

function predictDoddabeleStp(params) {
  const model = state.stpData?.model_weights;
  if (!model || !model.stp_registry) return null;

  const stpInfo = model.stp_registry[params.stp_id];
  if (!stpInfo) return null;

  const cap = Number(stpInfo.design_capacity_mld);
  const stpIs40 = Number(stpInfo.stp_is_40mld);
  const { doy, month, dayOfWeek } = getDayOfYearUTC(params.date);

  const isMonsoon = (month >= 6 && month <= 11) ? 1.0 : 0.0;
  const isWeekend = (dayOfWeek >= 5) ? 1.0 : 0.0;
  const sinDoy = Math.sin((2.0 * Math.PI * doy) / 365.25);
  const cosDoy = Math.cos((2.0 * Math.PI * doy) / 365.25);
  const prevDayUtil = Number(params.prev_day_inflow_mld) / cap;

  const fv = [
    stpIs40,
    Number(params.rainfall_mm),
    Number(params.rain_3d_sum_mm),
    prevDayUtil,
    isMonsoon,
    isWeekend,
    sinDoy,
    cosDoy,
    Number(params.power_failure_flag || 0),
    Number(params.maintenance_flag || 0)
  ];

  const mu = model.scaler_mean;
  const sigma = model.scaler_std;
  const weights = model.weights;
  const ovfThresh = Number(model.overflow_threshold_ratio ?? 0.98);

  let rawRatio = Number(weights[0]);
  for (let i = 0; i < fv.length; i++) {
    rawRatio += ((fv[i] - Number(mu[i])) / Number(sigma[i])) * Number(weights[i + 1]);
  }

  const predRatio = Math.max(0.05, Math.min(1.35, rawRatio));
  const predInflow = Math.round(predRatio * cap * 1000) / 1000;
  const predUtil = Math.round((predInflow / cap) * 10000) / 100;
  const overflowFlag = predRatio >= ovfThresh ? 1 : 0;
  const overflowExcess = Math.round(Math.max(0, predInflow - cap) * 1000) / 1000;
  const reusableWater = Math.round(Math.min(predInflow, cap) * 0.97 * 1000) / 1000;

  let alertTier = 'Safe_Normal';
  if (predUtil > 100.0) alertTier = 'Critical_Overflow';
  else if (overflowFlag === 1 || predUtil >= 85.0) alertTier = 'Watch_HighLoad';

  return {
    stp_id: params.stp_id,
    stp_name: stpInfo.stp_name,
    date: params.date,
    design_capacity_mld: cap,
    overflow_threshold_pct: Math.round(ovfThresh * 1000) / 10,
    predicted_inflow_mld: predInflow,
    predicted_utilization_pct: predUtil,
    predicted_overflow_risk_flag: overflowFlag,
    predicted_overflow_excess_mld: overflowExcess,
    predicted_reusable_water_mld: reusableWater,
    dss_alert_tier: alertTier
  };
}

function autoLookupStpRainfall() {
  const dateInput = document.getElementById('stpDateInput');
  const rainInput = document.getElementById('stpRainfallMm');
  const rain3dInput = document.getElementById('stpRain3dMm');
  const statusEl = document.getElementById('stpRainfallStatus');
  if (!dateInput || !rainInput || !rain3dInput) return;

  const dateVal = dateInput.value;
  const lookup = state.stpData?.rainfall_lookup?.[dateVal];
  if (lookup) {
    rainInput.value = lookup.rainfall_mm;
    rain3dInput.value = lookup.rain_3d_sum_mm;
    if (statusEl) {
      statusEl.className = 'lg:col-span-6 h-9 flex items-center text-[11px] font-mono px-3 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-900 truncate';
      statusEl.textContent = `ECMWF ERA5 rainfall loaded for ${dateVal}`;
      statusEl.title = `Auto-loaded rainfall from ECMWF ERA5 dataset for ${dateVal} (${lookup.rainfall_mm} mm / 3d: ${lookup.rain_3d_sum_mm} mm)`;
    }
  } else {
    if (statusEl) {
      statusEl.className = 'lg:col-span-6 h-9 flex items-center text-[11px] font-mono px-3 rounded-lg bg-amber-50 border border-amber-200 text-amber-900 truncate';
      statusEl.textContent = `Date ${dateVal} outside 2018–2023 dataset — custom rainfall active`;
      statusEl.title = `Date ${dateVal} is outside historical dataset (2018–2023) — enter custom rainfall`;
    }
  }
}

function syncStpDefaultsForPlant() {
  const prevInput = document.getElementById('stpPrevInflow');
  const plant = state.stpData?.plants?.find(p => p.stp_id === state.selectedStpId);
  if (prevInput && plant) {
    const defaultInflow = plant.latest?.inlet_flow_mld ?? (plant.design_capacity_mld * 0.95);
    prevInput.value = Number(defaultInflow).toFixed(1);
    prevInput.max = String(Math.round(plant.design_capacity_mld * 1.8));
  }
}

function runLiveStpPrediction() {
  if (!state.stpData?.model_weights) return;

  const stpId = document.getElementById('stpSelect')?.value || state.selectedStpId;
  const dateVal = document.getElementById('stpDateInput')?.value || '2022-09-05';
  const prevInflow = parseFloat(document.getElementById('stpPrevInflow')?.value || '0') || 0;
  const rainMm = parseFloat(document.getElementById('stpRainfallMm')?.value || '0') || 0;
  const rain3dMm = parseFloat(document.getElementById('stpRain3dMm')?.value || '0') || 0;
  const powerFlag = document.getElementById('stpPowerFlag')?.checked ? 1 : 0;
  const maintFlag = document.getElementById('stpMaintFlag')?.checked ? 1 : 0;

  const res = predictDoddabeleStp({
    stp_id: stpId,
    date: dateVal,
    prev_day_inflow_mld: prevInflow,
    rainfall_mm: rainMm,
    rain_3d_sum_mm: rain3dMm,
    power_failure_flag: powerFlag,
    maintenance_flag: maintFlag
  });
  if (!res) return;
  state.latestStpPrediction = res;

  // Update Predictor Output Card
  const elInflow = document.getElementById('stpOutInflow');
  const elUtil = document.getElementById('stpOutUtil');
  const elExcess = document.getElementById('stpOutExcess');
  const elReuse = document.getElementById('stpOutReuse');
  const elBadge = document.getElementById('stpOutAlertBadge');
  const elNote = document.getElementById('stpOutFormulaNote');

  if (elInflow) elInflow.textContent = `${res.predicted_inflow_mld.toFixed(2)} MLD`;
  if (elUtil) elUtil.textContent = `${res.predicted_utilization_pct.toFixed(1)}%`;
  if (elExcess) elExcess.textContent = `${res.predicted_overflow_excess_mld.toFixed(2)} MLD`;
  if (elReuse) elReuse.textContent = `${res.predicted_reusable_water_mld.toFixed(2)} MLD`;

  if (elBadge) {
    elBadge.textContent = res.dss_alert_tier;
    if (res.dss_alert_tier === 'Critical_Overflow') {
      elBadge.className = 'px-2.5 py-0.5 rounded-full font-mono text-[11px] font-semibold bg-red-100 text-red-800 border border-red-200 whitespace-nowrap';
    } else if (res.dss_alert_tier === 'Watch_HighLoad') {
      elBadge.className = 'px-2.5 py-0.5 rounded-full font-mono text-[11px] font-semibold bg-amber-100 text-amber-800 border border-amber-200 whitespace-nowrap';
    } else {
      elBadge.className = 'px-2.5 py-0.5 rounded-full font-mono text-[11px] font-semibold bg-emerald-100 text-emerald-800 border border-emerald-200 whitespace-nowrap';
    }
  }
  if (elNote) {
    elNote.textContent = `Overflow Risk Flag: ${res.predicted_overflow_risk_flag} (≥ ${res.overflow_threshold_pct}% of ${res.design_capacity_mld} MLD) • 97% reusable recovery`;
  }

  // Sync Top KPI Card 6
  const kpi6Label = document.getElementById('kpi6Label');
  const kpi6Val = document.getElementById('kpi6Val');
  const kpi6Chip = document.getElementById('kpi6Chip');
  const kpi6UtilText = document.getElementById('kpi6UtilText');
  const kpi6ReuseText = document.getElementById('kpi6ReuseText');
  const kpi6UtilBar = document.getElementById('kpi6UtilBar');
  const kpi6AlertTier = document.getElementById('kpi6AlertTier');

  const shortId = res.stp_id.replace('BWSSB-VV-', '');
  if (kpi6Label) kpi6Label.textContent = `STP (${shortId})`;
  if (kpi6Val) kpi6Val.textContent = res.predicted_inflow_mld.toFixed(2);
  if (kpi6UtilText) kpi6UtilText.textContent = `Util ${res.predicted_utilization_pct.toFixed(1)}%`;
  if (kpi6ReuseText) kpi6ReuseText.textContent = `Reuse ${res.predicted_reusable_water_mld.toFixed(1)} MLD`;
  if (kpi6UtilBar) {
    kpi6UtilBar.style.width = `${Math.min(100, res.predicted_utilization_pct)}%`;
    kpi6UtilBar.className = `h-full rounded-full transition-all ${res.predicted_overflow_risk_flag ? 'bg-red-500' : 'bg-primary-container'}`;
  }
  if (kpi6Chip) {
    kpi6Chip.textContent = res.predicted_overflow_risk_flag ? 'Overflow' : 'Normal';
    kpi6Chip.title = res.predicted_overflow_risk_flag ? 'Overflow Risk' : 'Normal Load';
    kpi6Chip.className = res.predicted_overflow_risk_flag
      ? 'bg-red-100 text-red-800 text-[10px] leading-none px-1.5 py-1 rounded font-mono font-semibold border border-red-200 whitespace-nowrap shrink-0'
      : 'bg-on-primary-container text-primary-container text-[10px] leading-none px-1.5 py-1 rounded font-mono font-medium whitespace-nowrap shrink-0';
  }
  if (kpi6AlertTier) {
    kpi6AlertTier.textContent = res.dss_alert_tier.replace('_', ' ');
    kpi6AlertTier.title = res.dss_alert_tier;
  }
}

function renderStpModule() {
  if (!state.stpData) return;
  autoLookupStpRainfall();
  runLiveStpPrediction();
  renderStpChart();
  renderStpSummaryStrip();
}

function buildGapAwareSeries(rows, valueKey, maxGapDays = 14) {
  const out = [];
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i];
    if (i > 0) {
      const prevMs = Date.parse(rows[i - 1].date);
      const currMs = Date.parse(row.date);
      if (!isNaN(prevMs) && !isNaN(currMs) && (currMs - prevMs) / 86400000 > maxGapDays) {
        out.push([new Date(prevMs + 86400000).toISOString().slice(0, 10), null]);
      }
    }
    out.push([row.date, row[valueKey]]);
  }
  return out;
}

function renderStpChart() {
  const chartDom = document.getElementById('stpMainChartCanvas');
  if (!chartDom || !state.stpData) return;

  if (!state.echartsInstances.stp) {
    state.echartsInstances.stp = echarts.init(chartDom);
  }
  const chart = state.echartsInstances.stp;

  const stpId = state.selectedStpId;
  const plant = state.stpData.plants?.find(p => p.stp_id === stpId);
  const cap = plant ? plant.design_capacity_mld : 40.0;
  const threshMld = Number((cap * 0.98).toFixed(2));

  const markLines = [
    {
      yAxis: cap,
      lineStyle: { color: COLORS.critical, type: 'dashed', width: 1.8 },
      label: { formatter: `Design Capacity (${cap} MLD)`, position: 'insideEndTop', color: COLORS.critical, fontSize: 10, fontFamily: 'JetBrains Mono', backgroundColor: 'rgba(255,255,255,0.85)', padding: [1, 4], borderRadius: 3 }
    },
    {
      yAxis: threshMld,
      lineStyle: { color: COLORS.watch, type: 'dotted', width: 1.5 },
      label: { formatter: `98% Alert (${threshMld} MLD)`, position: 'insideStartTop', color: COLORS.watch, fontSize: 10, fontFamily: 'JetBrains Mono', backgroundColor: 'rgba(255,255,255,0.85)', padding: [1, 4], borderRadius: 3 }
    }
  ];

  let series = [];
  if (state.stpChartMode === 'test') {
    const trows = state.stpData.test_predictions?.[stpId] || [];
    series = [
      {
        name: 'Actual Inflow (Test 20%)',
        type: 'line',
        connectNulls: false,
        data: buildGapAwareSeries(trows, 'actual_inflow_mld'),
        lineStyle: { color: COLORS.observed, width: 2.2 },
        itemStyle: { color: COLORS.observed },
        symbol: 'none',
        markLine: { silent: true, symbol: ['none', 'none'], data: markLines }
      },
      {
        name: 'Linear Ridge Predicted',
        type: 'line',
        connectNulls: false,
        data: buildGapAwareSeries(trows, 'predicted_inflow_mld'),
        lineStyle: { color: '#7C3AED', width: 2.0, type: 'dashed' },
        itemStyle: { color: '#7C3AED' },
        symbol: 'none'
      }
    ];
  } else {
    const drows = state.stpData.daily_series?.[stpId] || [];
    series = [
      {
        name: 'Observed Inlet Flow (MLD)',
        type: 'line',
        connectNulls: false,
        data: buildGapAwareSeries(drows, 'inlet_flow_mld'),
        lineStyle: { color: COLORS.observed, width: 2 },
        itemStyle: { color: COLORS.observed },
        symbol: 'none',
        markLine: { silent: true, symbol: ['none', 'none'], data: markLines }
      },
      {
        name: 'Reusable Water Available (MLD)',
        type: 'line',
        connectNulls: false,
        data: buildGapAwareSeries(drows, 'reusable_water_mld'),
        lineStyle: { color: COLORS.safe, width: 1.6 },
        areaStyle: { color: 'rgba(13, 130, 103, 0.12)' },
        itemStyle: { color: COLORS.safe },
        symbol: 'none'
      }
    ];
  }

  chart.setOption({
    tooltip: {
      trigger: 'axis',
      backgroundColor: 'rgba(15, 23, 42, 0.95)',
      textStyle: { color: '#F8FAFC', fontFamily: 'JetBrains Mono', fontSize: 12 }
    },
    legend: {
      top: 0,
      textStyle: { color: '#475569', fontFamily: 'Geist', fontSize: 11 }
    },
    grid: { left: '2%', right: '2%', top: '14%', bottom: '8%', containLabel: true },
    xAxis: {
      type: 'time',
      axisLine: { lineStyle: { color: '#CBD5E1' } },
      axisLabel: { color: '#64748B', fontFamily: 'JetBrains Mono', fontSize: 11 },
      splitLine: { show: true, lineStyle: { color: '#F1F5F9' } }
    },
    yAxis: {
      type: 'value',
      name: 'Flow (MLD)',
      nameLocation: 'middle',
      nameGap: 44,
      max: val => Math.max(Math.ceil(cap * 1.15), Math.ceil(val.max * 1.05)),
      nameTextStyle: { color: '#64748B', fontFamily: 'Geist', fontSize: 11 },
      axisLabel: { color: '#64748B', fontFamily: 'JetBrains Mono', fontSize: 11 },
      splitLine: { lineStyle: { color: '#E2E8F0', type: 'dashed' } }
    },
    series
  }, true);
}

function renderStpSummaryStrip() {
  const container = document.getElementById('stpPlantSummaryStrip');
  if (!container || !state.stpData?.plants) return;

  const p20 = state.stpData.plants.find(p => p.stp_id === 'BWSSB-VV-DOD-20');
  const p40 = state.stpData.plants.find(p => p.stp_id === 'BWSSB-VV-DOD-40');
  const overall = state.stpData.evaluation?.ridge_model;

  container.innerHTML = `
    <div class="bg-surface-container-low p-3 rounded-lg border border-slate-200 flex flex-col justify-between gap-1">
      <span class="font-label-sm text-outline block">BWSSB-VV-DOD-20 (20 MLD)</span>
      <strong class="font-mono text-on-surface block">${p20?.test_metrics?.mean_accuracy_pct ?? '93.06'}% Inflow • ${p20?.test_metrics ? (p20.test_metrics.overflow_accuracy * 100).toFixed(2) : '98.15'}% Ovf Acc</strong>
      <span class="text-[11px] text-primary font-mono">Mean Reuse: ${p20?.mean_reusable_mld ?? '—'} MLD (${p20?.total_records ?? 809} days)</span>
    </div>
    <div class="bg-surface-container-low p-3 rounded-lg border border-slate-200 flex flex-col justify-between gap-1">
      <span class="font-label-sm text-outline block">BWSSB-VV-DOD-40 (40 MLD)</span>
      <strong class="font-mono text-on-surface block">${p40?.test_metrics?.mean_accuracy_pct ?? '97.69'}% Inflow • ${p40?.test_metrics ? (p40.test_metrics.overflow_accuracy * 100).toFixed(2) : '95.19'}% Ovf Acc</strong>
      <span class="text-[11px] text-primary font-mono">Mean Reuse: ${p40?.mean_reusable_mld ?? '—'} MLD (${p40?.total_records ?? 1036} days)</span>
    </div>
    <div class="bg-surface-container-low p-3 rounded-lg border border-slate-200 flex flex-col justify-between gap-1">
      <span class="font-label-sm text-outline block">Combined Corridor STP Model (n=370)</span>
      <strong class="font-mono text-emerald-700 block">${overall?.mean_accuracy_pct ?? '95.66'}% Inflow • ${overall ? (overall.overflow_accuracy * 100).toFixed(2) : '96.49'}% Ovf Acc</strong>
      <span class="text-[11px] text-outline font-mono">RMSE: ${overall?.rmse_mld ?? '1.366'} MLD • F1: ${overall?.overflow_f1 ?? '0.9791'}</span>
    </div>
  `;
}

window.selectStpFromMap = function(stpId) {
  state.selectedStpId = stpId;
  const sel = document.getElementById('stpSelect');
  if (sel) sel.value = stpId;
  syncStpDefaultsForPlant();
  runLiveStpPrediction();
  renderStpChart();
  const el = document.getElementById('stp');
  if (el) el.scrollIntoView({ behavior: 'smooth' });
};

function exportStpTestCsv() {
  const rows = state.stpData?.test_predictions?.[state.selectedStpId] || [];
  if (!rows.length) return;
  const headers = ['stp_id', 'date', 'actual_inflow_mld', 'predicted_inflow_mld', 'absolute_error_mld', 'percentage_error_pct', 'accuracy', 'actual_overflow_flag', 'predicted_overflow_flag', 'overflow_match'];
  const csvLines = [headers.join(',')].concat(
    rows.map(r => [
      state.selectedStpId, r.date, r.actual_inflow_mld, r.predicted_inflow_mld,
      r.absolute_error_mld, r.percentage_error_pct, r.accuracy,
      r.actual_overflow_flag, r.predicted_overflow_flag, r.overflow_match
    ].join(','))
  );
  const blob = new Blob([csvLines.join('\n')], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${state.selectedStpId}_test_predictions.csv`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
}
