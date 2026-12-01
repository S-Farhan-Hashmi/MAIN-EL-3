'use strict';

// The coverage cards use the same packaged counts as the developer dashboard.
// Historical preview data remains available in the snapshot; the landing hero is now text-only.
const preview = window.WATER_PREVIEW;
if (preview?.counts) {
  for (const [key,id] of Object.entries({wells:'well-count',sensors:'sensor-count',lakes:'lake-count',rain:'rain-count'})) {
    const node = document.getElementById(id), value = preview.counts[key];
    if (node && Number.isFinite(value)) node.textContent = value.toLocaleString('en-IN', {maximumFractionDigits:0});
  }
}
