import unittest
from unittest.mock import patch
import advanced as a
import service
from unittest.mock import Mock
class Advanced(unittest.TestCase):
    def test_quantity(self):
        for s,v in [('250m',.25),('100000000n',.1),('1Gi',1073741824),('2e3',2000),('bad',None),('2',2)]:self.assertEqual(a.quantity(s),v)
    def test_projection(self):
        p=a.project_pod({'metadata':{'name':'api','labels':{'app':'api'}},'spec':{'nodeName':'w1','containers':[{'env':[{'value':'secret'}]}]},'status':{'conditions':[{'type':'Ready','status':'True'}],'containerStatuses':[{'restartCount':2,'name':'api','state':{'waiting':{'reason':'X','message':'secret'}}}]}})
        self.assertTrue(p['ready']);self.assertEqual(p['restarts'],2);self.assertNotIn('secret',str(p))
    def test_metrics(self):
        m=a.project_metrics({'containers':[{'usage':{'cpu':'10m','memory':'1Mi'}},{'usage':{'cpu':'20m','memory':'2Mi'}}]})
        self.assertAlmostEqual(m['usage']['cpu'],.03);self.assertEqual(m['usage']['memory'],3*1048576)
    def test_outage(self):
        x=a.outages([{'labels':{'instance':'test'},'points':[[0,1],[30,0],[60,0],[90,1]]}]);self.assertEqual(x[0]['duration'],60)
    def test_gap(self):
        x=a.outages([{'labels':{},'points':[[0,1],[30,0],[120,1]]}]);self.assertIsNone(x[0]['duration']);self.assertEqual(x[0]['state'],'gap')
    def test_left_censor(self):
        x=a.outages([{'labels':{},'points':[[0,0],[30,1]]}]);self.assertIsNone(x[0]['duration'])
    def test_partial(self):
        a.CACHE=None
        with patch.object(a,'kget',side_effect=RuntimeError()),patch.object(a,'tls_info',return_value={'verified':True}),patch.object(a,'evidence',return_value={}):
            v=a.collect(lambda *args:[])
        self.assertIn('nodes',v['errors']);self.assertTrue(v['data']['tls']['verified'])
    def test_route_auth_and_params(self):
        h=Mock();h.headers={'Host':'127.0.0.1:8766'};h.path='/advanced'
        with patch.object(service,'authenticate',return_value=401):service.Handler.do_GET(h)
        self.assertEqual(h.respond.call_args.args[0],401)
        h.path='/advanced?query=up';service.Handler.do_GET(h);self.assertEqual(h.respond.call_args.args[0],400)
    def test_route_advanced(self):
        h=Mock();h.headers={'Host':'127.0.0.1:8766','Authorization':'Bearer demo'};h.path='/advanced'
        with patch.object(service,'authenticate',return_value=200),patch.object(a,'collect',return_value={'data':{}}):service.Handler.do_GET(h)
        h.respond.assert_called_once_with(200,{'data':{}})
if __name__=='__main__':unittest.main()
