import ssl,subprocess,re,json,urllib.request,urllib.error
base='https://nexus.phoenix.lab:8443'
ctx=ssl.create_default_context(cafile='/root/phoenix-p1/nexus-v6/gateway/tls/ca.crt')
logs=subprocess.check_output(['journalctl','-u','phoenix-nexus','--no-pager','-o','cat'],text=True)
tokens=re.findall(r'Jeton éphémère à saisir dans Live Command : (\S+)',logs)
if not tokens:raise SystemExit('Nexus session unavailable')

def check(path,code,auth=False,method='GET',invalid=False):
    h={'Authorization':'Bearer '+('invalid' if invalid else tokens[-1])} if auth else {}
    try:
        with urllib.request.urlopen(urllib.request.Request(base+path,headers=h,method=method),context=ctx,timeout=44) as r:status=r.status;data=r.read()
    except urllib.error.HTTPError as e:status=e.code;data=b''
    print(f'{method} {path}: HTTP {status}',flush=True)
    if status!=code:raise SystemExit('HTTP check failed')
    return data

assert b'Enterprise intelligence' in check('/nexus7.js',200)
check('/nexus-v7/advanced',401)
check('/nexus-v7/advanced',401,True,invalid=True)
check('/nexus-v7/advanced',403,True,method='POST')
check('/nexus-v7/advanced?query=up',400,True)
d=json.loads(check('/nexus-v7/advanced',200,True));data=d['data'];err=d['errors']
required=['nodes','tls','evidence','incidents']+[f'{e}/{k}' for e in ('phoenix-staging','phoenix-prod') for k in ('pods','deployments','pvc')]
for k in required:
    if k not in data:raise SystemExit('Mandatory source missing: '+k)
assert data['nodes'] and data['tls']['verified'] and data['evidence']['generated_at']
for e in ('phoenix-staging','phoenix-prod'):
    assert data[e+'/pods'] and data[e+'/deployments'] and data[e+'/pvc'],e
print('ENTERPRISE SMOKE OK: Kubernetes inventory, TLS, evidence, incident data and access controls')
print('Optional source errors:', ', '.join(err) or 'none')
print('Nodes:',len(data['nodes']),'Pods:',sum(len(data[e+'/pods']) for e in ('phoenix-staging','phoenix-prod')))
