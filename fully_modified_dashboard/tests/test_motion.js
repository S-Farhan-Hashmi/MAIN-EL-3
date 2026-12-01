const ROOT = require('node:path').resolve(__dirname, '..');
/* Exercise cursor, navigation and reduced-motion behaviour without a browser. */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const script = fs.readFileSync(path.join(ROOT,'motion.js'),'utf8');

function fixture({reduced=false,fine=true,landing=true}={}) {
  const handlers = {}, docHandlers = {}, styles = new Map(), frames = new Map(), timers = new Map();
  const media = [{matches:reduced,addEventListener(){}},{matches:fine,addEventListener(){}}];
  const set = () => {const values=new Set();return {add:v=>values.add(v),remove:v=>values.delete(v),contains:v=>values.has(v)}};
  const pattern={classList:set(),style:{setProperty:(k,v)=>styles.set(k,v)}};
  const body={classList:set()};
  let sequence=0, visited=[];
  const window = {
    matchMedia:query=>query.includes('reduced-motion')?media[0]:media[1],
    location:{href:`file:///C:/project/${landing?'index.html':'dashboard.html'}`,assign:url=>visited.push(url)},
    addEventListener:(key,value)=>handlers[key]=value,
    requestAnimationFrame:fn=>{const i=++sequence;frames.set(i,fn);return i},
    cancelAnimationFrame:id=>frames.delete(id),
    setTimeout:fn=>{const i=++sequence;timers.set(i,fn);return i},
    clearTimeout:id=>timers.delete(id)
  };
  const document={body,getElementById:()=>landing?pattern:null,addEventListener:(key,value)=>docHandlers[key]=value};
  vm.runInNewContext(script,{window,document,URL});
  const pointer=(x,y,type='mouse')=>handlers.pointermove?.({clientX:x,clientY:y,pointerType:type});
  function click(href,flags={}) {
    const link={href:new URL(href,window.location.href).href,target:flags.target||'',hasAttribute:()=>!!flags.download};
    const event={button:0,defaultPrevented:false,target:{closest:()=>link},...flags,preventDefault(){this.defaultPrevented=true}};
    docHandlers.click(event);return event;
  }
  const flushFrames=()=>{let iterations=0;while(frames.size&&iterations++<200){const batch=[...frames.values()];frames.clear();for(const fn of batch)fn()}assert.equal(frames.size,0,'Pointer animation should settle');};
  const flushTimers=()=>{const batch=[...timers.values()];timers.clear();for(const fn of batch)fn()};
  return {window,handlers,body,pattern,styles,frames,timers,visited,pointer,click,flushFrames,flushTimers};
}

const f=fixture();
f.pointer(120,200);assert(f.pattern.classList.contains('is-active'));
assert.equal(f.styles.get('--pointer-x'),'120.00px');
f.pointer(460,370);f.flushFrames();assert.equal(f.styles.get('--pointer-x'),'460.00px');assert.equal(f.styles.get('--pointer-y'),'370.00px');
f.handlers.pointerout({relatedTarget:null});assert(!f.pattern.classList.contains('is-active'));
assert(!f.click('#models').defaultPrevented);assert(!f.click('dashboard.html',{ctrlKey:true}).defaultPrevented);assert(!f.click('https://example.org/dashboard.html').defaultPrevented);assert(!f.click('dashboard.html',{download:true}).defaultPrevented);
assert(f.click('dashboard.html#groundwater').defaultPrevented);assert(f.body.classList.contains('is-leaving'));assert(f.click('dashboard.html#lakes').defaultPrevented);assert.equal(f.timers.size,1);
f.flushTimers();assert.deepEqual(f.visited,['file:///C:/project/dashboard.html#groundwater']);f.handlers.pageshow();assert(!f.body.classList.contains('is-leaving'));
const back=fixture({landing:false});assert(back.click('index.html').defaultPrevented);back.flushTimers();assert.deepEqual(back.visited,['file:///C:/project/index.html']);
let animations=0,cancels=0;const element={animate(){animations++;return {cancel(){cancels++}}}};
back.window.waterMotion.section(element,'overview');back.window.waterMotion.section(element,'groundwater/seasonal');back.window.waterMotion.section(element,'groundwater/telemetry');back.window.waterMotion.section(element,'groundwater/telemetry');assert.equal(animations,2);assert.equal(cancels,2);
const r=fixture({reduced:true});r.pointer(200,250);assert(!r.pattern.classList.contains('is-active'));assert(!r.click('dashboard.html').defaultPrevented);r.window.waterMotion.section(element,'a');r.window.waterMotion.section(element,'b');assert.equal(animations,2);
const t=fixture({fine:false});t.pointer(100,100,'touch');assert(!t.pattern.classList.contains('is-active'));
console.log('PASS: pointer tracking and easing, local page switching, hash and modified-click navigation, back/forward cleanup, dashboard tab motion, and reduced-motion preferences.');
