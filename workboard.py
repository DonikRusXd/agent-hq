"""Local collaborative workboard. SQLite transactions serialize advisory file leases."""
from __future__ import annotations
import pathlib, os, sqlite3, json, uuid, datetime as dt, re
from contextlib import contextmanager
from bisect import bisect_left
DB: pathlib.Path | None = None
ROLES=['leader','executor','reviewer','critic']
STATUSES=['queued','claimed','in_review','done','blocked','cancelled']
REPORT_KINDS=('progress','command','test')
REPORT_OUTCOMES=('ok','failed','skipped')
# If an apparent credential occurs anywhere, withhold the whole summary.
# This avoids accidentally exposing a quoted/multiline secret's remainder.
# This is a fallback, not a guarantee: agents must never submit secret material.
_CREDENTIAL=re.compile(
    r'(?i)(?:\b(?:authorization|proxy-authorization|cookie|set-cookie)\s*:'
    r'|\b(?:basic|bearer)\s+[a-z0-9+/_.=-]{4,}'
    r'|(?:api[-_]?key|access[-_]?key|password|passwd|token|secret|credential|signature)'
    r'''(?:["']?\s*[:=]\s*|\s+["']?\S)'''
    r'|://[^\s/?#@]+@|-----BEGIN [^-]*(?:PRIVATE KEY|CERTIFICATE)-----'
    r'|\b(?:sk-|nvapi-|gh[pousr]_|github_pat_|xox[baprs]-|ka-)[A-Za-z0-9_-]{12,}'
    r'|\beyJ[A-Za-z0-9_-]{5,}\.eyJ[A-Za-z0-9_-]+\.)')
def now():return dt.datetime.now(dt.timezone.utc).isoformat()
def _name(s,n=120):
    if not isinstance(s,str) or not s.strip() or len(s)>n:raise ValueError('Пустое или слишком длинное поле')
    return s.strip()
def _text(s,n=14000,required=False):
    if not isinstance(s,str) or len(s)>n or (required and not s.strip()):raise ValueError('Некорректный текст')
    return s.strip()
_WINDOWS_DEVICES={'con','prn','aux','nul','conin$','conout$',
                 *(name+digit for name in ('com','lpt') for digit in '123456789¹²³')}
def scopes(values):
    if not isinstance(values,list) or len(values)>40:raise ValueError('Максимум 40 областей файлов')
    out=[]
    for v in values:
        if isinstance(v,str) and any(ord(ch)<32 or ord(ch)==127 or ch in '<>"|' for ch in v):
            raise ValueError('Недопустимый Windows путь')
        v=_name(v,240).replace('\\','/')
        if v.startswith('/') or ':' in v or any(x in ('..','.') for x in v.split('/')) or '*' in v or '?' in v:raise ValueError('Укажи безопасный относительный путь, без шаблонов')
        parts=[x for x in v.split('/') if x]
        if not parts:raise ValueError('Пустая область')
        if any(x.endswith(' ') or x.endswith('.') or
               x.split('.',1)[0].rstrip(' ').casefold() in _WINDOWS_DEVICES for x in parts):
            raise ValueError('Недопустимый Windows путь')
        norm='/'.join(parts).casefold()
        if norm not in out:out.append(norm)
    return sorted(out)
def intersects(a,b):
    return a==b or a.startswith(b+'/') or b.startswith(a+'/')
@contextmanager
def tx():
    if DB is None: raise RuntimeError("Set a board data directory before opening the database")
    DB.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    # SQLite's normal creation mode follows umask. Keep new board files owner-only
    # on POSIX; on Windows the per-user directory inherits the user's ACL.
    try:
        fd=os.open(DB,os.O_WRONLY | os.O_CREAT | os.O_EXCL,0o600)
    except FileExistsError:
        pass
    else:
        os.close(fd)
    c=sqlite3.connect(DB,timeout=6,isolation_level=None);c.row_factory=sqlite3.Row
    try:
        c.execute('pragma busy_timeout=6000')
        c.execute('begin immediate')
        c.execute('''create table if not exists tasks(id text primary key,title text not null,project text not null,role text not null,description text not null,status text not null,assignee text,files text not null,depends_on text not null,created text not null,updated text not null,result text not null default '',notes text not null default '[]',parent_id text)''')
        c.execute('''create table if not exists contexts(project text primary key,summary text not null,updated text not null)''')
        c.execute('''create table if not exists events(n integer primary key autoincrement,time text not null,task_id text,action text not null,actor text not null,detail text not null)''')
        yield c;c.commit()
    except Exception:c.rollback();raise
    finally:c.close()
def unpack(r):
    x=dict(r);x['files']=json.loads(x['files']);x['depends_on']=json.loads(x['depends_on']);x['notes']=json.loads(x['notes']);return x
def get(c,id):
    r=c.execute('select * from tasks where id=?',(id,)).fetchone()
    if not r:raise ValueError('Задача не найдена')
    return unpack(r)
def event(c,id,action,actor,detail='',*,stamp=None):
    c.execute('insert into events(time,task_id,action,actor,detail) values(?,?,?,?,?)',(stamp or now(),id,action,_name(actor,100),_text(detail,16000)))
def note(c,t,actor,text,*,stamp=None,report=None):
    n=t['notes'];n.append({'time':stamp or now(),'actor':actor,'text':_text(text,8000,True),**(report or {})})
    c.execute('update tasks set notes=?,updated=? where id=?',(json.dumps(n[-100:],ensure_ascii=False),now(),t['id']))
def _project(project,projects):
    project=_name(project,120)
    if project not in set(projects or []):raise ValueError('Сначала добавь проект в панель')
    return project
def _create(c,obj,projects,actor='operator',parent=None):
    title=_name(obj.get('title'),180);project=_project(obj.get('project'),projects);role=obj.get('role','executor')
    if role not in ROLES:raise ValueError('Неизвестная роль')
    desc=_text(obj.get('description',''),16000,True);files=scopes(obj.get('files',[]))
    deps=obj.get('depends_on',[])
    if not isinstance(deps,list) or len(deps)>40 or any(not isinstance(x,str) for x in deps):raise ValueError('Некорректные зависимости')
    deps=list(dict.fromkeys(deps))
    for x in deps:
        if get(c,x)['project']!=project:raise ValueError('Зависимость в другом проекте')
    id=str(uuid.uuid4());stamp=now()
    c.execute('insert into tasks(id,title,project,role,description,status,files,depends_on,created,updated,parent_id) values(?,?,?,?,?,?,?,?,?,?,?)',(id,title,project,role,desc,'queued',json.dumps(files,ensure_ascii=False),json.dumps(deps),stamp,stamp,parent))
    event(c,id,'created',actor,title);return get(c,id)
def create(obj,projects):
    with tx() as c:return _create(c,obj,projects)
def context(project,summary,projects):
    project=_project(project,projects);summary=_text(summary,24000)
    with tx() as c:
        c.execute('insert into contexts(project,summary,updated) values(?,?,?) on conflict(project) do update set summary=excluded.summary,updated=excluded.updated',(project,summary,now()))
        event(c,None,'context','operator',project);return {'project':project,'summary':summary}
class _WaitGraph:
    """Current completion and active-lease waits within one project/transaction."""
    def __init__(self,c,project):
        self.tasks={}
        self.children={}
        self.leases=[]
        for row in c.execute(
                "select id,status,parent_id,files,depends_on from tasks where project=? "
                "and status not in ('done','cancelled') order by created,id",(project,)):
            task=dict(row)
            task['files']=json.loads(task['files'])
            task['depends_on']=json.loads(task['depends_on'])
            self.tasks[task['id']]=task
            self.children.setdefault(task['parent_id'],[]).append(task['id'])
            if task['status'] in ('claimed','in_review') and task['files']:
                self.leases.append(task)

    def reachable(self,start):
        """Traverse dependencies, unfinished children, and current lease waits."""
        todo=[start]
        seen=set()
        while todo:
            task_id=todo.pop()
            if task_id in seen or task_id not in self.tasks:
                continue
            seen.add(task_id)
            task=self.tasks[task_id]
            yield task
            todo.extend(task['depends_on'])
            todo.extend(self.children.get(task_id,[]))
            if task['status']=='queued' and task['files']:
                todo.extend(lease['id'] for lease in self.leases
                            if any(intersects(a,b) for a in task['files'] for b in lease['files']))

    def reaches(self,source,target):
        return any(task['id']==target for task in self.reachable(source))

    def prospective_claim(self,t):
        """A new lease could make unfinished work wait back on its owner.

        Caller has already established direct claimability, so the candidate
        has no unfinished dependency or existing lease conflict. Only a task
        with open children and a nonempty scope can close a new wait cycle.
        """
        if not t['files'] or not self.children.get(t['id']):
            return None
        for waiting in self.reachable(t['id']):
            if waiting['id']==t['id'] or waiting['status']!='queued':
                continue
            overlapping=[scope for scope in t['files']
                         if any(intersects(scope,other) for other in waiting['files'])]
            if overlapping:
                return {'code':'wait_cycle','task_id':waiting['id'],
                        'status':'queued','scopes':overlapping}
        return None

    def prospective_requeue(self,t):
        """Requeue adds waits on active reservations, without acquiring a lease."""
        return any(any(intersects(a,b) for a in t['files'] for b in lease['files'])
                   and self.reaches(lease['id'],t['id']) for lease in self.leases)



class _ScopeIndex:
    """Transaction-local exact/ancestor/descendant lookup of active scopes.

    Leases are supplied in the existing created/id order. The index returns
    reasons in the same order and each overlapping candidate scope in its
    original order. It is never retained across a transaction or a write.
    """
    def __init__(self,leases):
        self.leases=leases
        self.owners={}
        for rank,(_task_id,_status,held) in enumerate(leases):
            for scope in held:
                self.owners.setdefault(scope,set()).add(rank)
        self.paths=sorted(self.owners)
        self.query_cache={}
        self.cached_ranks=0

    def _ranks(self,scope):
        cached=self.query_cache.get(scope)
        if cached is not None:
            return cached
        # A held ancestor or exact match is a component-prefix, not a
        # mere string prefix (for example src/a never reserves src/ab).
        owners=set(self.owners.get(scope,()))
        pos=scope.find('/')
        while pos!=-1:
            owners.update(self.owners.get(scope[:pos],()))
            pos=scope.find('/',pos+1)
        # All held descendants occupy one contiguous lexicographic range.
        prefix=scope+'/'
        start=bisect_left(self.paths,prefix)
        while start<len(self.paths):
            path=self.paths[start]
            if not path.startswith(prefix):
                break
            owners.update(self.owners[path])
            start+=1
        ranks=tuple(sorted(owners))
        # Repeated broad requests are common in a dense queue. Memoize only
        # bounded, structural results in this transaction, not full cards.
        if len(self.query_cache)<256 and self.cached_ranks+len(ranks)<=16384:
            self.query_cache[scope]=ranks
            self.cached_ranks+=len(ranks)
        return ranks

    def overlaps(self,scopes):
        if len(scopes)==1:
            scope=scopes[0]
            for rank in self._ranks(scope):
                task_id,status,_held=self.leases[rank]
                yield task_id,status,[scope]
            return
        matches={}
        for scope in scopes:
            # A lease can hold several matching paths; report each candidate
            # scope once, just like the previous any(intersects(...)) check.
            for rank in self._ranks(scope):
                matches.setdefault(rank,[]).append(scope)
        for rank in sorted(matches):
            task_id,status,_held=self.leases[rank]
            yield task_id,status,matches[rank]


class _Claimability:
    """One transaction's view of dependencies and advisory leases.

    Cache only data used by the check; never a mutable snapshot across transactions.
    A caller which assigns a task must not use this cache after the assignment.
    """
    def __init__(self,c):
        self.c=c
        self.statuses={}
        self.leases={}
        self.scope_indexes={}
        self.unfinished_parents=None
        self.graphs={}

    def _status(self,task_id):
        if task_id not in self.statuses:
            row=self.c.execute('select status from tasks where id=?',(task_id,)).fetchone()
            self.statuses[task_id]=row['status'] if row else None
        return self.statuses[task_id]

    def _leases(self,project):
        if project not in self.leases:
            self.leases[project]=[
                (row['id'],row['status'],json.loads(row['files']))
                for row in self.c.execute(
                    "select id,status,files from tasks where project=? "
                    "and status in ('claimed','in_review') order by created,id",(project,))
            ]
        return self.leases[project]

    def _claim_cycle(self,t):
        if not t['files']:
            return None
        # Ordinary independent claims do not need a graph traversal.
        if self.unfinished_parents is None:
            self.unfinished_parents={row[0] for row in self.c.execute(
                "select distinct parent_id from tasks where parent_id is not null "
                "and status not in ('done','cancelled')")}
        if t['id'] not in self.unfinished_parents:
            return None
        if t['project'] not in self.graphs:
            self.graphs[t['project']]=_WaitGraph(self.c,t['project'])
        return self.graphs[t['project']].prospective_claim(t)

    def check(self,t,*,first_only=False):
        reasons=[]
        if t['status']!='queued':
            reasons.append({'code':'status_not_queued','status':t['status']})
        else:
            for dep in t['depends_on']:
                status=self._status(dep)
                if status!='done':
                    reasons.append({'code':'dependency_not_done','task_id':dep,'status':status})
                    if first_only:
                        break
            if t['files'] and (not first_only or not reasons):
                leases=self._leases(t['project'])
                if first_only:
                    # Claims stop after the first blocker and can benefit from
                    # the old early-exit scan. Keep the write path unchanged.
                    conflicts=((lease_id,status,[scope for scope in t['files']
                                if any(intersects(scope,other) for other in held)])
                               for lease_id,status,held in leases)
                else:
                    project=t['project']
                    if project not in self.scope_indexes:
                        self.scope_indexes[project]=_ScopeIndex(leases)
                    conflicts=self.scope_indexes[project].overlaps(t['files'])
                for lease_id,status,overlapping in conflicts:
                    if overlapping:
                        reasons.append({'code':'scope_conflict','task_id':lease_id,
                                        'status':status,'scopes':overlapping})
                        if first_only:
                            break
            if not reasons:
                cycle=self._claim_cycle(t)
                if cycle:
                    reasons.append(cycle)
        return {'task_id':t['id'],'ready':not reasons,'reasons':reasons}


def readiness(task_id):
    """Describe whether a task is currently claimable; not a reservation."""
    with tx() as c:
        return _Claimability(c).check(get(c,task_id))


def _assign_claim(c,t,agent):
    # Same transaction as the check, with an additional queued-state guard.
    changed=c.execute("update tasks set status='claimed',assignee=?,updated=? "
                      "where id=? and status='queued'",(agent,now(),t['id']))
    if changed.rowcount!=1:
        raise ValueError('Задача уже взята или недоступна')
    event(c,t['id'],'claimed',agent)
    return get(c,t['id'])


def claim(id,agent):
    agent=_name(agent,100)
    with tx() as c:
        t=get(c,id)
        checked=_Claimability(c).check(t,first_only=True)
        if not checked['ready']:
            reason=checked['reasons'][0]
            if reason['code']=='status_not_queued':
                raise ValueError('Задача уже взята или недоступна')
            if reason['code']=='dependency_not_done':
                if reason['status'] is None:
                    raise ValueError('Задача не найдена')
                raise ValueError('Сначала должны завершиться зависимости')
            if reason['code']=='wait_cycle':
                raise ValueError("Claim would create a wait cycle. Finish the waiting work first.")
            conflicting=get(c,reason['task_id'])
            raise ValueError('Область занята задачей '+conflicting['id'][:8]+' · '+conflicting['title'])
        return _assign_claim(c,t,agent)


def claim_next(agent='operator',*,project=None,role=None):
    """Claim the oldest eligible task, skipping blocked candidates atomically.

    Missing filters mean all projects/roles. Empty or invalid filters are errors;
    an unmatched project/role or no eligible task is a normal empty result.
    """
    agent=_name(agent,100)
    conditions=["status='queued'"]
    params=[]
    if project is not None:
        conditions.append('project=?')
        params.append(_name(project,120))
    if role is not None:
        if not isinstance(role,str) or role not in ROLES:
            raise ValueError('Неизвестная роль')
        conditions.append('role=?')
        params.append(role)
    with tx() as c:
        eligible=_Claimability(c)
        # All queued rows, not merely the most recent 500 displayed by list().
        # Avoid fetching potentially large notes/results for skipped candidates.
        query=('select id,project,status,files,depends_on from tasks where '+
               ' and '.join(conditions)+' order by created,id')
        for row in c.execute(query,params):
            task=dict(row)
            task['files']=json.loads(task['files'])
            task['depends_on']=json.loads(task['depends_on'])
            if eligible.check(task,first_only=True)['ready']:
                return {'task':_assign_claim(c,task,agent),'reason':None}
        return {'task':None,'reason':'no_ready_task'}
def _owned(c,id,agent):
    a=get(c,id)
    if a['status']!='claimed' or a['assignee']!=agent:raise ValueError('Задача не закреплена за этим агентом')
    return a
def progress(id,agent,text,*,kind='progress',outcome=None):
    """Record a voluntary summary from the assignee. Never run or discover commands."""
    agent=_name(agent,100)
    with tx() as c:
        t=_owned(c,id,agent)
        if kind not in REPORT_KINDS or (outcome is not None and outcome not in REPORT_OUTCOMES):
            raise ValueError('Некорректный тип или итог записи')
        text=_text(text,8000 if kind=='progress' else 600,True)
        if kind!='progress' and (len(text.splitlines())!=1 or any(ord(ch)<32 or ord(ch)==127 for ch in text)):
            raise ValueError('Нужна короткая однострочная сводка, без вывода терминала')
        if _CREDENTIAL.search(text):
            text='[Сводка скрыта: возможно, содержала секрет]'
        stamp=now()
        meta={'kind':kind,'source':'agent_report'}
        if outcome is not None:meta['outcome']=outcome
        note(c,t,agent,text,stamp=stamp,report=meta)
        event(c,id,kind,agent,text if outcome is None else f'[{outcome}] {text}',stamp=stamp)
        return get(c,id)
def _check_delegation(c, parent, child):
    """An unfinished child must never wait on its own unfinished ancestors.

    Parent file leases remain in place through review; rejecting conflicting
    delegation is explicit and does not silently alter somebody's reservation.
    The whole provisional insert and its activity record roll back on error.
    """
    ancestors = {}
    current = parent
    while current:
        ancestors[current["id"]] = current
        if current["parent_id"] is None:
            break
        current = get(c, current["parent_id"])
    reserved = [scope for ancestor in ancestors.values() for scope in ancestor["files"]]
    if any(intersects(a, b) for a in child["files"] for b in reserved):
        raise ValueError("Subtask overlaps an ancestor's reserved file scope. Choose a disjoint scope.")
    # Include implicit waits: a parent cannot submit while a delegated child is open.
    todo = list(child["depends_on"])
    seen = set()
    while todo:
        dep = todo.pop()
        if dep in ancestors:
            raise ValueError("Subtask dependency waits on its own ancestor")
        if dep in seen:
            continue
        seen.add(dep)
        entry = get(c, dep)
        if entry["status"] == "done":
            continue
        if entry["status"] == "cancelled":
            raise ValueError("Subtask depends on a cancelled task")
        if entry["status"] == "queued" and any(intersects(a, b) for a in entry["files"] for b in reserved):
            raise ValueError("Subtask dependency waits on an ancestor's reserved file scope")
        todo.extend(entry["depends_on"])
        todo.extend(row[0] for row in c.execute(
            "select id from tasks where parent_id=? and status not in ('done','cancelled')", (dep,)))


def _check_current_wait_cycle(c,parent,child):
    """Reject only when this provisional parent -> child edge closes a cycle."""
    if _WaitGraph(c,parent['project']).reaches(child['id'],parent['id']):
        raise ValueError("Delegation would create a wait cycle between tasks. "
                         "Finish an existing blocker or choose a disjoint scope.")


def delegate(id,agent,obj,projects):
    agent=_name(agent,100)
    with tx() as c:
        t=_owned(c,id,agent);obj=dict(obj);obj['project']=t['project']
        child=_create(c,obj,projects,agent,id)
        _check_delegation(c,t,child)
        _check_current_wait_cycle(c,t,child)
        event(c,id,'delegated',agent,child['id']);return child
def submit(id,agent,result):
    agent=_name(agent,100);result=_text(result,16000,True)
    with tx() as c:
        t=_owned(c,id,agent)
        if c.execute("select 1 from tasks where parent_id=? and status not in ('done','cancelled')",(id,)).fetchone():raise ValueError('Не завершены делегированные подзадачи')
        c.execute("update tasks set status='in_review',result=?,updated=? where id=?",(result,now(),id));event(c,id,'submitted',agent,result);return get(c,id)
def block(id,agent,reason):
    agent=_name(agent,100);reason=_text(reason,8000,True)
    with tx() as c:
        t=_owned(c,id,agent);note(c,t,agent,reason);c.execute("update tasks set status='blocked',assignee=null,updated=? where id=?",(now(),id));event(c,id,'blocked',agent,reason);return get(c,id)
def review(id,decision,text,actor='operator'):
    actor=_name(actor,100);text=_text(text,8000,required=(decision=='changes'))
    if decision not in ('accepted','changes'):raise ValueError('Выбери принять или доработать')
    with tx() as c:
        t=get(c,id)
        if t['status']!='in_review' or t['assignee']==actor:raise ValueError('Нужен результат на проверке и другой проверяющий')
        if text:note(c,t,actor,text)
        if decision=='accepted':c.execute("update tasks set status='done',updated=? where id=?",(now(),id))
        else:c.execute("update tasks set status='queued',assignee=null,updated=? where id=?",(now(),id))
        event(c,id,decision,actor,text);return get(c,id)
def cancel(id):
    with tx() as c:
        t=get(c,id)
        if t['status'] not in ('queued','blocked'):raise ValueError('Нельзя отменить выполняемую/проверяемую задачу: сначала агент должен остановиться')
        c.execute("update tasks set status='cancelled',updated=? where id=?",(now(),id));event(c,id,'cancelled','operator');return get(c,id)
def requeue(id):
    with tx() as c:
        t=get(c,id)
        if t['status']!='blocked':raise ValueError('Только заблокированная задача')
        if t['files'] and _WaitGraph(c,t['project']).prospective_requeue(t):
            raise ValueError("Requeue would create a wait cycle. Release a blocking lease first.")
        c.execute("update tasks set status='queued',assignee=null,updated=? where id=?",(now(),id));event(c,id,'requeued','operator');return get(c,id)
def listing(*,include_status=False):
    with tx() as c:
        eligible=_Claimability(c)
        tasks=[unpack(row) for row in c.execute(
            'select * from tasks order by created desc,id desc limit 500')]
        for task in tasks:
            task['readiness']=eligible.check(task)
        snapshot={'tasks':tasks,
                  'contexts':[dict(r) for r in c.execute('select * from contexts order by updated desc')],
                  'events':[dict(r) for r in c.execute('select time,task_id,action,actor,detail from events order by n desc limit 100')],
                  'roles':[{'id':x,'label':{'leader':'Руководитель','executor':'Исполнитель','reviewer':'Проверяющий','critic':'Критик'}[x]} for x in ROLES]}
        if include_status:
            snapshot['status']=_status(c)
        return snapshot
def _status(c):
    counts={x:0 for x in STATUSES}
    for s,n in c.execute('select status,count(*) from tasks group by status'):counts[s]=n
    return {'tasks':counts,'total':sum(counts.values())}
def status():
    with tx() as c:
        return _status(c)


def detail(id):
    with tx() as c:
        task=get(c,id); r=c.execute('select project,summary,updated from contexts where project=?',(task['project'],)).fetchone()
        return {'task':task,'context':dict(r) if r else None}
