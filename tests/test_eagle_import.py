"""Source grouping and retry safety for local Eagle intake."""
import json
import plistlib
from contextlib import ExitStack
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from PIL import Image

import cms_content
import store
from scripts.import_eagle import apply_manifest, scan, source_key
from scripts import import_eagle


class EagleTests(unittest.TestCase):
    def test_icloud_placeholder_is_not_opened_for_hashing(self):
        with patch.object(Path, 'stat', return_value=SimpleNamespace(st_flags=0x40000000)), \
                patch.object(Path, 'open', side_effect=AssertionError('Cloud content must not be opened')):
            with self.assertRaisesRegex(OSError, 'not downloaded locally'):
                import_eagle.digest(Path('/cloud/video.mp4'))

    def test_incomplete_scan_preserves_inventory_and_never_touches_cms(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            baseline = '{"complete":true,"items":[{"id":"keep"}]}'
            (root/'inventory.json').write_text(baseline)
            manifest = root/'manifest.json'
            manifest.write_text(json.dumps({'groups':[{'sourceUrl':'https://x.com/a/status/123'}]}))
            partial = {'complete':False,'items':[], 'failures':[{'error':'iCloud content is not downloaded locally'}]}
            with patch.object(import_eagle, 'scan', return_value=partial), \
                    patch.object(import_eagle.sys, 'argv', ['import_eagle.py', str(root/'source.library'),
                        '--output',str(root),'--apply',str(manifest)]), \
                    patch.object(store, 'load_cases', side_effect=AssertionError('CMS must stay untouched')):
                self.assertEqual(import_eagle.main(), 1)
            self.assertEqual((root/'inventory.json').read_text(), baseline)
            self.assertEqual(json.loads((root/'inventory.partial.json').read_text()), partial)
            self.assertEqual(json.loads((root/'result.json').read_text())[0]['status'], 'failed')

    def test_canonical_source_keys_keep_post_identity(self):
        self.assertEqual(source_key('https://twitter.com/a/status/123/photo/2?s=1'),
                         source_key('https://x.com/b/status/123/video/1'))
        self.assertEqual(source_key('https://instagram.com/user/reel/AbC/?igsh=x'),
                         source_key('https://www.instagram.com/p/AbC/'))
        self.assertNotEqual(source_key('https://instagram.com/p/AbC/'), source_key('https://instagram.com/p/abc/'))
        self.assertEqual(source_key('https://threads.net/@a/post/AbC?x=1'), source_key('https://threads.com/@a/post/AbC'))
        self.assertEqual(source_key('https://www.youtube.com/watch?v=abcde123456&feature=share'),
                         source_key('https://youtu.be/abcde123456'))
        self.assertNotEqual(source_key('https://youtube.com/watch?v=abcde123456'),
                            source_key('https://youtube.com/watch?v=abcde123457'))

    def test_bookmarks_are_review_candidates_not_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'metadata.json').write_text('{}')
            def add(key, ext, raw=None, **extra):
                d = root/'images'/(key+'.info')
                d.mkdir(parents=True)
                (d/'metadata.json').write_text(json.dumps(dict(id=key, ext=ext, name='work', **extra)))
                if raw is not None:
                    (d/('work.'+ext)).write_bytes(raw)
            add('web', 'webloc', plistlib.dumps({'URL':'https://example.org/portfolio'}))
            add('internet', 'url', '[InternetShortcut]\r\nURL=https://example.org/page\r\n'.encode('utf-16'))
            add('meta', 'url', url='https://example.org/author')
            add('memo', '', annotation='作品 https://example.org/design')
            add('broken', 'webloc', b'<plist><dict>')
            add('private', 'url', url='http://127.0.0.1:8787/review')
            add('bad', 'url', url='javascript:alert(1)')
            add('trash', 'url', url='https://example.org/deleted', isDeleted=True)
            add('image', 'jpg', b'asset', url='https://example.org/post')
            result = scan(root)
            self.assertTrue(result['complete'])
            self.assertEqual([x['id'] for x in result['items']], ['image'])
            self.assertEqual({x['id'] for x in result['linkFailures']}, {'broken','private','bad'})
            self.assertEqual({x['id']:x['url'] for x in result['links']}, {
                'web':'https://example.org/portfolio', 'internet':'https://example.org/page',
                'meta':'https://example.org/author', 'memo':'https://example.org/design'})

    def test_reviewed_link_uses_original_media_and_keeps_one_card(self):
        with tempfile.TemporaryDirectory() as temp, ExitStack() as patches:
            root = Path(temp)
            for name, value in {'DATA':root, 'CASES':root/'cases.json', 'REJECTED':root/'rejected.json',
                                'LOCK':root/'.lock', 'MEDIA':root/'media'}.items():
                patches.enter_context(patch.object(store, name, str(value)))
            (root/'link-media').mkdir()
            image = root/'link-media'/'work.png'
            Image.new('RGB', (16, 10), 'blue').save(image)
            original = 'https://x.com/artist/status/234'
            short = 'https://example.org/short'
            inventory = {'complete': True, 'items': [], 'links': [{'id':'mark','url':short}]}
            group = {'sourceUrl':original,'links':{'mark':short},'classificationReason':'版式',
                     'fields':{'type':'graphic','title':'Test','category':'海报','tags':['版式'],
                               'description':'A poster','source':{'author':'@artist','url':original}}}
            state = root/'state.json'
            def apply():
                return apply_manifest(inventory, {'groups':[group]}, state)[0]['status']
            self.assertEqual(apply(), 'failed')
            proof = root/'source.txt'
            proof.write_text('Original author and work')
            group['evidence'] = [str(proof)]
            self.assertEqual(apply(), 'failed')
            item = {'path':'work.png','sha256':import_eagle.digest(image)}
            group['linkedMedia'] = [dict(item, path='../source.txt')]
            self.assertEqual(apply(), 'failed')
            group['linkedMedia'] = [dict(item, sha256='0'*64)]
            self.assertEqual(apply(), 'failed')
            group['linkedMedia'] = [item, item]
            inventory['links'][0]['url'] = 'https://example.org/changed'
            self.assertEqual(apply(), 'failed')
            self.assertEqual(store.load_cases(), [])
            inventory['links'][0]['url'] = short
            self.assertEqual(apply(), 'published')
            self.assertEqual(apply(), 'skipped_existing')
            case, = store.load_cases()
            self.assertEqual(case['source']['url'], original)
            self.assertEqual(len(case['media']['images']), 1)
            self.assertNotIn(short, json.dumps(cms_content.public_view(case)))
            group.pop('linkedMedia')
            self.assertEqual(apply(), 'skipped_existing')
            mapping = json.loads(state.read_text())['groups'][source_key(original)]
            self.assertEqual(mapping['cmsId'], case['id'])
            self.assertEqual(mapping['links'], {'mark':short})
            self.assertEqual(list(mapping['hashes'].values()), [item['sha256']])
            store.save_rejected([store.norm_url(original)])
            self.assertEqual(apply(), 'skipped_rejected')
            self.assertEqual(store.load_cases(), [case])

            # The cover is not the video. The public case mounts the original player.
            watch = 'https://www.youtube.com/watch?v=abcde123456'
            inventory['links'] = [{'id':'movie','url':watch}]
            Image.new('RGB', (16, 10), 'green').save(image)
            group.update(links={'movie':watch}, sourceUrl=watch, onlineVideo=True,
                         linkedMedia=[{'path':'work.png','sha256':import_eagle.digest(image)}],
                         classificationReason='节奏与转场')
            group['fields'].update(type='showcase', category='动效设计', source={'author':'@artist','url':watch})
            self.assertEqual(apply(), 'published')
            self.assertEqual(apply(), 'skipped_existing')
            video = cms_content.public_view(next(c for c in store.load_cases() if c['source']['url'] == watch))
            self.assertEqual(video['type'], 'showcase')
            self.assertEqual(video['media']['embed'], 'remote')
            self.assertNotIn('images', video['media'])
            self.assertTrue(video['media']['thumbnail'].startswith('/media/eagle-'))

    def test_grouped_images_are_published_once_and_increments_preserve_manual_edits(self):
        with tempfile.TemporaryDirectory() as temp, ExitStack() as patches:
            root = Path(temp)
            for name, value in {'DATA':str(root), 'CASES':str(root/'cases.json'),
                                'REJECTED':str(root/'rejected.json'), 'LOCK':str(root/'.lock'),
                                'MEDIA':str(root/'media')}.items():
                patches.enter_context(patch.object(store, name, value))
            library = root/'test.library'; library.mkdir()
            (library/'metadata.json').write_text('{}')
            def add(number):
                folder = library/'images'/f'{number}.info';folder.mkdir(parents=True)
                Image.new('RGB', (10, 10), (number*50, 0, 0)).save(folder/'sample.png')
                (folder/'metadata.json').write_text(json.dumps({'id':str(number),'ext':'png','name':'sample',
                    'url':'https://x.com/example/status/123/photo/'+str(number),'btime':number}))
            add(1);add(2)
            evidence = root/'evidence.txt';evidence.write_text('Original source evidence')
            group = {'sourceUrl':'https://x.com/example/status/123', 'eagleIds':['1','2'],
                     'evidence':[str(evidence)], 'fields':{'title':'Original title','description':'Verified description',
                     'category':'图标设计','tags':['图标'], 'source':{'author':'@example','url':'https://x.com/example/status/123'}}}
            state = root/'state.json'
            result = apply_manifest(scan(library), {'groups':[group]}, state)
            self.assertEqual(result[0]['status'], 'published')
            case = store.load_cases()[0]
            self.assertEqual(case['type'], 'graphic')
            self.assertEqual(len(case['media']['images']), 2)
            self.assertEqual(apply_manifest(scan(library), {'groups':[group]}, state)[0]['status'], 'skipped_existing')
            self.assertEqual(len(store.load_cases()), 1)
            edited = cms_content.change(case['id'], 'edit', {'title':'Human title','type':'video','_version':case['_version']})
            edited = cms_content.change(case['id'], 'submit', {'_version':edited['_version']})
            cms_content.change(case['id'], 'approve', {'_version':edited['_version']})
            add(3);group['eagleIds'].append('3')
            self.assertEqual(apply_manifest(scan(library), {'groups':[group]}, state)[0]['status'], 'updated')
            case = store.load_cases()[0]
            self.assertEqual(case['title'], 'Human title')
            self.assertEqual(case['type'], 'video')
            self.assertEqual(len(case['media']['images']), 3)
            self.assertEqual(len(store.load_cases()), 1)
            add(4);group['eagleIds'].append('4')
            self.assertEqual(apply_manifest(scan(library), {'groups':[group]}, state)[0]['status'], 'updated')
            self.assertEqual(store.load_cases()[0]['type'], 'video')
            store.save_rejected([store.norm_url(group['sourceUrl'])])
            self.assertEqual(apply_manifest(scan(library), {'groups':[group]}, state)[0]['status'], 'skipped_rejected')

    def test_same_media_can_have_different_editorial_purposes(self):
        items = [{'kind':'video'}, {'kind':'image'}]
        for choice in ('showcase', 'graphic'):
            self.assertEqual(import_eagle.editorial_type({'type':choice}, items, None), choice)
            self.assertEqual(import_eagle.editorial_type({}, items, {'autoType':choice}), choice)
            self.assertEqual(import_eagle.editorial_type({'type':choice}, items[:1], None), choice)
        for fields in ({}, {'type':'video'}):
            with self.assertRaisesRegex(ValueError, 'fields.type'):
                import_eagle.editorial_type(fields, items, None)

    def test_mixed_media_validation(self):
        value = {'media':{'kind':'images','items':[{'kind':'image','url':'/media/test/1.png'},
                {'kind':'video','url':'/media/test/2.mp4','thumbnail':'/media/test/cover.jpg'}]}}
        self.assertEqual(cms_content.validate(value), value)
        value['media']['items'][1]['url'] = 'javascript:alert(1)'
        with self.assertRaises(cms_content.ContentError):
            cms_content.validate(value)


if __name__ == '__main__':
    unittest.main()
