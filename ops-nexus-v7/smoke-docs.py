#!/usr/bin/env python3
"""Verify actual FastAPI documentation responses, not generic HTML fallback."""
import json, ssl, sys, urllib.request, urllib.error
hosts=['http://staging.phoenix.lab','http://app.phoenix.lab']
if '--web-only' not in sys.argv:
    hosts.append('https://nexus.phoenix.lab:8443')
ctx=ssl.create_default_context(cafile='/root/phoenix-p1/nexus-v6/gateway/tls/ca.crt') if len(hosts)==3 else None
for host in hosts:
    for path in ['/docs','/openapi.json','/redoc','/docs/oauth2-redirect']:
        with urllib.request.urlopen(host+path,context=ctx,timeout=10) as r:
            data=r.read(4*1024*1024+1); mime=r.headers.get_content_type(); assert r.status==200
        assert len(data)<=4*1024*1024, 'Unexpectedly large response'
        if path=='/openapi.json':
            schema=json.loads(data)
            assert mime=='application/json' and schema.get('openapi') and '/api/version' in schema.get('paths',{}), 'Invalid FastAPI schema'
        elif path=='/docs':
            assert mime=='text/html' and b'SwaggerUIBundle' in data and b'/openapi.json' in data, 'Invalid Swagger HTML'
        elif path=='/redoc':
            assert mime=='text/html' and b'redoc' in data.lower() and b'/openapi.json' in data, 'Invalid ReDoc HTML'
        else:
            assert mime=='text/html' and b'oauth2' in data.lower(), 'Invalid OAuth redirect HTML'
        print(f'{host}{path}: HTTP 200 - content OK',flush=True)
    if host.startswith('https:'):
        req=urllib.request.Request(host+'/openapi.json',method='POST',data=b'')
        try:
            with urllib.request.urlopen(req,context=ctx,timeout=10): pass
        except urllib.error.HTTPError as e:
            assert e.code==403, f'Expected 403, got {e.code}'
        else: raise AssertionError('Documentation write method not blocked')
        print(f'{host}/openapi.json POST: HTTP 403 - OK')
print('SWAGGER / OPENAPI / REDOC SMOKE OK')
