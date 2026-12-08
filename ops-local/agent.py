#!/usr/bin/env python3
"""Local, opt-in Kubernetes lab connector. No remote shell or arbitrary commands."""
import argparse, datetime, hmac, json, os, re, secrets, shutil, subprocess, threading, time, sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from alerting import Engine, TARGETS, Channels, load_channel_config

NS = 'phoenix-staging'
ORIGINS = {'http://localhost:8080', 'http://127.0.0.1:8080'}
HOSTS = {'localhost:8765', '127.0.0.1:8765'}
LOCK = threading.Lock()
LAST_RESTART = 0.0
MAX_OUTPUT = 22000

def clean(text):
    # Best-effort filtering only. Never return credentials, env dumps, or secrets intentionally.
    text = re.sub(r'(?i)\bBearer\s+[^\s,;]+', 'Bearer [REDACTED]', text)
    text = re.sub(r'(?i)(\b(?:password|passwd|token|secret|authorization|api[_-]?key)\b[\s"\']*[:=][\s"\']*)[^\s,;"\']+', r'\1[REDACTED]', text)
    text = re.sub(r'(?i)([a-z][a-z0-9+.-]*://)[^\s/@:]+:[^\s/@]+@', r'\1[REDACTED]@', text)
    text = re.sub(r'\b(?:ghp_|github_pat_|glpat-)[A-Za-z0-9_-]+', '[REDACTED]', text)
    return text[:MAX_OUTPUT] + ('\n[sortie tronquée]' if len(text)>MAX_OUTPUT else '')

def commands(action):
    if action=='topology': return ['get','pods','-o','jsonpath={range .items[*]}{.metadata.name}{"\\t"}{.spec.nodeName}{"\\t"}{.status.phase}{"\\t"}{range .status.containerStatuses[*]}{.ready}{","}{end}{"\\t"}{range .status.containerStatuses[*]}{.restartCount}{","}{end}{"\\n"}{end}']
    if action=='services': return ['get','services','-o','custom-columns=NAME:.metadata.name,TYPE:.spec.type,PORT:.spec.ports[*].port']
    if action=='status': return ['get','pods','-o','wide']
    if action=='events': return ['get','events','--sort-by=.lastTimestamp']
    if action=='logs': return ['logs','deployment/api','--tail=80','--limit-bytes=20000','--timestamps=true']
    if action=='rollout': return ['get','deployment','api','-o','custom-columns=NAME:.metadata.name,DESIRED:.spec.replicas,UPDATED:.status.updatedReplicas,READY:.status.readyReplicas,AVAILABLE:.status.availableReplicas,GENERATION:.metadata.generation,OBSERVED:.status.observedGeneration']
    if action=='restart':
        stamp=datetime.datetime.now(datetime.timezone.utc).isoformat()
        patch={'spec':{'template':{'metadata':{'annotations':{'kubectl.kubernetes.io/restartedAt':stamp}}}}}
        return ['patch','deployment','api','--type=merge','-p',json.dumps(patch)]
    raise ValueError('unsupported action')

def run(action, cfg):
    argv=[cfg.kubectl,'--kubeconfig',cfg.kubeconfig,'--context',cfg.context,'--namespace',NS,'--request-timeout=12s',*commands(action)]
    try:
        proc=subprocess.run(argv,capture_output=True,text=True,errors='replace',timeout=18,check=False)
        output=clean(proc.stdout+'\n'+proc.stderr).strip('\r\n')
        return proc.returncode,output or '(aucune sortie)'
    except subprocess.TimeoutExpired:
        return 124,'Délai dépassé. L’état d’une action d’écriture doit être vérifié avant tout nouvel essai.'
    except OSError:
        return 1,'Impossible de lancer kubectl.'

def alert_cluster(cfg):
    # Only allowed read actions; no Kubernetes writes from the collector.
    code,out=run('topology',cfg)
    if code:return {'ok':False,'pods_ok':None,'rollout_ok':None}
    rows=[line.split('\t') for line in out.splitlines() if '\t' in line]
    if any(len(r)<4 for r in rows):return {'ok':False,'pods_ok':None,'rollout_ok':None}
    active=[r for r in rows if r[2]!='Succeeded']
    ready=bool(active) and all(r[2]=='Running' and bool(r[3].strip(',')) and all(x=='true' for x in r[3].split(',') if x) for r in active)
    code,out=run('rollout',cfg)
    rollout=None
    if not code:
        lines=out.splitlines()
        try:
            name,desired,updated,ready_count,available,generation,observed=lines[1].split()
            rollout=(int(desired)>0 and int(updated)==int(desired) and int(ready_count)==int(desired) and int(available)==int(desired) and int(observed)>=int(generation))
        except (ValueError,IndexError):rollout=False
    return {'ok':not code,'pods_ok':ready,'rollout_ok':rollout}

def stamp(): return datetime.datetime.now(datetime.timezone.utc).isoformat()

def database(cfg):
    path=getattr(cfg,'audit_db',None)
    if not path: raise ValueError('Stockage local non configuré')
    conn=sqlite3.connect(path,timeout=5)
    conn.row_factory=sqlite3.Row
    conn.execute('CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, action TEXT NOT NULL, code INTEGER NOT NULL)')
    conn.execute('CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, ticket INTEGER NOT NULL, severity TEXT NOT NULL, owner TEXT NOT NULL, note TEXT NOT NULL)')
    return conn

def audit(cfg,action,code):
    if not getattr(cfg,'audit_db',None): return
    with database(cfg) as db:
        db.execute('INSERT INTO audit(ts,action,code) VALUES(?,?,?)',(stamp(),action,code))

def records(cfg,table):
    if table not in {'audit','notes'}: raise ValueError('table')
    with database(cfg) as db:
        return [dict(row) for row in db.execute(f'SELECT * FROM {table} ORDER BY id DESC LIMIT 200')]

def save_note(cfg,data):
    if not isinstance(data,dict) or set(data)!={'ticket','severity','owner','note'}: raise ValueError('Champs invalides')
    ticket=data['ticket']; sev=data['severity']; owner=data['owner']; note=data['note']
    if type(ticket) is not int or not 1<=ticket<=9007199254740991 or sev not in ('P1','P2','P3','P4') or not isinstance(owner,str) or not isinstance(note,str) or len(owner)>80 or not 1<=len(note.strip())<=1000: raise ValueError('Valeurs invalides')
    with database(cfg) as db:
        db.execute('INSERT INTO notes(ts,ticket,severity,owner,note) VALUES(?,?,?,?,?)',(stamp(),ticket,sev,clean(owner.strip()),clean(note.strip())))
        db.execute('INSERT INTO audit(ts,action,code) VALUES(?,?,?)',(stamp(),'war-room-note',0))

def handler(cfg, token):
    class Handler(BaseHTTPRequestHandler):
        server_version='PhoenixLocal'; sys_version=''
        def log_message(self,*args): pass
        def reply(self,status,data):
            raw=json.dumps(data,ensure_ascii=False).encode(); self.send_response(status)
            if self.headers.get('Origin') in ORIGINS:
                self.send_header('Access-Control-Allow-Origin',self.headers['Origin']); self.send_header('Vary','Origin')
            self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
        def local(self): return self.headers.get('Host') in HOSTS and self.headers.get('Origin') in ORIGINS
        def do_OPTIONS(self):
            if not self.local(): return self.reply(403,{'detail':'Origine refusée'})
            self.send_response(204);self.send_header('Access-Control-Allow-Origin',self.headers['Origin']);self.send_header('Vary','Origin');self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS');self.send_header('Access-Control-Allow-Headers','Authorization, Content-Type');self.send_header('Content-Length','0');self.end_headers()
        def do_GET(self): self.dispatch(False)
        def do_POST(self): self.dispatch(True)
        def dispatch(self,write):
            global LAST_RESTART
            if not self.local(): return self.reply(403,{'detail':'Origine refusée'})
            auth=self.headers.get('Authorization','')
            if not hmac.compare_digest(auth.encode(),('Bearer '+token).encode()):return self.reply(401,{'detail':'Jeton invalide'})
            action=urlsplit(self.path).path.removeprefix('/v1/')
            if action.startswith('alert-') and self.path.startswith('/v1/'):
                engine=getattr(cfg,'alert_engine',None)
                if not engine:return self.reply(503,{'detail':'Moteur alerting non configuré'})
                try:
                    if not write and action=='alert-state':
                        period=parse_qs(urlsplit(self.path).query).get('period',['1h'])[0]
                        return self.reply(200,engine.snapshot(period))
                    if write and action in {'alert-config','alert-maintenance','alert-test','alert-ack','alert-mute','alert-unmute'}:
                        length=int(self.headers.get('Content-Length','0'))
                        if not 0<length<=8192:raise ValueError('Taille invalide')
                        return self.reply(200,engine.action(action,json.loads(self.rfile.read(length))))
                    return self.reply(404,{'detail':'Action non autorisée'})
                except (ValueError,TypeError):return self.reply(400,{'detail':'Paramètres invalides ou action temporairement indisponible'})
                except sqlite3.Error:return self.reply(503,{'detail':'Stockage alerting indisponible'})
            allowed={'restart','note'} if write else {'info','status','events','logs','rollout','topology','services','audit','notes'}
            if not self.path.startswith('/v1/') or action not in allowed:return self.reply(404,{'detail':'Action non autorisée'})
            if action=='info':return self.reply(200,{'allow_restart':cfg.allow_restart,'cluster_enabled':not getattr(cfg,'local_only',False),'persistent':bool(getattr(cfg,'audit_db',None)),'output':('Connecteur local actif · stockage SQLite, sans Kubernetes\n' if getattr(cfg,'local_only',False) else f'Connecteur local actif · namespace {NS}\nContexte : {cfg.context}\nMode : ')+('lecture + redémarrage API' if cfg.allow_restart else 'lecture seule')+('' if getattr(cfg,'local_only',False) else '\nLa connectivité au cluster reste à vérifier avec État des pods.')})
            if action in {'audit','notes','note'}:
                if not getattr(cfg,'audit_db',None): return self.reply(503,{'detail':'Stockage local indisponible'})
                try:
                    if action=='note':
                        length=int(self.headers.get('Content-Length','0'))
                        if not 0<length<=8192: raise ValueError('Taille invalide')
                        save_note(cfg,json.loads(self.rfile.read(length)))
                        return self.reply(201,{'output':'Note enregistrée'})
                    return self.reply(200,{'records':records(cfg,action)})
                except (ValueError,TypeError): return self.reply(400,{'detail':'Données invalides'})
                except sqlite3.Error: return self.reply(503,{'detail':'Stockage local indisponible'})
            if getattr(cfg,'local_only',False): return self.reply(403,{'detail':'Mode local sans accès Kubernetes'})
            if write:
                if not cfg.allow_restart:return self.reply(403,{'detail':'Redémarrage désactivé côté agent'})
                try:
                    length=int(self.headers.get('Content-Length','0'))
                    if not 0<length<=512:raise ValueError()
                    if json.loads(self.rfile.read(length))!={'confirm':'phoenix-staging/api'}:raise ValueError()
                except (ValueError,TypeError):return self.reply(400,{'detail':'Confirmation explicite requise'})
            if not LOCK.acquire(blocking=False):return self.reply(429,{'detail':'Une opération est déjà en cours'})
            try:
                if write:
                    if LAST_RESTART and time.monotonic()-LAST_RESTART<60:return self.reply(429,{'detail':'Attendre 60 secondes entre deux tentatives de redémarrage'})
                    LAST_RESTART=time.monotonic()
                if write:
                    try: audit(cfg,'restart-requested',-1)
                    except sqlite3.Error: return self.reply(503,{'detail':'Audit indisponible : intervention refusée'})
                code,out=run(action,cfg)
                try: audit(cfg,action,code)
                except sqlite3.Error:
                    return self.reply(502,{'detail':'Action exécutée mais audit indisponible. Vérifier le résultat avant de réessayer.'})
                print(f'{datetime.datetime.now(datetime.timezone.utc).isoformat()} action={action} namespace={NS} result={code}',flush=True)
                return self.reply(200 if code==0 else 502,{'output':out,'detail':out if code else '', 'exit_code':code})
            finally:LOCK.release()
    return Handler

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--kubeconfig');p.add_argument('--context',default='phoenix-nexus');p.add_argument('--local-only',action='store_true');p.add_argument('--audit-db',default='~/.local/state/phoenix-nexus/nexus.sqlite3');p.add_argument('--allow-restart',action='store_true');p.add_argument('--notification-config',help='Fichier privé key=value, chmod 600');p.add_argument('--monitor-url',choices=TARGETS,default='http://localhost:8080');p.add_argument('--monitor-interval',type=int,choices=range(5,301),default=15,metavar='5..300');cfg=p.parse_args()
    os.umask(0o077)
    cfg.audit_db=str(Path(cfg.audit_db).expanduser().resolve())
    Path(cfg.audit_db).parent.mkdir(parents=True,exist_ok=True)
    if Path(cfg.audit_db).exists() and os.stat(cfg.audit_db).st_mode & 0o077:p.error('chmod 600 sur la base audit')
    with database(cfg): pass
    if cfg.local_only:
        if cfg.allow_restart: p.error('Redémarrage incompatible avec --local-only')
    else:
        if not cfg.kubeconfig:p.error('--kubeconfig dédié requis, ou --local-only')
        cfg.kubeconfig=str(Path(cfg.kubeconfig).expanduser().resolve());cfg.kubectl=shutil.which('kubectl')
        if not cfg.kubectl or not os.path.isfile(cfg.kubeconfig):p.error('kubectl et un kubeconfig de recette dédié sont requis')
        if os.stat(cfg.kubeconfig).st_mode & 0o077:p.error('chmod 600 sur le kubeconfig dédié avant utilisation')
    token=secrets.token_urlsafe(32)
    server=ThreadingHTTPServer(('127.0.0.1',8765),handler(cfg,token));server.timeout=2
    try:
        channels=Channels(load_channel_config(cfg.notification_config)) if cfg.notification_config else Channels()
        cfg.alert_engine=Engine(cfg.audit_db,cfg.monitor_url,cfg.monitor_interval,channels=channels,cluster_probe=(lambda:alert_cluster(cfg)) if not cfg.local_only and cfg.monitor_url=='http://staging.phoenix.lab' else None)
    except (ValueError,OSError,sqlite3.Error):server.server_close();p.error('Configuration alerting invalide : vérifier les variables Discord/SMTP et la base locale')
    cfg.alert_engine.start()
    print(f'Alerting actif : {cfg.monitor_url} | intervalle {cfg.monitor_interval}s | canaux {cfg.alert_engine.channels.names()}',flush=True)
    print(f'Agent local : http://localhost:8765 | {NS} | restart={cfg.allow_restart}\nJeton éphémère à saisir dans Live Command : {token}\nCtrl+C pour arrêter. Ne partagez pas ce jeton.',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:cfg.alert_engine.close();server.server_close()
if __name__=='__main__':main()
