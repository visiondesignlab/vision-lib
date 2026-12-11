"""Migration safety, URL compatibility, publication and future import boundaries."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from asset_storage import AssetStorage
from scripts.sync_oss_assets import inventory, OSS
from scripts import build_pages, export_pages_snapshot
import test_pages as page_fixtures
import test_cms as cms_fixtures
from urllib.request import build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from types import SimpleNamespace
import server


def configure(root, paths, enabled=True):
    (root / 'catalog').mkdir(exist_ok=True)
    (root / 'catalog/storage.json').write_text(json.dumps({'enabled':enabled,
        'assetBaseUrl':'https://assets.example.com', 'bucket':'viaim-design',
        'endpoint':'https://oss-ap-southeast-1.aliyuncs.com'}))
    assets = {}
    for path, content in paths.items():
        sha = hashlib.sha256(content).hexdigest()
        assets[path] = {'key':f'vision-lib/assets/{sha[:2]}/{sha}/{Path(path).name}',
                        'sha256':sha, 'bytes':len(content)}
    (root/'catalog/oss-assets.json').write_text(json.dumps({'version':1,'assets':assets}))
    return AssetStorage(root)


class StorageTests(unittest.TestCase):
    def test_optimized_provenance_retains_source_facts(self):
        with tempfile.TemporaryDirectory() as temp:
            storage=configure(Path(temp),{'/static/motion-log/report/assets/a.jpg':b'optimized'})
            record={'dest':'report/assets/a.jpg','sha256':'original-sha','size':100}
            result=storage.rewrite_data(record,'/static/motion-log/report')
            self.assertEqual(result['sourceSha256'],'original-sha')
            self.assertEqual(result['sourceSize'],100)
            self.assertEqual(result['size'],len(b'optimized'))
            self.assertEqual(result['sha256'],hashlib.sha256(b'optimized').hexdigest())
            self.assertTrue(result['dest'].startswith('https://assets.example.com/'))

    def test_resolution_preserves_queries_fragments_and_external_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            storage=configure(root, {'/static/图片 a.png':b'asset'})
            actual=storage.url('%E5%9B%BE%E7%89%87%20a.png?v=2#zoom', '/static')
            self.assertTrue(actual.startswith('https://assets.example.com/vision-lib/assets/'))
            self.assertTrue(actual.endswith('/%E5%9B%BE%E7%89%87%20a.png?v=2#zoom'))
            for url in ('https://app.air.inc/a/example', '//elsewhere/a.png', '#section', 'https://[bad'):
                self.assertEqual(storage.url(url),url)

    def test_manifest_rejects_outside_prefix_and_traversal(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);configure(root,{'/static/a.png':b'a'})
            path=root/'catalog/oss-assets.json';data=json.loads(path.read_text())
            data['assets']['/static/a.png']['key']='company-private/a.png'
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError): AssetStorage(root)

    def test_prepare_only_reads_public_owned_build_and_maps_optimized_original(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);build=root/'output/build';(build/'public').mkdir(parents=True)
            (build/'.vision-pages-build').touch()
            (build/'public/cases.json').write_text('{"cases":[{"id":"approved","status":"published"}]}')
            source=root/'static/journal/1/a.png';source.parent.mkdir(parents=True);source.write_bytes(b'original')
            preview=build/'static/journal/1/a.lossless.webp';preview.parent.mkdir(parents=True);preview.write_bytes(b'optimized')
            (root/'media').mkdir();(root/'media/private.png').write_bytes(b'private')
            assets,files=inventory(build,root)
            self.assertEqual(len(files),1)
            self.assertEqual(assets['/static/journal/1/a.png']['sha256'],hashlib.sha256(b'optimized').hexdigest())
            self.assertEqual(assets['/static/journal/1/a.png']['sourceSha256'],hashlib.sha256(b'original').hexdigest())
            self.assertNotIn('/media/private.png',assets)
            (build/'public/cases.json').write_text('{"cases":[{"id":"draft","status":"draft"}]}')
            with self.assertRaises(ValueError):inventory(build,root)

    def test_browser_runtime_maps_dynamic_paths_without_touching_routes(self):
        runtime=(Path(__file__).resolve().parents[1]/'static/site.js').read_text()
        script='''global.location={origin:'https://design.viaim.cn',href:'https://design.viaim.cn/vision-lib/journal'};
global.window={VISION_CONFIG:{basePath:'/vision-lib'},VISION_ASSETS:{'/static/journal/1/a.png':'https://assets.example.com/a.webp'}};
'''+runtime+'''
const assert=require('node:assert/strict'),s=window.VisionSite;
assert.equal(s.path('/static/journal/1/a.png?v=2'),'https://assets.example.com/a.webp?v=2');
assert.equal(s.path('/vision-lib/static/journal/1/a.png'),'https://assets.example.com/a.webp');
assert.equal(s.path('/journal'),'/vision-lib/journal');
assert.equal(s.assetURL('a.png','https://design.viaim.cn/static/journal/1/'),'https://assets.example.com/a.webp');
assert.equal(s.path('https://app.air.inc/a/test'),'https://app.air.inc/a/test');
'''
        subprocess.run(['node','-e',script],check=True)

    def test_design_software_images_resolve_complete_object_paths(self):
        root = Path(__file__).resolve().parents[1]
        runtime = (root / 'static/site.js').read_text()
        software = (root / 'static/tools/design-software.js').read_text()
        script = '''global.location={origin:'https://design.viaim.cn',href:'https://design.viaim.cn/vision-lib/tools/ai-nav'};
const names=['affinity','photocraft','vectorcraft','filmcraft','effectcraft'];
global.window={VISION_CONFIG:{basePath:'/vision-lib'},VISION_ASSETS:Object.fromEntries(names.map(n=>['/static/tools/design-software-icons/'+n+'.webp','https://assets.example.com/'+n+'.webp']))};
''' + runtime + '''
(async()=>{
const {designSoftware}=await import('data:text/javascript;base64,'+Buffer.from(''' + json.dumps(software) + ''').toString('base64'));
const images=[...designSoftware().matchAll(/<img[^>]*src="([^"]+)"/g)].map(m=>m[1]);
require('node:assert/strict').deepEqual(images,names.map(n=>'https://assets.example.com/'+n+'.webp'));
})().catch(error=>{console.error(error);process.exitCode=1;});
'''
        subprocess.run(['node','-e',script],check=True)

    def test_legacy_direct_asset_bookmark_redirects_to_public_object(self):
        runtime=(Path(__file__).resolve().parents[1]/'static/site.js').read_text()
        script='''global.redirected=null;
global.location={origin:'https://design.viaim.cn',href:'https://design.viaim.cn/media/a.png',replace:u=>global.redirected=u};
global.window={VISION_CONFIG:{staticMode:true},VISION_ASSETS:{'/media/a.png':'https://assets.example.com/a.png'}};
'''+runtime+'''require('node:assert/strict').equal(global.redirected,'https://assets.example.com/a.png');'''
        subprocess.run(['node','-e',script],check=True)

    def test_article_assets_are_rewritten_without_entering_global_map(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            paths = {'/static/motion-log/report/assets/a.jpg': b'frame',
                     '/static/journal/1/image.png': b'article',
                     '/static/journal/1/cover.webp': b'cover',
                     '/media/thumb.png': b'cms'}
            storage = configure(root, paths)
            output = root / 'build'
            report = output / 'static/motion-log/report/report.html'
            report.parent.mkdir(parents=True)
            report.write_text('<img src="assets/a.jpg" data-motion-asset="assets/a.jpg">')
            index = output / 'static/motion-log/index.json'
            index.write_text('[{"id":"report","cover":"assets/a.jpg"}]')
            storage.apply_build(output)
            remote = storage.url('/static/motion-log/report/assets/a.jpg')
            self.assertEqual(json.loads(index.read_text())[0]['cover'], remote)
            self.assertEqual(report.read_text(), f'<img src="{remote}" data-motion-asset="{remote}">')
            runtime = (output / 'static/asset-map.js').read_text()
            actual = json.loads(subprocess.check_output(['node', '-e',
                'global.window={};' + runtime + 'console.log(JSON.stringify(window.VISION_ASSETS));'], text=True))
            self.assertEqual(actual, {p: storage.url(p) for p in paths if p in ('/media/thumb.png', '/static/journal/1/cover.webp')})
            for section, item, path in [('motion-log', 'report', '/static/motion-log/report/assets/a.jpg'),
                                        ('journal', '1', '/static/journal/1/image.png')]:
                shard = json.loads((output / f'static/asset-maps/{section}/{item}.json').read_text())
                self.assertEqual(shard['base'] + shard['assets'][path], storage.url(path))

    def test_deferred_bookmarks_fetch_only_their_shard_and_preserve_url_suffix(self):
        runtime = (Path(__file__).resolve().parents[1] / 'static/site.js').read_text()
        script = '''const assert=require('node:assert/strict');
global.redirected=null;global.requests=[];
global.location={origin:'https://design.viaim.cn',pathname:'/vision-lib/static/motion-log/report/a%20b.jpg',href:'https://design.viaim.cn/vision-lib/static/motion-log/report/a%20b.jpg?v=2#frame',replace:u=>global.redirected=u};
global.window={VISION_CONFIG:{staticMode:true,basePath:'/vision-lib'},VISION_ASSETS:{}};
global.fetch=async url=>{requests.push(url);return {ok:true,json:async()=>({base:'https://assets.example.com/',assets:{'/static/motion-log/report/a b.jpg':'a.webp'}})};};
''' + runtime + '''
window.VisionSite.assetRedirect.then(ok=>{
assert.equal(ok,true);assert.equal(redirected,'https://assets.example.com/a.webp?v=2#frame');
assert.deepEqual(requests,['/vision-lib/static/asset-maps/motion-log/report.json']);
}).catch(error=>{console.error(error);process.exitCode=1;});
'''
        subprocess.run(['node', '-e', script], check=True)
        normal = script[:script.index('global.fetch=')] + '''
global.location={origin:'https://design.viaim.cn',href:'https://design.viaim.cn/vision-lib/motion-log?id=report'};
global.fetch=()=>{throw new Error('Normal pages must not fetch legacy maps');};
''' + runtime + '''assert.equal(window.VisionSite.assetRedirect,null);'''
        subprocess.run(['node', '-e', normal], check=True)


class ExternalBuildTests(unittest.TestCase):
    setUp = page_fixtures.PagesTests.setUp
    snapshot = page_fixtures.PagesTests.snapshot
    build = page_fixtures.PagesTests.build
    def test_external_build_omits_bytes_and_resolves_references(self):
        storage=configure(self.root,{'/media/approved.png':b'PUBLIC_MEDIA'})
        result=self.build()
        self.assertEqual(result['assetStorage'],'oss')
        self.assertFalse((self.output/'media/approved.png').exists())
        case=json.loads((self.output/'public/cases.json').read_text())['cases'][0]
        self.assertEqual(case['media']['thumbnail'],storage.url('/media/approved.png'))
        self.assertIn('/vision-lib/static/startup.js?v=',(self.output/'index.html').read_text())
        self.assertIn('window.VISION_ASSETS=',(self.output/'static/startup.js').read_text())
        self.assertTrue((self.root/'publish/media/approved.png').exists())

    def test_missing_migrated_source_builds_from_catalog(self):
        configure(self.root,{'/media/approved.png':b'PUBLIC_MEDIA'})
        (self.root/'publish/media/approved.png').unlink()
        self.assertEqual(self.build()['assetStorage'],'oss')

    def test_new_and_changed_media_block_publication_until_verified(self):
        configure(self.root,{'/media/approved.png':b'old bytes'})
        with self.assertRaisesRegex(ValueError,'synchronization'): self.build()
        with patch.object(build_pages,'ROOT',self.root):
            result=build_pages.build(self.output,'',prepare_assets=True)
        self.assertTrue(result['preparationOnly'])
        self.assertEqual((self.output/'media/approved.png').read_bytes(),b'PUBLIC_MEDIA')

    def test_disabled_cutover_does_not_change_delivery(self):
        configure(self.root,{'/media/approved.png':b'PUBLIC_MEDIA'},enabled=False)
        self.assertEqual(self.build()['assetStorage'],'local')
        self.assertTrue((self.output/'media/approved.png').exists())


class RedirectTests(unittest.TestCase):
    setUp = cms_fixtures.CMSTests.setUp
    tearDown = cms_fixtures.CMSTests.tearDown

    def test_missing_public_media_redirects_but_private_media_is_denied(self):
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs):return None
        client=build_opener(NoRedirect())
        storage=SimpleNamespace(url=lambda path:'https://assets.example.com/approved.png')
        with patch('asset_storage.storage_for',return_value=storage):
            for allowed,status in [(True,307),(False,404)]:
                with self.subTest(public=allowed),patch.object(server.cms,'public_asset',return_value=allowed):
                    with self.assertRaises(HTTPError) as error:
                        client.open(self.base+'/media/missing.png')
                    self.assertEqual(error.exception.code,status)
                    if allowed:self.assertEqual(error.exception.headers['Location'],'https://assets.example.com/approved.png')
