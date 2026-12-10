#!/usr/bin/env python3
"""Infinity: independent incident store, individual sessions, read-only telemetry."""
import argparse, datetime, hashlib, hmac, json, os, re, secrets, sqlite3, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.parse import urlencode, urlsplit
from contextlib import contextmanager
DB=Path(os.environ.get('NEXUS8_DB','/var/lib/nexus-v8/infinity.sqlite3'))
ORIGIN='https://nexus.phoenix.lab:8443'
ROLES={'reader','operator','admin'}
STATES=('Open','Investigating','Mitigated','Resolved')
ENVS=('phoenix-staging','phoenix-prod','infrastructure')
VMS={'devops01':'192.168.100.20','master01':'192.168.100.10','worker01':'192.168.100.11','worker02':'192.168.100.12'}
class Error(Exception):
 def __init__(self,status,message): self.status=status;self.message=message
class NoRedirect(HTTPRedirectHandler):
 def redirect_request(self,*a,**kw): return None
opener=build_opener(ProxyHandler({}),NoRedirect())
@contextmanager
def db():
 c=sqlite3.connect(DB,timeout=8);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON')
 try:
  with c:yield c
 finally:c.close()
def now():return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')
def init():
 DB.parent.mkdir(parents=True,exist_ok=True)
 with db() as c:
  c.executescript('''CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY,role TEXT NOT NULL,salt TEXT NOT NULL,digest TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,name TEXT REFERENCES users(name) ON DELETE CASCADE,expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS incidents(id INTEGER PRIMARY KEY,title TEXT NOT NULL,environment TEXT NOT NULL,severity TEXT NOT NULL,status TEXT NOT NULL,owner TEXT NOT NULL,created TEXT NOT NULL,updated TEXT NOT NULL,resolved TEXT,source TEXT NOT NULL DEFAULT '',version INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,incident INTEGER REFERENCES incidents(id),actor TEXT NOT NULL,action TEXT NOT NULL,detail TEXT NOT NULL,at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS approvals(id INTEGER PRIMARY KEY,incident INTEGER REFERENCES incidents(id),requester TEXT NOT NULL,action TEXT NOT NULL,status TEXT NOT NULL,reviewer TEXT,created TEXT NOT NULL,reviewed TEXT);
CREATE TABLE IF NOT EXISTS workspace(name TEXT PRIMARY KEY REFERENCES users(name),layout TEXT NOT NULL);
''')
 os.chmod(DB,0o600)
def pw_hash(p,s):return hashlib.scrypt(p.encode(),salt=bytes.fromhex(s),n=16384,r=8,p=1).hex()
def useradd(name,role,p):
 if not re.fullmatch(r'[A-Za-z0-9_.-]{2,40}',name) or role not in ROLES or not 12<=len(p)<=256:raise ValueError('Compte, role ou mot de passe invalide (12 caracteres minimum)')
 s=secrets.token_hex(16)
 with db() as c:
  c.execute('INSERT INTO users VALUES(?,?,?,?) ON CONFLICT(name) DO UPDATE SET role=excluded.role,salt=excluded.salt,digest=excluded.digest',(name,role,s,pw_hash(p,s)))
  c.execute('DELETE FROM sessions WHERE name=?',(name,))
  event(c,None,'local-admin','user-configured',name+' / '+role)
def event(c,i,u,a,d):c.execute('INSERT INTO events(incident,actor,action,detail,at) VALUES(?,?,?,?,?)',(i,u,a,d,now()))
def clean(x,n,required=True):
 if not isinstance(x,str) or len(x)>n or (required and not x.strip()):raise Error(400,'Champ invalide')
 return x.strip()
def enum(x,values):
 if x not in values:raise Error(400,'Valeur invalide')
 return x
def rows(c,q,args=()):return [dict(x) for x in c.execute(q,args)]
def incident(c,i):
 r=c.execute('SELECT * FROM incidents WHERE id=?',(i,)).fetchone()
 if not r:raise Error(404,'Incident introuvable')
 return dict(r)
def role(u,*allowed):
 if u['role'] not in allowed:raise Error(403,'Permission insuffisante')
def create(c,u,b):
 role(u,'operator','admin');title=clean(b.get('title'),160);env=enum(b.get('environment'),ENVS);sev=enum(b.get('severity'),('P1','P2','P3','P4'));owner=clean(b.get('owner',''),40,False);source=clean(b.get('source',''),200,False)
 if owner and not c.execute('SELECT 1 FROM users WHERE name=?',(owner,)).fetchone():raise Error(400,'Responsable inconnu')
 stamp=now();i=c.execute('INSERT INTO incidents(title,environment,severity,status,owner,created,updated,source) VALUES(?,?,?,?,?,?,?,?)',(title,env,sev,'Open',owner,stamp,stamp,source)).lastrowid
 event(c,i,u['name'],'created',title);return incident(c,i)
def update(c,u,i,b):
 role(u,'operator','admin');old=incident(c,i)
 if b.get('version')!=old['version']:raise Error(409,'Incident modifie : actualisez')
 status=enum(b.get('status',old['status']),STATES);sev=enum(b.get('severity',old['severity']),('P1','P2','P3','P4'));owner=clean(b.get('owner',old['owner']),40,False)
 if owner and not c.execute('SELECT 1 FROM users WHERE name=?',(owner,)).fetchone():raise Error(400,'Responsable inconnu')
 stamp=now();res=(old['resolved'] or stamp) if status=='Resolved' else None
 c.execute('UPDATE incidents SET status=?,severity=?,owner=?,updated=?,resolved=?,version=version+1 WHERE id=?',(status,sev,owner,stamp,res,i));event(c,i,u['name'],'updated',f"{old['status']} → {status}; {old['severity']} → {sev}; responsable: {owner or 'non affecte'}");return incident(c,i)
def get_json(url):
 with opener.open(url,timeout=4) as r:raw=r.read(1_000_001)
 if len(raw)>1_000_000:raise ValueError('limite')
 return json.loads(raw)
def prom(q):
 d=get_json('http://127.0.0.1:9090/api/v1/query?'+urlencode({'query':q}));return d['data']['result']
QUERIES={'cpu_pct':'100*(1-avg by(instance)(rate(node_cpu_seconds_total{job="phoenix-vm",mode="idle"}[5m])))','ram_pct':'100*(1-node_memory_MemAvailable_bytes{job="phoenix-vm"}/node_memory_MemTotal_bytes{job="phoenix-vm"})','disk_pct':'100*(1-node_filesystem_avail_bytes{job="phoenix-vm",mountpoint="/"}/node_filesystem_size_bytes{job="phoenix-vm",mountpoint="/"})','disk_forecast_24h':'predict_linear(node_filesystem_avail_bytes{job="phoenix-vm",mountpoint="/"}[6h],86400) and (count_over_time(node_filesystem_avail_bytes{job="phoenix-vm",mountpoint="/"}[6h])>=300)','vm_up':'up{job="phoenix-vm"}','api_p95':'1000*histogram_quantile(0.95,sum by(namespace,le)(rate(phoenix_http_request_duration_seconds_bucket{job="phoenix-api-pods"}[5m])))','rx_bytes_s':'sum by(instance)(rate(node_network_receive_bytes_total{job="phoenix-vm",device!="lo"}[5m]))','tx_bytes_s':'sum by(instance)(rate(node_network_transmit_bytes_total{job="phoenix-vm",device!="lo"}[5m]))','uptime_s':'time()-node_boot_time_seconds{job="phoenix-vm"}'}
cache_lock=threading.Lock();cached={};cached_at=0
def telemetry():
 global cached,cached_at
 with cache_lock:
  if time.monotonic()-cached_at<15:return cached
  out={'metrics':{},'errors':{},'alerts':None,'at':now()}
  for k,q in QUERIES.items():
   try:out['metrics'][k]=prom(q)
   except Exception:out['errors'][k]='Source indisponible'
  try:
   data=get_json('http://127.0.0.1:9093/api/v2/alerts');out['alerts']=[{'id':a.get('fingerprint',''),'name':a.get('labels',{}).get('alertname',''),'environment':a.get('labels',{}).get('namespace',''),'severity':a.get('labels',{}).get('severity',''),'state':a.get('status',{}).get('state',''),'starts':a.get('startsAt','')} for a in data[:100]]
  except Exception:out['errors']['alerts']='Alertmanager indisponible'
  cached=out;cached_at=time.monotonic();return out
attempts={};lock=threading.Lock()
def login(b):
 name=clean(b.get('name'),40);p=b.get('password')
 if not isinstance(p,str) or not 1<=len(p)<=256:raise Error(400,'Identifiants invalides')
 with lock:
  t=time.monotonic();global attempts;attempts={k:v for k,v in attempts.items() if t-v[0]<60};key=name.lower();a=attempts.get(key,(t,0));total=attempts.get('*',(t,0))
  if a[1]>=5 or total[1]>=40:raise Error(429,'Trop de tentatives')
  attempts[key]=(a[0],a[1]+1);attempts['*']=(total[0],total[1]+1)
 with db() as c:
  u=c.execute('SELECT * FROM users WHERE name=?',(name,)).fetchone();digest=pw_hash(p,u['salt'] if u else '00'*16)
  if not u or not hmac.compare_digest(digest,u['digest']):raise Error(401,'Identifiants invalides')
  t=secrets.token_urlsafe(32);c.execute('DELETE FROM sessions WHERE expires<?',(int(time.time()),));c.execute('INSERT INTO sessions VALUES(?,?,?)',(hashlib.sha256(t.encode()).hexdigest(),name,int(time.time())+3600));event(c,None,name,'login','Session Infinity');return {'token':t,'name':name,'role':u['role']}
def auth(c,header):
 if not header.startswith('Bearer '):raise Error(401,'Session requise')
 digest=hashlib.sha256(header[7:].encode()).hexdigest();u=c.execute('SELECT users.name,users.role FROM sessions JOIN users USING(name) WHERE token=? AND expires>?',(digest,int(time.time()))).fetchone()
 if not u:raise Error(401,'Session expiree')
 return dict(u)
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def setup(self):super().setup();self.connection.settimeout(12)
 def send_json(self,status,obj):
  data=json.dumps(obj,ensure_ascii=False,allow_nan=False).encode();self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
 def do_GET(self):self.handle_api('GET')
 def do_POST(self):self.handle_api('POST')
 def handle_api(self,m):
  try:
   if self.headers.get('Host')!='127.0.0.1:8767':raise Error(421,'Host invalide')
   path=urlsplit(self.path)
   if path.query or path.fragment:raise Error(400,'Parametres interdits')
   p=path.path;b={}
   if m=='POST':
    if self.headers.get('Origin')!=ORIGIN:raise Error(403,'Origine interdite')
    n=int(self.headers.get('Content-Length','0'))
    if not 0<n<=16384 or self.headers.get('Content-Type','').split(';')[0]!='application/json':raise Error(400,'Corps JSON requis')
    b=json.loads(self.rfile.read(n));
    if not isinstance(b,dict):raise Error(400,'Objet JSON requis')
   if p=='/login' and m=='POST':return self.send_json(200,login(b))
   with db() as c:
    if m=='POST':c.execute('BEGIN IMMEDIATE')
    u=auth(c,self.headers.get('Authorization',''))
    if p=='/logout' and m=='POST':c.execute('DELETE FROM sessions WHERE token=?',(hashlib.sha256(self.headers['Authorization'][7:].encode()).hexdigest(),));event(c,None,u['name'],'logout','Session fermee');out={}
    elif p=='/state' and m=='GET':out={'user':u,'incidents':rows(c,'SELECT * FROM incidents ORDER BY updated DESC LIMIT 500'),'users':rows(c,'SELECT name,role FROM users ORDER BY name'),'events':rows(c,'SELECT * FROM events ORDER BY id DESC LIMIT 300'),'approvals':rows(c,'SELECT * FROM approvals ORDER BY id DESC LIMIT 200'),'layout':json.loads((c.execute('SELECT layout FROM workspace WHERE name=?',(u['name'],)).fetchone() or ['[]'])[0]),'vms':VMS,'remote_enabled':Path('/etc/nexus-v8/guacamole-enabled').is_file()}
    elif p=='/telemetry' and m=='GET':out=telemetry()
    elif p=='/incidents' and m=='POST':out=create(c,u,b)
    elif (match:=re.fullmatch(r'/incidents/(\d+)/(update|note|report|approval)',p)):
     i=int(match[1]);action=match[2];old=incident(c,i)
     if action=='report' and m=='GET':out={'incident':old,'timeline':rows(c,'SELECT * FROM events WHERE incident=? ORDER BY id',(i,)),'approvals':rows(c,'SELECT * FROM approvals WHERE incident=?',(i,)),'root_cause':'A confirmer par operateur','generated_at':now()}
     elif action=='update' and m=='POST':out=update(c,u,i,b)
     elif action=='note' and m=='POST':role(u,'operator','admin');event(c,i,u['name'],'note',clean(b.get('detail'),2000));out={}
     elif action=='approval' and m=='POST':role(u,'operator','admin');a=clean(b.get('action'),400);c.execute('INSERT INTO approvals(incident,requester,action,status,created) VALUES(?,?,?,?,?)',(i,u['name'],a,'Pending',now()));event(c,i,u['name'],'approval-requested',a);out={}
     else:raise Error(405,'Methode interdite')
    elif (match:=re.fullmatch(r'/approvals/(\d+)',p)) and m=='POST':
     role(u,'admin');i=int(match[1]);a=c.execute('SELECT * FROM approvals WHERE id=?',(i,)).fetchone()
     if not a:raise Error(404,'Demande introuvable')
     if a['requester']==u['name'] or a['status']!='Pending':raise Error(409,'Separation des roles ou etat invalide')
     decision=enum(b.get('decision'),('Approved','Rejected'));c.execute('UPDATE approvals SET status=?,reviewer=?,reviewed=? WHERE id=? AND status=\'Pending\'',(decision,u['name'],now(),i));event(c,a['incident'],u['name'],'approval-'+decision.lower(),a['action']);out={}
    elif p=='/workspace' and m=='POST':
     layout=b.get('layout');allowed={'incidents','alerts','metrics','audit','remote','approvals'}
     if not isinstance(layout,list) or len(layout)!=6 or set(layout)!=allowed:raise Error(400,'Disposition invalide')
     c.execute('INSERT INTO workspace VALUES(?,?) ON CONFLICT(name) DO UPDATE SET layout=excluded.layout',(u['name'],json.dumps(layout)));out={}
    else:raise Error(404,'Route inconnue')
   self.send_json(200,out)
  except Error as e:self.send_json(e.status,{'error':e.message})
  except (ValueError,TypeError,KeyError):self.send_json(400,{'error':'Requete invalide'})
  except Exception:self.send_json(503,{'error':'Service temporairement indisponible'})
class Server(ThreadingHTTPServer):
 daemon_threads=True
 def __init__(self,*a):self.slots=threading.BoundedSemaphore(12);super().__init__(*a)
 def process_request(self,*a):
  if not self.slots.acquire(False):self.shutdown_request(a[0]);return
  try:super().process_request(*a)
  except Exception:self.slots.release();raise
 def process_request_thread(self,*a):
  try:super().process_request_thread(*a)
  finally:self.slots.release()
if __name__=='__main__':
 import getpass
 p=argparse.ArgumentParser();p.add_argument('action',choices=['serve','useradd','init']);p.add_argument('name',nargs='?');p.add_argument('role',nargs='?');a=p.parse_args();init()
 if a.action=='serve':Server(('127.0.0.1',8767),Handler).serve_forever()
 elif a.action=='useradd':
  pw=getpass.getpass('Mot de passe (12+): ');confirm=getpass.getpass('Confirmation: ')
  if pw!=confirm:raise SystemExit('Mots de passe differents')
  useradd(a.name,a.role,pw);print('Compte configure')
