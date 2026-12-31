"""Opt-in end-to-end test using installed Chrome/Chromium and Node with WebSocket.

Set JARVIS_UI_CHROME to an existing browser binary. No packages are downloaded.
Uses an isolated temp profile, an in-process loopback server, and a temp SQLite
database. Optionally set JARVIS_UI_SCREENSHOTS to a folder for synthetic previews.
"""
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import unittest

import hq
import workboard

CHROME = os.environ.get("JARVIS_UI_CHROME")
NODE = shutil.which("node")
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@contextmanager
def isolated_board(root):
    old = workboard.DB
    workboard.DB = root / "board" / "board.sqlite3"
    try:
        with hq.BoardServer(("127.0.0.1", 0), hq.Handler) as server:
            server.csrf = secrets.token_urlsafe(32)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                yield f"http://127.0.0.1:{server.server_port}/"
            finally:
                server.shutdown()
                thread.join(timeout=5)
    finally:
        workboard.DB = old


@unittest.skipUnless(CHROME and NODE, "set JARVIS_UI_CHROME and install Node with built-in WebSocket")
class BrowserUI(unittest.TestCase):
    def test_tasks_keyboard_mobile_claim_review_and_handoff(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            profile = root / "browser"
            runner = root / "ui.mjs"
            runner.write_text(BROWSER_SCRIPT, encoding="utf-8")
            with isolated_board(root) as url:
                cmd = [CHROME, "--headless=new", "--disable-gpu", "--no-first-run",
                       "--no-default-browser-check", "--disable-background-networking",
                       "--disable-component-update", "--disable-sync", "--disable-extensions",
                       "--disable-default-apps", "--disable-domain-reliability",
                       "--proxy-server=direct://", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                       "--remote-debugging-address=127.0.0.1", "--remote-debugging-port=0",
                       "--user-data-dir=" + str(profile), "about:blank"]
                proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, creationflags=HIDDEN)
                try:
                    port_file = profile / "DevToolsActivePort"
                    info = []
                    until = time.monotonic() + 18
                    while time.monotonic() < until and proc.poll() is None:
                        if port_file.exists():
                            info = port_file.read_text(encoding="ascii").splitlines()
                            if len(info) >= 2:
                                break
                        time.sleep(.06)
                    self.assertGreaterEqual(len(info), 2, "isolated Chrome did not start")
                    ws = "ws://127.0.0.1:" + str(int(info[0])) + info[1]
                    run = subprocess.run([NODE, runner, ws, url], capture_output=True, text=True,
                                         encoding="utf-8", errors="replace", timeout=100, creationflags=HIDDEN)
                    self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                        proc.wait(timeout=12)


BROWSER_SCRIPT = r"""
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
const [ws,base]=process.argv.slice(2);
const socket=new WebSocket(ws); await new Promise((ok,no)=>{socket.onopen=ok;socket.onerror=no;});
let serial=0,sid; const pending=new Map(), errors=[], requests=[];
socket.onclose=()=>{for(const [,p] of pending)p[1](Error('Chrome DevTools connection closed'));pending.clear();};
socket.onmessage=e=>{
  const m=JSON.parse(e.data);
  if(m.id){ const p=pending.get(m.id); if(!p)return; pending.delete(m.id); m.error?p[1](Error(m.error.message)):p[0](m.result); }
  else if(m.method==='Runtime.exceptionThrown')errors.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
  else if(m.method==='Network.requestWillBeSent')requests.push(m.params.request.url);
};
function cmd(method,params={},local=true){
  const id=++serial; return new Promise((ok,no)=>{pending.set(id,[ok,no]);socket.send(JSON.stringify({id,method,params,...(local&&sid?{sessionId:sid}:{})}));});
}
async function js(code){
  const r=await cmd('Runtime.evaluate',{expression:code,returnByValue:true,awaitPromise:true,userGesture:true});
  if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);return r.result.value;
}
const nap=n=>new Promise(ok=>setTimeout(ok,n));
async function wait(code,why=''){
  const end=Date.now()+7000; do{
    try{if(await js(code))return;}catch(err){if(!/Execution context was destroyed|Cannot find context|Cannot find default execution context|Inspected target navigated/.test(String(err)))throw err;}
    await nap(35);
  }while(Date.now()<end);
  throw Error('Timed out: '+(why || code)+'; status='+await js("document.querySelector('#status')?.textContent+' / '+document.querySelector('#dialog-status')?.textContent"));
}
const qs=s=>'document.querySelector('+JSON.stringify(s)+')';
const click=s=>js(qs(s)+'.click()');
async function reloadReady(){
  await js('window.__hqReloadMarker=true');
  await cmd('Page.reload');
  await wait('!window.__hqReloadMarker && '+qs('#status')+'?.textContent.includes("refreshed") && !'+qs('#refresh')+'?.disabled');
  assert.equal(await js(qs('#mission')+'.hidden'),false);
  await click('#nav-workboard');
}
const dialogText=t=>wait(qs('#dialog-title')+'.textContent==='+JSON.stringify(t)+' && '+qs('#dialog')+'.open');
const snap=async name=>{
  if(!process.env.JARVIS_UI_SCREENSHOTS)return;
  const dir=process.env.JARVIS_UI_SCREENSHOTS;await fs.mkdir(dir,{recursive:true});
  const {data}=await cmd('Page.captureScreenshot',{format:'png'});
  await fs.writeFile(path.join(dir,name+'.png'),Buffer.from(data,'base64'));
};
async function theme(value){
  await js(qs('#appearance')+'.value='+JSON.stringify(value)+';'+qs('#appearance')+'.dispatchEvent(new Event("change",{bubbles:true}));');
  assert.equal(await js('document.documentElement.dataset.theme'),value);
  await wait('document.getAnimations().length===0');
}
async function key(k,code,virtual){
  for(const type of ['keyDown','keyUp'])await cmd('Input.dispatchKeyEvent',{type,key:k,code,windowsVirtualKeyCode:virtual,nativeVirtualKeyCode:virtual,...(k==='Enter'&&type==='keyDown'?{text:'\r'}:{})});
}
async function fill(name,value){
  const sel='dialog [name="'+name+'"]';
  await js('{const e='+qs(sel)+';e.value='+JSON.stringify(value)+';e.dispatchEvent(new Event("input",{bubbles:true}));e.dispatchEvent(new Event("change",{bubbles:true}));}');
}
async function save(){await click('dialog button[type=submit]');await wait('!'+qs('#dialog')+'.open && !'+qs('#refresh')+'.disabled');}
const op=t=>js('[...document.querySelectorAll("#detail .actions button")].find(b=>b.textContent==='+JSON.stringify(t)+').click()');
const view = (w,h)=>cmd('Emulation.setDeviceMetricsOverride',{width:w,height:h,deviceScaleFactor:1,mobile:false});
const noOverflow=()=>js('document.documentElement.scrollWidth<=innerWidth');
async function task(title,description,dependency=''){
  await click('#new-button');await dialogText('New task');await fill('title',title);await fill('description',description);
  await fill('project','Studio');await fill('files',dependency?'web/layout':'web/tokens.css');
  if(dependency){
    await fill('dep_choice',dependency);await click('.dependency-picker button');
    assert.equal(await js(qs('dialog [name=depends_on]')+'.value'),dependency);
    assert.equal(await js('document.querySelectorAll(".dependency-item").length'),1);
    assert.equal(await js(qs('.advanced-deps')+'.open'),false);
    assert.equal(await js(qs('.dependency-picker button')+'.disabled'),true);
    assert.equal(await js('(()=>{let a='+qs('dialog button[type=submit]')+'.getBoundingClientRect(),d='+qs('#dialog')+'.getBoundingClientRect();return a.bottom<=d.bottom&&a.top>=d.top})()'),true);
    await snap('01b-create-with-dependency');
  }
  await save(); return await js(qs('#detail .sub-id')+'.textContent');
}
async function openCard(id){await click('[data-task="'+id+'"]');await wait(qs('#task-title')+'===document.activeElement');}
async function flow(){
  const {targetId}=await cmd('Target.createTarget',{url:'about:blank'},false);
  sid=(await cmd('Target.attachToTarget',{targetId,flatten:true},false)).sessionId;
  await cmd('Runtime.enable');await cmd('Page.enable');await cmd('Network.enable');
  await view(1280,840);await cmd('Page.navigate',{url:base});await wait(qs('#status')+'?.textContent.includes("refreshed")');
  assert.equal(await js(qs('#mission')+'.hidden'),false);
  assert.equal(await js(qs('#workbench')+'.hidden'),true);
  assert.equal(await js(qs('#mission-title')+'.textContent'),'00');
  assert.equal(await js(qs('#mission-title')+'.getAttribute("aria-label")'),'0 tasks on this workboard');
  assert.match(await js(qs('#mission-timeline')+'.innerText'),/No local actions recorded/);
  await snap('00-overview-empty-desktop');
  await js(qs('#mission-open')+'.focus()');await key('n','KeyN',78);await dialogText('New task');
  await key('Escape','Escape',27);await wait('!'+qs('#dialog')+'.open');
  await click('#mission-open');assert.equal(await js(qs('#workbench')+'.hidden'),false);
  assert.match(await js(qs('#tasks')+'.innerText'),/queue is empty/);
  assert.match(await js(qs('#tasks')+'.innerText'),/Nothing is sent or started/);
  await snap('01-desktop-empty');
  await click('#new-project');await fill('name','Studio');await fill('summary','Synthetic project for local testing.');await save();
  const a=await task('Prepare tokens <img>','Set the typography scale and audit dark surfaces.');
  const b=await task('Inspect mobile layout','Validate focus order and check real narrow widths.',a);
  // The alternate overview is driven by the same real board and events.
  await click('#nav-overview');
  assert.equal(await js(qs('#mission-title')+'.textContent'),'02');
  assert.equal(await js('document.querySelectorAll("#mission-title svg path").length'),2);
  assert.equal(await js(qs('#nav-overview')+'.getAttribute("aria-current")'),'page');
  assert.ok(await js(qs('#mission-timeline')+'.textContent.includes("Inspect mobile layout")'));
  await snap('01c-overview-populated-desktop');
  for(const width of [320,375,1280]){
    await view(width,812);assert.equal(await noOverflow(),true,'overview overflow at '+width);
    if(width===375)await snap('01d-overview-mobile');
  }
  await view(1280,840);
  await click('#mission-timeline .mission-event-link');
  assert.equal(await js(qs('#task-title')+'.textContent'),'Inspect mobile layout');
  assert.equal(await js(qs('#workbench')+'.hidden'),false);
  await click('#nav-activity');assert.equal(await js(qs('#activity-journal')+'.open'),true);
  assert.equal(await js(qs('#nav-activity')+'.getAttribute("aria-current")'),'location');
  await click('#nav-workboard');await openCard(b);
  assert.match(await js(qs('#detail')+'.innerText'),/Depends on/);
  assert.equal(await js('document.querySelectorAll("#tasks img,#detail img").length'),0);
  const modern=await js('!'+qs('#next')+'.hidden');
  if(modern){
    assert.match(await js(qs('#detail')+'.innerText'),/Dependency: Prepare tokens/);
    assert.equal(await js('[...document.querySelectorAll("#detail .actions button")].find(b=>b.textContent==="Claim task").disabled'),true);
    assert.equal(await js(qs('#detail .action-panel')+'.classList.contains("waiting")'),true);
    await click('#detail .issues button');assert.equal(await js(qs('#task-title')+'.textContent'),'Prepare tokens <img>');
    await openCard(b);
  }
  await click('#detail .relation');assert.equal(await js(qs('#task-title')+'.textContent'),'Prepare tokens <img>');
  await op('Claim task');await dialogText('Claim task');await fill('agent','design-operator');
  await key('Escape','Escape',27);await wait('!'+qs('#dialog')+'.open');
  assert.equal(await js(qs('#detail .task-phase')+'.textContent'),'Queued');
  if(modern){await click('#nav-overview');await click('#mission-claim');await dialogText('Claim next ready task');await fill('agent','design-operator');await fill('project','Studio');}
  else{await op('Claim task');await fill('agent','design-operator');}
  await save();assert.equal(await js(qs('#workbench')+'.hidden'),false);assert.equal(await js(qs('#detail .sub-id')+'.textContent'),a);
  assert.equal(await js(qs('#detail .task-phase')+'.textContent'),'Claimed');
  await op('Report progress');await fill('text','Measured actual UI: no layout overflow.');await save();
  await op('Submit result');await fill('text','Verified two responsive breakpoints.');await save();
  assert.equal(await js(qs('#detail .task-phase')+'.textContent'),'In review');
  await op('Accept result');await fill('actor','design-operator');
  assert.equal(await js(qs('dialog form')+'.checkValidity()'),false);
  await fill('actor','release-reviewer');await fill('text','Confirmed separately.');await save();
  assert.equal(await js(qs('#detail .task-phase')+'.textContent'),'Done');
  await openCard(b);if(modern)assert.match(await js(qs('#detail')+'.innerText'),/Ready to claim at last refresh/);
  await js('document.activeElement.blur()');await js('window.scrollTo(0,0)');
  // Three-column desktop; actual tablet and mobile breakpoints remain scrollable.
  assert.notEqual(await js('getComputedStyle('+qs('.rail')+').display'),'none');
  await snap('02-desktop-board');
  for(const width of [320,375,760,761,900,1024,1280,1440]){
    await view(width,840);assert.equal(await noOverflow(),true,'overflow at '+width);
  }
  await view(900,840);await snap('02b-tablet-board');
  await view(1280,840);
  // A theme toggle does not replace the task data, mutate a selected row, reset
  // filters, write to the API, nor add any external assets. Test both color modes
  // and system mode with actual Chromium device and media emulation.
  const startRequests=requests.length;
  await js('window.__themeSelected='+qs('[data-task="'+b+'"]')+';window.__themeTitle='+qs('#task-title')+';window.__themeFocus='+qs('#appearance')+';window.__themeFocus.focus()');
  for(const appearance of ['mac-light','mac-dark','mac-system','dondive']){
    if(appearance==='mac-system')await cmd('Emulation.setEmulatedMedia',{features:[{name:'prefers-color-scheme',value:'dark'}]});
    await theme(appearance);
    assert.equal(await js('window.__themeSelected==='+qs('[data-task="'+b+'"]')+' && window.__themeTitle==='+qs('#task-title')+' && document.activeElement===window.__themeFocus'),true);
    assert.equal(await js(qs('#task-title')+'.textContent'),'Inspect mobile layout');
    assert.equal(await js(qs('[data-task="'+b+'"]')+'.getAttribute("aria-pressed")'),'true');
    assert.equal(await js(qs('#search')+'.value'),'');
    if(appearance!=='dondive'){
      assert.equal(await js('getComputedStyle('+qs('.mast')+').position'),'fixed');
      assert.equal(await js('getComputedStyle('+qs('.night-backdrop')+').display'),'none');
      assert.notEqual(await js('getComputedStyle('+qs('#nav-workboard .mac-icon')+').display'),'none');
      assert.equal(await js('getComputedStyle(document.documentElement).colorScheme'),appearance==='mac-light'?'light':'dark');
      assert.equal(await js('getComputedStyle('+qs('#filter-extra')+').display'),'none');
      await click('#filter-toggle');assert.equal(await js('getComputedStyle('+qs('#filter-extra')+').display'),'grid');
      await click('#filter-toggle');
      await js('document.activeElement.blur()');await snap('mac-'+appearance+'-workboard');
      await js(qs('#search')+'.focus()');await key('ArrowDown','ArrowDown',40);await snap('mac-'+appearance+'-keyboard-focus');
      await js('document.activeElement.blur()');
      // WCAG contrast for core text and interactive control pairs; actual computed CSS colors.
      const contrast=await js(String.raw`(()=>{const l=s=>s.match(/[\d.]+/g).slice(0,3).map(Number).map(c=>{c/=255;return c<=.04045?c/12.92:((c+.055)/1.055)**2.4}).reduce((a,c,i)=>a+c*[.2126,.7152,.0722][i],0), ratio=(a,b)=>{const x=l(a),y=l(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05)},style=s=>getComputedStyle(document.querySelector(s)),root=getComputedStyle(document.documentElement),v=k=>root.getPropertyValue(k).trim(),colors={text:ratio(style('#task-title').color,style('.inspector').backgroundColor),muted:ratio(style('.card-meta').color,style('.card[aria-pressed=true]').backgroundColor),primary:ratio(style('#new-button').color,style('#new-button').backgroundColor),waiting:ratio(style('.readiness').color,style('.card[aria-pressed=true]').backgroundColor),nav:ratio(style('#nav-workboard').color,style('#nav-workboard').backgroundColor),input:ratio(style('#search').color,style('#search').backgroundColor)};return colors})()`);
      for(const [label,value] of Object.entries(contrast))assert.ok(value>=4.5,appearance+' '+label+' contrast '+value);
      for(const width of [320,375,760,761,900,1024,1159,1160,1280,1440]){
        await view(width,812);assert.equal(await noOverflow(),true,appearance+' workboard overflow at '+width);
      }
      await view(375,812);await click('#detail .back');await js('window.scrollTo(0,0)');
      await js('document.activeElement.blur()');await snap('mac-'+appearance+'-mobile-list');
      const firstTop=await js(qs('.card')+'.getBoundingClientRect().top');assert.ok(firstTop<560,appearance+' first card starts at '+firstTop+'px');
      await openCard(b);await js('document.activeElement.blur()');await snap('mac-'+appearance+'-mobile-inspector');
      await view(1280,840);await click('#nav-overview');await wait('document.getAnimations().length===0');
      assert.equal(await js(qs('#mission-title')+'.getAttribute("aria-label")'),'2 tasks on this workboard');
      await js('document.activeElement.blur()');await snap('mac-'+appearance+'-overview');
      for(const width of [320,375,761,900,1160,1280]){await view(width,812);assert.equal(await noOverflow(),true,appearance+' overview overflow at '+width);}
      await view(375,812);await js('document.activeElement.blur()');await snap('mac-'+appearance+'-mobile-overview');
      await view(1280,840);await click('#nav-workboard');await openCard(b);
      // openTask keeps the card node and recreates only the inspector by design.
      await js('window.__themeSelected='+qs('[data-task="'+b+'"]')+';window.__themeTitle='+qs('#task-title')+';window.__themeFocus='+qs('#appearance')+';window.__themeFocus.focus()');
    }
  }
  assert.equal(requests.length,startRequests,'theme switching initiated network traffic');
  await cmd('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'},{name:'prefers-color-scheme',value:'light'}]});
  await theme('mac-system');assert.equal(await js('getComputedStyle(document.documentElement).colorScheme'),'light');
  assert.equal(await js('getComputedStyle('+qs('#new-button')+').transitionDuration'),'0s');
  await click('#nav-overview');assert.equal(await js('getComputedStyle('+qs('#mission')+').animationName'),'none');
  await click('#mission-new');await dialogText('New task');await fill('title','Do not discard this draft');
  assert.equal(await js(qs('#appearance')+'.closest("header")==='+qs('.mast')),true);
  await js(qs('#appearance')+'.focus()');assert.notEqual(await js('document.activeElement.id'),'appearance');
  await key('n','KeyN',78);assert.equal(await js(qs('dialog [name=title]')+'.value'),'Do not discard this draft');
  assert.equal(await js('getComputedStyle('+qs('#dialog')+').animationName'),'none');
  await key('Escape','Escape',27);await wait('!'+qs('#dialog')+'.open');
  await cmd('Emulation.setEmulatedMedia',{features:[]});
  await theme('mac-dark');
  await reloadReady();assert.equal(await js('document.documentElement.dataset.theme'),'mac-dark');
  assert.equal(await js(qs('#appearance')+'.value'),'mac-dark');
  await js(qs('#view-settings')+'.open=true');await click('#reset-view');assert.equal(await js(qs('#appearance')+'.value'),'mac-dark');
  await theme('dondive');await openCard(b);
  // Search shortcuts, stable focus, and view preferences: never store search/project/task data.
  await js(qs('#board-heading')+'.focus()');await key('/','Slash',191);
  assert.equal(await js('document.activeElement.id'),'search');
  await key('n','KeyN',78);await key('r','KeyR',82);assert.equal(await js(qs('#dialog')+'.open'),false);
  await js(qs('#search')+'.value="mobile";'+qs('#search')+'.dispatchEvent(new Event("input"))');
  assert.equal(await js('document.querySelectorAll(".card").length'),1);
  await key('ArrowDown','ArrowDown',40);
  assert.equal(await js('document.activeElement.dataset.task'),b);
  await key('Enter','Enter',13);await wait(qs('#task-title')+'===document.activeElement');
  await js(qs('#project-filter')+'.value="Studio";'+qs('#project-filter')+'.dispatchEvent(new Event("change"))');
  await js(qs('#status-filter')+'.value="queued";'+qs('#status-filter')+'.dispatchEvent(new Event("change"))');
  await js(qs('#view-settings')+'.open=true;'+qs('#role-filter')+'.value="executor";'+qs('#role-filter')+'.dispatchEvent(new Event("change"))');
  await js(qs('#ready-filter')+'.value="ready";'+qs('#ready-filter')+'.dispatchEvent(new Event("change"))');
  assert.equal(await js('document.querySelectorAll(".card").length'),1);
  await js(qs('#group')+'.value="stage";'+qs('#group')+'.dispatchEvent(new Event("change"));'+qs('#sort')+'.value="oldest";'+qs('#sort')+'.dispatchEvent(new Event("change"));'+qs('#density')+'.value="compact";'+qs('#density')+'.dispatchEvent(new Event("change"))');
  const stored=await js('JSON.parse(localStorage.getItem("agent-hq-view-v3"))');
  assert.deepEqual(stored,{stage:'queued',ready:'ready',role:'executor',group:'stage',sort:'oldest',density:'compact',shortcuts:'on',theme:'dondive'});
  assert.equal(await js('localStorage.getItem("agent-hq-view-v3").includes("Studio") || localStorage.getItem("agent-hq-view-v3").includes("mobile")'),false);
  await reloadReady();
  assert.equal(await js(qs('#density')+'.value'),'compact');assert.equal(await js(qs('#group')+'.value'),'stage');
  assert.equal(await js(qs('#ready-filter')+'.value'),'ready');assert.equal(await js(qs('#status-filter')+'.value'),'queued');
  assert.equal(await js(qs('#role-filter')+'.value'),'executor');
  assert.equal(await js(qs('#project-filter')+'.value+ '+qs('#search')+'.value'),'');
  await js('localStorage.setItem("agent-hq-view-v3",JSON.stringify({stage:"unknown",role:"Alice secret",project:"Studio",search:"private brief",theme:"https://private.invalid",density:"compact"}))');
  await reloadReady();
  assert.deepEqual(await js('JSON.parse(localStorage.getItem("agent-hq-view-v3"))'),{stage:'',ready:'',role:'',group:'project',sort:'newest',density:'compact',shortcuts:'on',theme:'dondive'});
  await js(qs('#view-settings')+'.open=true');await click('#reset-view');
  assert.equal(await js(qs('#group')+'.value'),'project');assert.equal(await js(qs('#density')+'.value'),'comfortable');
  await openCard(b);
  await js(qs('#shortcut-mode')+'.value="off";'+qs('#shortcut-mode')+'.dispatchEvent(new Event("change"));'+qs('#board-heading')+'.focus()');
  await key('n','KeyN',78);assert.equal(await js(qs('#dialog')+'.open'),false);
  assert.equal(await js(qs('#new-button')+'.getAttribute("aria-keyshortcuts")'),null);
  await js(qs('#shortcut-mode')+'.value="on";'+qs('#shortcut-mode')+'.dispatchEvent(new Event("change"));'+qs('#board-heading')+'.focus()');await key('?','Slash',191);await dialogText('Keyboard shortcuts');await key('Escape','Escape',27);await wait('!'+qs('#dialog')+'.open');
  await openCard(b);
  await view(375,812);await js('window.scrollTo(0,0)');assert.equal(await noOverflow(),true);
  await click('#detail .back');await wait('document.activeElement.dataset.task==='+JSON.stringify(b));
  await js('window.scrollTo(0,0)');
  assert.equal(await js(qs('#filter-toggle')+'.getAttribute("aria-expanded")'),'false');
  assert.ok(await js(qs('.card')+'.getBoundingClientRect().top < 560'),'first mobile card below 560px');
  await snap('03-mobile-board');
  await js(qs('#search')+'.focus()');await key('Tab','Tab',9);assert.equal(await js('document.activeElement.id'),'filter-toggle');
  await key('Enter','Enter',13);assert.equal(await js(qs('#filter-toggle')+'.getAttribute("aria-expanded")'),'true');
  await key('Tab','Tab',9);assert.equal(await js('document.activeElement.id'),'project-filter');
  await js(qs('#search')+'.value="no-such-input";'+qs('#search')+'.dispatchEvent(new Event("input"));');
  assert.match(await js(qs('#tasks')+'.innerText'),/No matching tasks/);
  await click('#clear');assert.equal(await js('document.activeElement.id'),'search');
  await js(qs('#group')+'.value="stage";'+qs('#group')+'.dispatchEvent(new Event("change"))');
  assert.ok(await js('[...document.querySelectorAll(".group-head h3")].map(e=>e.textContent).includes("Done")'));
  await js(qs('[data-task="'+b+'"]')+'.focus()');await key('Enter','Enter',13);
  await wait(qs('#task-title')+'===document.activeElement');
  assert.equal(await js('getComputedStyle('+qs('#board')+').display'),'none');
  await snap('04-mobile-inspector');
  // Observe the app's clipboard contract without modifying the user's OS clipboard.
  await js('window.__copied="";Object.defineProperty(navigator,"clipboard",{configurable:true,value:{writeText:async v=>{window.__copied=v;}}})');
  await click('#detail .id-line button');await wait('window.__copied!==""');assert.equal(await js('window.__copied'),b);await js('window.__copied=""');
  await op('Preview handoff');await wait(qs('#handoff-output')+'!==null && !'+qs('#refresh')+'.disabled');
  assert.equal(await js('window.__copied'),'');
  assert.equal(await js('JSON.parse('+qs('#handoff-output')+'.value).task.id'),b);
  assert.equal(await js('Object.hasOwn(JSON.parse('+qs('#handoff-output')+'.value),"csrf")'),false);
  assert.equal(await noOverflow(),true);assert.equal(await js(qs('#handoff-output')+'.wrap'),'soft');
  assert.ok(await js(qs('#handoff-output')+'.scrollWidth<='+qs('#handoff-output')+'.clientWidth+2'));await snap('05-mobile-handoff');
  await click('dialog .primary');assert.equal(await js('JSON.parse(window.__copied).task.id'),b);
  await js('Object.defineProperty(navigator,"clipboard",{configurable:true,value:{writeText:async()=>{throw Error("unavailable")}}})');
  await click('dialog .primary');await wait(qs('#dialog-status')+'.textContent.includes("Text selected")');
  assert.equal(await js(qs('#handoff-output')+'.selectionEnd'),await js(qs('#handoff-output')+'.value.length'));
  await key('Escape','Escape',27);await click('#detail .back');await js('window.scrollTo(0,0)');
  // An unavailable board displays its stale snapshot and forbids writes until restored.
  await cmd('Network.emulateNetworkConditions',{offline:true,latency:0,downloadThroughput:0,uploadThroughput:0});await click('#refresh');
  await wait(qs('#status')+'.textContent.includes("last snapshot")');assert.equal(await js(qs('#new-button')+'.disabled'),true);
  assert.equal(await js(qs('#mission-new')+'.disabled'),true);
  assert.match(await js(qs('#mission-context')+'.textContent'),/LAST SNAPSHOT/);
  await cmd('Network.emulateNetworkConditions',{offline:false,latency:0,downloadThroughput:-1,uploadThroughput:-1});await click('#refresh');
  await wait(qs('#status')+'.textContent.includes("refreshed")');
  assert.equal(await js(qs('#new-button')+'.disabled'),false);
  if(modern){
    await click('#next');await fill('agent','test-worker');await fill('role','critic');await save();
    assert.match(await js(qs('#status')+'.textContent'),/No ready task matches/);
  }
  // Repeat a real write/review round-trip in both Mac palettes. No change to
  // the existing HTTP action contract, and appearance settings remain local.
  await view(1280,840);await theme('mac-light');await click('#nav-workboard');await click('#new-button');await dialogText('New task');
  await fill('title','Mac theme task');await fill('description','Verify cross-appearance review.');await fill('project','workspace');await fill('files','ui/theme');await save();
  assert.equal(await js(qs('#task-title')+'.textContent'),'Mac theme task');
  await op('Claim task');await fill('agent','mac-worker');await save();assert.equal(await js(qs('#detail .task-phase')+'.textContent'),'Claimed');
  await theme('mac-dark');await op('Submit result');await fill('text','Visible and verified.');await save();
  assert.equal(await js(qs('#detail .task-phase')+'.textContent'),'In review');
  await snap('mac-dark-review');await op('Accept result');await fill('actor','other-reviewer');await save();assert.equal(await js(qs('#detail .task-phase')+'.textContent'),'Done');
  // Storage unavailable (privacy mode) must not prevent use of either design.
  const disabledStorage=(await cmd('Page.addScriptToEvaluateOnNewDocument',{source:'Storage.prototype.getItem=function(){throw new DOMException("denied","SecurityError")};Storage.prototype.setItem=Storage.prototype.getItem;'})).identifier;
  await reloadReady();assert.equal(await js('document.documentElement.dataset.theme'),'dondive');await theme('mac-light');assert.equal(await js(qs('#appearance')+'.value'),'mac-light');
  await cmd('Page.removeScriptToEvaluateOnNewDocument',{identifier:disabledStorage});await reloadReady();assert.equal(await js('document.documentElement.dataset.theme'),'mac-dark');
  assert.deepEqual(errors,[]);assert.deepEqual(requests.filter(u=>u.startsWith('http')&&!u.startsWith(base)),[]);
  console.log('Passed local UI workflow; readiness API: '+modern+'; remote requests: 0.');
}
try{await flow();}finally{try{await Promise.race([cmd('Browser.close',{},false),nap(1200)]);}catch{}socket.close();}
"""
