import json,tempfile,threading,unittest,urllib.request,urllib.error
from pathlib import Path
import service as s
class Infinity(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory();s.DB=Path(cls.tmp.name)/'test.sqlite';s.init()
  for n,r in [('alice','operator'),('bob','admin'),('reader','reader')]:s.useradd(n,r,'test-password-123')
  cls.server=s.Server(('127.0.0.1',0),s.Handler);cls.t=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.t.start();cls.url='http://127.0.0.1:'+str(cls.server.server_port)
 @classmethod
 def tearDownClass(cls):cls.server.shutdown();cls.server.server_close();cls.tmp.cleanup()
 def call(self,path,b=None,t='',origin=s.ORIGIN):
  req=urllib.request.Request(self.url+path,data=None if b is None else json.dumps(b).encode(),headers={'Host':'127.0.0.1:8767','Origin':origin,'Content-Type':'application/json','Authorization':'Bearer '+t})
  try:
   with urllib.request.urlopen(req,timeout=5) as r:return r.status,json.load(r)
  except urllib.error.HTTPError as e:return e.code,json.load(e)
 def login(self,n):
  status,d=self.call('/login',{'name':n,'password':'test-password-123'});self.assertEqual(status,200);return d['token']
 def test_no_session(self):self.assertEqual(self.call('/state')[0],401)
 def test_origin(self):self.assertEqual(self.call('/login',{},origin='https://invalid.example')[0],403)
 def test_bad_password(self):self.assertEqual(self.call('/login',{'name':'alice','password':'wrong'})[0],401)
 def test_full_workflow(self):
  t=self.login('alice');a=self.login('bob');r=self.login('reader');payload={'title':'Incident test','environment':'phoenix-staging','severity':'P2','owner':'alice'}
  self.assertEqual(self.call('/incidents',payload,r)[0],403)
  self.assertEqual(self.call('/incidents',dict(payload,severity='P9'),t)[0],400)
  st,d=self.call('/incidents',payload,t);self.assertEqual(st,200);i=d['id'];p=f'/incidents/{i}/'
  self.assertEqual(self.call(p+'update',{'version':1,'status':'Investigating'},t)[0],200)
  self.assertEqual(self.call(p+'update',{'version':1,'status':'Resolved'},t)[0],409)
  self.assertEqual(self.call(p+'note',{'detail':'Test note'},t)[0],200)
  self.assertEqual(self.call(p+'approval',{'action':'Diagnostic staging'},t)[0],200)
  state=self.call('/state',t=t)[1];aid=state['approvals'][0]['id'];self.assertEqual(self.call(f'/approvals/{aid}',{'decision':'Approved'},t)[0],403)
  self.assertEqual(self.call(f'/approvals/{aid}',{'decision':'Approved'},a)[0],200)
  self.assertEqual(self.call(f'/approvals/{aid}',{'decision':'Rejected'},a)[0],409)
  self.assertEqual(self.call(p+'update',{'version':2,'status':'Resolved'},t)[0],200)
  st,report=self.call(p+'report',t=r);self.assertEqual(st,200);self.assertTrue(report['incident']['resolved']);self.assertGreaterEqual(len(report['timeline']),5)
  self.assertEqual(self.call('/workspace',{'layout':['remote','metrics','audit','incidents','approvals','alerts']},t)[0],200)
  self.assertEqual(self.call('/logout',{},t)[0],200);self.assertEqual(self.call('/state',t=t)[0],401)
 def test_self_approval(self):
  a=self.login('bob');_,d=self.call('/incidents',{'title':'Test two person','environment':'infrastructure','severity':'P3'},a);self.call(f"/incidents/{d['id']}/approval",{'action':'Test'},a);aid=self.call('/state',t=a)[1]['approvals'][0]['id'];self.assertEqual(self.call(f'/approvals/{aid}',{'decision':'Approved'},a)[0],409)
if __name__=='__main__':unittest.main()
