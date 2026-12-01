'use strict';

(() => {
  const win = window, doc = document, root = doc.documentElement;
  const key = 'vrishabhavathi.theme', collapseKey = 'vrishabhavathi.compactSidebar';
  const get = name => { try { return win.localStorage.getItem(name); } catch { return null; } };
  const set = (name,value) => { try { win.localStorage.setItem(name,value); } catch { /* Offline browsers may disable file storage. */ } };
  const query = new URL(win.location.href).searchParams.get('theme');
  const valid = value => value === 'dark' || value === 'light';
  let theme = valid(query) ? query : valid(get(key)) ? get(key) : 'light';
  root.dataset.theme = theme;
  set(key,theme);
  const compact = get(collapseKey) === 'true';
  let collapseTimer = 0;

  const sun = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2.2 2.2m9.6 9.6L19 19M5 19l2.2-2.2m9.6-9.6L19 5"/></svg>';
  const moon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M20.6 15.1A8.8 8.8 0 0 1 8.9 3.4a8.9 8.9 0 1 0 11.7 11.7Z"/></svg>';

  function updateThemeLinks() {
    // The query is a fallback for file:// browsers with isolated localStorage per file.
    const base = new URL(win.location.href);
    const siblings = ['index.html','dashboard.html','login.html','farmer.html','user.html'].map(name=>new URL(name,base));
    for (const link of doc.querySelectorAll('a[href]')) {
      if (link.getAttribute('href').startsWith('#')) continue;
      const url = new URL(link.href,base);
      if (!siblings.some(page=>page.protocol===url.protocol&&page.host===url.host&&page.pathname===url.pathname)) continue;
      url.searchParams.set('theme',theme);
      link.href = url.href;
    }
  }
  function refreshThemeButton() {
    const button = doc.getElementById('themeToggle');
    if (!button) return;
    const title = theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode';
    button.innerHTML = theme === 'dark' ? sun : moon;
    button.setAttribute('aria-label',title);
    button.setAttribute('aria-pressed',String(theme==='dark'));
    button.title = title;
  }
  function applyTheme(value) {
    if (!valid(value)) return;
    theme = value;
    root.dataset.theme = value;
    set(key,value);
    try {
      const current = new URL(win.location.href);
      current.searchParams.set('theme',value);
      win.history.replaceState(win.history.state,'',current.href);
    } catch { /* Keep the stored preference and linked-page fallback if history is unavailable. */ }
    refreshThemeButton();
    updateThemeLinks();
  }
  function applyCollapse(value,resize=false) {
    const button = doc.getElementById('collapseSidebar');
    if (!button) return;
    doc.body.classList.toggle('sidebar-collapsed',value);
    button.setAttribute('aria-expanded',String(!value));
    button.title = value ? 'Expand sidebar' : 'Collapse sidebar';
    button.setAttribute('aria-label',button.title);
    set(collapseKey,String(value));
    if (resize) {
      win.clearTimeout(collapseTimer);
      collapseTimer = win.setTimeout(()=>win.dispatchEvent(new Event('resize')),win.matchMedia('(prefers-reduced-motion: reduce)').matches?0:260);
    }
  }
  doc.addEventListener('DOMContentLoaded',()=>{
    refreshThemeButton();updateThemeLinks();applyCollapse(compact,compact);
    doc.getElementById('themeToggle')?.addEventListener('click',()=>applyTheme(theme==='dark'?'light':'dark'));
    doc.getElementById('collapseSidebar')?.addEventListener('click',()=>applyCollapse(!doc.body.classList.contains('sidebar-collapsed'),true));
  });
  // A restored back/forward page should match the most recent saved preference.
  win.addEventListener('pageshow',event=>{if(event.persisted){const value=get(key);if(valid(value))applyTheme(value);}});
  win.addEventListener('storage',event=>{if(event.key===key&&valid(event.newValue))applyTheme(event.newValue)});
})();

/* Secondary information stays accessible without occupying the primary workspace. */
window.PORTAL_DISCLOSURES=(()=>{
  const titles={
    overview:['Corridor lake BOD','Groundwater monitoring','Model portfolio'],
    groundwater:['Rainfall at selected well','Forecast audit','Stress classification audit','Seasonal well directory','Retrospective regression','Initial telemetry stress challenger','Atlas provisional historical rounds','Expanded coordinate inventory'],
    lakes:['Model provenance','Byramangala outlet chart (separate reference)','Lake station directory','Lake model expansion and validation'],
    stp:[],
    gis:['Mapped monitoring & treatment assets','STP proximity screening','All watershed scores'],
    reuse:['Watershed demand coverage','Fairness coverage','Policy comparison','Historical irrigation evidence','Groundwater priority evidence','Weather and supply sensitivity','STP source constraints','Archived effluent evidence','Allocation table','Data evidence'],
    models:[],
    data:['Dataset catalog','Model exports & documentation'],
    farmer:['Nearby treatment plants','Estimate irrigation volume']
  };
  function wrap(panel,title,onOpen){
    if(!panel||panel.parentElement?.matches('details.portal-disclosure'))return;
    const details=document.createElement('details'),summary=document.createElement('summary');
    details.className='portal-disclosure'+(panel.classList.contains('section')?' section':'');
    summary.textContent=title;
    details.appendChild(summary);
    panel.replaceWith(details);
    panel.classList.remove('section');
    details.appendChild(panel);
    if(onOpen)details.addEventListener('toggle',()=>{if(details.open)onOpen();});
  }
  function mount(root,scope,onOpen){
    if(!root)return;
    const selected=new Set(titles[scope]||[]);
    root.querySelectorAll('.panel').forEach(panel=>{
      const h=panel.querySelector(':scope > .panel-head h2, :scope > .panel-head h3');
      if(h&&selected.has(h.textContent.trim()))wrap(panel,h.textContent.trim(),onOpen);
    });
    if(scope==='reuse'){
      const profiles=root.querySelector('#reuseDemandProfiles');
      if(profiles)wrap(profiles,'Demand assumption comparison',onOpen);
    }
  }
  return {mount};
})();
