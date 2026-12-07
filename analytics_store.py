"""First-party, bounded analytics. Never store request bodies, credentials or raw IPs."""
import hashlib
import json
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, quote

import store
from cms_content import ContentError

CONTRACT = json.loads((Path(__file__).parent / 'analytics-contract.json').read_text())
DAY = 86400000
ZONE = timezone(timedelta(hours=8))
UUID = re.compile(r'^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$')
DOMAIN = re.compile(r'^(?:[a-z0-9-]+\.)+[a-z]{2,20}$')


def day(at):
    return datetime.fromtimestamp(at / 1000, ZONE).date().isoformat()


def canonical_route(value):
    if not isinstance(value, str) or len(value) > 240 or not value.startswith('/') or value.startswith('//'):
        return None
    url = urlsplit(value)
    path = url.path.rstrip('/') or '/'
    if re.fullmatch(r'/c/[\w.-]{1,120}', path, re.ASCII):
        return path
    if path not in CONTRACT['routes']:
        return None
    query = parse_qs(url.query)
    checks = {'/': ('tab', lambda v: v in CONTRACT['tabs']),
              '/assets/brand': ('section', lambda v: v in CONTRACT['sections']),
              '/journal': ('vol', lambda v: bool(re.fullmatch(r'\d{1,4}', v, re.ASCII))),
              '/motion-log': ('id', lambda v: bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}-[\w-]{1,120}', v, re.ASCII)))}
    if path in checks:
        key, valid = checks[path]
        item = (query.get(key) or [''])[0]
        if path=='/' and not valid(item): item='video'
        if valid(item):
            return path + '?' + key + '=' + quote(item)
    return path


@contextmanager
def database():
    Path(store.DATA).mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(Path(store.DATA) / 'analytics.sqlite3'), timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('PRAGMA journal_mode=WAL')
        conn.executescript('''
          CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,at INTEGER,day TEXT,name TEXT,route TEXT,visitor TEXT,session TEXT,target TEXT,device TEXT,referrer TEXT);
          CREATE INDEX IF NOT EXISTS events_day ON events(day,name);
          CREATE TABLE IF NOT EXISTS audit(id TEXT PRIMARY KEY,at INTEGER,day TEXT,action TEXT,target TEXT,actor TEXT,source TEXT,synced INTEGER DEFAULT 0);
          CREATE INDEX IF NOT EXISTS audit_day ON audit(day,at);
          CREATE TABLE IF NOT EXISTS rate_limits(id TEXT PRIMARY KEY,count INTEGER,expires INTEGER);
          CREATE TABLE IF NOT EXISTS settings(id TEXT PRIMARY KEY,value TEXT);
        ''')
        conn.execute("INSERT OR IGNORE INTO settings VALUES('started',?)", (datetime.now(timezone.utc).isoformat(),))
        yield conn
        conn.commit()
    finally:
        conn.close()


def clean(conn, now):
    cutoff = now - CONTRACT['retentionDays'] * DAY
    conn.execute('DELETE FROM events WHERE at<?', (cutoff,))
    conn.execute('DELETE FROM audit WHERE at<?', (cutoff,))
    conn.execute('DELETE FROM rate_limits WHERE expires<?', (now,))


def receive(body, client, now=None):
    now = int(time.time()*1000) if now is None else now
    if not isinstance(body, dict) or not isinstance(body.get('events'), list) or len(body['events']) > 20:
        raise ContentError('事件格式无效', 400)
    accepted = 0
    with database() as conn:
        clean(conn, now)
        bucket = hashlib.sha256((day(now)+':'+client).encode()).hexdigest()
        rate = conn.execute('SELECT count FROM rate_limits WHERE id=?', (bucket,)).fetchone()
        if (rate['count'] if rate else 0) + len(body['events']) > 2000:
            raise ContentError('请求过多', 429)
        conn.execute('INSERT INTO rate_limits VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET count=count+excluded.count', (bucket,len(body['events']),now+DAY))
        for e in body['events']:
            if not isinstance(e, dict) or any(not isinstance(e.get(k), str) or not UUID.fullmatch(e[k]) for k in ('id','visitor','session')):
                continue
            path = canonical_route(e.get('route'))
            at = e.get('at')
            if not path or e.get('name') not in CONTRACT['events'] or type(at) is not int or not now-DAY <= at <= now+300000:
                continue
            at = min(at, now)
            target = e.get('target', '')
            if target not in CONTRACT['targets'] and not (e['name']=='outbound_click' and isinstance(target,str) and len(target)<=120 and DOMAIN.fullmatch(target)):
                target = ''
            referrer = e.get('referrer','')
            if not isinstance(referrer,str) or len(referrer)>120 or not DOMAIN.fullmatch(referrer):
                referrer = ''
            device = e.get('device') if e.get('device') in ('mobile','tablet','desktop') else 'desktop'
            conn.execute('INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?,?,?,?,?)',
                         (e['id'],at,day(at),e['name'],path,e['visitor'],e['session'],target,device,referrer))
            accepted += 1
    return {'accepted':accepted}


def audit(action, target='', actor='admin', now=None):
    if action not in CONTRACT['actions']:
        return
    at = int(time.time()*1000) if now is None else now
    target = target if isinstance(target,str) and re.fullmatch(r'[\w.:-]{0,120}',target,re.ASCII) else ''
    with database() as conn:
        clean(conn, at)
        conn.execute('INSERT INTO audit VALUES(?,?,?,?,?,?,?,0)',
                     (str(uuid.uuid4()),at,day(at),action,target,actor if actor in ('admin','contributor','system') else 'system','local'))


def audit_response(method, path, response, actor='admin'):
    """Called only after a successful API mutation; whitelist paths, never serialize bodies."""
    if method not in ('POST','PUT'):
        return
    match = re.fullmatch(r'/api/admin/cases/([\w.-]+)(?:/(submit|approve|reject|unpublish|delete))?', path)
    if match:
        return audit('content.'+(match[2] or 'edit'),match[1],actor)
    actions = {'/api/admin/cases':'content.create','/api/admin/ai-directory':'directory.update',
               '/api/admin/video-migration':'content.migrate','/api/admin/uploads':'media.upload',
               '/api/admin/submissions/sync':'submission.sync','/api/submissions':'submission.create',
               '/api/auth/login':'account.login','/api/auth/logout':'account.logout','/api/auth/password':'account.password'}
    if re.fullmatch(r'/api/admin/submissions/[a-f0-9]{32}',path):
        return audit('submission.review',path.rsplit('/',1)[-1],actor)
    if path in actions:
        target = response.get('id','') if isinstance(response,dict) else ''
        audit(actions[path],target,'contributor' if path=='/api/submissions' else actor)


def summary(days=7, page=0):
    days = days if days in (1,7,30,90) else 7
    page = min(10000,max(0,page))
    now = int(time.time()*1000)
    bounds = (day(now-(days-1)*DAY),day(now))
    with database() as conn:
        clean(conn, now)
        def query(sql, args=bounds):
            return [dict(r) for r in conn.execute(sql,args)]
        where='day BETWEEN ? AND ?'
        totals=query(f"SELECT COUNT(*) AS events,COALESCE(SUM(name='page_view'),0) AS views,COUNT(DISTINCT CASE WHEN name='page_view' THEN visitor END) AS visitors,COUNT(DISTINCT CASE WHEN name='page_view' THEN session END) AS sessions FROM events WHERE {where}")[0]
        daily=query(f"SELECT day,COUNT(*) AS views,COUNT(DISTINCT visitor) AS visitors FROM events WHERE {where} AND name='page_view' GROUP BY day ORDER BY day")
        totals['interactions']=totals['events']-totals['views']
        totals['audits']=query(f'SELECT COUNT(*) AS count FROM audit WHERE {where}')[0]['count']
        return {'days':days,'from':bounds[0],'to':bounds[1],'source':'local','timezone':'Asia/Shanghai',
            'retentionDays':CONTRACT['retentionDays'],'startedAt':query("SELECT value FROM settings WHERE id='started'",())[0]['value'],
            'generatedAt':datetime.now(timezone.utc).isoformat(),'totals':totals,
            'daily':[next((r for r in daily if r['day']==day(now-(days-1-i)*DAY)),{'day':day(now-(days-1-i)*DAY),'views':0,'visitors':0}) for i in range(days)],
            'pages':query(f"SELECT route,COUNT(*) AS views,COUNT(DISTINCT visitor) AS visitors FROM events WHERE {where} AND name='page_view' GROUP BY route ORDER BY views DESC,route LIMIT 30"),
            'actions':query(f"SELECT name,target,COUNT(*) AS count FROM events WHERE {where} AND name!='page_view' GROUP BY name,target ORDER BY count DESC,name LIMIT 50"),
            'devices':query(f"SELECT device,COUNT(*) AS count FROM events WHERE {where} AND name='page_view' GROUP BY device ORDER BY count DESC"),
            'referrers':query(f"SELECT referrer,COUNT(*) AS count FROM events WHERE {where} AND name='page_view' GROUP BY referrer ORDER BY count DESC LIMIT 15"),
            'audit':query(f'SELECT id,at,action,target,actor,source FROM audit WHERE {where} ORDER BY at DESC,id DESC LIMIT 30 OFFSET ?',bounds+(page*30,)),
            'auditPage':page,'auditHasMore':(page+1)*30<totals['audits']}


def sync_audit():
    """Retry an idempotent outbox off the request path; browser never receives the service key."""
    import video_library
    with database() as conn:
        rows=[dict(r) for r in conn.execute('SELECT id,at,action,target,actor,source FROM audit WHERE synced=0 ORDER BY at LIMIT 20')]
    if not rows:
        return
    result=video_library.cloud_request('/admin/analytics/audit',method='POST',body={'events':rows})
    if result.get('ok'):
        with database() as conn:
            conn.executemany('UPDATE audit SET synced=1 WHERE id=?',[(r['id'],) for r in rows])


def start():
    if not (Path(store.DATA)/'video_service_admin.json').exists():
        return
    def run():
        while True:
            try: sync_audit()
            except Exception: pass  # Retained outbox retries; analytics must not interrupt content work.
            time.sleep(30)
    threading.Thread(target=run,name='analytics-audit-sync',daemon=True).start()
