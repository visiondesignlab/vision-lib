"""Public, content-addressed assets. Credentials never enter this module or catalog."""
import hashlib
import json
from functools import lru_cache
from pathlib import Path
import posixpath
import re
from urllib.parse import quote, unquote, urlsplit

MEDIA = {'.jpg', '.jpeg', '.png', '.webp', '.avif', '.gif', '.mp4', '.webm',
         '.mov', '.mp3', '.wav', '.pdf', '.zip', '.pptx', '.otf', '.ttf', '.woff', '.woff2'}


def storage_for(root):
    root = Path(root)
    paths = [root / 'catalog/storage.json', root / 'catalog/oss-assets.json']
    stamps = tuple(p.stat().st_mtime_ns if p.exists() else 0 for p in paths)
    return _cached_storage(str(root.resolve()), stamps)


@lru_cache(maxsize=4)
def _cached_storage(root, stamps):
    return AssetStorage(root)


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def eligible(path):
    return (path.startswith(('/static/', '/media/', '/brand_skills/'))
            and not path.startswith(('/static/vendor/', '/static/icons/'))
            and Path(path).suffix.lower() in MEDIA)


def deferred_group(path):
    """Article images are rewritten at build time; only legacy bookmarks need a map."""
    parts = path.split('/')
    if len(parts) < 5 or parts[1] != 'static' or parts[2] not in ('motion-log', 'journal'):
        return None
    # Journal cards construct this one path dynamically for each volume.
    if parts[2] == 'journal' and parts[-1] == 'cover.webp':
        return None
    return parts[2], parts[3]


class AssetStorage:
    def __init__(self, root, force=False):
        self.root = Path(root)
        config = self.root / 'catalog/storage.json'
        self.config = json.loads(config.read_text()) if config.exists() else {}
        manifest = self.root / 'catalog/oss-assets.json'
        self.entries = json.loads(manifest.read_text()).get('assets', {}) if manifest.exists() else {}
        self.enabled = force or self.config.get('enabled', False)
        self.base = self.config.get('assetBaseUrl', '').rstrip('/')
        if self.entries:
            parsed = urlsplit(self.base)
            if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise ValueError('assetBaseUrl must be a public HTTPS URL')
            for path, item in self.entries.items():
                if not eligible(path) or posixpath.normpath(path) != path:
                    raise ValueError('Invalid public asset path')
                key = item['key']
                if (not key.startswith('vision-lib/assets/') or posixpath.normpath(key) != key
                        or not re.fullmatch(r'[a-f0-9]{64}', item['sha256'])
                        or item['sha256'] not in key.split('/') or item['bytes'] < 0):
                    raise ValueError('Invalid content-addressed object')

    def url(self, value, parent='/', force=False):
        if not (self.enabled or force) or not isinstance(value, str):
            return value
        try:
            parsed = urlsplit(value)
        except ValueError:
            return value
        if parsed.scheme or parsed.netloc or not parsed.path:
            return value
        path = posixpath.normpath(posixpath.join(parent, unquote(parsed.path)))
        item = self.entries.get(path)
        if not item:
            return value
        return self.base + '/' + quote(item['key'], safe='/@-._~') + value[len(parsed.path):]

    def source_matches(self, path, source):
        item = self.entries.get(path)
        return bool(item and digest(source) == item.get('sourceSha256', item['sha256']))

    def mapped(self, path):
        return self.enabled and path in self.entries

    def public_map(self):
        return {path: self.url(path) for path in self.entries} if self.enabled else {}

    def rewrite_data(self, value, parent='/'):
        if isinstance(value, dict):
            rewritten = {k: self.rewrite_data(v, parent) for k, v in value.items()}
            # Imported provenance may describe the original JPEG/PNG. Keep those
            # source facts, but report the bytes/hash actually delivered by OSS.
            if 'sha256' in value:
                for field in ('localPath', 'path', 'dest', 'src', 'href'):
                    relative = value.get(field)
                    if not isinstance(relative, str): continue
                    if field == 'dest':
                        relative = relative.removeprefix(posixpath.basename(parent) + '/')
                    item = self.entries.get(posixpath.normpath(posixpath.join(parent, relative)))
                    if item and self.enabled:
                        rewritten[field] = self.url(relative, parent)
                        if value['sha256'] != item['sha256']:
                            rewritten['sourceSha256'] = value['sha256']
                            size_key = 'bytes' if 'bytes' in value else 'size'
                            if size_key in value:
                                rewritten['sourceSize'] = value[size_key]
                                rewritten[size_key] = item['bytes']
                            rewritten['sha256'] = item['sha256']
                        break
            return rewritten
        if isinstance(value, list):
            return [self.rewrite_data(v, parent) for v in value]
        return self.url(value, parent) if isinstance(value, str) else value

    def rewrite_text(self, text, parent):
        text = re.sub(r'(\b(?:src|href|poster|data-motion-asset)\s*=\s*["\'])([^"\']+)(["\'])',
                      lambda m: m[1] + self.url(m[2], parent) + m[3], text)
        return re.sub(r'(url\(\s*["\']?)([^)"\']+)(["\']?\s*\))',
                      lambda m: m[1] + self.url(m[2], parent) + m[3], text)

    def apply_build(self, output):
        if not self.enabled:
            return
        for target in output.rglob('*'):
            if not target.is_file():
                continue
            path = '/' + target.relative_to(output).as_posix()
            if eligible(path):
                item = self.entries.get(path)
                if not item or digest(target) != item['sha256']:
                    raise ValueError(f'Asset not synchronized to OSS: {path}. Run scripts/sync_oss_assets.py first.')
                target.unlink()
            elif target.suffix in ('.json', '.html', '.css'):
                parent = posixpath.dirname(path)
                before = target.read_text()
                if target.suffix == '.json':
                    value = json.loads(before)
                    if path == '/static/motion-log/index.json':
                        for report in value:
                            if isinstance(report.get('cover'), str):
                                report['cover'] = self.url(report['cover'], posixpath.join(parent, report['id']))
                    after = json.dumps(self.rewrite_data(value, parent), ensure_ascii=False, separators=(',', ':'))
                else:
                    after = self.rewrite_text(before, parent)
                if after != before:
                    target.write_text(after)
        # Small UI sprites and PDF.js runtime resources intentionally remain same-origin.
        # Keep growing article collections out of the shared bootstrap. Their
        # HTML/data already contains final URLs; old image bookmarks load one shard.
        base = self.base + '/vision-lib/assets/'
        core, groups = {}, {}
        for path, url in self.public_map().items():
            group = deferred_group(path)
            target = core if group is None else groups.setdefault(group, {})
            target[path] = url.removeprefix(base)
        mapping = json.dumps(core, ensure_ascii=True, separators=(',', ':'))
        # Expand the shared prefix once. Values remain absolute URLs, compatible
        # with existing consumers and with a cached copy of site.js during rollout.
        script = ('window.VISION_ASSETS=Object.fromEntries(Object.entries(' + mapping +
                  ').map(([path,key])=>[path,' + json.dumps(base) + '+key]));\n')
        (output / 'static/asset-map.js').write_text(script)
        for (section, item), assets in groups.items():
            target = output / 'static/asset-maps' / section / (item + '.json')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps({'base': base, 'assets': assets}, ensure_ascii=True, separators=(',', ':')))
