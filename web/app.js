'use strict';

// All remote-looking text is board data. Only same-origin JSON is fetched; task content
// is always inserted as a text node or an input value, never as markup or a command.
const $ = (selector, root = document) => root.querySelector(selector);
const phases = ['queued', 'claimed', 'in_review', 'blocked', 'done', 'cancelled'];
const names = {queued:'Queued', claimed:'Claimed', in_review:'In review', blocked:'Blocked', done:'Done', cancelled:'Cancelled'};
const model = {state:null, byId:new Map(), searchIndex:new Map(), railState:null, selected:'', busy:false, stale:false};
const PREF_KEY='agent-hq-view-v3';
const prefSchema={
  stage:['','queued','claimed','in_review','blocked','done','cancelled'],
  ready:['','ready','waiting'],
  role:['','leader','executor','reviewer','critic'],
  group:['project','stage','none'],
  sort:['newest','oldest','title','ready'],
  density:['comfortable','compact'],
  shortcuts:['on','off'],
  theme:['dondive','mac-light','mac-dark','mac-system']
};
const prefControls={
  stage:'#status-filter',ready:'#ready-filter',role:'#role-filter',
  group:'#group',sort:'#sort',density:'#density',shortcuts:'#shortcut-mode',theme:'#appearance'
};
// Only closed-enum UI preferences may survive a reload. Never persist or stringify
// the task snapshot, search text, project names, labels, task IDs, or CSRF token.
function readPrefs() {
  let raw={}; try {raw=JSON.parse(localStorage.getItem(PREF_KEY)||'{}') || {};} catch {}
  const safe=Object.fromEntries(Object.entries(prefSchema).map(([key,values])=>
    [key,values.includes(raw[key]) ? raw[key] : values[0]]));
  try {localStorage.setItem(PREF_KEY,JSON.stringify(safe));} catch {}
  return safe;
}
function savePrefs() {
  const safe={};
  for(const [key,values] of Object.entries(prefSchema)) {
    // Before the first successful snapshot, the role select has not yet received
    // its options. An appearance change must not erase a previously saved role.
    const value=key==='role'&&!model.state ? initialPrefs.role : $(prefControls[key]).value;
    safe[key]=values.includes(value) ? value : values[0];
  }
  try {const encoded=JSON.stringify(safe);if(localStorage.getItem(PREF_KEY)!==encoded)localStorage.setItem(PREF_KEY,encoded);} catch {}
}
function applyTheme() {
  const choice=$('#appearance').value;
  document.documentElement.dataset.theme=prefSchema.theme.includes(choice)?choice:'dondive';
}
function applyDensity() {
  $('#workspace').dataset.density=$('#density').value;
  const enabled=$('#shortcut-mode').value==='on';
  document.body.dataset.shortcuts=enabled?'on':'off';
  for(const [selector,key] of [['#new-button','N'],['#refresh','R'],['#search','/']]){
    if(enabled)$(selector).setAttribute('aria-keyshortcuts',key);
    else $(selector).removeAttribute('aria-keyshortcuts');
  }
}

const dialog = $('#dialog');
const normalize = s => String(s ?? '').toLocaleLowerCase();
const lines = s => String(s).split(/\r?\n/).map(v => v.trim()).filter(Boolean);
const stage = s => names[s] || s || 'Unknown';
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = String(text);
  if (cls) node.className = cls;
  return node;
}
function button(label, cb, cls) {
  const node = addActionIcon(el('button',label,cls),label); node.type = 'button';
  node.addEventListener('click', cb); return node;
}
// Original local symbols: names come only from the fixed action map below.
const actionIcons={'Claim task':'claim','Report progress':'edit','Submit result':'file','Accept result':'check','Request changes':'edit','Mark blocked':'pause','Return to queue':'refresh','Cancel task':'close','Preview handoff':'file','Copy task ID':'copy','Copy JSON':'copy','Open full journal':'activity'};
function addActionIcon(node,name){
  if(!Object.hasOwn(actionIcons,name))return node;const symbol=actionIcons[name];
  const ns='http://www.w3.org/2000/svg',icon=document.createElementNS(ns,'svg'),use=document.createElementNS(ns,'use');
  icon.setAttribute('class','mac-icon');icon.setAttribute('aria-hidden','true');icon.setAttribute('focusable','false');
  use.setAttribute('href','#hq-i-'+symbol);icon.append(use);node.prepend(icon);return node;
}
function badge(s) { return el('span', stage(s), 'task-phase phase-'+(phases.includes(s) ? s : 'unknown')); }
function hint(s) { return el('p', s, 'hint'); }
function notify(message, err=false, inDialog=false) {
  const inModal=inDialog && dialog.open;
  const box=$(inModal?'#dialog-status':'#status');
  box.textContent=message;box.classList.toggle('error',err);
  if(!inModal){const other=$('#mission-status');other.textContent=message;other.classList.toggle('error',err);}
}
function errorText(error) {
  return error instanceof TypeError ? 'The local server is unreachable.' : (error?.message || 'Unexpected local error.');
}
async function api(path, cfg={}) {
  const response = await fetch(path, {cache:'no-store', redirect:'error', ...cfg});
  let body; try { body = await response.json(); } catch { throw new Error('The local server returned an unreadable response.'); }
  if (!response.ok) throw new Error(body.error || 'The local server rejected the request.');
  return body;
}
function options(select, pairs, value='') {
  select.replaceChildren(...pairs.map(([v,label]) => new Option(label, v)));
  if (pairs.some(([v]) => v === value)) select.value = value;
}
function surfacesBusy() {
  const unavailable = !model.state || model.busy || model.stale;
  $('#refresh').disabled = model.busy;
  for (const id of ['#new-project','#new-button','#next','#nav-projects','#mission-new','#mission-claim']) $(id).disabled = unavailable;
  for (const b of document.querySelectorAll('[data-write]')) b.disabled = unavailable || b.dataset.locked === 'true';
  for (const b of dialog.querySelectorAll('button')) b.disabled = model.busy || b.dataset.locked === 'true';
  $('#workspace').setAttribute('aria-busy', String(model.busy));
  $('#sync').dataset.stale=String(model.stale);
  $('#mission').setAttribute('aria-busy',String(model.busy));
  $('#mission').dataset.stale=String(model.stale);
  $('#mission-context').textContent=model.stale?(model.state?'LAST SNAPSHOT · REFRESH REQUIRED':'LOCAL BOARD UNAVAILABLE'):'LOCAL TASK COORDINATION';
}
async function snapshot() {
  const data = await api('/api/state');
  model.state = data;
  model.byId = new Map(data.tasks.map(task => [task.id, task]));
  // Search index is recreated on each snapshot, held in memory only, and never
  // persisted. Avoid rebuilding long task text for every typed character.
  model.searchIndex=new Map(data.tasks.map(t=>[t.id,normalize([t.title,t.description,t.id,t.project,t.role,t.assignee,stage(t.status),...t.files].join('\n'))]));
  model.stale = false;
  if (!model.byId.has(model.selected)) { model.selected = ''; $('#workspace').dataset.open = 'false'; }
  const oldProject=$('#project-filter').value, oldRole=$('#role-filter').value || initialPrefs.role;
  options($('#project-filter'), [['','All projects'], ...data.projects.map(x => [x,x])],oldProject);
  options($('#role-filter'), [['','All roles'],...data.roles.map(x=>[x.id,x.id])],oldRole);
  initialPrefs.role='';
  $('#snapshot').hidden=false;
  $('#snapshot').textContent='Snapshot: '+new Date().toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});
  // Older API snapshots lack readiness: do not advertise a claim-next route they don't have.
  $('#next').hidden = !data.tasks.some(t => typeof t.readiness?.ready === 'boolean');
  $('#mission-claim').hidden=$('#next').hidden;
  const n = data.status;
  const ready=data.tasks.length && !data.tasks.some(t=>typeof t.readiness?.ready==='boolean')?'—':data.tasks.filter(t=>t.status==='queued'&&t.readiness?.ready).length;
  $('#counts').replaceChildren(...[['All tasks',n.total],['Ready (loaded)',ready],['In review',n.tasks.in_review],['Done',n.tasks.done]].map(([name,count],i) => {
    const node=el('div',null,'metric'+(i===1?' metric-ready':'')); node.append(el('small',name),el('strong',count)); return node;
  }));
  $('#mobile-summary').textContent=n.total+' tasks · '+ready+' ready (loaded) · '+n.tasks.in_review+' review · '+n.tasks.done+' done';
  renderMission(data,ready);
  showTasks(); showDetail(); const journal = $('#events'); journal.replaceChildren();
  for (const e of data.events) {
    const li=el('li'); const date = el('time', new Date(e.time).toLocaleString()); date.dateTime=e.time;
    li.append(date, document.createTextNode(' · '+e.actor+' · '+e.action+(e.detail ? ' · '+e.detail : ''))); journal.append(li);
  }
  if (!data.events.length) journal.append(el('li','No actions recorded yet.'));
}
// The overview is an alternate view of the same snapshot, not a second data
// source. Events are recorded locally by actual board actions; no live feed.
function displayTime(value){
  const d=new Date(value);return Number.isNaN(d.getTime()) ? '—' : d.toLocaleTimeString([],{hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false});
}
// Original monoline numerical geometry. Only digits from the actual task
// total select static paths; no font assets, user strings, or remote images.
const missionGlyphs={
  '0':'M55 9 C22 9 9 39 9 90 C9 141 22 171 55 171 C88 171 101 141 101 90 C101 39 88 9 55 9 Z',
  '1':'M17 48 L66 10 H70 V171',
  '2':'M11 49 C12 23 31 9 54 9 C84 9 101 28 101 53 C101 74 91 89 70 109 L13 169 H104',
  '3':'M13 27 C27 14 39 9 58 9 C87 9 102 27 102 51 C102 72 85 88 55 88 H49 C85 88 104 104 104 130 C104 156 85 171 56 171 C31 171 14 160 7 142',
  '4':'M81 171 V9 L8 119 H108',
  '5':'M98 10 H23 L15 79 C28 67 41 61 58 61 C87 61 102 82 102 115 C102 150 83 171 53 171 C28 171 13 158 8 138',
  '6':'M95 22 C83 13 71 9 55 9 C22 9 10 37 10 91 V112 C10 151 25 171 55 171 C85 171 101 149 101 116 C101 86 83 65 55 65 C35 65 18 77 10 95',
  '7':'M8 10 H103 L39 171',
  '8':'M55 88 C27 88 13 71 13 48 C13 23 29 9 55 9 C81 9 97 23 97 48 C97 71 83 88 55 88 C24 88 9 108 9 131 C9 157 27 171 55 171 C83 171 101 157 101 131 C101 108 86 88 55 88',
  '9':'M14 156 C26 166 38 171 55 171 C88 171 101 143 101 89 V68 C101 30 85 9 55 9 C25 9 9 31 9 64 C9 94 27 115 55 115 C75 115 93 103 101 84'
};
function renderMissionNumber(title,number,total){
  const ns='http://www.w3.org/2000/svg',picture=document.createElementNS(ns,'svg');
  picture.setAttribute('class','mission-digits');picture.setAttribute('aria-hidden','true');picture.setAttribute('focusable','false');
  picture.setAttribute('viewBox','0 0 '+(number.length*118-8)+' 180');picture.setAttribute('preserveAspectRatio','xMinYMid meet');
  for(const [i,digit] of [...number].entries()){
    const path=document.createElementNS(ns,'path');path.setAttribute('d',missionGlyphs[digit]||'');
    path.setAttribute('transform','translate('+(i*118)+' 0)');path.setAttribute('fill','none');path.setAttribute('stroke','currentColor');
    path.setAttribute('stroke-width','3.2');path.setAttribute('stroke-linecap','butt');path.setAttribute('stroke-linejoin','round');picture.append(path);
  }
  title.replaceChildren(el('span',number,'sr-only'),picture);title.dataset.digits=String(number.length);
  title.setAttribute('aria-label',total+' tasks on this workboard');
}
function renderMission(data,ready) {
  const n=data.status,number=String(n.total).padStart(2,'0'),title=$('#mission-title');
  if(title.textContent!==number)renderMissionNumber(title,number,n.total);
  $('#mission-summary').textContent=n.total===0?'The queue is empty. Create your first task when ready.':
    ready+' ready in the loaded list · '+n.tasks.claimed+' claimed · '+n.tasks.in_review+' in review';
  const stages=$('#mission-stages');stages.replaceChildren();
  for(const [label,count] of [['Ready · loaded',ready],['Claimed',n.tasks.claimed],['In review',n.tasks.in_review],['Accepted',n.tasks.done],['Blocked',n.tasks.blocked]]){
    const item=el('div',null,'mission-stage');item.append(el('small',label),el('strong',String(count).padStart(2,'0')));stages.append(item);
  }
  const list=$('#mission-timeline');list.replaceChildren();
  for(const event of data.events.slice(0,5)){
    const li=el('li'),time=el('time',displayTime(event.time));time.dateTime=event.time;
    const body=el('div',null,'mission-event-body'),task=model.byId.get(event.task_id);
    if(task) {
      const link=button(task.title,()=>openTask(task.id),'mission-event-link');
      link.setAttribute('aria-label','Open task: '+task.title);body.append(link);
    }else body.append(el('strong',event.task_id?'Task event':'Project event'));
    body.append(el('span',String(event.action).replaceAll('_',' ')+' · '+event.actor));
    li.append(time,body);list.append(li);
  }
  if(!data.events.length)list.append(el('li','No local actions recorded.','mission-empty-event'));
}
function switchView(view,focus=false) {
  const overview=view==='overview';
  document.body.dataset.view=overview?'overview':'workboard';
  $('#mission').hidden=!overview;$('#workbench').hidden=overview;
  $('#nav-activity').removeAttribute('aria-current');
  for(const [id,active] of [['#nav-overview',overview],['#nav-workboard',!overview]]){
    if(active)$(id).setAttribute('aria-current','page');else $(id).removeAttribute('aria-current');
  }
  if(focus) {
    if(!overview){$('#workspace').dataset.open='false';$('#board-heading').focus();}
    else $('#mission-open').focus();
    window.scrollTo({top:0,behavior:'auto'});
  }
}
function showJournal(){
  switchView('workboard');
  $('#nav-workboard').removeAttribute('aria-current');$('#nav-activity').setAttribute('aria-current','location');
  const journal=$('#activity-journal');journal.open=true;
  $('#workspace').dataset.open='false';journal.querySelector('summary').focus();journal.scrollIntoView({block:'start'});
}
async function refresh() {
  if (model.busy) return;
  model.busy = true; surfacesBusy();
  try { await snapshot(); notify('Local board refreshed.'); }
  catch (err) {
    model.stale = true; notify(errorText(err)+' Refresh to reconnect.'+(model.state ? ' Showing the last snapshot.' : ''),true);
    if (!model.state) {
      const box = el('div',null,'empty-box'); box.append(el('h3','Board unavailable'),hint('Check the local server, then choose Refresh above.'));
      $('#tasks').replaceChildren(box); showDetail();
      $('#mission-summary').textContent='Local board unavailable. Choose Refresh to reconnect.';
    }
  } finally { model.busy = false; surfacesBusy(); }
}
function activeFilters() {
  return Boolean($('#search').value.trim() ||
    ['#project-filter','#status-filter','#ready-filter','#role-filter'].some(id=>$(id).value));
}
function orderKey(){return $('#sort').value;}
function visibleTasks() {
  if(!model.state)return [];
  const {tasks}=model.state;
  const p=$('#project-filter').value, s=$('#status-filter').value,
    role=$('#role-filter').value, ready=$('#ready-filter').value;
  const terms=normalize($('#search').value).trim().split(/\s+/).filter(Boolean);
  const key=JSON.stringify([p,s,role,ready,terms,orderKey()]);
  if(model.visibleCache?.state===model.state&&model.visibleCache.key===key)return model.visibleCache.tasks;
  const visible=tasks.filter(t=> (!p||t.project===p) && (!s||t.status===s) && (!role||t.role===role) &&
    (!ready || (t.status==='queued' && typeof t.readiness?.ready==='boolean' && (ready==='ready' ? t.readiness.ready : !t.readiness.ready))) &&
    (!terms.length || terms.every(term=>model.searchIndex.get(t.id)?.includes(term))));
  const order=orderKey();
  const date=t=>Date.parse(t.created)||0;
  const byNewest=(a,b)=>date(b)-date(a) || a.id.localeCompare(b.id);
  visible.sort(order==='title' ? (a,b)=>a.title.localeCompare(b.title)||byNewest(a,b) :
    order==='oldest' ? (a,b)=>date(a)-date(b)||a.id.localeCompare(b.id) :
    order==='ready' ? (a,b)=>Number(Boolean(b.readiness?.ready))-Number(Boolean(a.readiness?.ready))||byNewest(a,b) : byNewest);
  model.visibleCache={state:model.state,key,tasks:visible};return visible;
}
function resetFilters(focus=true) {
  $('#search').value='';
  for(const id of ['#project-filter','#status-filter','#ready-filter','#role-filter'])$(id).value='';
  savePrefs(); if(focus)$('#search').focus();
}
function clearFilters() {
  resetFilters();showTasks();showDetail();
}
function rail() {
  if(!model.state)return;
  const tasks=model.state.tasks, project=$('#project-filter').value, stageFilter=$('#status-filter').value;
  if(model.railState?.state===model.state && model.railState.project===project && model.railState.stage===stageFilter)return;
  model.railState={state:model.state,project,stage:stageFilter};
  const counts={project:new Map(),status:new Map()};
  for(const t of tasks)for(const key of ['project','status'])counts[key].set(t[key],(counts[key].get(t[key])||0)+1);
  const active=document.activeElement;
  const preserve=active?.dataset.railType ? [active.dataset.railType,active.dataset.railValue] : null;
  const render=(container,type,items,filterId,field)=>{
    container.replaceChildren();
    for(const [value,label] of items) {
      const b=button('',() => {
        $(filterId).value=value;applyFilters(filterId!=='#project-filter');
      },'rail-button');
      b.dataset.railType=type;b.dataset.railValue=value;
      b.setAttribute('aria-pressed',String($(filterId).value===value));
      const count=value?(counts[field].get(value)||0):tasks.length;
      b.append(el('span',label),el('span',count));container.append(b);
      if(preserve?.[0]===type&&preserve[1]===value)b.focus();
    }
  };
  render($('#project-nav'),'project',[['','All projects'],...model.state.projects.map(x=>[x,x])],'#project-filter','project');
  render($('#stage-nav'),'stage',[['','All stages'],...phases.map(x=>[x,stage(x)])],'#status-filter','status');
}
function showTasks() {
  if (!model.state) return;
  const visible=visibleTasks(), grouping=$('#group').value, projects=grouping==='project';
  const filtered=activeFilters(), loaded=model.state.tasks.length,total=model.state.status.total;
  const limit=total>loaded ? ' · '+loaded+' newest loaded' : '';
  $('#result-count').textContent=visible.length+' of '+total+' tasks'+limit;
  $('#clear').hidden=!filtered;rail();
  $('#view-meta').textContent=$('#role-filter').value?'Role: '+$('#role-filter').value:'';
  const activeCount=['#project-filter','#status-filter','#ready-filter','#role-filter'].filter(id=>Boolean($(id).value)).length;
  $('#filter-count').textContent=activeCount?'· '+activeCount+' active':'';
  const list=$('#tasks'); const focused=document.activeElement?.dataset.task;
  list.replaceChildren();
  if(!visible.length) {
    const empty=el('div',null,'empty-box');
    empty.append(el('h3',filtered?'No matching tasks':'Your queue is empty'),
      hint(filtered?'Clear or adjust filters to see tasks.':'Create the first task, for example “Review login form”, then claim and review it. Nothing is sent or started.'));
    if(filtered)empty.append(button('Clear filters',clearFilters,'primary-soft'));
    else {const add=button('+ New task',createTask,'primary');add.dataset.write='';empty.append(add);}
    list.append(empty);surfacesBusy();return;
  }
  const groups=new Map();
  for(const t of visible) {
    const key=grouping==='none'?'':projects?t.project:t.status;
    if(!groups.has(key))groups.set(key,[]);groups.get(key).push(t);
  }
  const keys=[...groups.keys()].sort((a,b)=>grouping==='none'?0:projects?a.localeCompare(b):phases.indexOf(a)-phases.indexOf(b));
  const fragment=document.createDocumentFragment();
  for(const key of keys) {
    const section=el('div',null,'group');
    if(grouping!=='none') {
      const heading=el('div',null,'group-head');
      heading.append(el('h3',projects?key:stage(key)),el('span',groups.get(key).length,'group-count'));section.append(heading);
    }
    for(const t of groups.get(key)) {
      const card=button('',()=>openTask(t.id),'card');
      card.dataset.task=t.id;
      card.setAttribute('aria-pressed',String(model.selected===t.id));card.setAttribute('aria-controls','detail');
      const line=el('span',null,'task-line');line.append(el('strong',t.title),badge(t.status));
      const facts=[projects?null:t.project,t.role,t.assignee||'Unassigned'];
      card.append(line,el('span',facts.filter(Boolean).join(' · '),'card-meta'));
      if(t.status==='queued'&&t.readiness)card.append(el('span',t.readiness.ready?'Ready to claim':'Waiting · dependency or scope','readiness'+(t.readiness.ready?'':' readiness-waiting')));
      section.append(card);
    }fragment.append(section);
  }
  list.append(fragment);
  if(focused)[...list.querySelectorAll('[data-task]')].find(b=>b.dataset.task===focused)?.focus();
}
function openTask(id) {
  if (!model.byId.has(id)) return;
  switchView('workboard');
  model.selected=id; $('#workspace').dataset.open='true';
  // Selecting a card changes only pressed state and inspector; a 500-row board
  // must not be rebuilt merely because its selection changed.
  for(const card of $('#tasks').querySelectorAll('[data-task]')){const pressed=String(card.dataset.task===id);if(card.getAttribute('aria-pressed')!==pressed)card.setAttribute('aria-pressed',pressed);}
  showDetail(); $('#task-title').focus();
}
function backToList() {
  $('#workspace').dataset.open='false';
  const row=[...$('#tasks').querySelectorAll('[data-task]')].find(t=>t.dataset.task===model.selected);
  (row || $('#board-heading')).focus();
}
function openDialog(title, content, readOnly=false) {
  if (model.busy || (!readOnly && (model.stale || !model.state)) || dialog.open) return;
  $('#dialog-title').textContent=title; $('#dialog-content').replaceChildren(content);
  $('#dialog-status').textContent=''; $('#dialog-status').className='';
  dialog.showModal();
  // Focus an editable field when useful; readonly previews and destructive dialogs default to Close.
  const input=content.querySelector('input:not([readonly]),textarea:not([readonly])');
  (input || $('#dialog-close')).focus();
}
$('#dialog-close').addEventListener('click',() => { if (!model.busy) dialog.close(); });
dialog.addEventListener('cancel',e=>{ if (model.busy) e.preventDefault(); });
dialog.addEventListener('close',()=>{ if (!dialog.open) $('#dialog-content').replaceChildren(); });
function field(key, caption, type='text', cfg={}) {
  const wrap=el('label',caption), input=el(type === 'textarea' ? 'textarea' : type === 'select' ? 'select' : 'input');
  if (input.tagName === 'INPUT') input.type=type;
  input.name=key; input.required=Boolean(cfg.required);
  if (cfg.max) input.maxLength=cfg.max;
  if (cfg.placeholder) input.placeholder=cfg.placeholder;
  if (cfg.choices) options(input,cfg.choices,cfg.value || '');
  else if (cfg.value) input.value=cfg.value;
  wrap.append(input); if(cfg.help) wrap.append(el('span',cfg.help,'help'));
  return [wrap,input];
}
function pair(a,b) { const x=el('div',null,'pair'); x.append(a,b); return x; }
function note(text) { return el('p',text,'form-note'); }
function makeForm(caption, submit, destructive=false) {
  const form=el('form'); const bar=el('div',null,'actions form-actions'); const yes=el('button',caption,destructive ? 'danger' : 'primary');
  yes.type='submit'; bar.append(yes,button('Go back',()=>dialog.close()));
  form.addEventListener('submit',e=>{ e.preventDefault(); if (!model.busy) submit(Object.fromEntries(new FormData(form)),form); });
  return [form,bar];
}
async function writeAction(verb, args, {select=false, idle=null}={}) {
  if (model.busy || model.stale || !model.state) return;
  model.busy=true; surfacesBusy(); notify('Saving locally…',false,true);
  let saved=false;
  try {
    const result=await api('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-HQ-CSRF':model.state.csrf},
      body:JSON.stringify({...args,action:verb})});
    saved=true;
    const id=result?.task?.id || result?.id;
    if(select && id) {switchView('workboard');model.selected=id; $('#workspace').dataset.open='true';}
    dialog.close(); await snapshot();
    const hiddenByFilters=select && id && model.byId.has(id) && !visibleTasks().some(t=>t.id===id);
    if(hiddenByFilters){resetFilters(false);showTasks();showDetail();}
    notify(idle && result.task===null ? idle : hiddenByFilters?'Saved locally. Filters cleared to show the selected task.':'Saved locally.');
    if(select && id && model.byId.has(id)) $('#task-title').focus();
    else if (args.id && model.byId.has(args.id)) $('#task-title')?.focus();
  } catch(err) {
    if(saved) { model.stale=true; notify('Action saved, but refresh failed. Do not repeat it. Choose Refresh to see the result.',true); }
    else if(err instanceof TypeError) {
      model.stale=true; dialog.close(); notify('Connection lost. The action may have reached the server. Refresh before trying again.',true);
    } else notify(errorText(err),true,true);
  } finally { model.busy=false; surfacesBusy(); }
}
function createTask() {
  if(!model.state||model.busy||model.stale)return;
  const [form,bar]=makeForm('Create task',args=>{
    args.files=lines(args.files);args.depends_on=lines(args.depends_on);
    delete args.dep_choice;
    writeAction('create',args,{select:true});
  });
  const project=$('#project-filter').value || 'workspace';
  const [projectLabel,projectInput]=field('project','Project','select',{choices:model.state.projects.map(x=>[x,x]),value:project});
  const [depsLabel,depsInput]=field('depends_on','Dependency IDs (optional)','textarea',{
    placeholder:'Task IDs, one per line',help:'Only tasks in this project; they must be accepted (Done) before the new task can be claimed.'});
  const [depChoiceLabel,depChoice]=field('dep_choice','Choose a dependency from this project','select',{choices:[['','Select a task']]});
  const items=el('div',null,'dependency-list');
  const advanced=el('details',null,'advanced-deps');advanced.append(el('summary','Paste dependency IDs (optional)'),depsLabel);
  const add=button('Add',()=>{
    if(!depChoice.value)return;
    const existing=lines(depsInput.value);
    if(!existing.includes(depChoice.value))depsInput.value=[...existing,depChoice.value].join('\n');
    refreshPicker();depChoice.focus();
  },'primary-soft');
  function refreshPicker(){
    const selected=lines(depsInput.value), projectName=projectInput.value, old=depChoice.value;
    options(depChoice,[['','Select a task'],...model.state.tasks.filter(t=>t.project===projectName&&!selected.includes(t.id))
      .map(t=>[t.id,t.title+' · '+stage(t.status)])],old);
    const lock=!depChoice.value || selected.length>=40;
    add.dataset.locked=String(lock);add.disabled=lock;
    const wrong=selected.find(id=>model.byId.has(id)&&model.byId.get(id).project!==projectName);
    depsInput.setCustomValidity(wrong?'Remove dependencies from other projects.':selected.length>40?'Use at most 40 dependencies.':'');
    if(wrong||selected.length>40)advanced.open=true;
    items.replaceChildren();
    for(const id of [...new Set(selected)]){
      const t=model.byId.get(id), row=el('div',null,'dependency-item');
      row.append(el('span',t?t.title+' · '+stage(t.status)+(t.project!==projectName?' · other project':''):id+' · not in loaded list'),
        button('Remove',()=>{depsInput.value=lines(depsInput.value).filter(x=>x!==id).join('\n');refreshPicker();depChoice.focus();},'quiet'));
      items.append(row);
    }
  }
  depChoice.addEventListener('change',refreshPicker);depsInput.addEventListener('input',refreshPicker);
  projectInput.addEventListener('change',refreshPicker);
  const picker=el('div',null,'dependency-picker');picker.append(depChoiceLabel,add);
  const constraints=el('div',null,'constraint-box');
  constraints.append(el('h3','Constraints (optional)'),
    field('files','File scopes','textarea',{placeholder:'src/components',help:'One relative path per line. Advisory reservations; not operating-system file locks.'})[0],
    picker,items,advanced);
  form.append(field('title','Task title','text',{required:true,max:180})[0],
    field('description','Work brief','textarea',{required:true,max:16000,placeholder:'Describe the deliverable and how it will be checked.'})[0],
    pair(projectLabel,field('role','Role','select',{choices:model.state.roles.map(x=>[x.id,x.id]),value:'executor'})[0]),
    constraints,note('Creating a local queue entry does not start an agent.'),bar);
  refreshPicker();openDialog('New task',form);
}
function manageProject() {
  const [form,bar]=makeForm('Save project',args=>writeAction('project',args));
  const entries=model.state.projects.map(p=>[p,p]); const [which,choice]=field('existing','Choose a project','select',{choices:[['','Create new project'],...entries]});
  const [label,name]=field('name','Project name','text',{required:true,max:120});
  const [brief,summary]=field('summary','Shared brief','textarea',{max:24000,help:'Included in manual handoffs for this project.'});
  function syncProject() {
    name.readOnly=Boolean(choice.value); name.value=choice.value; summary.value=model.state.contexts.find(c=>c.project===choice.value)?.summary || '';
    name.setCustomValidity('');
  }
  choice.addEventListener('change',syncProject);
  name.addEventListener('input',()=>name.setCustomValidity(!choice.value && model.state.projects.includes(name.value.trim()) ? 'Choose the existing project above to edit it.' : ''));
  form.append(which,label,brief,note('Save updates this local project brief. No files are read or moved.'),bar);
  openDialog('Manage project',form);
}
function claimNext() {
  const [form,bar]=makeForm('Confirm claim',args=>writeAction('claim-next',{
    agent:args.agent, ...(args.project ? {project:args.project} : {}), ...(args.role ? {role:args.role} : {})
  },{select:true,idle:'No ready task matches those claim filters.'}));
  form.append(note('Reserves the oldest ready task matching the project and role below. Search, stage and readiness filters do not limit this claim. Nothing runs.'),
    field('agent','Agent label','text',{required:true,max:100,placeholder:'e.g. worker-1'})[0],
    pair(field('project','Project','select',{choices:[['','All projects'],...model.state.projects.map(x=>[x,x])],value:$('#project-filter').value})[0],
      field('role','Role','select',{choices:[['','All roles'],...model.state.roles.map(x=>[x.id,x.id])],value:$('#role-filter').value})[0]),bar);
  openDialog('Claim next ready task',form);
}
const ops = {
  claim:['Claim task','Confirm claim','Reserve this task and its file scopes under your label. No worker is launched.'],
  report:['Report progress','Record progress','Add a voluntary local note. This is not terminal output.'],
  submit:['Submit result','Submit for review','Move this task into review. Its file scopes remain reserved until review is resolved.'],
  accept:['Accept result','Accept and complete','Mark the result done and release reserved file scopes.'],
  changes:['Request changes','Return for changes','Return this task to the queue, release its reservation and record your feedback.'],
  block:['Mark blocked','Confirm block','Mark this task blocked, clear its assignee and release its file scopes.'],
  requeue:['Return to queue','Confirm requeue','Make this blocked task available to claim again.'],
  cancel:['Cancel task','Confirm cancellation','Mark this task cancelled. It will no longer be available to claim.']
};
function actionDialog(key,t) {
  const [title,label,explain]=ops[key]; const review=key==='accept' || key==='changes';
  const [form,bar]=makeForm(label,args=>writeAction(review?'review':key,{id:t.id,...args,
    ...(review ? {decision:key==='accept'?'accepted':'changes'} : {})}),key==='cancel');
  form.append(el('strong',t.title),el('p',t.project+' · '+t.id,'sub-id'),note(explain));
  if(review) {
    const [l,a]=field('actor','Reviewer label','text',{required:true,max:100,help:'Must be different from the assignee: '+t.assignee});
    a.addEventListener('input',()=>a.setCustomValidity(a.value.trim()===t.assignee ? 'Use a different reviewer label.' : '')); form.append(l);
  } else if (['claim','report','submit','block'].includes(key)) {
    form.append(field('agent','Agent label','text',{required:true,max:100,value:t.assignee || '',help:'Manual label; not an authenticated identity.'})[0]);
  }
  if(['report','submit','block','accept','changes'].includes(key)){
    const label={report:'Progress note',submit:'Result to review',block:'Reason',accept:'Review note (optional)',changes:'Required changes'}[key];
    form.append(field('text',label,'textarea',{required:key!=='accept',max:key==='submit'?16000:8000})[0]);
  }
  form.append(bar); openDialog(title,form);
}
function section(d,title){ const s=el('div',null,'section'); s.append(el('h3',title)); d.append(s); return s; }
function showRelations(d,t) {
  const other=model.state.tasks;
  const groups=[['Depends on',t.depends_on],['Blocks',other.filter(o=>o.depends_on.includes(t.id)).map(o=>o.id)],
    ['Parent task',t.parent_id ? [t.parent_id] : []],['Delegated tasks',other.filter(o=>o.parent_id===t.id).map(o=>o.id)]];
  const s=section(d,'Task relationships');
  if(!groups.some(([,ids])=>ids.length)) {s.append(hint('No relationships in the loaded task list.'));return;}
  for(const [label,ids] of groups) {
    if(!ids.length) continue;
    s.append(el('h4',label)); const ul=el('ul',null,'relations');
    for (const id of ids) {
      const target=model.byId.get(id), li=el('li');
      if(!target) li.append(el('p',id+' · outside the loaded list','hint'));
      else {
        const link=button('',()=>openTask(id),'relation'); link.append(el('span',target.title),badge(target.status)); li.append(link);
      } ul.append(li);
    } s.append(ul);
  }
}
function reasonText(r) {
  const task=r.task_id ? model.byId.get(r.task_id)?.title || r.task_id : '';
  if(r.code==='dependency_not_done') return 'Dependency: '+task+' · '+(r.status?stage(r.status):'not found');
  if(r.code==='scope_conflict') return 'File scope held by '+task+': '+(r.scopes||[]).join(', ');
  if(r.code==='wait_cycle') return 'Claim would block unfinished work: '+task+'. Finish that work first or use a disjoint scope.';
  if(r.code==='status_not_queued') return 'Already '+stage(r.status).toLowerCase()+'.';
  return 'Not ready: '+(r.code || 'check server state')+'.';
}
async function handoff(t) {
  const box=el('div'); box.append(hint('Preparing handoff…'));
  openDialog('Manual handoff',box);
  if(!dialog.open || model.busy) return;
  model.busy=true; surfacesBusy();
  try {
    const result=await api('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-HQ-CSRF':model.state.csrf},
      body:JSON.stringify({action:'handoff',id:t.id})});
    const field=el('textarea'); field.readOnly=true; field.wrap='soft'; field.id='handoff-output'; field.setAttribute('aria-label','Manual handoff JSON');
    field.value=JSON.stringify(result,null,2);
    const copy=button('Copy JSON',async()=>{
      try { await navigator.clipboard.writeText(field.value); notify('Copied. No message has been sent.',false,true); }
      catch { field.focus();field.select();notify('Text selected. Press Ctrl+C or the device Copy command.',false,true); }
    },'primary');
    const actions=el('div',null,'actions'); actions.append(copy,button('Select text',()=>{field.focus();field.select();}));
    box.replaceChildren(el('h3',t.title),note('Review before sharing: includes the task brief, notes, scopes and project context. Only copy to a recipient allowed to see them.'),field,actions);
  } catch(err) { box.replaceChildren(hint('No handoff was copied or sent.')); notify(errorText(err),true,true); }
  finally { model.busy=false; surfacesBusy(); }
}
function metaItem(label,value){
  const item=el('div',null,'meta-item');item.append(el('small',label),el('strong',value));return item;
}
function showDetail() {
  const d=$('#detail'),t=model.byId.get(model.selected);d.replaceChildren();
  if(!t){
    const blank=el('div',null,'inspector-empty');
    blank.append(el('span','→','empty-mark'),el('p','TASK INSPECTOR','kicker'),el('h2','Select a task'),
      hint('Open a task to see whether it is ready, what is blocking it and the next action.'));
    if(model.state?.tasks.length===0)blank.append(hint('Create the first task from the queue.'));
    d.append(blank);return;
  }
  const title=el('h2',t.title);title.id='task-title';title.tabIndex=-1;
  const row=el('div',null,'badge-row');row.append(badge(t.status),el('span',t.project+' / '+t.role,'hint'));
  const idLine=el('div',null,'id-line'),idText=el('p',t.id,'sub-id');
  const copy=button('Copy task ID',async()=>{
    try{await navigator.clipboard.writeText(t.id);notify('Task ID copied locally.');}
    catch{const sel=window.getSelection();const range=document.createRange();range.selectNodeContents(idText);sel.removeAllRanges();sel.addRange(range);notify('Task ID selected. Copy it with your device’s Copy command.');}
  },'quiet');
  idLine.append(idText,copy);
  const meta=el('div',null,'meta-grid');meta.append(metaItem('Assignee',t.assignee||'Unassigned'),metaItem('Role',t.role),
    metaItem('File scopes',String(t.files.length)),metaItem('Dependencies',String(t.depends_on.length)));
  d.append(button('← Task list',backToList,'back'),el('p','TASK INSPECTOR','kicker'),title,row,idLine,meta);
  const preview=String(t.description||'').trim();
  const longBrief=preview.length>150;
  if(longBrief){
    d.append(el('h3','Work brief','brief-title'),el('p',preview.slice(0,150)+'…','brief-preview'),button('Read full brief',()=>{
      $('#full-brief').focus();$('#full-brief').scrollIntoView({block:'start'});
    },'quiet brief-link'));
  }else if(preview)d.append(el('h3','Work brief','brief-title'),el('p',preview,'brief-preview'));
  if(!visibleTasks().some(x=>x.id===t.id)){
    const banner=el('div',null,'filter-alert');banner.append(el('span','Selected task is outside current filters.'),button('Show in list',()=>{
      resetFilters(false);showTasks();showDetail();$('#task-title').focus();
    },'quiet'));d.append(banner);
  }
  const waiting=t.status==='queued'&&t.readiness?.ready===false;
  const controls=el('div',null,'action-panel'+(waiting?' waiting':t.status==='in_review'?' review':t.status==='done'?' complete':''));
  const nextHeading={queued:waiting?'Waiting to claim':t.readiness?.ready?'Ready to claim':'Claim task',claimed:'Claimed · record work',in_review:'Independent review required',
    blocked:'Marked blocked',done:'Review accepted',cancelled:'Cancelled'}[t.status]||'Next actions';
  controls.append(el('h3',nextHeading));
  if(t.status==='queued'&&t.readiness){
    controls.append(hint(t.readiness.ready?'Ready to claim at last refresh. The server rechecks before reserving.':'Cannot claim at last refresh:'));
    if(waiting){
      const ul=el('ul',null,'issues');
      for(const r of t.readiness.reasons||[]){
        const li=el('li',reasonText(r));const target=model.byId.get(r.task_id);
        if(target&&target.id!==t.id)li.append(document.createTextNode(' '),button('Open blocker',()=>openTask(target.id),'quiet'));
        ul.append(li);
      }controls.append(ul);
    }
  }else if(t.status==='claimed')controls.append(hint('Record voluntary progress or submit a result. The file scopes remain reserved.'));
  else if(t.status==='in_review')controls.append(hint('A different reviewer label must accept the result or request changes.'));
  else if(t.status==='blocked')controls.append(hint('The assignee and file reservations were released. Requeue when work can resume.'));
  else if(['done','cancelled'].includes(t.status))controls.append(hint('This task has no further state transitions.'));
  if(t.result){
    const result=el('div',null,'result-block');result.append(el('h4',t.status==='in_review'?'Submitted result':'Last submitted result'),el('p',t.result,'detail-text'));controls.append(result);
  }
  const verbs={queued:['claim','cancel'],claimed:['report','submit','block'],in_review:['accept','changes'],blocked:['requeue','cancel']};
  const actions=el('div',null,'actions');
  for(const [i,key] of (verbs[t.status]||[]).entries()){
    const b=button(ops[key][0],()=>actionDialog(key,t),key==='cancel'?'danger':i===0?'primary':'');
    b.dataset.write='';if(key==='claim'&&waiting)b.dataset.locked='true';actions.append(b);
  }
  const h=button('Preview handoff',()=>handoff(t));h.dataset.write='';actions.append(h);controls.append(actions);d.append(controls);
  const ctx=model.state.contexts.find(c=>c.project===t.project);
  if(longBrief){
    const brief=section(d,'Full work brief');brief.id='full-brief';brief.tabIndex=-1;brief.append(el('p',t.description,'detail-text'));
  }
  if(ctx?.summary){
    const project=el('details',null,'section');project.append(el('summary','Project brief'),el('p',ctx.summary,'detail-text'));d.append(project);
  }
  const scopes=section(d,'File scopes');
  if(t.files.length){const items=el('ul',null,'scope-list');for(const f of t.files)items.append(el('li',f));scopes.append(items);}
  else scopes.append(hint('No file scopes specified.'));
  showRelations(d,t);
  const eventSection=section(d,'Recent recorded events'),events=el('ol',null,'task-timeline');
  for(const event of model.state.events.filter(e=>e.task_id===t.id).slice(0,6)){
    const li=el('li'),date=el('time',displayTime(event.time));date.dateTime=event.time;
    li.append(date,el('span',String(event.action).replaceAll('_',' ')+' · '+event.actor));events.append(li);
  }
  if(events.childElementCount)eventSection.append(events,button('Open full journal',showJournal,'quiet'));
  else eventSection.append(hint('No events for this task in the loaded journal.'));
  if(t.notes.length){
    const sec=section(d,'Task notes'),ol=el('ol',null,'notes');for(const n of t.notes)ol.append(el('li',n.actor+' · '+(n.kind||'note')+' · '+n.text));sec.append(ol);
  }
  surfacesBusy();
}
options($('#status-filter'),[['','All stages'],...phases.map(p=>[p,stage(p)])]);
const initialPrefs=readPrefs();
for(const [key,value] of Object.entries(initialPrefs))if(key!=='role')$(prefControls[key]).value=value;
applyDensity();applyTheme();
$('#appearance').addEventListener('change',()=>{applyTheme();savePrefs();});
function applyFilters(persist=true) {
  if(!model.state)return;
  if(model.selected&&!visibleTasks().some(t=>t.id===model.selected)){
    model.selected='';$('#workspace').dataset.open='false';showDetail();
  }
  if(persist===true)savePrefs();showTasks();
}
for(const id of ['#status-filter','#ready-filter','#role-filter'])$(id).addEventListener('change',()=>applyFilters());
$('#project-filter').addEventListener('change',()=>applyFilters(false));
for(const id of ['#group','#sort','#density','#shortcut-mode'])$(id).addEventListener('change',()=>{applyDensity();savePrefs();showTasks();});
$('#search').addEventListener('input',()=>applyFilters(false));
$('#reset-view').addEventListener('click',()=>{
  for(const [key,values] of Object.entries(prefSchema))if(key!=='theme')$(prefControls[key]).value=values[0];
  applyDensity();savePrefs();applyFilters();$('#view-settings').open=false;$('#search').focus();
});
$('#clear').addEventListener('click',clearFilters);
$('#filter-toggle').addEventListener('click',()=>{const b=$('#filter-toggle');b.setAttribute('aria-expanded',String(b.getAttribute('aria-expanded')!=='true'));});
$('#refresh').addEventListener('click',refresh);
$('#new-button').addEventListener('click',createTask);
$('#new-project').addEventListener('click',manageProject);
$('#next').addEventListener('click',claimNext);
$('#mission-open').addEventListener('click',()=>switchView('workboard',true));
$('#nav-overview').addEventListener('click',()=>switchView('overview',true));
$('#nav-workboard').addEventListener('click',()=>switchView('workboard',true));
$('#mission-new').addEventListener('click',createTask);
$('#mission-claim').addEventListener('click',claimNext);
$('#nav-projects').addEventListener('click',manageProject);
$('#nav-activity').addEventListener('click',showJournal);
$('#mission-journal').addEventListener('click',showJournal);
function showShortcuts() {
  const content=el('div'),list=el('ul',null,'shortcut-list');
  for(const [label,k] of [['Find a task','/'],['New task','N'],['Refresh','R'],['Move between task cards','↑ / ↓'],['Open focused card','Enter'],['Keyboard shortcuts','?']]){
    const li=el('li');li.append(el('span',label),el('kbd',k));list.append(li);
  }
  content.append(list,note('Shortcuts never submit, claim, review or cancel work. Text fields and open dialogs keep their normal keyboard behavior. Disable letter shortcuts in View & more filters.'));
  openDialog('Keyboard shortcuts',content,true);
}
$('#shortcuts').addEventListener('click',showShortcuts);
function focusSearch() {
  switchView('workboard');
  if($('#workspace').dataset.open==='true' && window.matchMedia('(max-width:760px)').matches)$('#workspace').dataset.open='false';
  $('#search').focus();
}
document.addEventListener('keydown',e=>{
  if(e.defaultPrevented||e.ctrlKey||e.altKey||e.metaKey||e.isComposing||dialog.open)return;
  const target=e.target, field=target instanceof Element && target.closest('input,textarea,select,[contenteditable]:not([contenteditable=false])');
  const cards=[...$('#tasks').querySelectorAll('[data-task]')];
  if((e.key==='ArrowDown'||e.key==='ArrowUp')&&(target===$('#search')||target?.dataset?.task)){
    const i=cards.indexOf(target),next=target===$('#search')?(e.key==='ArrowDown'?0:cards.length-1):Math.max(0,Math.min(cards.length-1,i+(e.key==='ArrowDown'?1:-1)));
    if(cards[next]&&($('#workspace').dataset.open!=='true'||!window.matchMedia('(max-width:760px)').matches)){
      e.preventDefault();cards[next].focus();
    }return;
  }
  if(field||e.repeat||$('#shortcut-mode').value==='off')return;
  const k=e.key.toLowerCase();
  if(k==='/'){e.preventDefault();focusSearch();}
  else if(k==='n'&&!$('#new-button').disabled){e.preventDefault();createTask();}
  else if(k==='r'&&!model.busy){e.preventDefault();refresh();}
  else if(k==='?'){e.preventDefault();showShortcuts();}
});
$('.skip').addEventListener('click',event=>{event.preventDefault();switchView('workboard',true);});
refresh();
