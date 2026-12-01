const ROOT = require('node:path').resolve(__dirname, '..');
/* Verify the simplified landing page, portal links and packaged coverage counts. */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const read = name => fs.readFileSync(path.join(ROOT, name), 'utf8');
const html = read('index.html');
const dashboard = read('dashboard.html');
const knownPages = ['overview','groundwater','lakes','stp','gis','models','data'];
const ids = new Set([...html.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]));
const nodes = Object.fromEntries([...ids].map(id=>[id,{textContent:'',innerHTML:''}]));
for (const value of html.matchAll(/\b(?:href|src)="([^"]+)"/g)) {
  const [file, anchor] = value[1].split('#');
  if (!file) assert(ids.has(anchor), `Missing landing anchor ${anchor}`);
  else {
    const pathname=file.split('?')[0];
    assert(fs.existsSync(path.join(ROOT,pathname)),`Missing linked file ${file}`);
    if (pathname==='dashboard.html' && anchor) assert(knownPages.includes(anchor), `Invalid dashboard section ${anchor}`);
  }
}
assert.match(dashboard,/href="index\.html"[^>]*aria-label="Project home"/);
assert.doesNotMatch(html,/id="landingPreview"|class="preview-caption"|class="tag"/);
assert.match(html,/href="user\.html">User portal/);
assert.match(html,/href="login\.html\?role=developer"/);
assert.match(html,/href="login\.html\?role=farmer"/);
assert.match(read('landing.css'),/\.hero-inner\{min-height:calc\(100vh - 72px\);min-height:calc\(100svh - 72px\);display:grid;place-items:center/);
const window = {};
const context = vm.createContext({window,document:{getElementById:id=>nodes[id]},console,Intl});
vm.runInContext(read('landing_preview.js'),context);
vm.runInContext(read('dashboard_snapshot.js'),context);
vm.runInContext(read('landing.js'),context);
const p=window.WATER_PREVIEW,d=window.WATER_DATA;
assert.equal(p.groundwater.at(-1).value,d.telemetry['Thalaghattapurapz_1'].at(-1).depth_m);
assert.equal(p.lake.at(-1).value,d.lakeSeries.kengeritank.filter(row=>row.bod_mgl!==null).at(-1).bod_mgl);
assert.equal(p.plants.reduce((sum,plant)=>sum+plant.capacity,0),60);
assert.equal(nodes['well-count'].textContent,String(d.wells.length));
assert.equal(nodes['sensor-count'].textContent,String(Object.keys(d.telemetry).length));
assert.equal(nodes['lake-count'].textContent,String(d.lakes.length));
assert.equal(nodes['rain-count'].textContent,String(Object.keys(d.rain).length));
assert(!nodes['spark-groundwater']&&!nodes['spark-lake']&&!nodes['capacity-chart']);
for (const node of Object.values(nodes)) assert(!/NaN|Infinity/.test(node.innerHTML));
const loginHtml=read('login.html');
const loginNodes=Object.fromEntries([...loginHtml.matchAll(/\bid="([^"]+)"/g)].map(m=>[m[1],{classList:{toggle(){}},setAttribute(){},value:''}]));
const roleButtons=['farmer','developer'].map(role=>({dataset:{role},classList:{toggle(){}},setAttribute(){}}));
const loginContext=vm.createContext({URLSearchParams,location:{search:'?role=developer',protocol:'https:'},document:{getElementById:id=>loginNodes[id],querySelectorAll:()=>roleButtons}});
vm.runInContext(read('login.js'),loginContext);
assert.equal(loginNodes.toggleRegister.textContent,'Create a developer account');
assert.equal(loginNodes.developerInvite.disabled,true);
loginNodes.toggleRegister.onclick();
assert.equal(loginNodes.loginForm.action,'/register');
assert.equal(loginNodes.developerInviteField.hidden,false);
assert.equal(loginNodes.developerInvite.required,true);
roleButtons[0].onclick();loginNodes.toggleRegister.onclick();
assert.equal(loginNodes.loginRole.value,'farmer');
assert.equal(loginNodes.developerInvite.disabled,true);
assert.equal(loginNodes.developerInviteField.hidden,true);
console.log('PASS: all landing and portal links, centered preview-free hero, return-to-home link and measured monitoring counts.');
