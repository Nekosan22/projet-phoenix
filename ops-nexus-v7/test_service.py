import unittest, unittest.mock as m, math, service
from urllib.error import HTTPError
class TestService(unittest.TestCase):
    def test_values(self):
        self.assertIsNone(service.value('NaN'));self.assertIsNone(service.value('Inf'));self.assertEqual(service.value('2.5'),2.5)
    def test_no_token(self):
        with m.patch.object(service,'read_json') as f:
            self.assertEqual(service.authenticate(''),401);f.assert_not_called()
    def test_valid_token(self):
        with m.patch.object(service,'read_json',return_value={}):self.assertEqual(service.authenticate('Bearer test'),200)
    def test_reject_token(self):
        with m.patch.object(service,'read_json',side_effect=HTTPError('http://localhost',401,'bad',{},None)):self.assertEqual(service.authenticate('Bearer wrong'),401)
    def test_agent_failure(self):
        with m.patch.object(service,'read_json',side_effect=TimeoutError):self.assertEqual(service.authenticate('Bearer test'),503)
    def test_instant(self):
        payload={'status':'success','data':{'resultType':'vector','result':[{'metric':{'pod':'api-1'},'value':[1,'NaN']}]}}
        with m.patch.object(service,'read_json',return_value=payload):self.assertEqual(service.query('up',end=1),[{'labels':{'pod':'api-1'},'value':None,'timestamp':1}])
    def test_range(self):
        payload={'status':'success','data':{'resultType':'matrix','result':[{'metric':{'pod':'api-1'},'values':[[1,'2'],[2,'NaN']]}]}}
        with m.patch.object(service,'read_json',return_value=payload):self.assertEqual(service.query('up','15m',900)[0]['points'],[[1,2.0],[2,None]])
if __name__=='__main__':unittest.main()
