'use strict';
const q = (selector, root = document) => root.querySelector(selector);
const el = (name, value, cls) => {
  const node = document.createElement(name);
  if (value !== undefined) node.textContent = value;
  if (cls) node.className = cls;
  return node;
};
const model = {state: null, selected: '', busy: false};
const phases = ['queued', 'claimed', 'in_review', 'done', 'blocked', 'cancelled'];
const asLines = value => (value || '').split(/\r?\n/).map(x => x.trim()).filter(Boolean);
function notify(message, error = false) {
  const status = q('#status');
  status.textContent = message;
  status.classList.toggle('error', error);
}
function options(select, values, fallback) {
  const before = select.value || fallback;
  select.replaceChildren();
  for (const val of values) select.add(new Option(val.replaceAll('_', ' '), val));
  if (values.includes(before)) select.value = before;
}
async function http(url, config) {
  const response = await fetch(url, config);
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || 'Request failed');
  return body;
}
async function load() {
  const current = await http('/api/state');
  model.state = current;
  const counts = q('#counts');
  counts.replaceChildren();
  for (const [name, n] of [['Total tasks', current.status.total], ['Claimed', current.status.tasks.claimed],
      ['In review', current.status.tasks.in_review], ['Done', current.status.tasks.done]]) {
    const cell = el('div', undefined, 'metric');
    cell.append(el('strong', String(n)), el('span', name)); counts.append(cell);
  }
  options(q('#new-task [name=project]'), current.projects, 'workspace');
  options(q('#new-task [name=role]'), current.roles.map(item => item.id), 'executor');
  showTasks(); showDetail();
  const events = q('#events');
  events.replaceChildren();
  for (const item of current.events) {
    events.append(el('li', new Date(item.time).toLocaleString()+' · '+item.actor+' · '+item.action+' · '+item.detail));
  }
  if (!current.events.length) events.append(el('li', 'No recorded activity.'));
}
function showTasks() {
  const current = model.state;
  if (!current) return;
  const filter = q('#status-filter').value, node = q('#tasks');
  const items = current.tasks.filter(t => !filter || t.status === filter);
  node.replaceChildren();
  if (!items.length) node.append(el('p', filter ? 'No tasks match this status.' : 'Queue empty. Add the first task above.', 'meta'));
  for (const t of items) {
    const btn = el('button', undefined, 'task'); btn.type = 'button';
    btn.setAttribute('aria-pressed', String(t.id === model.selected));
    btn.append(el('span', t.status.replaceAll('_', ' '), 'badge'), el('strong', t.title),
               el('span', [t.project, t.role, t.assignee || 'unassigned'].join(' / '), 'meta'));
    btn.onclick = () => { model.selected = t.id; showTasks(); showDetail(); };
    node.append(btn);
  }
}
async function action(action, params, selectResult = false) {
  if (model.busy) return false;
  model.busy = true;
  try {
    const result = await http('/api/action', {method:'POST', headers:{'Content-Type':'application/json',
      'X-HQ-CSRF':model.state.csrf}, body:JSON.stringify({...params, action})});
    if (action === 'handoff') {
      const field = q('#handoff-output'); field.value = JSON.stringify(result, null, 2);
      field.hidden = false; field.focus(); field.select();
      notify('Handoff JSON selected. Copy it and paste it into the tool you choose.'); return true;
    }
    if (selectResult && result.id) model.selected = result.id;
    await load();
    notify('Saved locally.'); return true;
  } catch (err) { notify(err.message, true); return false; }
  finally { model.busy = false; }
}
function showDetail() {
  const t = model.state.tasks.find(row => row.id === model.selected);
  if (!t) return;
  const d = q('#detail'); d.replaceChildren(el('p','TASK INSPECTOR','eyebrow'), el('h2',t.title),
    el('p',t.status+' · '+t.project+' / '+t.role+' · '+(t.assignee || 'unassigned'),'meta'),
    el('p', t.id, 'mono'), el('p', t.description, 'detail-text'));
  const project = model.state.contexts.find(row => row.project === t.project);
  if (project && project.summary) d.append(el('p','Project brief: '+project.summary,'detail-text'));
  if (t.files.length) d.append(el('p','File scopes: '+t.files.join(', '),'mono'));
  if (t.depends_on.length) d.append(el('p','Depends on: '+t.depends_on.join(', '),'mono'));
  if (t.parent_id) d.append(el('p','Parent: '+t.parent_id,'mono'));
  if (t.result) d.append(el('h3','Submitted result'), el('p',t.result,'detail-text'));
  const handoff = el('button','Prepare manual handoff'); handoff.type = 'button';
  handoff.onclick = () => action('handoff',{id:t.id});
  const hf = el('textarea'); hf.id='handoff-output'; hf.readOnly = true; hf.hidden = true;
  hf.setAttribute('aria-label','Manual handoff JSON');
  d.append(handoff,hf,el('hr'));
  const form = el('form'); form.addEventListener('submit', event => event.preventDefault());
  const field = (key, label, value = '', multiline = false) => {
    const wrapper = el('label', label);
    const input = el(multiline ? 'textarea' : 'input');
    input.name=key; input.value=value; wrapper.append(input);form.append(wrapper);return input;
  };
  let who, msg;
  if (['queued','claimed','in_review'].includes(t.status))
    who = field('actor', t.status === 'in_review' ? 'Reviewer (different from assignee)' : 'Agent label',
                t.status === 'in_review' ? '' : t.assignee || '');
  if (['in_review','claimed'].includes(t.status))
    msg = field('text',t.status === 'in_review' ? 'Review notes' : 'Reported work, result, or reason', '', true);
  const buttons = el('div',undefined,'actions');
  function add(caption, verb, extra = {}, confirmQuestion) {
    const b=el('button',caption);b.type='button';
    b.addEventListener('click',() => {
      if (confirmQuestion && !window.confirm(confirmQuestion)) return;
      action(verb,{id:t.id,agent:who?.value,actor:who?.value,text:msg?.value,...extra});
    });buttons.append(b);
  }
  if(t.status==='queued'){add('Claim','claim');add('Cancel task','cancel',{},'Cancel this queued task?');}
  if(t.status==='blocked'){add('Return to queue','requeue');add('Cancel task','cancel',{},'Cancel this blocked task?');}
  if(t.status==='claimed'){
    add('Report progress','report');add('Submit result','submit');add('Mark blocked','block');
  }
  if(t.status==='in_review'){add('Accept','review',{decision:'accepted'});add('Request changes','review',{decision:'changes'});}
  if(buttons.childElementCount){form.append(buttons);d.append(form);}
  if(t.notes.length){
    const notes=el('ol',undefined,'notes');
    for(const n of t.notes)notes.append(el('li',n.actor+' · '+(n.kind || 'note')+' · '+n.text));
    d.append(el('h3','Notes'),notes);
  }
}
for (const s of phases) q('#status-filter').add(new Option(s.replaceAll('_',' '),s));
q('#status-filter').onchange=showTasks;
q('#refresh').onclick=()=>load().then(()=>notify('Up to date.')).catch(e=>notify(e.message,true));
q('#new-task').onsubmit=async function(event){
  event.preventDefault();
  const args=Object.fromEntries(new FormData(this));
  args.files=asLines(args.files);args.depends_on=asLines(args.depends_on);
  if(await action('create',args,true)){this.reset();q('[name=role]',this).value='executor';}
};
q('#project').onsubmit=async function(event){
  event.preventDefault();
  if(await action('project',Object.fromEntries(new FormData(this))))this.reset();
};
load().then(()=>notify('Board ready.')).catch(e=>notify(e.message,true));
