/* Regression checks for theme persistence, cross-page links, and desktop sidebar behaviour. */
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const ROOT = path.resolve(__dirname, "..");
const source=fs.readFileSync(path.join(ROOT,'polish.js'),'utf8');
const read=name=>fs.readFileSync(path.join(ROOT,name),'utf8');
function fixture(href,initial={},denyStorage=false){
  const values=new Map(Object.entries(initial)),events={},winEvents={},timers=new Map(),root={dataset:{}},classes=new Set();
  let id=0,resized=0;
  const element=()=>({attrs:{},listeners:{},innerHTML:'',title:'',setAttribute(k,v){this.attrs[k]=v},addEventListener(k,v){this.listeners[k]=v}});
  const themeButton=element(),collapseButton=element();
  const makeLink=relative=>({href:new URL(relative,href).href,getAttribute:()=>relative});
  const links=[makeLink('dashboard.html#lakes'),makeLink('index.html'),makeLink('#models'),makeLink('DASHBOARD_GUIDE.md'),makeLink('https://example.org/dashboard.html')];
  const doc={documentElement:root,body:{classList:{toggle:(k,v)=>v?classes.add(k):classes.delete(k),contains:k=>classes.has(k)}},getElementById:k=>k==='themeToggle'?themeButton:k==='collapseSidebar'?collapseButton:null,querySelectorAll:()=>links,addEventListener:(k,v)=>events[k]=v};
  const win={location:{href},localStorage:{getItem:k=>{if(denyStorage)throw Error('disabled');return values.get(k)||null},setItem:(k,v)=>{if(denyStorage)throw Error('disabled');values.set(k,v)}},history:{state:null,replaceState:(_a,_b,url)=>win.location.href=url},addEventListener:(k,v)=>winEvents[k]=v,matchMedia:()=>({matches:false}),setTimeout:fn=>{timers.set(++id,fn);return id},clearTimeout:k=>timers.delete(k),dispatchEvent:()=>resized++};
  vm.runInNewContext(source,{window:win,document:doc,URL,Event:class{}});
  events.DOMContentLoaded();
  return {win,root,themeButton,collapseButton,classes,values,links,timers,winEvents,flush(){for(const fn of timers.values())fn();timers.clear()},get resized(){return resized}};
}
const f=fixture('file:///C:/project/dashboard.html');assert.equal(f.root.dataset.theme,'light');
assert.equal(f.themeButton.attrs['aria-pressed'],'false');f.themeButton.listeners.click();assert.equal(f.root.dataset.theme,'dark');assert.equal(f.themeButton.attrs['aria-pressed'],'true');assert.equal(f.values.get('vrishabhavathi.theme'),'dark');assert.match(f.links[0].href,/dashboard\.html\?theme=dark#lakes$/);assert.match(f.win.location.href,/theme=dark/);assert.match(f.links[3].href,/DASHBOARD_GUIDE\.md$/);assert.match(f.links[4].href,/example\.org\/dashboard\.html$/);
f.themeButton.listeners.click();assert.equal(f.root.dataset.theme,'light');assert.match(f.links[0].href,/theme=light#lakes$/);
f.collapseButton.listeners.click();assert(f.classes.has('sidebar-collapsed'));assert.equal(f.collapseButton.attrs['aria-expanded'],'false');assert.equal(f.values.get('vrishabhavathi.compactSidebar'),'true');f.flush();assert.equal(f.resized,1);f.collapseButton.listeners.click();assert(!f.classes.has('sidebar-collapsed'));assert.equal(f.collapseButton.attrs['aria-expanded'],'true');
const restored=fixture('file:///C:/project/dashboard.html',{'vrishabhavathi.theme':'dark','vrishabhavathi.compactSidebar':'true'});assert.equal(restored.root.dataset.theme,'dark');assert(restored.classes.has('sidebar-collapsed'));
const offline=fixture('file:///C:/project/index.html?theme=dark',{},true);assert.equal(offline.root.dataset.theme,'dark');offline.themeButton.listeners.click();assert.equal(offline.root.dataset.theme,'light');assert.match(offline.links[0].href,/theme=light#lakes$/);
const dashboard=read('dashboard.html'),landing=read('index.html'),css=read('polish.css');assert.match(dashboard,/class="dashboard-skeleton"/);assert.match(dashboard,/aria-busy="true"/);assert.match(landing,/class="water-contours"/);assert.doesNotMatch(landing,/class="preview is-loading"/);assert.match(css,/prefers-reduced-motion:reduce/);assert.match(css,/html\[data-theme=dark\]/);
// Secondary panel disclosures move the existing DOM nodes, preserving controls
// and handlers, rather than redrawing their content.
const created=[],makeDisclosure=tag=>({tag,children:[],open:false,handlers:{},appendChild(node){this.children.push(node);node.parentElement=this;},matches(sel){return sel==='details.portal-disclosure'&&this.tag==='details';},addEventListener(k,fn){this.handlers[k]=fn;}});
const disclosureWindow={},disclosureDocument={createElement(tag){const n=makeDisclosure(tag);created.push(n);return n;}};
vm.runInNewContext(source.slice(source.indexOf('window.PORTAL_DISCLOSURES=')),{window:disclosureWindow,document:disclosureDocument,Set});
const makePanel=title=>({title,parentElement:null,classList:{contains:()=>true,remove(){}},querySelector:()=>({textContent:title}),replaceWith(n){this.replacement=n;}});
const primary=makePanel('Agricultural demand and candidate links'),secondary=makePanel('Policy comparison'),advanced=makePanel('Historical irrigation evidence');
let reopened=0;disclosureWindow.PORTAL_DISCLOSURES.mount({querySelectorAll:()=>[primary,secondary,advanced],querySelector:()=>null},'reuse',()=>reopened++);
assert(!primary.replacement);assert.equal(secondary.replacement.tag,'details');assert.equal(secondary.replacement.open,false);assert.equal(secondary.replacement.children[0].textContent,'Policy comparison');assert.equal(secondary.replacement.children[1],secondary);assert.equal(advanced.replacement.open,false);
secondary.replacement.open=true;secondary.replacement.handlers.toggle();assert.equal(reopened,1);
console.log('PASS: theme toggling/persistence, file URL fallback, other-page links, collapsed sidebar persistence and resize, skeletons and contours.');
