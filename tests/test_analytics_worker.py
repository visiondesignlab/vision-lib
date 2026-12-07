"""Run only against the disposable local Worker; production is forbidden."""
import os,time,uuid,unittest
from test_video_library import VideoLibraryContract,BASE

@unittest.skipUnless(BASE and os.environ.get('VISION_VIDEO_TEST_ADMIN_KEY'),'Local Worker and test credentials required')
class AnalyticsWorkerTests(unittest.TestCase):
    setUp=VideoLibraryContract.setUp
    tearDown=VideoLibraryContract.tearDown
    call=VideoLibraryContract.call
    def test_auth_privacy_dedupe_and_forged_audit(self):
        key=os.environ['VISION_VIDEO_TEST_ADMIN_KEY']
        self.assertEqual(self.call('/admin/analytics')[0],401)
        token=self.call('/auth/login','POST',{'password':os.environ['VISION_VIDEO_TEST_ADMIN_PASSWORD']})[2]['token']
        self.assertEqual(self.call('/admin/analytics',token=token)[0],200)
        self.assertEqual(self.call('/admin/analytics/audit','POST',{'events':[]},token)[0],403)
        before=self.call('/admin/analytics',token=key)[2]['totals']['views']
        e=dict(id=str(uuid.uuid4()),at=int(time.time()*1000),visitor=str(uuid.uuid4()),session=str(uuid.uuid4()),name='page_view',route='/?tab=video&q=secret',prompt='not-stored')
        self.assertEqual(self.call('/events','POST',{'events':[e,e]})[0],202)
        self.assertEqual(self.call('/events','POST',{'events':[e]},origin='https://evil.invalid')[0],403)
        self.assertEqual(self.call('/events','POST',None)[0],400)
        self.assertEqual(self.call('/events','POST',b'x'*17000)[0],413)
        after=self.call('/admin/analytics',token=token)[2];self.assertEqual(after['totals']['views'],before+1);self.assertNotIn('secret',str(after));self.assertNotIn('not-stored',str(after))
        audit=dict(id=str(uuid.uuid4()),at=int(time.time()*1000),action='content.edit',target='test-case',actor='admin',source='local')
        self.assertEqual(self.call('/admin/analytics/audit','POST',{'events':[audit,audit]},key)[0],200)
        after=self.call('/admin/analytics',token=key)[2];self.assertEqual(sum(r['id']==audit['id'] for r in after['audit']),1)
        self.call('/auth/logout','POST',{},token);self.assertEqual(self.call('/admin/analytics',token=token)[0],401)

if __name__=='__main__':unittest.main()
