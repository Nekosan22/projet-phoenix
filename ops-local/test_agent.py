"""Tests sans cluster, en utilisant un exécuteur simulé."""
import unittest, threading, json, http.client
from types import SimpleNamespace
from unittest.mock import patch
from http.server import ThreadingHTTPServer
import agent

class AgentTest(unittest.TestCase):
    def setUp(self):
        agent.LAST_RESTART=0
        self.cfg=SimpleNamespace(context='test',allow_restart=False)
        self.token='test-only-token'
        self.server=ThreadingHTTPServer(('127.0.0.1',0),agent.handler(self.cfg,self.token))
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True); self.thread.start()
        self.mock=patch('agent.run',return_value=(0,'mock output'));self.run_mock=self.mock.start()
    def tearDown(self):
        self.mock.stop();self.server.shutdown();self.server.server_close();self.thread.join()
    def call(self,path,method='GET',origin='http://localhost:8080',token=None,data=None,host='localhost:8765'):
        c=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=3)
        headers={'Origin':origin,'Host':host,'Authorization':'Bearer '+(self.token if token is None else token)}
        body=None if data is None else json.dumps(data)
        if body:headers['Content-Type']='application/json'
        c.request(method,path,body,headers);r=c.getresponse();raw=r.read();status=r.status;c.close();return status,json.loads(raw) if raw else {}
    def test_auth_and_origin(self):
        self.assertEqual(self.call('/v1/status',token='bad')[0],401)
        self.assertEqual(self.call('/v1/status',origin='https://evil.example')[0],403)
        self.assertEqual(self.call('/v1/status',host='evil.example')[0],403)
        self.run_mock.assert_not_called()
    def test_read(self):
        self.assertEqual(self.call('/v1/status')[0],200)
        self.assertEqual(self.call('/v1/logs')[0],200)
        self.assertEqual(self.call('/v1/arbitrary')[0],404)
        self.assertEqual(self.call('/v1/restart')[0],404)
    def test_restart_requires_permission_and_confirmation(self):
        self.assertEqual(self.call('/v1/restart','POST',data={'confirm':'phoenix-staging/api'})[0],403)
        self.cfg.allow_restart=True
        self.assertEqual(self.call('/v1/restart','POST',data={'confirm':'phoenix-prod/api'})[0],400)
        self.run_mock.assert_not_called()
        self.assertEqual(self.call('/v1/restart','POST',data={'confirm':'phoenix-staging/api'})[0],200)
        self.run_mock.assert_called_once_with('restart',self.cfg)
        self.assertEqual(self.call('/v1/restart','POST',data={'confirm':'phoenix-staging/api'})[0],429)
    def test_command_is_fixed_and_redaction(self):
        self.assertEqual(agent.commands('restart')[:4],['patch','deployment','api','--type=merge'])
        self.assertNotIn('secretvalue',agent.clean('password=secretvalue'))
        self.assertNotIn('secretvalue',agent.clean('Bearer secretvalue'))
        with self.assertRaises(ValueError):agent.commands('exec')
if __name__=='__main__':unittest.main()
