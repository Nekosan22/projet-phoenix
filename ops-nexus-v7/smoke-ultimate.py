import json,ssl,re,subprocess,urllib.request
base='https://nexus.phoenix.lab:8443';ctx=ssl.create_default_context(cafile='/root/phoenix-p1/nexus-v6/gateway/tls/ca.crt')
logs=subprocess.check_output(['journalctl','-u','phoenix-nexus','--no-pager','-o','cat'],text=True)
tokens=re.findall(r'Jeton éphémère à saisir dans Live Command : (\S+)',logs);assert tokens,'Agent token unavailable'
def get(path):
    with urllib.request.urlopen(urllib.request.Request(base+path,headers={'Authorization':'Bearer '+tokens[-1]}),context=ctx,timeout=44) as r:return r.read()
js=get('/nexus7.js');assert all(x in js for x in (b'20 \xc2\xb7 Ultimate Brief',b'GitHub Live',b'Chaos Lab',b'Digital Twin'))
d=json.loads(get('/nexus-v7/advanced'))['data']['ultimate'];assert d['evidence'] and isinstance(d['rules'],list) and d['alertmanagers'] is not None
assert d['evidence']['repo']=='gab93800f-old/projet-phoenix'
print('ULTIMATE SMOKE OK: protected snapshot, GitHub evidence collector, Prometheus rules and delivery discovery')
print('Optional GitHub source errors:',d['evidence']['errors'])
print('Alert rules:',len(d['rules']),'Alertmanagers:',d['alertmanagers']['active'])
