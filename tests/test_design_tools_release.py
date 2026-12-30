"""Release ownership, integrity and coexistence with the original host tools."""
import hashlib
import json
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from scripts import design_tools_release as release
import test_pages


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pin = {'url': 'https://github.com/visiondesignlab/viaim-icons-ui/releases/download/v1/tools.zip',
                    'sha256': '0' * 64, 'version': 'v1', 'sourceCommit': 'a' * 40}
        self.metadata = {'version': 'v1', 'sourceCommit': 'a' * 40, 'basePath': '/tools/',
                         'siteUrl': 'https://design.viaim.cn/tools/', 'assetPrefix': 'design-tools/product-ui/'}
        self.files = {'index.html': '<a href="product-ui.html">工具</a>',
                      'product-ui.html': '<script src="src/app.js"></script>',
                      'src/app.js': '/* independent tool */', 'assets/product-ui/catalog.json': '{}',
                      'release.json': json.dumps(self.metadata)}
        (self.root / 'catalog').mkdir()

    def archive(self, extra=None):
        path = self.root / 'tools.zip'
        with zipfile.ZipFile(path, 'w') as out:
            for name, data in {**self.files, **(extra or {})}.items():
                out.writestr(name, data)
        self.pin['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
        return path

    def test_installs_beside_reserved_routes_without_rewriting_tool_assets(self):
        archive = self.archive()
        target = self.root / 'dist/tools'
        for route in release.RESERVED:
            (target / route).mkdir(parents=True)
            (target / route / 'index.html').write_text('host shell')
        (self.root / 'catalog/design-tools-release.json').write_text(json.dumps(self.pin))
        with patch.object(release, 'cached_archive', return_value=archive):
            report = release.install(self.root, target)
        self.assertEqual(report['archiveSha256'], self.pin['sha256'])
        for route in release.RESERVED:
            self.assertEqual((target / route / 'index.html').read_text(), 'host shell')
        for name, data in self.files.items():
            self.assertEqual((target / name).read_text(), data)

    def test_rejects_unowned_traversal_and_duplicate_names_before_writing(self):
        for path in ('../escape', '/escape', 'src/../../escape', 'src\\escape',
                     'ai-nav/index.html', 'playground/index.html', 'CNAME', 'catalog/oss-assets.json',
                     'INDEX.html', 'src/./alias.js'):
            with self.subTest(path=path):
                archive = self.archive({path: 'bad'})
                destination = self.root / 'unpacked'
                with self.assertRaises(ValueError):
                    release.extract_release(archive, destination, self.pin)
                self.assertFalse(destination.exists())

    def test_rejects_symlinks(self):
        archive = self.archive()
        with zipfile.ZipFile(archive, 'a') as out:
            info = zipfile.ZipInfo('src/alias')
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            out.writestr(info, '../../host')
        self.pin['sha256'] = hashlib.sha256(archive.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, 'special file'):
            release.extract_release(archive, self.root / 'unpacked', self.pin)

    def test_refuses_corrupt_or_mismatched_release(self):
        archive = self.archive()
        self.pin['sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            release.extract_release(archive, self.root / 'unpacked', self.pin)
        archive = self.archive()
        self.pin['sourceCommit'] = 'b' * 40
        with self.assertRaisesRegex(ValueError, 'metadata mismatch'):
            release.extract_release(archive, self.root / 'unpacked', self.pin)
        self.assertFalse((self.root / 'unpacked').exists())

    def test_cannot_replace_already_installed_tool_files(self):
        archive = self.archive()
        (self.root / 'catalog/design-tools-release.json').write_text(json.dumps(self.pin))
        target = self.root / 'tools'
        target.mkdir()
        (target / 'index.html').write_text('existing')
        with patch.object(release, 'cached_archive', return_value=archive), self.assertRaises(ValueError):
            release.install(self.root, target)
        self.assertEqual((target / 'index.html').read_text(), 'existing')
        self.assertFalse((target / 'product-ui.html').exists())

    def test_pinned_download_only_and_verified_cache(self):
        archive = self.archive()
        config = self.root / 'catalog/design-tools-release.json'
        for url in ('http://github.com/visiondesignlab/viaim-icons-ui/releases/download/v1/tools.zip',
                    'https://github.com/visiondesignlab/viaim-icons-ui/releases/latest/download/tools.zip',
                    'https://github.com/other/repo/releases/download/v1/tools.zip'):
            config.write_text(json.dumps({**self.pin, 'url': url}))
            with self.assertRaises(ValueError):
                release.read_pin(self.root)
        config.write_text(json.dumps(self.pin))
        self.assertEqual(release.read_pin(self.root), self.pin)
        cache = self.root / 'output/design-tools-cache'
        cache.mkdir(parents=True)
        cached = cache / (self.pin['sha256'] + '.zip')
        cached.write_bytes(archive.read_bytes())
        with patch.object(release.subprocess, 'run') as run:
            self.assertEqual(release.cached_archive(self.root, self.pin), cached)
            run.assert_not_called()
        cached.write_bytes(b'corrupted cache')
        with patch.object(release.subprocess, 'run', side_effect=RuntimeError('download attempted')):
            with self.assertRaisesRegex(RuntimeError, 'download attempted'):
                release.cached_archive(self.root, self.pin)


class HostIntegrationTests(unittest.TestCase):
    setUp = test_pages.PagesTests.setUp
    snapshot = test_pages.PagesTests.snapshot
    build = test_pages.PagesTests.build

    def test_visible_entry_requires_pinned_release(self):
        (self.root / 'static/index.html').write_text('<a href="/tools/" data-tab="design-tools">Tools</a>')
        with self.assertRaisesRegex(ValueError, 'requires a pinned'):
            self.build()

    def test_build_merges_release_after_host_asset_processing(self):
        fixture = ReleaseTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        archive = fixture.archive()
        (self.root / 'catalog/design-tools-release.json').write_text(json.dumps(fixture.pin))
        (self.root / 'static/assets/product-ui.js').write_text('old product ui')
        with patch.object(release, 'cached_archive', return_value=archive):
            report = self.build()
        self.assertEqual(report['designTools']['version'], 'v1')
        self.assertEqual((self.output / 'tools/index.html').read_text(), fixture.files['index.html'])
        self.assertEqual((self.output / 'tools/assets/product-ui/catalog.json').read_text(), '{}')
        self.assertEqual((self.output / 'static/assets/product-ui.js').read_text(), 'old product ui')
        shell = (self.output / 'index.html').read_text()
        for route in release.RESERVED:
            self.assertEqual((self.output / 'tools' / route / 'index.html').read_text(), shell)
