"""Use pixel-identical WebP copies of journal PNGs in the Pages build only."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import posixpath
import re
from urllib.parse import urlsplit

from PIL import Image


def optimize_journal_images(output):
    root = output / 'static/journal'
    if not root.is_dir():
        return {'converted': 0, 'savedBytes': 0}

    def convert(source):
        target = source.with_name(source.stem + '.lossless.webp')
        if target.exists():
            return None
        original = source.read_bytes()
        # Pillow exposes 16-bit RGB PNGs as RGB too; inspect IHDR before decoding.
        if original[:8] != b'\x89PNG\r\n\x1a\n' or len(original) < 26 or original[24] > 8:
            return None
        with Image.open(io.BytesIO(original)) as image:
            # WebP cannot preserve PNG animation or greater-than-8-bit channels here.
            if image.format != 'PNG' or image.mode not in ('RGB', 'RGBA', 'L', 'LA', 'P') \
                    or getattr(image, 'n_frames', 1) != 1 or max(image.size) > 16383:
                return None
            # WebP has no PNG gamma/chromaticity chunks. Keep unusual color spaces
            # as PNG unless an ICC profile can carry their rendering information.
            if not image.info.get('icc_profile'):
                gamma = image.info.get('gamma', .45455)
                chromaticity = image.info.get('chromaticity', (.3127, .329, .64, .33, .3, .6, .15, .06))
                if abs(gamma - .45455) > .00001 or any(abs(a - b) > .00001 for a, b in
                        zip(chromaticity, (.3127, .329, .64, .33, .3, .6, .15, .06))):
                    return None
            buffer = io.BytesIO()
            metadata = {key: image.info[key] for key in ('icc_profile', 'exif') if image.info.get(key)}
            image.save(buffer, 'WEBP', lossless=True, exact=True, method=6, **metadata)
            encoded = buffer.getvalue()
            if len(encoded) >= len(original) * .95:
                return None
            with Image.open(io.BytesIO(encoded)) as preview:
                if preview.size != image.size or preview.convert('RGBA').tobytes() != image.convert('RGBA').tobytes():
                    raise ValueError(f'Journal preview pixels changed: {source.name}')
        target.write_bytes(encoded)
        source.unlink()
        return {'source': '/' + source.relative_to(output).as_posix(),
                'preview': '/' + target.relative_to(output).as_posix(),
                'sourceSha256': hashlib.sha256(original).hexdigest(),
                'sha256': hashlib.sha256(encoded).hexdigest(),
                'sourceBytes': len(original), 'bytes': len(encoded)}

    with ThreadPoolExecutor(max_workers=4) as pool:
        converted = [item for item in pool.map(convert, sorted(root.glob('*/*.png'))) if item]
    changes = {item['source']: item['preview'] for item in converted}
    if not changes:
        return {'converted': 0, 'savedBytes': 0}

    def rewrite_url(value, parent):
        parsed = urlsplit(value)
        if parsed.scheme or parsed.netloc or not parsed.path:
            return value
        absolute = posixpath.normpath(posixpath.join(parent, parsed.path))
        replacement = changes.get(absolute)
        if replacement is None:
            return value
        if not parsed.path.startswith('/'):
            replacement = posixpath.relpath(replacement, parent)
        # Preserve query strings, fragments, and HTML entity spelling verbatim.
        return replacement + value[len(parsed.path):]

    for article in root.glob('*/*.html'):
        parent = '/' + article.parent.relative_to(output).as_posix()
        before = article.read_text()
        after = re.sub(r'(\b(?:src|href|poster)\s*=\s*["\'])([^"\']+)(["\'])',
                       lambda m: m[1] + rewrite_url(m[2], parent) + m[3], before)
        if before != after:
            article.write_text(after)

    index_path = root / 'issues.json'
    if index_path.exists():
        def rewrite(value):
            if isinstance(value, dict):
                return {key: rewrite(child) for key, child in value.items()}
            if isinstance(value, list):
                return [rewrite(child) for child in value]
            return rewrite_url(value, '/static/journal') if isinstance(value, str) else value
        index = json.loads(index_path.read_text())
        updated = rewrite(index)
        if updated != index:
            index_path.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + '\n')
    (root / 'image-previews.json').write_text(json.dumps(converted, ensure_ascii=False, indent=2) + '\n')
    return {'converted': len(converted),
            'savedBytes': sum(item['sourceBytes'] - item['bytes'] for item in converted),
            'format': 'webp', 'lossless': True, 'pixels': 'identical'}
