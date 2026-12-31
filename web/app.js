'use strict';

// All remote-looking text is board data. Only same-origin JSON is fetched; task content
// is always inserted as a text node or an input value, never as markup or a command.
const $ = (selector, root = document) => root.querySelector(selector);
const phases = ['queued', 'claimed', 'in_review', 'blocked', 'done', 'cancelled'];
const names = {queued:'Queued', claimed:'Claimed', in_review:'In review', blocked:'Blocked', done:'Done', cancelled:'Cancelled'};
const model = {state:null, byId:new Map(), selected:'', busy:false, stale:false};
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
  const node = el('button', label, cls); node.type = 'button';
  node.addEventListener('click', cb); return node;
}
function badge(s) { return el('span', stage(s), 'task-phase phase-'+(phases.includes(s) ? s : 'unknown')); }
function hint(s) { return el('p', s, 'hint'); }
function notify(message, err=false, inDialog=false) {
  const box = $(inDialog && dialog.open ? '#dialog-status' : '#status');
  box.textContent = message; box.classList.toggle('error', err);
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
  for (const id of ['#new-project','#new-button','#next']) $(id).disabled = unavailable;
  for (const b of document.querySelectorAll('[data-write]')) b.disabled = unavailable || b.dataset.locked === 'true';
  for (const b of dialog.querySelectorAll('button')) b.disabled = model.busy;
  $('#workspace').setAttribute('aria-busy', String(model.busy));
}
async function snapshot() {
  const data = await api('/api/state');
  model.state = data;
  model.byId = new Map(data.tasks.map(task => [task.id, task]));
  model.stale = false;
  if (!model.byId.has(model.selected)) { model.selected = ''; $('#workspace').dataset.open = 'false'; }
  const oldProject = $('#project-filter').value;
  options($('#project-filter'), [['','All projects'], ...data.projects.map(x => [x,x])], oldProject);
  // Older API snapshots lack readiness: do not advertise a claim-next route they don't have.
  $('#next').hidden = !data.tasks.some(t => typeof t.readiness?.ready === 'boolean');
  const n = data.status;
  $('#counts').replaceChildren(...[['All tasks',n.total],['Claimed',n.tasks.claimed],['In review',n.tasks.in_review],['Done',n.tasks.done]].map(([name,count]) => {
    const node = el('div', null, 'metric'); node.append(el('small',name),el('strong',count)); return node;
  }));
  showTasks(); showDetail(); const journal = $('#events'); journal.replaceChildren();
  for (const e of data.events) {
    const li=el('li'); const date = el('time', new Date(e.time).toLocaleString()); date.dateTime=e.time;
    li.append(date, document.createTextNode(' · '+e.actor+' · '+e.action+(e.detail ? ' · '+e.detail : ''))); journal.append(li);
  }
  if (!data.events.length) journal.append(el('li','No actions recorded yet.'));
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
    }
  } finally { model.busy = false; surfacesBusy(); }
}
function visibleTasks() {
  const {tasks} = model.state; const p = $('#project-filter').value, s = $('#status-filter').value;
  const terms = normalize($('#search').value).trim().split(/\s+/).filter(Boolean);
  return tasks.filter(t => (!p || t.project === p) && (!s || t.status === s) &&
    (!terms.length || (() => {
      const hay = normalize([t.title,t.description,t.id,t.project,t.role,t.assignee,stage(t.status),...t.files].join('\n'));
      return terms.every(term => hay.includes(term));
    })()));
}
function clearFilters() {
  $('#search').value=''; $('#project-filter').value=''; $('#status-filter').value=''; showTasks(); $('#search').focus();
}
function showTasks() {
  if (!model.state) return;
  const visible = visibleTasks(), projects = $('#group').value === 'project';
  const filtered = Boolean($('#search').value.trim() || $('#status-filter').value || $('#project-filter').value);
  const limit = model.state.status.total > model.state.tasks.length ? ' · newest '+model.state.tasks.length+' loaded' : '';
  $('#result-count').textContent = visible.length+' of '+model.state.status.total+' tasks'+limit;
  $('#clear').hidden = !filtered;
  const list = $('#tasks'); list.replaceChildren();
  if (!visible.length) {
    const empty = el('div',null,'empty-box');
    empty.append(el('h3',filtered ? 'No matching tasks' : 'Your queue is empty'),
      hint(filtered ? 'Try a different search, project or stage.' : 'Create a task to record its brief, assign a role and track a review.'));
    list.append(empty); return;
  }
  const groups = new Map();
  for (const t of visible) {
    const key = projects ? t.project : t.status;
    if (!groups.has(key)) groups.set(key,[]);
    groups.get(key).push(t);
  }
  const keys = [...groups.keys()].sort((a,b) => projects ? a.localeCompare(b) : phases.indexOf(a)-phases.indexOf(b));
  for (const key of keys) {
    const section=el('div',null,'group'), heading=el('div',null,'group-head');
    heading.append(el('h3',projects ? key : stage(key)),el('span',groups.get(key).length,'group-count')); section.append(heading);
    for (const t of groups.get(key)) {
      const card=button('',() => openTask(t.id),'card');
      card.dataset.task=t.id; card.setAttribute('aria-pressed',String(model.selected === t.id)); card.setAttribute('aria-controls','detail');
      const line=el('span',null,'task-line'); line.append(el('strong',t.title),badge(t.status));
      const facts = [projects ? null : t.project,t.role,t.assignee || 'Unassigned'];
      if (t.status === 'queued' && t.readiness) facts.push(t.readiness.ready ? 'Ready to claim' : 'Waiting');
      card.append(line,el('span',facts.filter(Boolean).join(' · '),'card-meta')); section.append(card);
    }
    list.append(section);
  }
}
function openTask(id) {
  if (!model.byId.has(id)) return;
  model.selected=id; $('#workspace').dataset.open='true'; showTasks(); showDetail(); $('#task-title').focus();
}
function backToList() {
  $('#workspace').dataset.open='false';
  const row=[...$('#tasks').querySelectorAll('[data-task]')].find(t=>t.dataset.task===model.selected);
  (row || $('#board-heading')).focus();
}
function openDialog(title, content) {
  if (model.busy || model.stale || !model.state || dialog.open) return;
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
  const form=el('form'); const bar=el('div',null,'actions'); const yes=el('button',caption,destructive ? 'danger' : 'primary');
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
    if(select && id) {model.selected=id; $('#workspace').dataset.open='true';}
    dialog.close(); await snapshot();
    notify(idle && result.task===null ? idle : 'Saved locally.');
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
  const [form,bar]=makeForm('Create task', args=>{
    args.files=lines(args.files); args.depends_on=lines(args.depends_on);
    writeAction('create',args,{select:true});
  });
  const project=$('#project-filter').value || 'workspace';
  form.append(field('title','Task title','text',{required:true,max:180})[0],
    field('description','Work brief','textarea',{required:true,max:16000,placeholder:'Describe the deliverable and how it will be checked.'})[0],
    pair(field('project','Project','select',{choices:model.state.projects.map(x=>[x,x]),value:project})[0],
      field('role','Role','select',{choices:model.state.roles.map(x=>[x.id,x.id]),value:'executor'})[0]),
    field('files','File scopes (optional)','textarea',{placeholder:'src/components',help:'One relative path per line. Overlapping claimed scopes cannot be reserved twice.'})[0],
    field('depends_on','Dependencies (optional)','textarea',{placeholder:'Task IDs, one per line',help:'Use full IDs from task details. Dependencies must belong to this project.'})[0],
    note('Creating a local queue entry does not start an agent.'),bar);
  openDialog('New task',form);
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
  form.append(note('Reserves the oldest ready task matching the project and role below. Search and stage filters do not limit this claim. Nothing runs.'),
    field('agent','Agent label','text',{required:true,max:100,placeholder:'e.g. worker-1'})[0],
    pair(field('project','Project','select',{choices:[['','All projects'],...model.state.projects.map(x=>[x,x])],value:$('#project-filter').value})[0],
      field('role','Role','select',{choices:[['','All roles'],...model.state.roles.map(x=>[x.id,x.id])]})[0]),bar);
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
    const field=el('textarea'); field.readOnly=true; field.id='handoff-output'; field.setAttribute('aria-label','Manual handoff JSON');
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
function showDetail() {
  const d=$('#detail'), t=model.byId.get(model.selected); d.replaceChildren();
  if(!t){
    const blank=el('div',null,'inspector-empty');
    blank.append(el('p','TASK INSPECTOR','kicker'),el('h2','Select a task'),hint('Choose a task to inspect its brief, dependencies and next actions.')); d.append(blank); return;
  }
  const title=el('h2',t.title); title.id='task-title'; title.tabIndex=-1;
  const row=el('div',null,'badge-row'); row.append(badge(t.status),el('span',t.project+' / '+t.role,'hint'));
  d.append(button('← Task list',backToList,'back'),el('p','TASK INSPECTOR','kicker'),title,row,
    el('p',t.id,'sub-id'),el('p','Assignee: '+(t.assignee || 'Unassigned'),'hint'));
  const brief=section(d,'Work brief'); brief.append(el('p',t.description,'detail-text'));
  const ctx=model.state.contexts.find(c=>c.project===t.project);
  if(ctx?.summary) {const explain=el('details'); explain.append(el('summary','Project brief'),el('p',ctx.summary,'detail-text')); brief.append(explain);}
  const scopes=section(d,'File scopes');
  if(t.files.length){ const items=el('ul',null,'scope-list'); for(const f of t.files) items.append(el('li',f)); scopes.append(items); }
  else scopes.append(hint('No file scopes specified.'));
  const controls=section(d,'Next actions');
  if(t.status==='queued' && t.readiness) {
    controls.append(hint(t.readiness.ready ? 'Ready to claim at last refresh. The server rechecks before reserving.' : 'Cannot claim at last refresh:'));
    if(!t.readiness.ready) {const ul=el('ul',null,'issues'); for(const r of t.readiness.reasons || [])ul.append(el('li',reasonText(r))); controls.append(ul);}
  } else if(t.status==='in_review') controls.append(hint('A different reviewer label must accept the result or request changes.'));
  else if(['done','cancelled'].includes(t.status)) controls.append(hint('This task has no further state transitions.'));
  if(t.result) {controls.append(el('h4',t.status==='in_review'?'Submitted result':'Last submitted result'),el('p',t.result,'detail-text'));}
  const verbs={queued:['claim','cancel'],claimed:['report','submit','block'],in_review:['accept','changes'],blocked:['requeue','cancel']};
  const actions=el('div',null,'actions');
  for(const [i,key] of (verbs[t.status] || []).entries()){
    const b=button(ops[key][0],()=>actionDialog(key,t),key==='cancel'?'danger':i===0?'primary':'');
    b.dataset.write=''; if(key==='claim' && t.readiness?.ready===false) b.dataset.locked='true'; actions.append(b);
  }
  const h=button('Preview handoff',()=>handoff(t)); h.dataset.write=''; actions.append(h); controls.append(actions);
  showRelations(d,t);
  if(t.notes.length) {
    const s=section(d,'Task notes'),ol=el('ol',null,'notes'); for(const n of t.notes) ol.append(el('li',n.actor+' · '+(n.kind || 'note')+' · '+n.text)); s.append(ol);
  }
  surfacesBusy();
}
options($('#status-filter'),[['','All stages'],...phases.map(p=>[p,stage(p)])]);
function applyFilters() {
  if (model.selected && !visibleTasks().some(t=>t.id===model.selected)) {
    model.selected=''; $('#workspace').dataset.open='false'; showDetail();
  }
  showTasks();
}
for(const id of ['#project-filter','#status-filter']) $(id).addEventListener('change',applyFilters);
$('#group').addEventListener('change',showTasks);
$('#search').addEventListener('input',applyFilters);
$('#clear').addEventListener('click',clearFilters);
$('#refresh').addEventListener('click',refresh);
$('#new-button').addEventListener('click',createTask);
$('#new-project').addEventListener('click',manageProject);
$('#next').addEventListener('click',claimNext);
$('.skip').addEventListener('click',()=>{ $('#workspace').dataset.open='false'; });
refresh();
