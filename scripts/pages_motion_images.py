"""Create smaller same-size motion-report previews in the owned Pages build only."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
from pathlib import Path
import re

from PIL import Image


def optimize_motion_images(output):
    root = output / 'static/motion-log'
    if not root.is_dir():
        return {'converted': 0, 'savedBytes': 0}
    candidates = sorted(p for p in root.glob('*/assets/**/*.jpg') if p.is_file())

    def convert(source):
        target = source.with_suffix('.webp')
        if target.exists():
            return None
        original = source.read_bytes()
        with Image.open(io.BytesIO(original)) as image:
            buffer = io.BytesIO()
            options = {key: image.info[key] for key in ('icc_profile', 'exif') if image.info.get(key)}
            image.save(buffer, 'WEBP', quality=90, method=6, **options)
            encoded = buffer.getvalue()
            if len(encoded) >= len(original) * .95:
                return None
            with Image.open(io.BytesIO(encoded)) as preview:
                if preview.size != image.size:
                    raise ValueError('Motion preview dimensions changed')
                preview.verify()
        target.write_bytes(encoded)
        source.unlink()
        report = source.relative_to(root).parts[0]
        return {'report': report,
                'old': str(source.relative_to(root / report)),
                'new': str(target.relative_to(root / report)),
                'sourceSha256': hashlib.sha256(original).hexdigest(),
                'sha256': hashlib.sha256(encoded).hexdigest(),
                'before': len(original), 'after': len(encoded)}

    with ThreadPoolExecutor(max_workers=4) as pool:
        converted = [item for item in pool.map(convert, candidates) if item]
    groups = {}
    for item in converted:
        groups.setdefault(item['report'], {})[item['old']] = item

    index_path = root / 'index.json'
    index = json.loads(index_path.read_text())
    for report in index:
        changes = groups.get(report['id'], {})
        if report.get('cover') in changes:
            report['cover'] = changes[report['cover']]['new']
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2) + '\n')
    for report_id, changes in groups.items():
        folder = root / report_id
        article = folder / 'report.html'
        # The imported Markdown remains the exact source; only rendered URLs change.
        text = article.read_text()
        text = re.sub(r'((?:href|src|data-motion-asset)=["\'])([^"\']+)(["\'])',
                      lambda match: match[1] + changes.get(match[2], {}).get('new', match[2]) + match[3], text)
        article.write_text(text)
        provenance = folder / 'asset-sources.json'
        if provenance.exists():
            assets = json.loads(provenance.read_text())
            for asset in assets:
                key = next((key for key in ('localPath', 'path', 'dest') if key in asset), None)
                relative = asset.get(key, '')
                if key == 'dest':
                    relative = relative.removeprefix(report_id + '/')
                change = changes.get(relative)
                if change:
                    asset[key] = (report_id + '/' if key == 'dest' else '') + change['new']
                    asset['bytes' if 'bytes' in asset else 'size'] = change['after']
                    asset.update(sourceSha256=change['sourceSha256'], sourceSize=change['before'],
                                 sha256=change['sha256'])
            provenance.write_text(json.dumps(assets, ensure_ascii=False, indent=2) + '\n')
    return {'converted': len(converted), 'savedBytes': sum(x['before']-x['after'] for x in converted),
            'format': 'webp', 'quality': 90, 'method': 6, 'dimensions': 'original'}
