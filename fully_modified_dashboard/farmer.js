'use strict';
const root=document.getElementById('farmerContent');
if(window.FARMER_DATA&&window.GIS_UI)window.GIS_UI.farmer(window.FARMER_DATA,root);
else root.innerHTML='<div class="note">Watershed data is unavailable. Launch the project using the local portal server.</div>';
if(window.IRRIGATION_RECOMMENDER&&window.IRRIGATION_UI)window.IRRIGATION_UI.mount(window.FARMER_DATA,window.FARMER_REUSE_DATA);
window.PORTAL_DISCLOSURES?.mount(root,'farmer');
root.setAttribute('aria-busy','false');
