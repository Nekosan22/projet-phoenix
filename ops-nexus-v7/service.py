#!/usr/bin/env python3
"""Read-only SRE facade; no client-supplied PromQL or upstream URL."""
import json, time, threading, math
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.parse import urlencode, urlsplit, parse_qs
from urllib.error import HTTPError

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

HTTP = build_opener(ProxyHandler({}), NoRedirect())
PROM = 'http://127.0.0.1:9090/api/v1/'
AGENT = 'http://127.0.0.1:8765/v1/info'
J = 'job="phoenix-api-pods"'
P = 'job="phoenix-probe"'
G = 'namespace,pod'
TOTAL = f'sum by({G})(rate(phoenix_http_requests_total{{{J}}}[5m]))'
ERR = f'(sum by({G})(rate(phoenix_http_requests_total{{{J},status=~"5.."}}[5m])) or on({G}) (0 * {TOTAL}))'
QUERIES = {
    'pods': f'up{{{J}}}', 'cpu': f'100*rate(process_cpu_seconds_total{{{J}}}[5m])',
    'ram': f'process_resident_memory_bytes{{{J}}}', 'rps': TOTAL,
    'errors': ERR, 'error_pct': f'(100*{ERR}/{TOTAL}) and on({G}) ({TOTAL}>0)',
    'p95': f'1000*histogram_quantile(0.95,sum by({G},le)(rate(phoenix_http_request_duration_seconds_bucket{{{J}}}[5m])))',
    'probes': f'probe_success{{{P}}}', 'probe_ms': f'1000*probe_duration_seconds{{{P}}}',
    'codes': f'probe_http_status_code{{{P}}}',
    'slo': f'100*avg_over_time(probe_success{{{P}}}[1h])',
    'samples': f'count_over_time(probe_success{{{P}}}[1h])',
    'alerts': 'ALERTS{alertstate=~"firing|pending"}',
    'uptime': f'time()-process_start_time_seconds{{{J}}}',
}
HISTORY = {k: QUERIES[k] for k in ('cpu','ram','rps','error_pct','p95','probes')}
WINDOWS = {'15m': (900,15), '1h': (3600,30), '6h': (21600,120), '24h': (86400,480)}
POOL = ThreadPoolExecutor(max_workers=5)
CACHE = {}
LOCK = threading.Lock()

def read_json(url, headers=None, timeout=5):
    with HTTP.open(Request(url, headers=headers or {}), timeout=timeout) as response:
        raw = response.read(2_000_001)
        if len(raw)>2_000_000: raise ValueError('response too large')
        return json.loads(raw)

def authenticate(header):
    if not header.startswith('Bearer ') or len(header)>1024: return 401
    try:
        read_json(AGENT, {'Authorization':header, 'Origin':'http://localhost:8080', 'Host':'127.0.0.1:8765'}, 4)
        return 200
    except HTTPError as e:
        return 401 if e.code in (401,403) else 503
    except Exception:
        return 503

def value(v):
    try:
        n = float(v)
        return n if math.isfinite(n) else None
    except (ValueError,TypeError): return None

def query(expr, window=None, end=None):
    params={'query':expr,'timeout':'4s'}
    endpoint='query'
    if window:
        seconds,step=WINDOWS[window]
        endpoint='query_range'
        params.update(start=end-seconds,end=end,step=step)
    else: params['time']=end
    data=read_json(PROM+endpoint+'?'+urlencode(params),timeout=7)
    if data.get('status')!='success' or data['data']['resultType']!=('matrix' if window else 'vector'):
        raise ValueError('Prometheus response')
    rows=data['data']['result']
    if len(rows)>150: raise ValueError('too many series')
    result=[]
    for r in rows:
        labels={k:str(v)[:512] for k,v in r['metric'].items() if k!='__name__'}
        result.append({'labels':labels, 'points':[[t,value(v)] for t,v in r['values']]} if window else {'labels':labels,'value':value(r['value'][1]),'timestamp':r['value'][0]})
    return result

def release(host):
    try:
        v=read_json('http://'+host+'/api/version',timeout=4).get('version')
        return str(v)[:128] if v else None
    except Exception: return None

def collect(window=None):
    key=window or 'snapshot'
    with LOCK:
        now=time.time()
        if key in CACHE and now-CACHE[key][0]< (25 if window else 10): return CACHE[key][1]
        end=int(now)
        queries=HISTORY if window else QUERIES
        tasks={k:POOL.submit(query,v,window,end) for k,v in queries.items()}
        versions={} if window else {n:POOL.submit(release,h) for n,h in [('phoenix-staging','staging.phoenix.lab'),('phoenix-prod','app.phoenix.lab')]}
        output={'schema':1,'generated_at':end,'series':{},'errors':{},'window':window}
        for k,f in tasks.items():
            try: output['series'][k]=f.result()
            except Exception: output['errors'][k]='Collecte indisponible'
        output['versions']={k:f.result() for k,f in versions.items()}
        CACHE[key]=(time.time(),output)
        return output

class Handler(BaseHTTPRequestHandler):
    server_version='NexusV7'
    def log_message(self, fmt,*args): pass # No token, query, or payload in logs.
    def respond(self,status,payload):
        data=json.dumps(payload,allow_nan=False,separators=(',',':')).encode()
        self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    def do_GET(self):
        if self.headers.get('Host')!='127.0.0.1:8766': return self.respond(421,{'error':'Host'})
        p=urlsplit(self.path)
        if p.path not in ('/snapshot','/history','/advanced'): return self.respond(404,{'error':'Route inconnue'})
        params=parse_qs(p.query,keep_blank_values=True)
        window=None
        if p.path=='/history':
            if set(params)!={'window'} or len(params['window'])!=1 or params['window'][0] not in WINDOWS: return self.respond(400,{'error':'Fenetre invalide'})
            window=params['window'][0]
        elif params: return self.respond(400,{'error':'Parametres interdits'})
        auth=authenticate(self.headers.get('Authorization',''))
        if auth!=200:return self.respond(auth,{'error':'Authentification requise' if auth==401 else 'Agent indisponible'})
        try:
            if p.path=='/advanced':
                import advanced
                return self.respond(200,advanced.collect(query))
            return self.respond(200,collect(window))
        except (BrokenPipeError,ConnectionResetError): pass
    def do_POST(self): self.respond(405,{'error':'Lecture seule'})
    do_PUT=do_PATCH=do_DELETE=do_POST

class Server(ThreadingHTTPServer):
    daemon_threads=True
    request_queue_size=16
    slots=threading.BoundedSemaphore(12)
    def process_request(self,request,address):
        if not self.slots.acquire(False): self.shutdown_request(request);return
        try: super().process_request(request,address)
        except Exception:self.slots.release();raise
    def process_request_thread(self,request,address):
        try: super().process_request_thread(request,address)
        finally:self.slots.release()
    def get_request(self):
        s,a=super().get_request();s.settimeout(45);return s,a

if __name__=='__main__': Server(('127.0.0.1',8766),Handler).serve_forever()
