"""Publication previews preserve source data, dimensions and working image links."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image
from scripts import build_pages


class MotionPreviewTests(unittest.TestCase):
    def test_build_rewrites_previews_without_changing_originals_or_other_assets(self):
        from test_pages import PagesTests
        fixture = PagesTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        report = fixture.root / 'static/motion-log/example'
        image = report / 'assets/frames/frame.jpg'
        image.parent.mkdir(parents=True)
        pixels = Image.new('RGB', (320, 180))
        pixels.putdata([(x % 256, y % 256, (x+y) % 256) for y in range(180) for x in range(320)])
        pixels.save(image, quality=100, subsampling=0)
        original = image.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        markdown = b'# Original report\n![Frame](../frames/frame.jpg)\n'
        (report / 'report.md').write_bytes(markdown)
        (report / 'report.html').write_text('<a data-motion-asset="assets/frames/frame.jpg" href="assets/frames/frame.jpg"><img data-motion-asset="assets/frames/frame.jpg" src="assets/frames/frame.jpg"></a>')
        (report / 'asset-sources.json').write_text(json.dumps([dict(localPath='assets/frames/frame.jpg',
            sourcePath='../frames/frame.jpg', driveFileId='source-id', sha256=digest, size=len(original)),
            dict(path='assets/frames/frame.jpg', sha256=digest, bytes=len(original)),
            dict(dest='example/assets/frames/frame.jpg', sha256=digest, bytes=len(original))]))
        (report.parent / 'index.json').write_text(json.dumps([dict(id='example', cover='assets/frames/frame.jpg')]))
        brand = fixture.root / 'static/assets/brand.jpg'
        brand.write_bytes(original)
        result = fixture.build()
        preview = fixture.output / 'static/motion-log/example/assets/frames/frame.webp'
        self.assertEqual(result['motionImages']['converted'], 1)
        self.assertGreater(result['motionImages']['savedBytes'], 0)
        with Image.open(preview) as rendered:
            self.assertEqual(rendered.size, (320, 180))
            self.assertEqual(rendered.format, 'WEBP')
        self.assertEqual(image.read_bytes(), original)
        self.assertEqual((fixture.output / 'static/assets/brand.jpg').read_bytes(), original)
        published = fixture.output / 'static/motion-log/example'
        self.assertEqual((published/'report.md').read_bytes(), markdown)
        self.assertNotIn('frame.jpg', (published/'report.html').read_text())
        self.assertIn('frame.webp', (published/'report.html').read_text())
        index = json.loads((published.parent/'index.json').read_text())
        self.assertEqual(index[0]['cover'], 'assets/frames/frame.webp')
        record = json.loads((published/'asset-sources.json').read_text())[0]
        self.assertEqual(record['sourceSha256'], digest)
        self.assertEqual(record['sha256'], hashlib.sha256(preview.read_bytes()).hexdigest())
        self.assertEqual(record['driveFileId'], 'source-id')
        all_records = json.loads((published/'asset-sources.json').read_text())
        self.assertEqual(all_records[1]['path'], 'assets/frames/frame.webp')
        self.assertEqual(all_records[2]['dest'], 'example/assets/frames/frame.webp')
        self.assertEqual(all_records[1]['bytes'], preview.stat().st_size)

    def test_direct_asset_paths_are_relative_to_the_report(self):
        from scripts.pages_motion_images import optimize_motion_images
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = root/'static/motion-log/example'
            (report/'assets').mkdir(parents=True)
            Image.new('RGB', (400, 400), 'blue').save(report/'assets/frame.jpg', quality=100)
            (report/'report.html').write_text('<img src="assets/frame.jpg">')
            (report.parent/'index.json').write_text('[{"id":"example","cover":"assets/frame.jpg"}]')
            result = optimize_motion_images(root)
            self.assertEqual(result['converted'], 1)
            self.assertIn('assets/frame.webp', (report/'report.html').read_text())
            self.assertEqual(json.loads((report.parent/'index.json').read_text())[0]['cover'], 'assets/frame.webp')

    def test_existing_webp_is_not_replaced(self):
        from scripts.pages_motion_images import optimize_motion_images
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = root/'static/motion-log/example'
            images = report/'assets/frames'
            images.mkdir(parents=True)
            source = images/'frame.jpg'
            Image.new('RGB', (20, 20), 'red').save(source)
            authored = images/'frame.webp'
            authored.write_bytes(b'authored-webp')
            (report.parent/'index.json').write_text('[]')
            result = optimize_motion_images(root)
            self.assertEqual(result['converted'], 0)
            self.assertTrue(source.exists())
            self.assertEqual(authored.read_bytes(), b'authored-webp')


if __name__ == '__main__':
    unittest.main()
