"""Check completeness and provenance of the imported Figma directory."""
import json
from datetime import datetime
from pathlib import Path
import tempfile
import unittest

from scripts.import_design_directory import editor_profiles, import_catalog, safe_avatar_url, safe_url

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'static/design-files'


class DesignFilesTests(unittest.TestCase):
    def test_catalog_and_file_details_are_consistent(self):
        catalog = json.loads((DATA / 'catalog.json').read_text())
        files = catalog['files']
        self.assertEqual(len(files), catalog['totals']['files'])
        self.assertEqual(len({f['key'] for f in files}), len(files))
        self.assertEqual(sum(len(f['pages']) for f in files), catalog['totals']['pages'])
        self.assertEqual(catalog['source']['kind'], 'figma-account')
        self.assertNotIn('boardUrl', catalog['source'])
        self.assertNotIn('boardFiles', catalog['totals'])
        folders = {f['id']: f for f in catalog['folders']}
        for file in files:
            with self.subTest(file=file['name']):
                self.assertIn(file['folderId'], folders)
                detail = json.loads((DATA / 'files' / (file['key'] + '.json')).read_text())
                self.assertEqual(detail['fileKey'], file['key'])
                self.assertEqual(detail['pages'], file['pages'])
                pages = {p['id'] for p in detail['pages']}
                self.assertEqual(len(pages), len(detail['pages']))
                self.assertEqual(len({n['id'] for n in detail['nodes']}), len(detail['nodes']))
                self.assertTrue(all(n['pageId'] in pages for n in detail['nodes']))
                if file['structureStatus'] == 'verified':
                    self.assertTrue(file['verifiedAt'])
                    datetime.fromisoformat(file['verifiedAt'].replace('Z', '+00:00'))
                    self.assertEqual(file['nodeCount'], len(detail['nodes']))
                else:
                    self.assertIsNone(file['nodeCount'])
                    self.assertEqual(detail['nodes'], [])
                self.assertEqual(len(detail['history']), file['changeCount'])
                self.assertTrue(all(h['fileKey'] == file['key'] for h in detail['history']))
                self.assertIsNone(file['creator'])
                self.assertIsNone(file['createdAt'])
                self.assertIsNone(file['visitors'])
                safe_url(file['url'])
        for folder in folders.values():
            seen = {folder['id']}
            parent = folder['parentId']
            while parent:
                self.assertNotIn(parent, seen, 'Folder cycle')
                seen.add(parent)
                parent = folders[parent]['parentId']

    def test_history_has_independent_detection_and_edit_provenance(self):
        catalog = json.loads((DATA / 'catalog.json').read_text())
        self.assertGreater(len(catalog['history']), 0)
        signatures = set()
        for row in catalog['history']:
            signature = tuple(row[key] for key in ('fileKey', 'detectedAt', 'type', 'path', 'objectType', 'name', 'before', 'after'))
            self.assertNotIn(signature, signatures)
            signatures.add(signature)
            self.assertNotEqual(row['type'], '校验完成')
            self.assertNotIn('\ufffd', row['type'])
            self.assertEqual(row['source'], 'figma-account-diff')
            datetime.fromisoformat(row['detectedAt'])
            if row['editedAt']:
                datetime.fromisoformat(row['editedAt'].replace('Z', '+00:00'))
            self.assertIsInstance(row['editors'], list)
            safe_url(row['url'])

    def test_account_inventory_owns_membership_and_metadata_without_board_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evidence = root / 'evidence'
            (evidence / 'files').mkdir(parents=True)
            original = dict(key='AccountFile', name='账户里的名称', editorType='figma', folderId='123',
                            folderPath='设计', rootId='123', lastModified='2026-11-24T09:00:00Z')
            inventory = dict(generatedAt='2026-11-24T10:00:00Z', rootIds=['123'], roots=[dict(id='123',name='设计')],
                             folders=[dict(id='123',name='设计',parentFolderId='',rootId='123',path='设计')], files=[original])
            # A stale derived navigation list cannot rename a current file or
            # restore a deleted file to the account directory.
            live = dict(files=[dict(key='AccountFile',name='旧名称',pages=[]), dict(key='DeletedFile',pages=[])])
            change = dict(values=['2026-11-24 18:00','重命名','设计','文件','账户里的名称','旧名称','账户里的名称'],
                          link='https://www.figma.com/design/AccountFile')
            sources = {'folder-discovery': inventory, 'live': live,
                       'changelog-source': dict(generatedAt=inventory['generatedAt'],public=[change]),
                       'editors-supplement': dict(generatedAt=inventory['generatedAt'],scopes={'public':{'entries':{}}})}
            for suffix, data in sources.items():
                (root / f'figjam-navigation-{suffix}.json').write_text(json.dumps(data))
            output = root / 'result'
            import_catalog(root, evidence, output)
            result = json.loads((output / 'catalog.json').read_text())
            self.assertEqual([f['key'] for f in result['files']], ['AccountFile'])
            self.assertEqual(result['files'][0]['name'], original['name'])
            self.assertEqual(result['files'][0]['modifiedAt'], original['lastModified'])
            self.assertEqual(result['source']['metadataAsOf'], inventory['generatedAt'])
            self.assertEqual(len(result['history']), 1)
            self.assertEqual(result['history'][0]['source'], 'figma-account-diff')

    def test_untrusted_navigation_links_cannot_become_executable_links(self):
        for url in ['javascript:alert(1)', 'https://evil.example/file/a', 'https://www.figma.com@evil.example/a', 'http://www.figma.com/file/a']:
            with self.subTest(url=url), self.assertRaises(ValueError):
                safe_url(url)

    def test_avatar_profiles_cover_every_editor_without_guessing_identity(self):
        catalog = json.loads((DATA / 'catalog.json').read_text())
        editors = {name for row in catalog['history'] for name in row['editors']}
        self.assertEqual(set(catalog['users']), editors)
        for name, user in catalog['users'].items():
            self.assertEqual(user['name'], name)
            if user['avatarUrl']:
                safe_avatar_url(user['avatarUrl'])
                self.assertTrue(user['id'])
                self.assertTrue(user['verifiedAt'])
        with tempfile.TemporaryDirectory() as tmp:
            evidence = Path(tmp)
            (evidence / 'users.json').write_text(json.dumps({'users': [
                {'id':'1','name':'Same Name','avatarUrl':'https://s3-alpha.figma.com/profile/one'},
                {'id':'2','name':'Same Name','avatarUrl':'https://s3-alpha.figma.com/profile/two'}
            ]}))
            result = editor_profiles({'Same Name','Unknown'}, evidence)
            self.assertIsNone(result['Same Name']['avatarUrl'])
            self.assertIsNone(result['Unknown']['avatarUrl'])
        for url in ['javascript:alert(1)', 'data:image/svg+xml,a', 'https://evil.example/avatar.png', 'http://s3-alpha.figma.com/profile/a']:
            with self.subTest(url=url), self.assertRaises(ValueError):
                safe_avatar_url(url)


if __name__ == '__main__':
    unittest.main()
