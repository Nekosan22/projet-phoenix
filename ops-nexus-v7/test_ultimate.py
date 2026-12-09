import unittest,io,zipfile,json,hashlib
from unittest.mock import patch
import ultimate as u
import ultimate_collect as c
class Ultimate(unittest.TestCase):
    def test_trivy_counts(self):
        x=c.report('trivy',{'ArtifactName':'image:test','Results':[{'Vulnerabilities':[{'Severity':'HIGH','Description':'do not leak'},{'Severity':'CRITICAL'},{'Severity':'CUSTOM'}]},{'Vulnerabilities':None}]})
        self.assertEqual(x['counts'],{'CRITICAL':1,'HIGH':1,'MEDIUM':0,'LOW':0,'UNKNOWN':1});self.assertNotIn('do not leak',str(x))
    def test_empty_trivy_invalid(self):
        with self.assertRaises(ValueError):c.report('trivy',{'Results':[]})
    def test_gitleaks_redaction(self):self.assertEqual(c.report('gitleaks',[{'Secret':'secret','File':'private'}]),{'findings':1})
    def test_gitsha(self):
        self.assertEqual(c.sha('a'*40),'a'*40)
        with self.assertRaises(ValueError):c.sha('main')
    def test_run_projection(self):
        d=c.project_run({'id':5,'head_sha':'a'*40,'head_branch':'main','actor':{'email':'private'},'html_url':'https://other.invalid'})
        self.assertEqual(d['id'],5);self.assertNotIn('private',str(d));self.assertNotIn('html_url',d)
    def test_artifact_projection(self):
        d=c.project_artifact({'id':7,'name':'report','workflow_run':{'id':9},'archive_download_url':'secret'})
        self.assertEqual(d['run_id'],9);self.assertNotIn('secret',str(d))
    def test_rules_projection(self):
        d=u.rules({'groups':[{'name':'sre','rules':[{'name':'a','type':'alerting','labels':{'severity':'critical','secret':'private'},'query':'private'},{'name':'b','type':'recording'}]}]})
        self.assertEqual(len(d),1);self.assertEqual(d[0]['severity'],'critical');self.assertNotIn('private',str(d))
    def test_archive_report_no_extraction(self):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w') as z:
            z.writestr('gitleaks.json',json.dumps([{'Secret':'PRIVATE'}]))
            z.writestr('../../escape','NEVER EXTRACT')
        raw=buf.getvalue();a={'id':1,'name':'gitleaks-report','digest':'sha256:'+hashlib.sha256(raw).hexdigest(),'workflow_run':{'id':2,'head_sha':'a'*40}}
        result=c.archive_reports(raw,a);self.assertEqual(result[0]['findings'],1);self.assertEqual(result[0]['run_id'],2);self.assertNotIn('PRIVATE',str(result))
        a['digest']='sha256:'+'0'*64
        with self.assertRaises(ValueError):c.archive_reports(raw,a)
    def test_trivy_archive_duplicate_rejected(self):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w') as z:
            z.writestr('api.json','{}');z.writestr('reports/api.json','{}')
        with self.assertRaises(ValueError):c.archive_reports(buf.getvalue(),{'id':1,'name':'trivy-reports','workflow_run':{'id':2,'head_sha':'a'*40}})
    def test_partial_sources(self):
        with patch.object(u,'prom',side_effect=RuntimeError()):d=u.collect()
        self.assertIsNone(d['rules']);self.assertIn('rules',d['errors']);self.assertIn('alertmanagers',d['errors'])
if __name__=='__main__':unittest.main()
