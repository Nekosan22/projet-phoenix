"""Bounded, projected infrastructure data. Never forward arbitrary Kubernetes objects."""
import json, ssl, time, threading, re, math, socket
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler, HTTPSHandler, HTTPRedirectHandler
from concurrent.futures import ThreadPoolExecutor

ROOT=Path('/etc/phoenix-nexus-v7')
API='https://192.168.100.10:6443'
NS=('phoenix-staging','phoenix-prod')
LOCK=threading.Lock()
CACHE=None
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw): return None

def kget(path):
    ctx=ssl.create_default_context(cafile=str(ROOT/'ca.crt'))
    token=(ROOT/'token').read_text().strip()
    op=build_opener(ProxyHandler({}),HTTPSHandler(context=ctx),NoRedirect())
    with op.open(Request(API+path,headers={'Authorization':'Bearer '+token}),timeout=4) as r:
        raw=r.read(3_000_001)
    if len(raw)>3_000_000: raise ValueError('limit')
    d=json.loads(raw)
    if d.get('metadata',{}).get('continue'): raise ValueError('incomplete list')
    items=d['items']
    if len(items)>150: raise ValueError('limit')
    return items

def quantity(s):
    m=re.fullmatch(r'([+-]?(?:\d+(?:\.\d*)?|\.\d+))(n|u|m|Ki|Mi|Gi|Ti|Pi|Ei|k|M|G|T|P|E|e[+-]?\d+|E[+-]?\d+)?',str(s))
    if not m:return None
    n=float(m[1]); u=m[2] or ''
    scale={'':1,'n':1e-9,'u':1e-6,'m':1e-3,'k':1e3,'M':1e6,'G':1e9,'T':1e12,'P':1e15,'E':1e18,**{v:1024**i for i,v in enumerate(('Ki','Mi','Gi','Ti','Pi','Ei'),1)}}
    try:
        out=n*(scale[u] if u in scale else 10**int(u[1:]));return out if math.isfinite(out) else None
    except (ValueError,OverflowError):return None

def resources(r):return {k:quantity(r.get(k)) for k in ('cpu','memory','storage')}
def metadata(o):return o.get('metadata',{})
def name(o):return metadata(o).get('name','?')
def ready(o):return next((c.get('status')=='True' for c in o.get('status',{}).get('conditions',[]) if c.get('type')=='Ready'),None)
def project_node(o):
    s=o.get('status',{}); spec=o.get('spec',{}); info=s.get('nodeInfo',{})
    return dict(name=name(o),ready=ready(o),schedulable=not spec.get('unschedulable',False),capacity=resources(s.get('capacity',{})),allocatable=resources(s.get('allocatable',{})),version=info.get('kubeletVersion'),os=info.get('osImage'),runtime=info.get('containerRuntimeVersion'))
def project_pod(o):
    s=o.get('status',{}); spec=o.get('spec',{}); cs=s.get('containerStatuses',[])
    containers=[dict(name=c.get('name'),image=c.get('image'),image_id=c.get('imageID'),ready=c.get('ready'),restarts=c.get('restartCount',0),reason=next((v.get('reason') for v in c.get('state',{}).values() if v.get('reason')),None)) for c in cs]
    return dict(name=name(o),app=metadata(o).get('labels',{}).get('app','unknown'),node=spec.get('nodeName'),phase=s.get('phase'),ready=ready(o),created=metadata(o).get('creationTimestamp'),restarts=sum(c['restarts'] for c in containers),containers=containers)
def project_deploy(o):
    s=o.get('status',{}); spec=o.get('spec',{}); meta=metadata(o)
    return dict(name=name(o),desired=spec.get('replicas',1),ready=s.get('readyReplicas',0),available=s.get('availableReplicas',0),updated=s.get('updatedReplicas',0),generation=meta.get('generation'),observed=s.get('observedGeneration'),revision=meta.get('annotations',{}).get('deployment.kubernetes.io/revision'),images=[c.get('image') for c in spec.get('template',{}).get('spec',{}).get('containers',[])],conditions=[dict(type=c.get('type'),status=c.get('status'),reason=c.get('reason'),time=c.get('lastUpdateTime')) for c in s.get('conditions',[])])
def project_pvc(o):
    s=o.get('status',{});spec=o.get('spec',{})
    return dict(name=name(o),phase=s.get('phase'),storage_class=spec.get('storageClassName'),capacity=quantity(s.get('capacity',{}).get('storage')),requested=quantity(spec.get('resources',{}).get('requests',{}).get('storage')),modes=spec.get('accessModes',[]))
def project_metrics(o):
    if 'containers' in o:
        rr=[resources(c.get('usage',{})) for c in o['containers']]
        u={k:sum(r[k] for r in rr) if rr and all(r[k] is not None for r in rr) else None for k in ('cpu','memory')}
    else:u=resources(o.get('usage',{}))
    return dict(name=name(o),usage=u,timestamp=o.get('timestamp'),window=o.get('window'))
def tls_info():
    ctx=ssl.create_default_context(cafile=str(ROOT/'gateway-ca.crt'))
    with socket.create_connection(('192.168.100.20',8443),timeout=4) as sock:
        with ctx.wrap_socket(sock,server_hostname='nexus.phoenix.lab') as tls:
            cert=tls.getpeercert();return dict(verified=True,expires=ssl.cert_time_to_seconds(cert['notAfter']),protocol=tls.version())
def evidence():
    d=json.loads((ROOT/'evidence.json').read_text())
    return d

def outages(rows, step=30):
    out=[]
    for r in rows:
        start=None; prev=None; start_observed=False
        for t,v in r['points']:
            if prev is not None and t-prev>step*1.5:
                if start is not None:out.append(dict(endpoint=r['labels'].get('instance'),start=start,end=None,duration=None,state='gap',onset_observed=start_observed));start=None
                prev=None
            if v==0:
                if start is None:start=t;start_observed=prev is not None
            elif v==1:
                if start is not None:out.append(dict(endpoint=r['labels'].get('instance'),start=start,end=t,duration=t-start if start_observed else None,state='recovered',onset_observed=start_observed));start=None
            else:
                if start is not None:out.append(dict(endpoint=r['labels'].get('instance'),start=start,end=None,duration=None,state='gap',onset_observed=start_observed));start=None
                prev=None;continue
            prev=t
        if start is not None:out.append(dict(endpoint=r['labels'].get('instance'),start=start,end=None,duration=None,state='open_at_last_sample',onset_observed=start_observed))
    return sorted(out,key=lambda x:x['start'],reverse=True)[:150]

def collect(query):
    global CACHE
    with LOCK:
        now=time.time()
        if CACHE and now-CACHE['generated_at']<20:return CACHE
        result=dict(generated_at=int(now),data={},errors={})
        def projected(path,fn):return [fn(x) for x in kget(path)]
        jobs={'nodes':lambda:projected('/api/v1/nodes?limit=150',project_node),'node_metrics':lambda:projected('/apis/metrics.k8s.io/v1beta1/nodes',project_metrics),'tls':tls_info,'evidence':evidence,'incidents':lambda:outages(query('probe_success{job="phoenix-probe"}','1h',int(now)))}
        import ultimate
        jobs['ultimate']=ultimate.collect
        for ns in NS:
            for key,route,fn in [('pods',f'/api/v1/namespaces/{ns}/pods?limit=150',project_pod),('deployments',f'/apis/apps/v1/namespaces/{ns}/deployments?limit=150',project_deploy),('pvc',f'/api/v1/namespaces/{ns}/persistentvolumeclaims?limit=150',project_pvc),('pod_metrics',f'/apis/metrics.k8s.io/v1beta1/namespaces/{ns}/pods',project_metrics)]:
                jobs[ns+'/'+key]=lambda route=route,fn=fn:projected(route,fn)
        with ThreadPoolExecutor(max_workers=5) as pool:
            tasks={k:pool.submit(v) for k,v in jobs.items()}
            for k,f in tasks.items():
                try:result['data'][k]=f.result()
                except Exception:result['errors'][k]='Source indisponible ou non autorisee'
        CACHE=result;return result
