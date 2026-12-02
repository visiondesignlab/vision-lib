"""Contract checks against an explicitly opted-in, disposable local Worker only."""
import json
import os
import unittest
import urllib.error
import urllib.request
import uuid
import hashlib
import hmac
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

BASE = os.environ.get('VISION_VIDEO_TEST_URL', '').rstrip('/')
PART = 8 * 1024 * 1024
ORIGIN = 'http://127.0.0.1:8787'


@unittest.skipUnless(BASE, 'Start local Wrangler and set VISION_VIDEO_TEST_URL')
class VideoLibraryContract(unittest.TestCase):
    def setUp(self):
        self.assertIn(urlparse(BASE).hostname, ('127.0.0.1', 'localhost'), 'Never run against production')
        self.owned = []
        self.ip = 'test-' + str(uuid.uuid4())

    def call(self, path, method='GET', data=None, token=None, origin=ORIGIN, headers=None):
        h = {'Origin': origin, 'CF-Connecting-IP': self.ip, **(headers or {})}
        if token:
            h['Authorization'] = 'Bearer ' + token
        if isinstance(data, dict):
            data = json.dumps(data).encode()
            h['Content-Type'] = 'application/json'
        req = urllib.request.Request(BASE + path, data=data, headers=h, method=method)
        try:
            response = urllib.request.urlopen(req, timeout=30)
        except urllib.error.HTTPError as error:
            response = error
        raw = response.read()
        body = json.loads(raw) if raw and response.headers.get_content_type() == 'application/json' else raw
        result = response.status, dict(response.headers), body
        response.close()
        return result

    def start(self, size=64, **overrides):
        data = dict(title='Disposable contract test', author='Test', description='', bytes=size,
                    type='video/mp4', width=640, height=360, duration=3)
        data.update(overrides)
        result = self.call('/uploads', 'POST', data)
        if result[0] == 201:
            self.owned.append(result[2])
        return result

    def tearDown(self):
        for upload in self.owned:
            self.call('/uploads/' + upload['id'], 'DELETE', token=upload['token'])

    @unittest.skipUnless(os.environ.get('VISION_VIDEO_TEST_ADMIN_PASSWORD'), 'Local admin password required')
    def test_original_cms_relay_is_authenticated_and_restricted(self):
        password=os.environ['VISION_VIDEO_TEST_ADMIN_PASSWORD']
        key=os.environ['VISION_VIDEO_TEST_ADMIN_KEY']
        token=self.call('/auth/login','POST',{'password':password})[2]['token']
        self.assertEqual(self.call('/admin/cms-relay/poll',token=token)[0],403)
        self.assertEqual(self.call('/admin/cms','POST',{'path':'/data/cases.json','method':'GET'},token)[0],403)
        self.assertEqual(self.call('/admin/cms','POST',{'path':'/api/admin/cases','method':'GET'})[0],401)
        with ThreadPoolExecutor(max_workers=2) as pool:
            poll=pool.submit(self.call,'/admin/cms-relay/poll',token=key)
            # A browser request may reach the Worker just before its first poll.
            import time
            time.sleep(.2)
            browser=pool.submit(self.call,'/admin/cms','POST',{'path':'/api/admin/cases?status=all','method':'GET'},token)
            job=poll.result()[2]['jobs'][0]
            self.assertEqual(job['path'],'/api/admin/cases?status=all')
            result={'cases':[{'id':'disposable-relay-fixture'}]}
            self.assertEqual(self.call('/admin/cms-relay/reply','POST',{'id':job['id'],'status':200,'data':result},key)[0],200)
            self.assertEqual(browser.result()[2],result)
        self.call('/auth/logout','POST',{},token)

    @unittest.skipUnless(os.environ.get('VISION_VIDEO_TEST_ADMIN_PASSWORD'), 'Local admin password required')
    def test_password_rotation_revokes_cloud_sessions(self):
        password=os.environ['VISION_VIDEO_TEST_ADMIN_PASSWORD'];key=os.environ['VISION_VIDEO_TEST_ADMIN_KEY']
        token=self.call('/auth/login','POST',{'password':password})[2]['token']
        def config(value):
            salt=uuid.uuid4().hex
            material=hmac.new(key.encode(),value.encode(),hashlib.sha256).digest()
            return {'salt':salt,'iterations':100000,'hash':hashlib.pbkdf2_hmac('sha256',material,bytes.fromhex(salt),100000).hex()}
        self.assertEqual(self.call('/admin/cms-relay/password','POST',config(password),token)[0],403)
        changed=password+'-rotated'
        try:
            self.assertEqual(self.call('/admin/cms-relay/password','POST',config(changed),key)[0],200)
            self.assertEqual(self.call('/auth/session',token=token)[0],401)
            self.assertEqual(self.call('/auth/login','POST',{'password':password})[0],401)
            self.assertEqual(self.call('/auth/login','POST',{'password':changed})[0],200)
        finally:
            self.assertEqual(self.call('/admin/cms-relay/password','POST',config(password),key)[0],200)

    def test_multipart_publication_range_and_withdrawal(self):
        size = PART + 123
        status, _, upload = self.start(size)
        self.assertEqual(status, 201, upload)
        path = '/uploads/' + upload['id']
        token = upload['token']
        first = b'\x00\x00\x00\x18ftypmp42' + b'\x00' * (PART - 12)
        last = bytes(range(123))
        self.assertEqual(self.call(path + '/parts/1', 'PUT', first, 'wrong')[0], 403)
        self.assertEqual(self.call(path + '/parts/1', 'PUT', b'bad', token)[0], 400)
        self.assertEqual(self.call(path + '/parts/1', 'PUT', b'x' * PART, token)[0], 415)
        self.assertEqual(self.call(path + '/complete', 'POST', {}, token)[0], 409)
        self.assertEqual(self.call(path + '/parts/1', 'PUT', first, token)[0], 200)
        self.assertEqual(self.call(path + '/parts/1', 'PUT', first, token)[0], 200)  # Retry
        self.assertEqual(self.call('/media/' + upload['id'] + '/video.mp4')[0], 404)
        self.assertEqual(self.call(path + '/parts/2', 'PUT', last, token)[0], 200)
        self.assertEqual(self.call(path + '/cover', 'PUT', b'not-jpeg', token)[0], 415)
        self.assertEqual(self.call(path + '/cover', 'PUT', b'\xff\xd8\xff\xe0test', token)[0], 200)
        status, _, ready = self.call(path + '/complete', 'POST', {}, token)
        self.assertEqual(status, 201, ready)
        self.assertEqual(self.call(path + '/complete', 'POST', {}, token)[0], 200)
        cases = self.call('/videos')[2]['cases']
        case = next(c for c in cases if c['id'] == 'community-' + upload['id'])
        self.assertNotIn(token, json.dumps(cases))
        self.assertEqual(case['category'], '团队习作')
        media = urlparse(case['media']['video']).path
        status, headers, body = self.call(media, headers={'Range': 'bytes=0-11'})
        self.assertEqual((status, body), (206, first[:12]))
        self.assertEqual(headers['Content-Range'], f'bytes 0-11/{size}')
        self.assertEqual(self.call(media, headers={'Range': 'bytes=-123'})[2], last)
        self.assertEqual(self.call(media, headers={'Range': f'bytes={size}-'})[0], 416)
        self.assertEqual(self.call(media, headers={'Range': 'bytes=0-1,4-5'})[0], 416)
        status, headers, body = self.call(media, 'HEAD')
        self.assertEqual((status, headers['Content-Length'], body), (200, str(size), b''))
        self.assertEqual(self.call(media + '?download=1', 'HEAD')[1]['Content-Disposition'].split(';')[0], 'attachment')
        self.assertEqual(self.call(path, 'DELETE', token='wrong')[0], 403)
        self.assertEqual(self.call(path, 'DELETE', token=token)[0], 200)
        self.assertEqual(self.call(media)[0], 404)
        self.assertFalse(any(c['id'] == case['id'] for c in self.call('/videos')[2]['cases']))

    def test_restrictions_and_rate_limit(self):
        self.assertEqual(self.start(201 * 1024 * 1024)[0], 413)
        self.assertEqual(self.start(type='text/html')[0], 415)
        self.assertEqual(self.start(title='')[0], 400)
        self.assertEqual(self.start(duration=4000)[0], 400)
        self.assertEqual(self.call('/uploads', 'POST', {}, origin='https://other.invalid')[0], 403)
        self.assertEqual(self.call('/uploads', 'OPTIONS')[0], 204)
        self.assertEqual(self.call('/uploads', 'POST', b'x' * 17000)[0], 413)
        for _ in range(5):
            self.assertEqual(self.start()[0], 201)
        self.assertEqual(self.start()[0], 429)

    @unittest.skipUnless(os.environ.get('VISION_VIDEO_TEST_ADMIN_KEY'), 'Local admin key required')
    def test_admin_can_edit_and_delete_another_upload(self):
        _, _, upload = self.start()
        path = '/uploads/' + upload['id']
        self.assertEqual(self.call(path + '/parts/1', 'PUT', b'\x00\x00\x00\x18ftypmp42' + bytes(52), upload['token'])[0], 200)
        self.assertEqual(self.call(path + '/complete', 'POST', {}, upload['token'])[0], 201)
        admin = '/admin/videos/' + upload['id']
        edit = {'title': '管理员修改', 'author': 'Team', 'description': 'Updated', 'version': 1}
        self.assertEqual(self.call(admin, 'PUT', edit, upload['token'])[0], 401)
        self.assertEqual(self.call(admin, 'PUT', edit, headers={'X-Video-Admin': '1'})[0], 401)
        key = os.environ['VISION_VIDEO_TEST_ADMIN_KEY']
        status, _, result = self.call(admin, 'PUT', edit, key)
        self.assertEqual(status, 200, result)
        self.assertEqual(result['case']['version'], 2)
        self.assertEqual(result['case']['title'], edit['title'])
        self.assertEqual(self.call(admin, 'PUT', edit, key)[0], 409)
        self.assertEqual(self.call(admin, 'DELETE', token=key)[0], 200)
        self.assertEqual(self.call('/media/' + upload['id'] + '/video.mp4')[0], 404)

    def test_capacity_is_reserved_before_upload(self):
        for i in range(41):
            self.ip = 'capacity-' + str(uuid.uuid4())
            status, _, body = self.start(200 * 1024 * 1024)
            if i == 40:
                self.assertEqual(status, 507, body)
            else:
                self.assertEqual(status, 201, body)

    @unittest.skipUnless(os.environ.get('VISION_VIDEO_TEST_ADMIN_PASSWORD'), 'Local login password required')
    def test_browser_admin_login_revocation_and_permissions(self):
        password=os.environ['VISION_VIDEO_TEST_ADMIN_PASSWORD']
        self.assertEqual(self.call('/auth/login','POST',{'password':'incorrect'})[0],401)
        self.assertEqual(self.call('/auth/login','POST',{'password':password},origin='https://other.invalid')[0],403)
        status,headers,session=self.call('/auth/login','POST',{'password':password})
        self.assertEqual(status,200,session)
        token=session['token']
        self.assertEqual(headers['Cache-Control'],'no-store')
        self.assertNotIn(password,json.dumps(session))
        self.assertEqual(self.call('/auth/session',token=token)[0],200)
        self.assertEqual(self.call('/admin/videos')[0],401)
        self.assertEqual(self.call('/admin/videos',token=token)[0],200)
        _,_,upload=self.start()
        path='/uploads/'+upload['id']
        self.call(path+'/parts/1','PUT',b'\x00\x00\x00\x18ftypmp42'+bytes(52),upload['token'])
        self.call(path+'/complete','POST',{},upload['token'])
        edit=dict(title='Online admin updated',author='Team',description='Updated',version=1)
        admin='/admin/videos/'+upload['id']
        self.assertEqual(self.call(admin,'PUT',edit,upload['token'])[0],401)
        self.assertEqual(self.call(admin,'PUT',edit,token)[2]['case']['version'],2)
        self.assertEqual(self.call(admin,'PUT',edit,token)[0],409)
        self.assertEqual(self.call(admin,'DELETE',token=token)[0],200)
        self.assertEqual(self.call('/auth/logout','POST',{},token)[0],200)
        self.assertEqual(self.call('/auth/session',token=token)[0],401)
        self.assertEqual(self.call('/admin/videos',token=token)[0],401)
        for _ in range(5):
            self.assertEqual(self.call('/auth/login','POST',{'password':'wrong'})[0],401)
        self.assertEqual(self.call('/auth/login','POST',{'password':password})[0],429)


if __name__ == '__main__':
    unittest.main(verbosity=2)
