"""Newly collected old films lead the list; edits and reruns never bump entries."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import import_motion_log as importer


class MotionCollectionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.dest = self.root / 'reports'
        self.source = self.root / 'source.json'
        patcher = patch.object(importer, 'DEST', self.dest)
        patcher.start()
        self.addCleanup(patcher.stop)

    def report(self, file_id, date='2026-10-21'):
        return dict(date=date, file=dict(id=file_id, title=file_id + '.md',
            url='https://drive.google.com/file/d/' + file_id + '/view'),
            report='# Film\n\nOriginal introduction.\n\n## Analysis\n\nOriginal body.\n',
            sourcePage='https://example.com/' + file_id,
            embeds=['https://player.vimeo.com/video/123'])

    def run_import(self, rows):
        self.source.write_text(json.dumps(rows))
        with redirect_stdout(StringIO()):
            importer.import_reports(self.source)
        return json.loads((self.dest / 'index.json').read_text())

    def test_new_intake_leads_even_when_report_date_is_older(self):
        old = self.report('old')
        old.update(collectedAt='2026-11-10T10:00:00+08:00', collectionOrder=1)
        first = self.run_import([old])
        new_a = self.report('new-a', '2026-01-01')
        new_b = self.report('new-b', '2026-01-01')
        result = self.run_import([old, new_a, new_b])
        self.assertEqual([r['reportFileId'] for r in result], ['new-b', 'new-a', 'old'])
        self.assertEqual(result[-1], first[0])
        self.assertEqual([r['collectionOrder'] for r in result], [3, 2, 1])
        self.assertEqual(result[0]['collectedAt'], result[1]['collectedAt'])
        # Inputs carry no collection fields for the newly added reports: the
        # catalog must preserve their first intake on subsequent runs.
        self.assertEqual(self.run_import([new_a, old, new_b]), result)

    def test_edit_rename_and_source_reorder_keep_first_intake(self):
        old, new = self.report('old'), self.report('new', '2026-01-01')
        old.update(collectedAt='2026-11-10T10:00:00+08:00', collectionOrder=1)
        new.update(collectedAt='2026-11-11T10:00:00+08:00', collectionOrder=2)
        before = self.run_import([old, new])
        old['date'] = '2027-01-01'
        old['file']['title'] = 'renamed.md'
        old['report'] += '\nUpdated analysis.\n'
        old.update(collectedAt='2099-01-01T00:00:00Z', collectionOrder=999)
        after = self.run_import([new, old])
        self.assertEqual([r['reportFileId'] for r in after], ['new', 'old'])
        self.assertEqual(after[1]['collectedAt'], before[1]['collectedAt'])
        self.assertEqual(after[1]['collectionOrder'], 1)
        self.assertNotEqual(after[1]['sha256'], before[1]['sha256'])
        self.assertEqual((self.dest / after[1]['id'] / 'report.md').read_text(), old['report'])

    def test_timezone_offsets_sort_by_instant_and_rebuild_keeps_metadata(self):
        earlier, later = self.report('earlier'), self.report('later')
        earlier.update(collectedAt='2026-12-08T10:00:00+08:00', collectionOrder=1)
        later.update(collectedAt='2026-12-08T03:00:00Z', collectionOrder=2)
        before = self.run_import([later, earlier])
        self.assertEqual(before[0]['reportFileId'], 'later')
        (self.dest / 'index.json').unlink()
        self.assertEqual(self.run_import([earlier, later]), before)

    def test_legacy_catalog_needs_evidence_backfill_before_any_writes(self):
        old = self.report('old')
        result = self.run_import([old])
        result[0].pop('collectedAt')
        result[0].pop('collectionOrder')
        index = self.dest / 'index.json'
        index.write_text(json.dumps(result))
        before = index.read_bytes()
        old['report'] += '\nChanged content.\n'
        with self.assertRaisesRegex(ValueError, 'Backfill first collection'):
            self.run_import([old])
        self.assertEqual(index.read_bytes(), before)
        self.assertNotIn('Changed content', (self.dest / result[0]['id'] / 'report.md').read_text())


if __name__ == '__main__':
    unittest.main()
