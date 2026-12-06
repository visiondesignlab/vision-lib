"""Journal publication keeps pixels, originals, links, and animation intact."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import struct
import zlib

from PIL import Image
from scripts.pages_journal_images import optimize_journal_images


class JournalImageTests(unittest.TestCase):
    def test_build_preserves_rgba_pixels_and_sources_and_rewrites_links(self):
        from test_pages import PagesTests
        fixture = PagesTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        folder = fixture.root / 'static/journal/1'
        folder.mkdir(parents=True)
        pixels = Image.new('RGBA', (96, 64))
        pixels.putdata([(x, y, 127, 0 if x % 3 == 0 else 128) for y in range(64) for x in range(96)])
        source = folder / 'image.png'
        pixels.save(source, compress_level=0)
        original = source.read_bytes()
        article = '<img src="image.png?x=1&amp;y=2#top"><a href="/static/journal/1/image.png">View</a><img src="https://example.com/image.png">'
        (folder/'article.html').write_text(article)
        (folder/'report.md').write_bytes(b'# Original\r\n![image](image.png)\r\n')
        (folder.parent/'issues.json').write_text('[{"vol":1,"cover":"/static/journal/1/image.png"}]')
        brand = fixture.root/'static/assets/brand.png'
        brand.write_bytes(original)
        result = fixture.build()
        rendered = fixture.output/'static/journal/1/image.lossless.webp'
        self.assertEqual(result['journalImages']['converted'], 1)
        with Image.open(rendered) as image:
            self.assertEqual(image.size, pixels.size)
            self.assertEqual(image.convert('RGBA').tobytes(), pixels.tobytes())
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual((fixture.output/'static/assets/brand.png').read_bytes(), original)
        self.assertEqual((fixture.output/'static/journal/1/report.md').read_bytes(), (folder/'report.md').read_bytes())
        html = (rendered.parent/'article.html').read_text()
        self.assertIn('image.lossless.webp?x=1&amp;y=2#top', html)
        self.assertIn('/vision-lib/static/journal/1/image.lossless.webp', html)
        self.assertIn('https://example.com/image.png', html)
        self.assertFalse((rendered.parent/'image.png').exists())
        index = json.loads((rendered.parent.parent/'issues.json').read_text())
        self.assertEqual(index[0]['cover'], '/static/journal/1/image.lossless.webp')
        provenance = json.loads((rendered.parent.parent/'image-previews.json').read_text())[0]
        self.assertEqual(provenance['sourceSha256'], hashlib.sha256(original).hexdigest())
        self.assertEqual(provenance['sha256'], hashlib.sha256(rendered.read_bytes()).hexdigest())

    def test_animation_high_bit_depth_and_existing_previews_are_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            folder = output/'static/journal/1'
            folder.mkdir(parents=True)
            Image.new('RGB', (20, 20), 'red').save(folder/'animated.png', save_all=True,
                append_images=[Image.new('RGB', (20, 20), 'blue')], duration=100, loop=0)
            Image.new('I;16', (20, 20), 40000).save(folder/'high-depth.png')
            Image.new('RGB', (20, 20), 'green').save(folder/'authored.png')
            (folder/'authored.lossless.webp').write_bytes(b'authored preview')
            before = {p.name:p.read_bytes() for p in folder.iterdir()}
            self.assertEqual(optimize_journal_images(output)['converted'], 0)
            self.assertEqual({p.name:p.read_bytes() for p in folder.iterdir()}, before)

    def test_palette_transparency_remains_pixel_identical(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            folder = output/'static/journal/1'
            folder.mkdir(parents=True)
            image = Image.new('P', (128, 128))
            image.putpalette([255, 0, 0, 0, 0, 255] + [0] * 762)
            image.putdata([n % 2 for n in range(128 * 128)])
            image.save(folder/'palette.png', transparency=0, compress_level=0)
            with Image.open(folder/'palette.png') as source:
                expected = source.convert('RGBA').tobytes()
            self.assertEqual(optimize_journal_images(output)['converted'], 1)
            with Image.open(folder/'palette.lossless.webp') as preview:
                self.assertEqual(preview.convert('RGBA').tobytes(), expected)

    def test_rgb_sixteen_bit_and_unusual_gamma_remain_png(self):
        from PIL.PngImagePlugin import PngInfo
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            folder = output/'static/journal/1'
            folder.mkdir(parents=True)
            def chunk(kind, data):
                return struct.pack('!I', len(data)) + kind + data + struct.pack('!I', zlib.crc32(kind + data))
            png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!IIBBBBB', 32, 32, 16, 2, 0, 0, 0))
            png += chunk(b'IDAT', zlib.compress((b'\x00' + b'\xff\xff\x80\x01\x00\x02' * 32) * 32)) + chunk(b'IEND', b'')
            (folder/'rgb16.png').write_bytes(png)
            with Image.open(folder/'rgb16.png') as image:
                self.assertEqual(image.mode, 'RGB')
            metadata = PngInfo()
            metadata.add(b'gAMA', struct.pack('!I', 100000))
            Image.new('RGB', (96, 64), 'red').save(folder/'linear.png', pnginfo=metadata, compress_level=0)
            before = {p.name:p.read_bytes() for p in folder.iterdir()}
            self.assertEqual(optimize_journal_images(output)['converted'], 0)
            self.assertEqual({p.name:p.read_bytes() for p in folder.iterdir()}, before)


if __name__ == '__main__':
    unittest.main()
