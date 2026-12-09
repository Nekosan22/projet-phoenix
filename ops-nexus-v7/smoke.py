#!/usr/bin/env python3
import json,ssl,re,subprocess,urllib.request,urllib.error,sys
base='https://nexus.phoenix.lab:8443'
ctx=ssl.create_default_context(cafile='/root/phoenix-p1/nexus-v6/gateway/tls/ca.crt')
logs=subprocess.check_output(['journalctl','-u','phoenix-nexus','--no-pager','-o','cat'],text=True)
tokens=re.findall(r'Jeton éphémère à saisir dans Live Command : (\S+)',logs)
if not tokens: raise SystemExit('Nexus token unavailable in journal')
token=tokens[-1]
def check(path,expected,auth=False,method='GET',decode=False):
    req=urllib.request.Request(base+path,headers={'Authorization':'Bearer '+token} if auth else {},method=method)
    try:
        with urllib.request.urlopen(req,context=ctx,timeout=44) as r:
            code=r.status; data=r.read()
    except urllib.error.HTTPError as e:code=e.code;data=b''
    print(f'{method} {path}: HTTP {code}',flush=True)
    if code!=expected: raise SystemExit('Smoke failure')
    return json.loads(data) if decode else data
assert b'nexus7.js' in check('/',200)
check('/readyz',200);check('/nexus7.js',200);check('/nexus7.css',200)
check('/nexus-agent/v1/info',401)
check('/nexus-v7/snapshot',401)
check('/nexus-v7/snapshot',403,method='POST')
check('/nexus-v7/query',403)
check('/nexus-v7/snapshot?query=up',400,True)
snap=check('/nexus-v7/snapshot',200,True,decode=True)
if snap['errors']: raise SystemExit('Snapshot query errors: '+','.join(snap['errors']))
for ns in ['phoenix-staging','phoenix-prod']:
    rows=[r for r in snap['series']['pods'] if r['labels']['namespace']==ns]
    if len(rows)!=2 or not all(r['value']==1 for r in rows):raise SystemExit('API replicas not healthy: '+ns)
    if not snap['versions'].get(ns):raise SystemExit('Version unavailable: '+ns)
if len(snap['series']['probes'])!=10 or not all(r['value']==1 for r in snap['series']['probes']):raise SystemExit('HTTP probes not healthy')
if snap['versions']['phoenix-staging']!=snap['versions']['phoenix-prod']: raise SystemExit('Environment versions differ')
history=check('/nexus-v7/history?window=15m',200,True,decode=True)
if history['errors'] or not history['series'].get('cpu'): raise SystemExit('History unavailable')
print('NEXUS V7 SMOKE OK: 4 API replicas, 10 probes, history, auth and matched releases')
