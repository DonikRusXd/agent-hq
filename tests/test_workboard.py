import unittest,tempfile,pathlib,threading,datetime,json
from unittest.mock import patch
import workboard as w
class Board(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  p=patch.object(w,'DB',pathlib.Path(self.temp.name)/'board.sqlite3');p.start();self.addCleanup(p.stop)
 def new(self,t='task',files=None,deps=None,project='demo'):
  return w.create({'title':t,'project':project,'role':'executor','description':'Do it','files':files or [],'depends_on':deps or []},['demo','other'])
 def test_dependencies_and_review(self):
  a=self.new('A');b=self.new('B',deps=[a['id']])
  with self.assertRaises(ValueError):w.claim(b['id'],'agentB')
  w.claim(a['id'],'agentA');w.submit(a['id'],'agentA','Result')
  with self.assertRaises(ValueError):w.review(a['id'],'accepted','','agentA')
  w.review(a['id'],'accepted','good','critic')
  self.assertEqual(w.claim(b['id'],'agentB')['status'],'claimed')
 def test_same_file_conflict_and_case_normalization(self):
  a=self.new('A',['src/Main.py']);b=self.new('B',['src']);c=self.new('C',['SRC/main.py'],project='other')
  w.claim(a['id'],'a')
  with self.assertRaises(ValueError):w.claim(b['id'],'b')
  w.claim(c['id'],'c')
  w.submit(a['id'],'a','done')
  with self.assertRaises(ValueError):w.claim(b['id'],'b')
  w.review(a['id'],'accepted','','human');self.assertEqual(w.claim(b['id'],'b')['status'],'claimed')
 def test_no_path_escape(self):
  for x in ('../private','C:/private','src/../secret','/root','*.py','x:stream'):
   with self.assertRaises(ValueError):self.new(files=[x])
 def test_claim_is_exclusive(self):
  a=self.new();results=[]
  def try_claim(n):
   try:results.append(w.claim(a['id'],n)['status'])
   except ValueError:results.append('denied')
  ts=[threading.Thread(target=try_claim,args=(f'a{i}',)) for i in range(4)]
  [t.start() for t in ts];[t.join() for t in ts]
  self.assertEqual(results.count('claimed'),1);self.assertEqual(results.count('denied'),3)
 def test_delegate_and_block(self):
  p=self.new('Parent',['a']);w.claim(p['id'],'leader')
  c=w.delegate(p['id'],'leader',{'title':'Child','description':'Independent','role':'critic','files':['b'],'depends_on':[]},['demo'])
  with self.assertRaises(ValueError):w.submit(p['id'],'leader','no')
  w.claim(c['id'],'child');w.block(c['id'],'child','waiting');w.requeue(c['id']);w.claim(c['id'],'child');w.submit(c['id'],'child','yes');w.review(c['id'],'accepted','checked','owner');self.assertEqual(w.submit(p['id'],'leader','done')['status'],'in_review')
 def test_delegation_refuses_ancestor_file_lease_without_mutating_board(self):
  p=self.new('Parent',['Src']);w.claim(p['id'],'lead')
  def child(parent, by, scope):
   return w.delegate(parent,by,{'title':'Child','role':'critic','description':'Audit',
                                'files':[scope]},['demo'])
  before=w.listing()
  for scope in ('SRC','src/Main.py'):
   with self.subTest(scope=scope),self.assertRaisesRegex(ValueError,'ancestor'):
    child(p['id'],'lead',scope)
  self.assertEqual(w.listing(),before)
  c=child(p['id'],'lead','docs/api');w.claim(c['id'],'worker')
  for scope in ('docs','src/extra'):
   with self.subTest(scope=scope),self.assertRaisesRegex(ValueError,'ancestor'):
    child(c['id'],'worker',scope)
  self.assertEqual(w.detail(p['id'])['task']['status'],'claimed')
  self.assertEqual(w.detail(c['id'])['task']['assignee'],'worker')
 def test_delegation_refuses_dependency_cycle_and_blocked_upstream_scope(self):
  p=self.new('Root',['lib']);w.claim(p['id'],'lead')
  first=self.new('First',deps=[p['id']]);later=self.new('Later',deps=[first['id']])
  leased=self.new('Needs root scope',['lib/A'])
  before=w.listing()
  for dep in (p,first,later,leased):
   with self.subTest(dep=dep['id']),self.assertRaisesRegex(ValueError,'ancestor'):
    w.delegate(p['id'],'lead',{'title':'Child','description':'Check',
                                'depends_on':[dep['id']]},['demo'])
  self.assertEqual(w.listing(),before)

 def test_context_and_note(self):
  t=self.new();w.context('demo','Plan',['demo']);w.claim(t['id'],'agent');w.progress(t['id'],'agent','Working');d=w.detail(t['id']);self.assertEqual(d['context']['summary'],'Plan');self.assertEqual(d['task']['notes'][0]['text'],'Working')
 def test_voluntary_command_timeline(self):
  t=self.new()['id'];w.claim(t,'agent')
  row=w.progress(t,'agent','git diff --check',kind='command',outcome='ok')['notes'][-1]
  self.assertEqual((row['actor'],row['kind'],row['text'],row['outcome'],row['source']),('agent','command','git diff --check','ok','agent_report'))
  event=w.listing()['events'][0]
  self.assertEqual((event['task_id'],event['time'],event['action'],event['detail']),(t,row['time'],'command','[ok] git diff --check'))
  self.assertIsNotNone(datetime.datetime.fromisoformat(event['time']).utcoffset())
  self.assertEqual(w.progress(t,'agent','Было 2 ошибки, тесты остановлены',kind='test',outcome='failed')['notes'][-1]['kind'],'test')
 def test_progress_scope_and_input_limits(self):
  t=self.new()['id'];w.claim(t,'owner')
  for agent,note,extra in [('other','hello',{}),('owner','x',{'kind':'shell'}),('owner','x',{'outcome':'done'}),('owner','x'*601,{'kind':'command'}),('owner','first\nsecond',{'kind':'test'}),('owner','a\x1bb',{'kind':'command'})]:
   with self.subTest(extra=extra),self.assertRaises(ValueError):w.progress(t,agent,note,**extra)
  self.assertEqual(w.detail(t)['task']['notes'],[])
  self.assertEqual(w.listing()['events'][0]['action'],'claimed')
  w.submit(t,'owner','ready')
  with self.assertRaises(ValueError):w.progress(t,'owner','late',kind='command')
 def test_progress_preserves_legacy_notes(self):
  t=self.new()['id'];w.claim(t,'runner')
  old={'time':'2024-01-01T00:00:00+00:00','actor':'runner','text':'старое'}
  with w.tx() as c:c.execute('update tasks set notes=? where id=?',(json.dumps([old]),t))
  notes=w.progress(t,'runner','legacy multi\nline')['notes']
  self.assertEqual(notes[0],old)
  self.assertEqual(notes[1]['kind'],'progress');self.assertNotIn('outcome',notes[1])
 def test_sensitive_summary_never_stored(self):
  t=self.new()['id'];w.claim(t,'runner')
  samples=['Authorization: Bearer FAKE_secret','curl --api-key "FAKE secret"', 'https://user:FAKE@localhost/status','test?access_token=FAKE','Set-Cookie: id=FAKE','example sk-FAKE1234_FAKE1234','-----BEGIN PRIVATE KEY----- FAKE']
  for sample in samples:
   with self.subTest(sample=sample):self.assertTrue(w.progress(t,'runner',sample,kind='command')['notes'][-1]['text'].startswith('[Сводка скрыта'))
  with w.tx() as c:
   self.assertNotIn('FAKE',c.execute('select notes from tasks where id=?',(t,)).fetchone()[0])
   self.assertFalse(any('FAKE' in row[0] for row in c.execute('select detail from events')))
 def test_cannot_cancel_claimed(self):
  t=self.new();w.claim(t['id'],'agent')
  with self.assertRaises(ValueError):w.cancel(t['id'])
 def test_invalid_project(self):
  with self.assertRaises(ValueError):self.new(project='unknown')
if __name__=='__main__':unittest.main()
