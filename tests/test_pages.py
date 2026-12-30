"""Publication boundaries and project-subdirectory routing, without private data."""
import importlib.util
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from scripts import export_pages_snapshot as exporter

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('pages_build', ROOT / 'scripts/build_pages.py')
pages = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pages)


class PagesTests(unittest.TestCase):
    def test_local_only_record_and_its_media_are_excluded_from_export(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            (root/'media').mkdir()
            (root/'media/public.png').write_bytes(b'public asset')
            (root/'media/local.png').write_bytes(b'local-only asset')
            cases = [
                {'id':'public','status':'published','media':{'thumbnail':'/media/public.png'}},
                {'id':'local','status':'published','notes':'[local-only]\nHold until authorized',
                 'media':{'thumbnail':'/media/local.png'}},
            ]
            with patch.object(exporter, 'ROOT', root), patch.object(exporter.store, 'load_cases', return_value=cases), \
                    patch.object(exporter.ai_directory, 'load', return_value={}), \
                    patch.object(exporter.ai_directory, 'public_view', return_value={}):
                exporter.main()
            snapshot=json.loads((root/'publish/cases.json').read_text())
            self.assertEqual([c['id'] for c in snapshot['cases']], ['public'])
            self.assertTrue((root/'publish/media/public.png').is_file())
            self.assertFalse((root/'publish/media/local.png').exists())
            self.assertTrue((root/'media/local.png').is_file())

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        files = {
            'static/index.html': '<a href="/">Home</a><script src="/static/site.js"></script>',
            'static/site.js': '/* runtime */',
            'static/style.css': 'video{filter:url("/static/media-controls.svg#half")}',
            'static/assets/viaim/manifest.json': '{"href":"/static/brand.pdf"}',
            'static/README.html': "<script>fetch('/static/README.md')</script>",
            'static/cms.js': 'PUBLIC_CMS_UI',
            'data/admin_token.txt': 'PRIVATE_TOKEN',
            'media/unpublished.png': 'PRIVATE_MEDIA',
            'publish/media/approved.png': 'PUBLIC_MEDIA',
            'publish/large-assets.json': '[]',
            'catalog/ai-directory.json': '{"categories":[],"entries":[]}',
            'docs/pages-guide.md': 'Public instructions',
        }
        for name, content in files.items():
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        self.case = {'id': 'published-case', 'status': 'published', 'media': {'thumbnail': '/media/approved.png'}}
        self.snapshot()
        self.output = self.root / 'dist'

    def snapshot(self):
        (self.root / 'publish/cases.json').write_text(json.dumps({'cases': [self.case]}))

    def build(self, base='/vision-lib'):
        with patch.object(pages, 'ROOT', self.root):
            return pages.build(self.output, base)

    def test_publication_is_allowlisted(self):
        self.build()
        self.assertFalse((self.output / 'data').exists())
        self.assertFalse((self.output / 'media/unpublished.png').exists())
        self.assertEqual((self.output / 'static/cms.js').read_text(), 'PUBLIC_CMS_UI')
        self.assertTrue((self.output / 'media/approved.png').exists())

    def test_project_paths_and_direct_routes(self):
        self.build()
        shell = (self.output / 'c/published-case/index.html').read_text()
        self.assertIn('href="/vision-lib/"', shell)
        self.assertIn('"staticMode": true', shell)
        self.assertIn('src="/vision-lib/static/startup.js?v=', shell)
        data = json.loads((self.output / 'public/cases.json').read_text())
        self.assertEqual(data['cases'][0]['media']['thumbnail'], '/vision-lib/media/approved.png')
        self.assertIn('/vision-lib/static/media-controls.svg#half', (self.output / 'static/style.css').read_text())
        self.assertEqual((self.output / 'submit/index.html').read_text(), shell)
        self.assertEqual((self.output / 'tools/ai-nav/index.html').read_text(), shell)
        self.assertEqual((self.output / 'tools/ai-models/index.html').read_text(), shell)
        self.assertEqual((self.output / 'tools/playground/index.html').read_text(), shell)
        self.assertEqual((self.output / 'assets/design/index.html').read_text(), shell)
        self.assertEqual((self.output / 'assets/files/index.html').read_text(), shell)
        self.assertEqual((self.output / 'journal/index.html').read_text(), shell)
        self.assertEqual((self.output / 'academy/index.html').read_text(), shell)
        self.assertEqual(json.loads((self.output / 'public/ai-directory.json').read_text()), {'categories': [], 'entries': []})
        self.assertEqual((self.output / 'guide/index.html').read_text(), shell)
        self.assertEqual((self.output / 'static/README.html').read_text(), shell)

    def test_unpublished_and_internal_fields_rejected(self):
        for mutation in ({'status': 'draft'}, {'notes': 'PRIVATE_NOTE'}, {'revision': {}}):
            with self.subTest(mutation=mutation):
                self.case = {'id': 'published-case', 'status': 'published', **mutation}
                self.snapshot()
                with self.assertRaises(ValueError):
                    self.build()

    def test_shell_bundle_preserves_cascade_and_relative_asset_paths(self):
        (self.root / 'static/nested').mkdir()
        (self.root / 'static/style.css').write_text('.card{color:red;background:url(./mark.svg)}')
        (self.root / 'static/nested/tool.css').write_text('.card{color:blue;background:url("../mark.svg");filter:url(#mask)}')
        (self.root / 'static/menu.js').write_text('/* menu */')
        (self.root / 'static/index.html').write_text('''
<link rel="stylesheet" href="https://fonts.example.test/font.css" media="print">
<link rel="stylesheet" href="/static/style.css">
<link rel="stylesheet" href="/static/nested/tool.css">
<script defer src="/static/site.js"></script><script defer src="/static/menu.js"></script>
''')
        self.build()
        shell = (self.output / 'index.html').read_text()
        css = (self.output / 'static/site.css').read_text()
        self.assertLess(css.index('color:red'), css.index('color:blue'))
        self.assertEqual(css.count('/vision-lib/static/mark.svg'), 2)
        self.assertIn('url(#mask)', css)
        self.assertIn('media="print"', shell)
        self.assertEqual(shell.count('/static/site.css?v='), 1)
        self.assertNotIn('/static/nested/tool.css', shell)
        self.assertEqual(shell.count('/static/startup.js?v='), 1)
        self.assertLess(shell.index('window.VISION_CONFIG'), shell.index('src="/vision-lib/static/startup.js'))
        startup = (self.output / 'static/startup.js').read_text()
        self.assertLess(startup.index('/* runtime */'), startup.index('/* menu */'))

    def test_custom_domain_root_paths_and_deep_links(self):
        self.build(base='')
        shell = (self.output / 'index.html').read_text()
        self.assertIn('href="/"', shell)
        self.assertIn('src="/static/startup.js?v=', shell)
        self.assertIn('"basePath": ""', shell)
        self.assertNotIn('/vision-lib/', shell)
        for route in ('c/published-case', 'review', 'cms', 'submit', 'journal', 'tools/playground', 'assets/brand'):
            self.assertEqual((self.output / route / 'index.html').read_text(), shell)
        data = json.loads((self.output / 'public/cases.json').read_text())
        self.assertEqual(data['cases'][0]['media']['thumbnail'], '/media/approved.png')
        self.assertIn('/static/media-controls.svg#half', (self.output / 'static/style.css').read_text())

    def test_does_not_erase_unowned_output(self):
        self.output.mkdir()
        (self.output / 'keep.txt').write_text('user file')
        with self.assertRaises(ValueError):
            self.build()
        self.assertTrue((self.output / 'keep.txt').exists())

    def test_missing_public_media_fails_the_build(self):
        (self.root / 'publish/media/approved.png').unlink()
        with self.assertRaisesRegex(ValueError, 'Missing published asset'):
            self.build()

    def test_release_asset_download_and_integrity(self):
        source = self.root / 'original.pdf'
        source.write_bytes(b'original release asset')
        asset = {'path': 'static/brand.pdf', 'name': 'brand.pdf', 'url': source.as_uri(),
                 'bytes': source.stat().st_size, 'sha256': hashlib.sha256(source.read_bytes()).hexdigest()}
        manifest = self.root / 'publish/large-assets.json'
        manifest.write_text(json.dumps([asset]))
        self.build()
        self.assertEqual((self.output / 'static/brand.pdf').read_bytes(), source.read_bytes())
        source.write_bytes(b'tampered release asset')
        with self.assertRaisesRegex(ValueError, 'integrity check failed'):
            self.build()

    def test_external_assets_are_not_copied_or_downloaded(self):
        (self.root / 'catalog/external-assets.json').write_text(json.dumps(['static/brand.pdf','static/film.mp4','static/assets/viaim/product-ui']))
        retired = self.root / 'static/assets/viaim/product-ui'
        retired.mkdir(parents=True)
        (retired / 'old.png').write_bytes(b'local retired backup')
        (self.root / 'static/brand.pdf').write_bytes(b'local backup')
        (self.root / 'static/film.mp4').write_bytes(b'local video backup')
        (self.root / 'publish/large-assets.json').write_text(json.dumps([{'path':'static/brand.pdf','url':'https://invalid.example/unused'}]))
        self.build()
        self.assertFalse((self.output / 'static/brand.pdf').exists())
        self.assertFalse((self.output / 'static/film.mp4').exists())
        self.assertTrue((self.root / 'static/brand.pdf').exists())
        self.assertFalse((self.output / 'static/assets/viaim/product-ui').exists())
        self.assertTrue((retired / 'old.png').exists())

    def test_route_runtime_is_idempotent(self):
        runtime = (ROOT / 'static/site.js').read_text()
        script = 'global.window={VISION_CONFIG:{basePath:"/vision-lib",staticMode:true}};global.location=new URL("https://design.viaim.cn/vision-lib/c/example/");'
        script += runtime
        script += '''
const s=window.VisionSite,assert=require('node:assert/strict');
assert.equal(s.path('/c/example'),'/vision-lib/c/example');
assert.equal(s.path('/vision-lib/c/example'),'/vision-lib/c/example');
assert.equal(s.path('https://example.com/'),'https://example.com/');
assert.equal(s.path('//example.com/'),'//example.com/');
assert.equal(s.routePath(),'/c/example');
assert.equal(s.routePath('/vision-lib/'),'/');
'''
        subprocess.run(['node', '-e', script], check=True)


if __name__ == '__main__':
    unittest.main()
