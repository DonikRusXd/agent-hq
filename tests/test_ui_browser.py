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
  const end=Date.now()+7000; do{if(await js(code))return;await nap(35);}while(Date.now()<end);
  throw Error('Timed out: '+(why || code)+'; status='+await js("document.querySelector('#status')?.textContent+' / '+document.querySelector('#dialog-status')?.textContent"));
}
const qs=s=>'document.querySelector('+JSON.stringify(s)+')';
const click=s=>js(qs(s)+'.click()');
const dialogText=t=>wait(qs('#dialog-title')+'.textContent==='+JSON.stringify(t)+' && '+qs('#dialog')+'.open');
const snap=async name=>{
  if(!process.env.JARVIS_UI_SCREENSHOTS)return;
  const dir=process.env.JARVIS_UI_SCREENSHOTS;await fs.mkdir(dir,{recursive:true});
  const {data}=await cmd('Page.captureScreenshot',{format:'png'});
  await fs.writeFile(path.join(dir,name+'.png'),Buffer.from(data,'base64'));
};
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
  if(dependency)await fill('depends_on',dependency);
  await save(); return await js(qs('#detail .sub-id')+'.textContent');
}
async function openCard(id){await click('[data-task="'+id+'"]');await wait(qs('#task-title')+'===document.activeElement');}
async function flow(){
  const {targetId}=await cmd('Target.createTarget',{url:'about:blank'},false);
  sid=(await cmd('Target.attachToTarget',{targetId,flatten:true},false)).sessionId;
  await cmd('Runtime.enable');await cmd('Page.enable');await cmd('Network.enable');
  await view(1280,840);await cmd('Page.navigate',{url:base});await wait(qs('#status')+'?.textContent.includes("refreshed")');
  assert.match(await js(qs('#tasks')+'.innerText'),/queue is empty/);await snap('01-desktop-empty');
  await click('#new-project');await fill('name','Studio');await fill('summary','Synthetic project for local testing.');await save();
  const a=await task('Prepare tokens <img>','Set the typography scale and audit dark surfaces.');
  const b=await task('Inspect mobile layout','Validate focus order and check real narrow widths.',a);
  assert.match(await js(qs('#detail')+'.innerText'),/Depends on/);
  assert.equal(await js('document.querySelectorAll("#tasks img,#detail img").length'),0);
  const modern=await js('!'+qs('#next')+'.hidden');
  if(modern)assert.match(await js(qs('#detail')+'.innerText'),/Dependency: Prepare tokens/);
  await click('#detail .relation');assert.equal(await js(qs('#task-title')+'.textContent'),'Prepare tokens <img>');
  await op('Claim task');await dialogText('Claim task');await fill('agent','design-operator');
  await key('Escape','Escape',27);await wait('!'+qs('#dialog')+'.open');
  assert.equal(await js(qs('#detail .task-phase')+'.textContent'),'Queued');
  if(modern){await click('#next');await dialogText('Claim next ready task');await fill('agent','design-operator');await fill('project','Studio');}
  else{await op('Claim task');await fill('agent','design-operator');}
  await save();assert.equal(await js(qs('#detail .sub-id')+'.textContent'),a);
  assert.equal(await js(qs('#detail .task-phase')+'.textContent'),'Claimed');
  await op('Report progress');await fill('text','Measured actual UI: no layout overflow.');await save();
  await op('Submit result');await fill('text','Verified two responsive breakpoints.');await save();
  assert.equal(await js(qs('#detail .task-phase')+'.textContent'),'In review');
  await op('Accept result');await fill('actor','design-operator');
  assert.equal(await js(qs('dialog form')+'.checkValidity()'),false);
  await fill('actor','release-reviewer');await fill('text','Confirmed separately.');await save();
  assert.equal(await js(qs('#detail .task-phase')+'.textContent'),'Done');
  await openCard(b);if(modern)assert.match(await js(qs('#detail')+'.innerText'),/Ready to claim at last refresh/);
  await js('document.activeElement.blur()');await js('window.scrollTo(0,0)');await snap('02-desktop-board');
  await view(375,812);await js('window.scrollTo(0,0)');assert.equal(await noOverflow(),true);
  await click('#detail .back');await wait('document.activeElement.dataset.task==='+JSON.stringify(b));
  await js('window.scrollTo(0,0)');await snap('03-mobile-board');
  await js(qs('#search')+'.focus()');await key('Tab','Tab',9);assert.equal(await js('document.activeElement.id'),'project-filter');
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
  await op('Preview handoff');await wait(qs('#handoff-output')+'!==null && !'+qs('#refresh')+'.disabled');
  assert.equal(await js('window.__copied'),'');
  assert.equal(await js('JSON.parse('+qs('#handoff-output')+'.value).task.id'),b);
  assert.equal(await js('Object.hasOwn(JSON.parse('+qs('#handoff-output')+'.value),"csrf")'),false);
  assert.equal(await noOverflow(),true);await snap('05-mobile-handoff');
  await click('dialog .primary');assert.equal(await js('JSON.parse(window.__copied).task.id'),b);
  await js('Object.defineProperty(navigator,"clipboard",{configurable:true,value:{writeText:async()=>{throw Error("unavailable")}}})');
  await click('dialog .primary');await wait(qs('#dialog-status')+'.textContent.includes("Text selected")');
  assert.equal(await js(qs('#handoff-output')+'.selectionEnd'),await js(qs('#handoff-output')+'.value.length'));
  await key('Escape','Escape',27);await click('#detail .back');await js('window.scrollTo(0,0)');
  // An unavailable board displays its stale snapshot and forbids writes until restored.
  await cmd('Network.emulateNetworkConditions',{offline:true,latency:0,downloadThroughput:0,uploadThroughput:0});await click('#refresh');
  await wait(qs('#status')+'.textContent.includes("last snapshot")');assert.equal(await js(qs('#new-button')+'.disabled'),true);
  await cmd('Network.emulateNetworkConditions',{offline:false,latency:0,downloadThroughput:-1,uploadThroughput:-1});await click('#refresh');
  await wait(qs('#status')+'.textContent.includes("refreshed")');
  assert.equal(await js(qs('#new-button')+'.disabled'),false);
  if(modern){
    await click('#next');await fill('agent','test-worker');await fill('role','critic');await save();
    assert.match(await js(qs('#status')+'.textContent'),/No ready task matches/);
  }
  assert.deepEqual(errors,[]);assert.deepEqual(requests.filter(u=>u.startsWith('http')&&!u.startsWith(base)),[]);
  console.log('Passed local UI workflow; readiness API: '+modern+'; remote requests: 0.');
}
try{await flow();}finally{try{await cmd('Browser.close',{},false);}catch{}socket.close();}
"""
