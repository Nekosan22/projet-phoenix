"""Local independent monitoring and notification engine; standard library only."""
from concurrent.futures import ThreadPoolExecutor
import contextlib, datetime as dt, json, os, sqlite3, ssl, smtplib, time, threading
from pathlib import Path
from email.message import EmailMessage
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from urllib.parse import urlsplit
from urllib.error import HTTPError

TARGETS = ('http://localhost:8080','http://127.0.0.1:8080','http://staging.phoenix.lab')
DEFAULTS = {'failures':2,'latency_ms':400,'open_limit':10,'escalate_min':5,'enabled':True,'slo_percent':99.9}
RULES = {'api-down':('CRITICAL','Sonde API en échec'), 'db-down':('CRITICAL','Readiness en échec (accès BDD)'), 'latency':('WARNING','Latence des sondes élevée'), 'tickets':('WARNING','Seuil d’incidents ouverts atteint'), 'version':('INFO','Version applicative modifiée'), 'pods':('CRITICAL','Pods de recette non prêts'), 'rollout':('WARNING','Rollout API non disponible'), 'kube':('WARNING','Collecteur Kubernetes indisponible'), 'http-errors':('WARNING','Sondes métier en échec')}
PATHS = {'api':'/healthz','db':'/readyz','tickets':'/api/stats','version':'/api/version','list':'/api/tickets?limit=1'}
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
OPENER=build_opener(ProxyHandler({}),NoRedirect())

def now(): return int(time.time())
def utc(t): return dt.datetime.fromtimestamp(t,dt.timezone.utc).isoformat()
def probe(base,key):
    start=time.monotonic()
    try:
        with OPENER.open(Request(base+PATHS[key],headers={'Accept':'application/json'}),timeout=3) as r:
            data=json.loads(r.read(65536)); code=r.status
        valid=(isinstance(data,list) if key=='list' else data.get('status')=='ok' if key=='api' else data.get('status')=='ready' if key=='db' else type(data.get('opened')) is int and data['opened']>=0 if key=='tickets' else isinstance(data.get('version'),str) and 0<len(data['version'])<=128)
        return {'ok':code==200 and valid,'ms':round((time.monotonic()-start)*1000),'code':code,'value':data.get('opened') if key=='tickets' and valid else data.get('version') if key=='version' and valid else None}
    except (OSError,ValueError,TypeError,AttributeError) as e:
        return {'ok':False,'ms':round((time.monotonic()-start)*1000),'code':e.code if isinstance(e,HTTPError) else 0,'value':None}

def load_channel_config(path):
    p=Path(path).expanduser()
    if not p.is_file():raise ValueError('Fichier notifications absent')
    if p.stat().st_mode & 0o077:raise ValueError('Permissions 600 requises')
    keys={'PHOENIX_DISCORD_WEBHOOK','PHOENIX_SMTP_HOST','PHOENIX_SMTP_PORT','PHOENIX_SMTP_MODE','PHOENIX_SMTP_FROM','PHOENIX_SMTP_TO','PHOENIX_SMTP_USER','PHOENIX_SMTP_PASSWORD'}
    result={}
    for line in p.read_text(encoding='utf-8').splitlines():
        if not line.strip() or line.lstrip().startswith('#'):continue
        key,sep,value=line.partition('=')
        if not sep or key.strip() not in keys or key.strip() in result:raise ValueError('Ligne de configuration invalide')
        result[key.strip()]=value.strip()
    return result

class Channels:
    def __init__(self,config=None):
        get=os.getenv if config is None else config.get
        self.discord=get('PHOENIX_DISCORD_WEBHOOK',''); self.host=get('PHOENIX_SMTP_HOST',''); self.sender=get('PHOENIX_SMTP_FROM',''); self.to=[x.strip() for x in get('PHOENIX_SMTP_TO','').split(',') if x.strip()]; self.user=get('PHOENIX_SMTP_USER',''); self.password=get('PHOENIX_SMTP_PASSWORD',''); self.mode=get('PHOENIX_SMTP_MODE','starttls'); self.port=int(get('PHOENIX_SMTP_PORT','465' if self.mode=='tls' else '587'))
        if not 1<=self.port<=65535:raise ValueError('Port SMTP invalide')
        if self.discord:
            u=urlsplit(self.discord)
            if u.scheme!='https' or u.netloc!='discord.com' or not u.path.startswith('/api/webhooks/') or u.query or u.fragment: raise ValueError('Webhook Discord HTTPS officiel requis')
        if self.host and (self.mode not in ('tls','starttls') or not self.sender or not self.to or bool(self.user)!=bool(self.password)): raise ValueError('Configuration SMTP TLS incomplète')
    def names(self): return [x for x,v in [('discord',self.discord),('email',self.host)] if v]
    def send(self,channel,title,message):
        if channel=='discord' and self.discord:
            data=json.dumps({'content':('**'+title+'**\n'+message)[:1900], 'allowed_mentions':{'parse':[]}}).encode()
            with OPENER.open(Request(self.discord,data=data,headers={'Content-Type':'application/json','User-Agent':'PhoenixOps/5'},method='POST'),timeout=8) as r:
                if r.status not in (200,204): raise OSError('HTTP')
        elif channel=='email' and self.host:
            msg=EmailMessage();msg['Subject']=title;msg['From']=self.sender;msg['To']=', '.join(self.to);msg.set_content(message)
            ctx=ssl.create_default_context()
            smtp=smtplib.SMTP_SSL(self.host,self.port,timeout=8,context=ctx) if self.mode=='tls' else smtplib.SMTP(self.host,self.port,timeout=8)
            with smtp:
                if self.mode=='starttls': smtp.ehlo();smtp.starttls(context=ctx);smtp.ehlo()
                if self.user:smtp.login(self.user,self.password)
                refused=smtp.send_message(msg)
                if refused:raise OSError('Destinataire refusé')
        else: raise OSError('Canal non configuré')

class Engine:
    def __init__(self,path,target,interval=15,channels=None,cluster_probe=None):
        if target not in TARGETS:raise ValueError('Cible non autorisée')
        self.path=path;self.target=target;self.cluster_probe=cluster_probe;self.interval=interval;self.channels=channels or Channels();self.stop=threading.Event(); self.worker=None; self.delivery_worker=None
        with self.db() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS nx5_config(target TEXT PRIMARY KEY, config TEXT NOT NULL, maintenance_until INTEGER NOT NULL DEFAULT 0, reason TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS nx5_samples(id INTEGER PRIMARY KEY, target TEXT NOT NULL, ts INTEGER NOT NULL, data TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS nx5_samples_target ON nx5_samples(target,ts);
            CREATE TABLE IF NOT EXISTS nx5_alerts(id INTEGER PRIMARY KEY, target TEXT NOT NULL, rule TEXT NOT NULL, severity TEXT NOT NULL, title TEXT NOT NULL, opened INTEGER NOT NULL, ack INTEGER, resolved INTEGER, muted INTEGER NOT NULL DEFAULT 0, escalated INTEGER NOT NULL DEFAULT 0);
            CREATE UNIQUE INDEX IF NOT EXISTS nx5_active ON nx5_alerts(target,rule) WHERE resolved IS NULL;
            CREATE TABLE IF NOT EXISTS nx5_timeline(id INTEGER PRIMARY KEY, target TEXT NOT NULL, ts INTEGER NOT NULL, alert_id INTEGER, event TEXT NOT NULL, detail TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS nx5_delivery(id INTEGER PRIMARY KEY, target TEXT NOT NULL, ts INTEGER NOT NULL, alert_id INTEGER, channel TEXT NOT NULL, title TEXT NOT NULL, message TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0, next_try INTEGER NOT NULL, error TEXT NOT NULL DEFAULT '');
            ''')
            c.execute('INSERT OR IGNORE INTO nx5_config(target,config) VALUES(?,?)',(target,json.dumps(DEFAULTS)))
            # After a crash the outcome of an in-flight delivery is unknown; do not silently resend.
            c.execute("UPDATE nx5_delivery SET state='unknown',error='Interruption pendant envoi' WHERE target=? AND state='sending'",(target,))
    @contextlib.contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=10);c.row_factory=sqlite3.Row
        try:
            with c:yield c
        finally:c.close()
    def config(self,c):
        r=c.execute('SELECT * FROM nx5_config WHERE target=?',(self.target,)).fetchone();return {**DEFAULTS,**json.loads(r['config'])},r['maintenance_until'],r['reason']
    def event(self,c,t,aid,event,detail=''):
        c.execute('INSERT INTO nx5_timeline(target,ts,alert_id,event,detail) VALUES(?,?,?,?,?)',(self.target,t,aid,event,detail))
    def queue(self,c,t,aid,title,message,channel=None):
        for name in self.channels.names():
            if channel and name!=channel:continue
            c.execute('INSERT INTO nx5_delivery(target,ts,alert_id,channel,title,message,next_try) VALUES(?,?,?,?,?,?,?)',(self.target,t,aid,name,title,message,t))
    def notify(self,c,t,row,event,maintenance):
        if maintenance>t or row['muted']>t:
            self.event(c,t,row['id'],'suppressed','Maintenance ou silence actif');return
        self.queue(c,t,row['id'],f"PhoenixOps | {row['severity']} | {event}",f"{row['title']}\nCible : {self.target}\nAlerte #{row['id']} · {utc(t)}")
    def evaluate(self,data,t=None):
        t=now() if t is None else t
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE'); cfg,maint,_=self.config(c)
            history=c.execute('SELECT ts,data FROM nx5_samples WHERE target=? ORDER BY id DESC LIMIT 10',(self.target,)).fetchall()
            prev=[json.loads(r['data']) for r in history]
            recent=[]; last_ts=t
            for r in history:
                if last_ts-r['ts']>max(self.interval*2,35):break
                recent.append(json.loads(r['data']));last_ts=r['ts']
            c.execute('INSERT INTO nx5_samples(target,ts,data) VALUES(?,?,?)',(self.target,t,json.dumps(data)))
            c.execute('DELETE FROM nx5_samples WHERE target=? AND ts<?',(self.target,t-7*86400))
            if not cfg['enabled']:return
            seq=[data]+recent; n=cfg['failures']
            # Unknown downstream state when API is unreachable; avoid duplicate DB alarms.
            def consecutive(fn): return len(seq)>=n and all(fn(x) for x in seq[:n])
            conditions={'api-down':(consecutive(lambda x:not x['api']['ok']),data['api']['ok']),
            'db-down':(consecutive(lambda x:x['api']['ok'] and not x['db']['ok']),data['db']['ok']),
            'latency':(consecutive(lambda x:any(x[k]['ok'] and x[k]['ms']>cfg['latency_ms'] for k in ('api','db'))),all(data[k]['ok'] and data[k]['ms']<=cfg['latency_ms'] for k in ('api','db'))),
            'tickets':(data['tickets']['ok'] and data['tickets']['value']>=cfg['open_limit'],data['tickets']['ok'] and data['tickets']['value']<cfg['open_limit'])}
            conditions['http-errors']=(consecutive(lambda x:x['api']['ok'] and x['db']['ok'] and not x.get('list',{'ok':True})['ok']),data.get('list',{}).get('ok',False))
            if self.cluster_probe and 'cluster' in data:
                cluster=data['cluster']
                for rule,field in [('pods','pods_ok'),('rollout','rollout_ok'),('kube','ok')]:
                    conditions[rule]=(consecutive(lambda x:x.get('cluster',{}).get(field) is False),cluster.get(field) is True)
            for key,(bad,recovered) in conditions.items():
                row=c.execute('SELECT * FROM nx5_alerts WHERE target=? AND rule=? AND resolved IS NULL',(self.target,key)).fetchone()
                if bad and row is None:
                    severity,title=RULES[key];aid=c.execute('INSERT INTO nx5_alerts(target,rule,severity,title,opened) VALUES(?,?,?,?,?)',(self.target,key,severity,title,t)).lastrowid
                    row=c.execute('SELECT * FROM nx5_alerts WHERE id=?',(aid,)).fetchone();self.event(c,t,aid,'opened',title);self.notify(c,t,row,'OPEN',maint)
                elif row and recovered:
                    c.execute('UPDATE nx5_alerts SET resolved=? WHERE id=?',(t,row['id']));self.event(c,t,row['id'],'resolved','Rétablissement observé');self.notify(c,t,row,'RECOVERY',maint)
                elif row and row['severity']=='CRITICAL' and not row['ack'] and not row['escalated'] and t-row['opened']>=cfg['escalate_min']*60 and maint<=t and row['muted']<=t:
                    c.execute('UPDATE nx5_alerts SET escalated=1 WHERE id=?',(row['id'],));self.event(c,t,row['id'],'escalated','Non acquittée');self.notify(c,t,row,'ESCALATION',maint)
            last=next((x['version']['value'] for x in prev if x['version']['ok']),None)
            if data['version']['ok'] and last is not None and last!=data['version']['value']:
                severity,title=RULES['version'];aid=c.execute('INSERT INTO nx5_alerts(target,rule,severity,title,opened,resolved) VALUES(?,?,?,?,?,?)',(self.target,'version',severity,title,t,t)).lastrowid;self.event(c,t,aid,'version','Changement de version observé');row=c.execute('SELECT * FROM nx5_alerts WHERE id=?',(aid,)).fetchone();self.notify(c,t,row,'CHANGE',maint)
    def snapshot(self,period='1h'):
        span={'15m':900,'1h':3600,'24h':86400,'7d':604800}.get(period,3600);t=now()
        with self.db() as c:
            cfg,maint,reason=self.config(c)
            samples=[{'ts':r['ts'],**json.loads(r['data'])} for r in c.execute('SELECT ts,data FROM nx5_samples WHERE target=? AND ts>=? ORDER BY id',(self.target,t-span))]
            alerts=[dict(r) for r in c.execute('SELECT * FROM nx5_alerts WHERE target=? ORDER BY (resolved IS NULL) DESC,id DESC LIMIT 200',(self.target,))]
            timeline=[dict(r) for r in c.execute('SELECT id,ts,alert_id,event,detail FROM nx5_timeline WHERE target=? ORDER BY id DESC LIMIT 100',(self.target,))]
            delivery=[dict(r) for r in c.execute('SELECT id,ts,alert_id,channel,state,attempts,error FROM nx5_delivery WHERE target=? ORDER BY id DESC LIMIT 100',(self.target,))]
            rows=c.execute("SELECT opened,ack,resolved FROM nx5_alerts WHERE target=? AND rule!='version' AND opened>=?",(self.target,t-span)).fetchall()
            ack=[r['ack']-r['opened'] for r in rows if r['ack'] is not None];rec=[r['resolved']-r['opened'] for r in rows if r['resolved'] is not None]
            active=c.execute('SELECT COUNT(*) FROM nx5_alerts WHERE target=? AND resolved IS NULL',(self.target,)).fetchone()[0]
        # Bounded chart payload: preserve per-bucket last sample, metrics still use all samples.
        step=max(1,(len(samples)+479)//480);chart=[]
        for start in range(0,len(samples),step):
            bucket=samples[start:start+step]
            failed=[x for x in bucket if not (x['api']['ok'] and x['db']['ok'])]
            chart.append(failed[-1] if failed else max(bucket,key=lambda x:max(x['api']['ms'],x['db']['ms'])))
        if samples and chart[-1]!=samples[-1]:chart.append(samples[-1])
        n=len(samples); success=sum(x['api']['ok'] and x['db']['ok'] for x in samples)
        return {'target':self.target,'interval':self.interval,'cluster_enabled':bool(self.cluster_probe),'config':cfg,'maintenance_until':maint,'reason':reason,'channels':self.channels.names(),'alerts':alerts,'timeline':timeline,'delivery':delivery,'samples':chart,'sample_step':step,'latest':samples[-1] if samples else None,'kpis':{'active':active,'samples':n,'success':success,'availability':round(success/n*100,2) if n else None,'coverage':round(min(1,n*self.interval/span)*100,1),'slo_target':cfg['slo_percent'],'error_budget':round((1-cfg['slo_percent']/100)*n,2),'failed_cycles':n-success,'mtta':round(sum(ack)/len(ack)) if ack else None,'mttr':round(sum(rec)/len(rec)) if rec else None},'server_time':t}
    def action(self,action,body):
        t=now()
        if not isinstance(body,dict):raise ValueError('Objet attendu')
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE');cfg,maint,_=self.config(c)
            if action=='alert-config':
                if set(body)!=set(DEFAULTS):raise ValueError('Champs invalides')
                limits={'failures':(1,10),'latency_ms':(50,10000),'open_limit':(1,10000),'escalate_min':(1,120)}
                if type(body['slo_percent']) not in (int,float) or not 90<=body['slo_percent']<=100 or type(body['enabled']) is not bool or any(type(body[k]) is not int or not lo<=body[k]<=hi for k,(lo,hi) in limits.items()):raise ValueError('Seuil invalide')
                c.execute('UPDATE nx5_config SET config=? WHERE target=?',(json.dumps(body),self.target));self.event(c,t,None,'rules','Seuils modifiés')
            elif action=='alert-maintenance':
                mins=body.get('minutes');reason=body.get('reason','')
                if type(mins) is not int or not 0<=mins<=1440 or not isinstance(reason,str) or len(reason)>120 or (mins and not reason.strip()):raise ValueError('Durée ou raison invalide')
                # Reason is local, never forwarded to notifications.
                c.execute('UPDATE nx5_config SET maintenance_until=?,reason=? WHERE target=?',(t+mins*60 if mins else 0,reason if mins else '',self.target));self.event(c,t,None,'maintenance','Activée' if mins else 'Terminée')
            elif action=='alert-test':
                channel=body.get('channel')
                if channel not in ['all',*self.channels.names()] or not self.channels.names():raise ValueError('Aucun canal sélectionné/configuré')
                last=c.execute("SELECT MAX(ts) FROM nx5_timeline WHERE target=? AND event='test'",(self.target,)).fetchone()[0]
                if last and t-last<60:raise ValueError('Un test par minute maximum')
                self.event(c,t,None,'test','Notification de test demandée');self.queue(c,t,None,'PhoenixOps | TEST',f'Test volontaire de notification · {self.target} · {utc(t)}',None if channel=='all' else channel)
            elif action in ('alert-ack','alert-mute','alert-unmute'):
                aid=body.get('id');row=c.execute('SELECT * FROM nx5_alerts WHERE target=? AND id=? AND resolved IS NULL',(self.target,aid)).fetchone() if type(aid) is int else None
                if row is None:raise ValueError('Alerte active introuvable')
                if action=='alert-ack':c.execute('UPDATE nx5_alerts SET ack=COALESCE(ack,?) WHERE id=?',(t,aid))
                else:
                    mins=body.get('minutes',0) if action=='alert-mute' else 0
                    if type(mins) is not int or not 0<=mins<=1440 or (action=='alert-mute' and not mins):raise ValueError('Durée invalide')
                    c.execute('UPDATE nx5_alerts SET muted=? WHERE id=?',(t+mins*60 if mins else 0,aid))
                self.event(c,t,aid,action,'Action opérateur local')
            else:raise ValueError('Action inconnue')
        return {'output':'Action enregistrée'}
    def deliver_one(self):
        t=now()
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE');r=c.execute("SELECT * FROM nx5_delivery WHERE target=? AND state='pending' AND next_try<=? ORDER BY id LIMIT 1",(self.target,t)).fetchone()
            if not r:return False
            cfg,maint,_=self.config(c)
            if r['alert_id'] is not None:
                alert=c.execute('SELECT muted FROM nx5_alerts WHERE id=?',(r['alert_id'],)).fetchone()
                if maint>t or (alert and alert['muted']>t) or not cfg['enabled']:
                    c.execute("UPDATE nx5_delivery SET state='suppressed' WHERE id=?",(r['id'],));self.event(c,t,r['alert_id'],'suppressed','Envoi bloqué');return True
            c.execute("UPDATE nx5_delivery SET state='sending',attempts=attempts+1 WHERE id=?",(r['id'],))
        try:self.channels.send(r['channel'],r['title'],r['message']);status='sent';error=''
        except Exception as e:
            # Never persist exception text: URLs / SMTP credentials may be embedded. Retry only explicit rate limiting.
            retry=isinstance(e,HTTPError) and e.code==429 and r['attempts']<2
            status='pending' if retry else 'failed';error=type(e).__name__
        with self.db() as c:
            c.execute('UPDATE nx5_delivery SET state=?,error=?,next_try=? WHERE id=?',(status,error,t+60,r['id']));self.event(c,now(),r['alert_id'],'delivery-'+status,r['channel'])
        return True
    def monitor(self):
        while not self.stop.is_set():
            start=time.monotonic()
            try:
                with ThreadPoolExecutor(max_workers=5) as pool:
                    data=dict(zip(PATHS,pool.map(lambda key:probe(self.target,key),PATHS)))
                if self.cluster_probe:data['cluster']=self.cluster_probe()
                self.evaluate(data)
            except Exception as e:print('Alerting monitor error:',type(e).__name__,flush=True)
            self.stop.wait(max(1,self.interval-(time.monotonic()-start)))
    def delivery_loop(self):
        while not self.stop.is_set():
            try: worked=self.deliver_one()
            except Exception as e:print('Alerting delivery error:',type(e).__name__,flush=True);worked=False
            self.stop.wait(0.5 if worked else 2)
    def start(self):
        self.worker=threading.Thread(target=self.monitor,daemon=True);self.delivery_worker=threading.Thread(target=self.delivery_loop,daemon=True);self.worker.start();self.delivery_worker.start()
    def close(self):self.stop.set()
