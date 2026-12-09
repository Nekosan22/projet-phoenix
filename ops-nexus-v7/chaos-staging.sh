#!/usr/bin/env bash
set -Eeuo pipefail
[[ $# == 0 || ( $# == 1 && $1 == --execute ) ]] || exit 2
[[ $EUID == 0 ]] || exit 1
# No target or namespace supplied by caller; only this exact staging Deployment.
python3 - "$@" <<'PY'
import json,subprocess,urllib.request,time,sys,os
from pathlib import Path
ns='phoenix-staging';base='http://staging.phoenix.lab';state=Path('/var/lib/phoenix-nexus-ultimate')
def k(*args):return subprocess.check_output(['kubectl','--request-timeout=8s','-n',ns,*args],text=True,timeout=12)
def pods():
    d=json.loads(k('get','pods','-l','app=api','-o','json'))['items']
    return [p for p in d if not p['metadata'].get('deletionTimestamp') and any(c['type']=='Ready' and c['status']=='True' for c in p['status'].get('conditions',[]))]
def deployment():return json.loads(k('get','deployment','api','-o','json'))
def req(path):
    with urllib.request.urlopen(base+path,timeout=3) as r:return r.read(100000)
def healthy():
    try:return json.loads(req('/readyz')).get('status')=='ready'
    except Exception:return False
p=pods();d=deployment();s=d['status'];spec=d['spec'];rv=d['metadata']['generation']
assert len(p)==2 and len({x['spec']['nodeName'] for x in p})==2,'Require two Ready API pods on distinct nodes'
rs=json.loads(k('get','replicasets','-l','app=api','-o','json'))['items']
owned={x['metadata']['uid'] for x in rs if any(o.get('controller') and o.get('kind')=='Deployment' and o.get('uid')==d['metadata']['uid'] for o in x['metadata'].get('ownerReferences',[]))}
assert all(any(o.get('controller') and o.get('kind')=='ReplicaSet' and o.get('uid') in owned for o in x['metadata'].get('ownerReferences',[])) for x in p),'Pods not owned by staging API Deployment'
assert spec['replicas']==s.get('readyReplicas')==s.get('updatedReplicas')==2 and s.get('observedGeneration')==rv,'Deployment not stable'
assert healthy(),'Readiness failed';version=json.loads(req('/api/version'))['version']
for endpoint in ('/','/healthz','/api/tickets'):req(endpoint)
name=p[0]['metadata']['name'];uid=p[0]['metadata']['uid'];old={x['metadata']['uid'] for x in p}
assert name.startswith('api-')
print('STAGING preflight OK:',name,'on',p[0]['spec']['nodeName'],flush=True)
if '--execute' not in sys.argv:sys.exit(0)
# Exercise requires explicit operator opt-in; abort on any deployment change.
assert state.is_dir() and Path('/opt/phoenix-nexus-v7/ultimate_collect.py').is_file(),'Install Ultimate first'
assert deployment()['metadata']['generation']==rv
start=time.monotonic();failed=0;checks=0;result='timeout';finished=None
try:
    k('delete','pod',name,'--wait=false')
    while time.monotonic()-start<180:
        checks+=1
        if not healthy():failed+=1
        try:
            if deployment()['metadata']['generation']!=rv:result='concurrent_deployment';break
            fresh=pods();new={x['metadata']['uid'] for x in fresh}
            if len(fresh)==2 and uid not in new and new-old and healthy() and json.loads(req('/api/version'))['version']==version:result='recovered';break
        except Exception:pass
        time.sleep(2)
except Exception:result='exercise_error'
finally:
    finished=int(time.time());proof=dict(pod=name,namespace=ns,sha=version,result=result,duration=round(time.monotonic()-start,2),failed_checks=failed,checks=checks,finished_at=finished)
    sys.path.insert(0,str(Path('/opt/phoenix-nexus-v7')))
    from ultimate_collect import write_json
    write_json(state/'chaos.json',proof);print(json.dumps(proof,indent=2))
if result!='recovered':raise SystemExit(1)
PY
systemctl start nexus-v7-ultimate-collect.service
