"""Local persistence, authorization and command-contract tests; no cluster required."""
import tempfile, unittest, threading, json, http.client
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from http.server import ThreadingHTTPServer
import agent

class PersistentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.cfg=SimpleNamespace(context='test',local_only=True,allow_restart=False,audit_db=str(Path(self.tmp.name)/'audit.sqlite3'))
        self.server=ThreadingHTTPServer(('127.0.0.1',0),agent.handler(self.cfg,'local-test-token'))
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True); self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.tmp.cleanup()
    def call(self,path,method='GET',body=None,token='local-test-token'):
        c=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=3)
        headers={'Host':'localhost:8765','Origin':'http://localhost:8080','Authorization':'Bearer '+token,'Content-Type':'application/json'}
        c.request(method,path,None if body is None else json.dumps(body),headers);r=c.getresponse();data=json.loads(r.read());status=r.status;c.close();return status,data
    def test_local_mode(self):
        self.assertFalse(self.call('/v1/info')[1]['cluster_enabled'])
        with patch('agent.run') as run:
            self.assertEqual(self.call('/v1/topology')[0],403)
            self.assertEqual(self.call('/v1/restart','POST',{'confirm':'phoenix-staging/api'})[0],403)
            run.assert_not_called()
    def test_notes_and_audit_persist(self):
        body={'ticket':5,'severity':'P2','owner':'infra','note':'investigation password=secretvalue'}
        self.assertEqual(self.call('/v1/note','POST',body)[0],201)
        self.assertEqual(self.call('/v1/note','POST',{**body,'severity':'P9'})[0],400)
        self.assertEqual(self.call('/v1/notes',token='wrong')[0],401)
        notes=self.call('/v1/notes')[1]['records'];self.assertEqual(len(notes),1);self.assertNotIn('secretvalue',notes[0]['note'])
        self.assertEqual(agent.records(self.cfg,'notes')[0]['ticket'],5)
        self.assertEqual(self.call('/v1/audit')[1]['records'][0]['action'],'war-room-note')
    def test_cluster_read_actions_audited(self):
        self.cfg.local_only=False
        with patch('agent.run',return_value=(0,'mock')) as run:
            self.assertEqual(self.call('/v1/topology')[0],200)
            self.assertEqual(self.call('/v1/services')[0],200)
            self.assertEqual(self.call('/v1/exec')[0],404)
            self.assertEqual(run.call_count,2)
        self.assertEqual([x['action'] for x in agent.records(self.cfg,'audit')],['services','topology'])
    def test_topology_fields_only(self):
        command=agent.commands('topology');self.assertEqual(command[:3],['get','pods','-o']);self.assertIn('.spec.nodeName',command[3]);self.assertNotIn('.spec.containers',command[3]);self.assertNotIn('secrets',command[3])
