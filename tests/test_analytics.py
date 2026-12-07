"""Isolated counters, privacy boundaries, retention and authenticated access."""
import json
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import analytics_store as stats
import store
import server

class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.patch=patch.object(store,'DATA',self.temp.name);self.patch.start()
        self.now=int(time.time()*1000);self.visitor=str(uuid.uuid4());self.session=str(uuid.uuid4())
    def tearDown(self):self.patch.stop();self.temp.cleanup()
    def event(self,**change):
        return dict(id=str(uuid.uuid4()),at=self.now,visitor=self.visitor,session=self.session,name='page_view',route='/?tab=video&q=private-search&token=secret',**change)
    def test_private_fields_are_discarded_and_retries_deduplicated(self):
        e=self.event();e.update(prompt='private-prompt',referrer='https://example.com/?key=secret',target='secret',device='desktop')
        stats.receive({'events':[e,e]},'private-ip');data=stats.summary();self.assertEqual(data['totals']['views'],1)
        self.assertEqual(data['pages'][0]['route'],'/?tab=video')
        with stats.database() as conn:row=dict(conn.execute('SELECT * FROM events').fetchone())
        self.assertEqual(row['referrer'],'');self.assertEqual(row['target'],'');self.assertNotIn('private',json.dumps(row));self.assertNotIn('secret',json.dumps(row))
    def test_unique_visitors_across_days_not_daily_sum(self):
        stats.receive({'events':[self.event()]},'a');second=self.event();second['at']=self.now-3600000;stats.receive({'events':[second]},'a')
        self.assertEqual(stats.summary()['totals']['visitors'],1)
    def test_invalid_routes_and_events_are_not_saved(self):
        self.assertIsNone(stats.canonical_route('/cms/edit/private'));self.assertIsNone(stats.canonical_route('//evil.invalid'))
        self.assertEqual(stats.canonical_route('/journal?vol=15&token=secret'),'/journal?vol=15')
        self.assertEqual(stats.canonical_route('/?q=password'),'/?tab=video')
        e=self.event();e['route']='/cms';bad=self.event();bad['at']=self.now-2*stats.DAY
        stats.receive({'events':[e,bad,None,{'name':'page_view'}]},'a');self.assertEqual(stats.summary()['totals']['events'],0)
        with self.assertRaises(Exception):stats.receive({'events':[self.event()]*21},'a')
    def test_rate_and_retention(self):
        for _ in range(100):stats.receive({'events':[self.event()]*20},'a')
        with self.assertRaises(Exception):stats.receive({'events':[self.event()]},'a')
        with stats.database() as conn:
            conn.execute('UPDATE events SET at=?',(self.now-91*stats.DAY,));stats.clean(conn,self.now)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM events').fetchone()[0],0)
    def test_audit_outbox_marks_only_acknowledged_rows(self):
        stats.audit_response('POST','/api/admin/cases',{'id':'case-one'});stats.audit_response('GET','/api/admin/cases',{})
        with patch('video_library.cloud_request',return_value={'ok':False}):stats.sync_audit()
        with stats.database() as conn:self.assertEqual(conn.execute('SELECT COUNT(*) FROM audit WHERE synced=0').fetchone()[0],1)
        with patch('video_library.cloud_request',return_value={'ok':True}) as call:
            stats.sync_audit();self.assertEqual(call.call_args.kwargs['body']['events'][0]['action'],'content.create')
        with stats.database() as conn:self.assertEqual(conn.execute('SELECT COUNT(*) FROM audit WHERE synced=0').fetchone()[0],0)
    def test_http_read_requires_admin_and_ingest_requires_origin(self):
        class Quiet(server.H):
            def log_message(self,*args):pass
        http=server.ThreadingHTTPServer(('127.0.0.1',0),Quiet);thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start();base=f'http://127.0.0.1:{http.server_port}'
        def call(path,data=None,headers=None):
            request=Request(base+path,data=json.dumps(data).encode() if data else None,headers=headers or {})
            try:r=urlopen(request)
            except HTTPError as e:r=e
            with r:return r.status,json.load(r)
        try:
            self.assertEqual(call('/api/admin/analytics?source=local')[0],401)
            self.assertEqual(call('/api/analytics/events',{'events':[self.event()]},{'Origin':'https://evil.invalid'})[0],403)
            self.assertEqual(call('/api/analytics/events',{'events':[self.event()]},{'Origin':base})[0],202)
            self.assertEqual(call('/api/analytics/events',{'events':[self.event()]},{'Origin':base,'DNT':'1'})[1]['accepted'],0)
            self.assertEqual(stats.summary()['totals']['views'],1)
        finally:http.shutdown();http.server_close();thread.join()

if __name__=='__main__':unittest.main()
