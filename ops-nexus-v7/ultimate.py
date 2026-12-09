"""Fixed local sources, returned only by existing authenticated Enterprise endpoint."""
import json,time
from pathlib import Path
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None

def prom(path):
    with build_opener(ProxyHandler({}),NoRedirect()).open('http://127.0.0.1:9090/api/v1/'+path,timeout=4) as r:
        raw=r.read(2_000_001)
    if len(raw)>2_000_000:raise ValueError('limit')
    d=json.loads(raw)
    if d.get('status')!='success':raise ValueError('Prometheus status')
    return d['data']
def rules(d):
    return [dict(group=g['name'],name=r.get('name'),state=r.get('state'),health=r.get('health'),severity=r.get('labels',{}).get('severity'),duration=r.get('duration')) for g in d.get('groups',[]) for r in g.get('rules',[]) if r.get('type')=='alerting'][:100]
def collect():
    out={'generated_at':int(time.time()),'errors':{},'evidence':None,'rules':None,'alertmanagers':None}
    try:
        with Path('/var/lib/phoenix-nexus-ultimate/snapshot.json').open('rb') as f:raw=f.read(1_000_001)
        if len(raw)>1_000_000:raise ValueError('limit')
        out['evidence']=json.loads(raw)
    except Exception:out['errors']['evidence']='Collector snapshot unavailable'
    try:out['rules']=rules(prom('rules?type=alert'))
    except Exception:out['errors']['rules']='Prometheus rules unavailable'
    try:
        d=prom('alertmanagers');out['alertmanagers']={'active':len(d.get('activeAlertmanagers',[])),'dropped':len(d.get('droppedAlertmanagers',[]))}
    except Exception:out['errors']['alertmanagers']='Alertmanager discovery unavailable'
    return out
