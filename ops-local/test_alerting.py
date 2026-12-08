import tempfile, unittest, time, json, os, threading, http.client
from pathlib import Path
from unittest.mock import patch, MagicMock
from types import SimpleNamespace
from http.server import ThreadingHTTPServer
from alerting import Engine, Channels, DEFAULTS, load_channel_config
import agent

class FakeChannels:
    def __init__(self):self.sent=[]
    def names(self):return ['discord','email']
    def send(self,*args):self.sent.append(args)

def sample(api=True,db=True,ms=50,opened=0,version='dev',tickets=True):
    return {k:{'ok':ok,'ms':ms,'code':200 if ok else 503,'value':value} for k,ok,value in [('api',api,None),('db',db,None),('tickets',True,opened),('version',True,version),('list',tickets,None)]}

class AlertTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=str(Path(self.tmp.name)/'state.sqlite3');self.channels=FakeChannels();self.e=Engine(self.path,'http://localhost:8080',channels=self.channels);self.t=int(time.time())-300
    def tearDown(self):self.tmp.cleanup()
    def test_lifecycle_dedup_escalation_recovery(self):
        self.e.evaluate(sample(False,False),self.t);self.assertEqual(self.e.snapshot()['kpis']['active'],0)
        self.e.evaluate(sample(False,False),self.t+15);self.e.evaluate(sample(False,False),self.t+30)
        a=self.e.snapshot()['alerts'];self.assertEqual(len(a),1);self.assertEqual(a[0]['rule'],'api-down')
        self.assertEqual(len(self.e.snapshot()['delivery']),2)
        self.e.evaluate(sample(False,False),self.t+315);self.assertEqual(len(self.e.snapshot()['delivery']),4)
        self.e.evaluate(sample(False,False),self.t+330);self.assertEqual(len(self.e.snapshot()['delivery']),4)
        self.e.evaluate(sample(),self.t+345);self.assertEqual(self.e.snapshot()['kpis']['active'],0);self.assertEqual(len(self.e.snapshot()['delivery']),6)
    def test_ack_and_mute(self):
        self.e.evaluate(sample(db=False),self.t);self.e.evaluate(sample(db=False),self.t+15);a=self.e.snapshot()['alerts'][0];self.e.action('alert-ack',{'id':a['id']});self.e.action('alert-mute',{'id':a['id'],'minutes':15});self.e.evaluate(sample(db=False),self.t+350)
        self.assertIsNotNone(self.e.snapshot()['alerts'][0]['ack']);self.assertEqual(len(self.e.snapshot()['delivery']),2);self.e.action('alert-unmute',{'id':a['id']});self.assertEqual(self.e.snapshot()['alerts'][0]['muted'],0)
    def test_maintenance_and_channels(self):
        self.e.action('alert-maintenance',{'minutes':15,'reason':'test'});self.e.evaluate(sample(False,False),self.t);self.e.evaluate(sample(False,False),self.t+15);self.assertEqual(len(self.e.snapshot()['delivery']),0);self.assertEqual(self.e.snapshot()['kpis']['active'],1)
        self.e.action('alert-test',{'channel':'all'});self.assertTrue(self.e.deliver_one());self.assertTrue(self.e.deliver_one());self.assertEqual(len(self.channels.sent),2);self.assertTrue(all(x['state']=='sent' for x in self.e.snapshot()['delivery']))
        with self.assertRaises(ValueError):self.e.action('alert-test',{'channel':'all'})
    def test_restart_persistence(self):
        self.e.evaluate(sample(opened=15),self.t);self.e.action('alert-config',{**DEFAULTS,'latency_ms':300});e=Engine(self.path,'http://localhost:8080',channels=self.channels);self.assertEqual(e.snapshot()['config']['latency_ms'],300);self.assertEqual(e.snapshot()['kpis']['active'],1)
    def test_rules_and_period(self):
        self.e.evaluate(sample(ms=800),self.t);self.e.evaluate(sample(ms=900,version='new'),self.t+15);s=self.e.snapshot('1h');self.assertEqual({x['rule'] for x in s['alerts']},{'latency','version'});self.assertEqual(s['kpis']['availability'],100);self.assertEqual(s['kpis']['samples'],2)
        with self.assertRaises(ValueError):self.e.action('alert-config',{**DEFAULTS,'failures':100})
    def test_http_alert_and_gap(self):
        self.e.evaluate(sample(tickets=False),self.t);self.e.evaluate(sample(tickets=False),self.t+100);self.assertEqual(self.e.snapshot()['kpis']['active'],0);self.e.evaluate(sample(tickets=False),self.t+115);self.assertEqual(self.e.snapshot()['alerts'][0]['rule'],'http-errors')
    def test_failure_never_persists_secret(self):
        self.e.action('alert-test',{'channel':'discord'});self.channels.send=lambda *args:(_ for _ in ()).throw(ValueError('secret-webhook-value'));self.e.deliver_one();d=self.e.snapshot()['delivery'][0];self.assertEqual(d['state'],'failed');self.assertNotIn('secret-webhook-value',json.dumps(d))
    def test_authorization_and_local_api(self):
        cfg=SimpleNamespace(context='test',local_only=True,allow_restart=False,audit_db=self.path,alert_engine=self.e);server=ThreadingHTTPServer(('127.0.0.1',0),agent.handler(cfg,'test-token'));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def req(token,origin='http://localhost:8080'):
            c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=3);c.request('GET','/v1/alert-state?period=24h',headers={'Host':'localhost:8765','Origin':origin,'Authorization':'Bearer '+token});r=c.getresponse();code=r.status;d=json.loads(r.read());c.close();return code,d
        try:
            self.assertEqual(req('bad')[0],401);self.assertEqual(req('test-token','http://evil.example')[0],403);self.assertEqual(req('test-token')[1]['target'],'http://localhost:8080')
        finally:server.shutdown();server.server_close();thread.join()
    def test_transport_mock(self):
        env={'PHOENIX_DISCORD_WEBHOOK':'https://discord.com/api/webhooks/123/fake','PHOENIX_SMTP_HOST':'smtp.example.test','PHOENIX_SMTP_FROM':'from@example.test','PHOENIX_SMTP_TO':'to@example.test','PHOENIX_SMTP_USER':'test','PHOENIX_SMTP_PASSWORD':'test','PHOENIX_SMTP_MODE':'starttls'}
        with patch.dict(os.environ,env,clear=True),patch('alerting.OPENER.open') as url,patch('alerting.smtplib.SMTP') as smtp:
            url.return_value.__enter__.return_value.status=204;smtp.return_value.send_message.return_value={};c=Channels();c.send('discord','test','hello');c.send('email','test','hello');self.assertEqual(json.loads(url.call_args.args[0].data)['allowed_mentions'],{'parse':[]});smtp.return_value.starttls.assert_called_once();smtp.return_value.login.assert_called_once()
    def test_cluster_rules(self):
        e=Engine(self.path,'http://staging.phoenix.lab',channels=self.channels,cluster_probe=lambda:None);data={**sample(),'cluster':{'ok':True,'pods_ok':False,'rollout_ok':False}};e.evaluate(data,self.t);e.evaluate(data,self.t+15);self.assertEqual({x['rule'] for x in e.snapshot()['alerts']},{'pods','rollout'})

    def test_private_notification_file(self):
        p=Path(self.tmp.name)/'notifications.env';p.write_text('PHOENIX_SMTP_HOST=\nPHOENIX_DISCORD_WEBHOOK=\n');p.chmod(0o600)
        self.assertEqual(Channels(load_channel_config(p)).names(),[])
        p.chmod(0o644)
        with self.assertRaises(ValueError):load_channel_config(p)
