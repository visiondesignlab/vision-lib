"""The relay exposes only existing CMS operations, never arbitrary local URLs."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cms_relay import allowed


class RelayBoundary(unittest.TestCase):
    def test_allowlist(self):
        for path, method in [('/api/admin/cases?status=all','GET'),('/api/admin/cases/example','PUT'),
                             ('/api/admin/cases/example/approve','POST'),('/api/admin/ai-directory','POST'),
                             ('/api/admin/submissions/sync','POST'),('/api/auth/password','POST')]:
            self.assertTrue(allowed(path,method),(path,method))
        for path in ['https://example.com/api/admin/cases','//example.com/api/admin/cases',
                     '/api/admin/cases/../../data/cms_password.json','/data/cases.json',
                     '/api/auth/login','/api/admin/cases#fragment','/api/admin/cases\\x',
                     '/api/admin/community-videos/123','/api/admin/cases/%2e%2e']:
            for method in ('GET','PUT','POST'):
                self.assertFalse(allowed(path,method),(path,method))


if __name__=='__main__':unittest.main()
