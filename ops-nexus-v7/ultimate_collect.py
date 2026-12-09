#!/usr/bin/env python3
"""Read-only GitHub metadata + explicitly imported, sanitized evidence. Never publish credentials or raw reports."""
import json, os, time, tempfile, re, hashlib, stat, sys, io, zipfile
from urllib.parse import urlsplit
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError
ROOT=Path('/etc/phoenix-nexus-v7')
STATE=Path('/var/lib/phoenix-nexus-ultimate')
REPO='gab93800f-old/projet-phoenix'
API='https://api.github.com/repos/'+REPO
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None

def load_json(path,limit=20_000_000):
    with path.open('rb') as f:raw=f.read(limit+1)
    if len(raw)>limit:raise ValueError('size')
    return json.loads(raw)
def write_json(path,d,mode=0o640):
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.tmp.')
    try:
        os.fchmod(fd,mode)
        os.fchown(fd,0,path.parent.stat().st_gid)
        with os.fdopen(fd,'w') as f:json.dump(d,f,allow_nan=False)
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def txt(v,n=120):return str(v or '')[:n]
def sha(v):
    if not re.fullmatch('[a-f0-9]{40}',v):raise ValueError('SHA Git complet requis')
    return v

def ghget(route,token):
    h={'Accept':'application/vnd.github+json','User-Agent':'PhoenixOps-Nexus-Ultimate','X-GitHub-Api-Version':'2022-11-28'}
    if token:h['Authorization']='Bearer '+token
    with build_opener(ProxyHandler({}),NoRedirect()).open(Request(API+route,headers=h),timeout=7) as r:
        raw=r.read(3_000_001)
    if len(raw)>3_000_000:raise ValueError('limit')
    return json.loads(raw)
def project_run(x):
    return dict(id=int(x['id']),number=x.get('run_number'),attempt=x.get('run_attempt'),name=txt(x.get('name')),branch=txt(x.get('head_branch')),sha=txt(x.get('head_sha'),40),status=txt(x.get('status')),conclusion=txt(x.get('conclusion')),event=txt(x.get('event')),created=txt(x.get('created_at')),updated=txt(x.get('updated_at')))
def project_artifact(x):
    return dict(id=int(x['id']),name=txt(x.get('name')),size=x.get('size_in_bytes'),expired=bool(x.get('expired')),created=txt(x.get('created_at')),expires=txt(x.get('expires_at')),run_id=(x.get('workflow_run') or {}).get('id'))
def archive_reports(raw,artifact):
    if len(raw)>20_000_000:raise ValueError('archive limit')
    if artifact.get('digest') and artifact['digest']!='sha256:'+hashlib.sha256(raw).hexdigest():raise ValueError('artifact digest mismatch')
    run=artifact['workflow_run'];commit=sha(run['head_sha']);kind='trivy' if artifact['name']=='trivy-reports' else 'gitleaks'
    expected={'api.json','web.json','reports/api.json','reports/web.json'} if kind=='trivy' else {'gitleaks.json'}
    result=[]
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        info=[x for x in z.infolist() if x.filename in expected]
        if not info or len(info)>2 or len({Path(x.filename).name for x in info})!=len(info):raise ValueError('report entries')
        if sum(x.file_size for x in info)>16_000_000 or len(z.infolist())>100:raise ValueError('decompression limit')
        for entry in info:
            with z.open(entry) as f:data=f.read(8_000_001)
            if len(data)>8_000_000:raise ValueError('report limit')
            d=report(kind,json.loads(data));d.update(kind=kind,sha=commit,imported_at=int(time.time()),sha256=hashlib.sha256(data).hexdigest(),source='GitHub Actions artifact',artifact_id=artifact['id'],run_id=run['id'],file=Path(entry.filename).name)
            result.append(d)
    return result

def download_artifact(artifact,token):
    if not token:raise ValueError('Read token required for download')
    ident=int(artifact['id']);op=build_opener(ProxyHandler({}),NoRedirect())
    h={'Accept':'application/vnd.github+json','User-Agent':'PhoenixOps-Nexus-Ultimate','X-GitHub-Api-Version':'2022-11-28','Authorization':'Bearer '+token}
    try:
        with op.open(Request(API+f'/actions/artifacts/{ident}/zip',headers=h),timeout=7):raise ValueError('Expected GitHub redirect')
    except HTTPError as e:
        if e.code!=302:raise
        location=e.headers.get('Location','');e.close()
    u=urlsplit(location);host=u.hostname or ''
    if u.scheme!='https' or u.username or u.password or u.port not in (None,443) or not any(host.endswith(x) for x in ('.blob.core.windows.net','.actions.githubusercontent.com','.githubusercontent.com')):raise ValueError('unexpected artifact host')
    # Never send Authorization to the signed storage URL. No archive extraction to disk.
    with op.open(Request(location,headers={'User-Agent':'PhoenixOps-Nexus-Ultimate'}),timeout=8) as r:raw=r.read(20_000_001)
    return archive_reports(raw,artifact)

def report(kind,d):
    if kind=='gitleaks':
        if not isinstance(d,list):raise ValueError('Gitleaks JSON array expected')
        return {'findings':len(d)}
    if kind=='trivy':
        if not isinstance(d,dict) or not isinstance(d.get('Results'),list) or not d['Results']:raise ValueError('Trivy JSON Results expected')
        counts={k:0 for k in ('CRITICAL','HIGH','MEDIUM','LOW','UNKNOWN')}
        for r in d['Results']:
            for v in r.get('Vulnerabilities') or []:
                s=v.get('Severity','UNKNOWN');counts[s if s in counts else 'UNKNOWN']+=1
        return {'counts':counts,'targets':len(d['Results']),'artifact':txt(d.get('ArtifactName'),240)}
    raise ValueError('Unknown report type')
def import_report(kind,commit,path):
    commit=sha(commit); p=Path(path)
    with p.open('rb') as f:raw=f.read(20_000_001)
    if len(raw)>20_000_000:raise ValueError('Report too large')
    d=report(kind,json.loads(raw));d.update(kind=kind,sha=commit,imported_at=int(time.time()),sha256=hashlib.sha256(raw).hexdigest(),source='manual report import; commit association declared by operator')
    dst=STATE/'imports';dst.mkdir(mode=0o750,exist_ok=True);os.chown(dst,0,STATE.stat().st_gid)
    write_json(dst/(kind+'-'+d['sha256']+'.json'),d)
    print('Imported',kind,commit[:8], 'without raw report contents')
def import_restore(result,duration,path):
    if result not in ('success','failure'):raise ValueError('result: success or failure')
    seconds=float(duration)
    if not 0<=seconds<=86400:raise ValueError('duration seconds outside range')
    p=Path(path)
    with p.open('rb') as f:raw=f.read(20_000_001)
    if not raw or len(raw)>20_000_000:raise ValueError('proof size')
    write_json(STATE/'restore.json',dict(result=result,duration=seconds,sha256=hashlib.sha256(raw).hexdigest(),imported_at=int(time.time()),source='operator attestation; underlying log not exported'))
    print('Restore attestation imported (not independently validated)')
def collect():
    now=int(time.time());out={'generated_at':now,'repo':REPO,'errors':{},'runs':None,'artifacts':None,'reports':[],'chaos':None,'restore':None}
    token_path=ROOT/'github-read.token';token=''
    if token_path.exists():
        if token_path.is_symlink() or token_path.stat().st_uid!=0 or stat.S_IMODE(token_path.stat().st_mode)&0o077:raise ValueError('GitHub token permissions')
        token=token_path.read_text().strip()
    artifacts_raw=[]
    for key,route,project in [('runs','/actions/runs?per_page=20',project_run),('artifacts','/actions/artifacts?per_page=50',project_artifact)]:
        try:
            d=ghget(route,token);out[key]=[project(x) for x in d['workflow_runs' if key=='runs' else key]]
            if key=='artifacts':artifacts_raw=d['artifacts']
        except HTTPError as e:out['errors'][key]='GitHub HTTP '+str(e.code)+' (repository visibility, token scope or rate limit)'
        except Exception:out['errors'][key]='GitHub unavailable'
    # Only the two latest known report artifacts for completed main-branch runs in this repository.
    auto=STATE/'auto';auto.mkdir(mode=0o750,exist_ok=True);os.chown(auto,0,STATE.stat().st_gid)
    if token:
        eligible=[]
        known={x['id']:x for x in out['runs'] or [] if x['branch']=='main' and x['status']=='completed'}
        for x in artifacts_raw:
            w=x.get('workflow_run') or {};r=known.get(w.get('id'))
            if x.get('name') not in ('gitleaks-report','trivy-reports') or x.get('expired') or not r or r['sha']!=w.get('head_sha') or w.get('head_repository_id')!=w.get('repository_id') or not w.get('repository_id') or not 0<x.get('size_in_bytes',0)<=20_000_000:continue
            eligible.append(x)
        seen=set();downloads=0
        for x in sorted(eligible,key=lambda a:a.get('created_at',''),reverse=True):
            if x['name'] in seen:continue
            seen.add(x['name']);dst=auto/(str(int(x['id']))+'.json')
            if not dst.exists() and downloads<2:
                downloads+=1
                try:write_json(dst,download_artifact(x,token))
                except Exception:out['errors']['artifact_'+x['name']]='Download or parsing unavailable; manual import possible'
    else:out['errors']['artifact_download']='No read-only GitHub token configured; manual import available'
    for p in sorted(auto.glob('*.json'),key=lambda p:p.stat().st_mtime,reverse=True)[:10]:
        try:out['reports'].extend(load_json(p,100_000))
        except Exception:out['errors']['reports']='An automatic import could not be read'
    for p in sorted((STATE/'imports').glob('*.json'),key=lambda p:p.stat().st_mtime,reverse=True)[:30]:
        try:out['reports'].append(load_json(p,100_000))
        except Exception:out['errors']['reports']='An import could not be read'
    for key in ('chaos','restore'):
        p=STATE/(key+'.json')
        if p.is_file():
            try:out[key]=load_json(p,100_000)
            except Exception:out['errors'][key]='Evidence unavailable'
    write_json(STATE/'snapshot.json',out)
    print('Ultimate evidence refreshed; unavailable sources:',','.join(out['errors']) or 'none')
if __name__=='__main__':
    if len(sys.argv)==5 and sys.argv[1]=='import-report':import_report(*sys.argv[2:])
    elif len(sys.argv)==5 and sys.argv[1]=='import-restore':import_restore(*sys.argv[2:])
    elif len(sys.argv)==1:collect()
    else:raise SystemExit('Usage: ultimate_collect.py [import-report trivy|gitleaks COMMIT REPORT.json | import-restore success|failure SECONDS LOG]')
