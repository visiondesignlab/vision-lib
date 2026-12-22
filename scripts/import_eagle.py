#!/usr/bin/env python3
"""Read an Eagle library; publish source-verified groups through the CMS lifecycle.

Scan is read-only. --apply requires an editorial manifest with original-post
evidence. Internal source paths and mappings remain in ignored output files.
"""
import argparse
import hashlib
import ipaddress
import json
from pathlib import Path
import plistlib
import re
import shutil
import stat
import subprocess
import sys
from urllib.parse import parse_qs, urlsplit
from xml.parsers.expat import ExpatError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cms_content
import media_delivery
import mediautil
import store

IMAGES = {'png', 'jpg', 'jpeg', 'webp', 'gif'}
VIDEOS = {'mp4', 'mov', 'webm'}
BOOKMARKS = {'url', 'webloc', 'website', 'bookmark', 'link', 'html', 'htm', 'txt', 'md', ''}


def require_local(path):
    # macOS can report a file's size while its content is only in iCloud.
    # Opening it would synchronously wait for FileProvider to download it.
    if getattr(Path(path).stat(), 'st_flags', 0) & getattr(stat, 'SF_DATALESS', 0x40000000):
        raise OSError('iCloud content is not downloaded locally: ' + str(path))


def digest(path):
    require_local(path)
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def source_key(url):
    parsed = urlsplit(url or '')
    host = (parsed.hostname or '').lower().removeprefix('www.')
    path = parsed.path.rstrip('/')
    if host in {'youtube.com', 'm.youtube.com', 'youtu.be'}:
        video = parse_qs(parsed.query).get('v', [''])[0] if path == '/watch' else path.split('/')[-1]
        if re.fullmatch(r'[\w-]{11}', video):
            return 'youtube.com/watch?v=' + video
    if host == 'player.vimeo.com' and re.fullmatch(r'/video/\d+', path):
        return 'vimeo.com/' + path.split('/')[-1]
    if host in {'x.com', 'twitter.com', 'mobile.twitter.com'}:
        match = re.search(r'/status(?:es)?/(\d+)', path)
        if match:
            return 'x.com/status/' + match[1]
    if host == 'instagram.com':
        match = re.search(r'/(?:reel|reels|p)/([^/]+)', path)
        if match:
            return 'instagram.com/p/' + match[1]
    if host in {'threads.net', 'threads.com'}:
        match = re.search(r'/post/([^/]+)', path)
        if match:
            return 'threads.com/post/' + match[1]
        host = 'threads.com'
    if host not in {'x.com', 'twitter.com', 'mobile.twitter.com', 'threads.com', 'instagram.com'}:
        query = parse_qs(parsed.query)
        for param in ('id', 'post_id', 'video_id', 'item_id'):
            if param in query:
                return host + path + '?' + param + '=' + query[param][0]
    return host + path


def web_link(value):
    value = cms_content.safe_url(value.strip())
    parsed = urlsplit(value)
    host = (parsed.hostname or '').rstrip('.')
    if (not host or parsed.username is not None or ('.' not in host and ':' not in host)
            or host.endswith(('.local', '.localhost'))):
        raise ValueError('A public web address is required')
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return value
    if not address.is_global:
        raise ValueError('Private addresses are not link candidates')
    return value


def note_url(data):
    for field in ('annotation', 'name'):
        found = re.findall(r'https?://[^\s<>"，。]+', str(data.get(field) or ''), re.I)
        if len(found) == 1:
            return found[0]
    return ''


def bookmark_url(metadata, data, ext):
    # Eagle often stores the address only in metadata. Never launch a shortcut.
    if data.get('url'):
        return web_link(data['url'])
    note = note_url(data)
    if note:
        return web_link(note)
    if ext not in {'url', 'webloc', 'txt', 'md'}:
        raise ValueError('No web address in bookmark metadata')
    candidates = [p for p in metadata.parent.iterdir() if p.suffix.lower() == '.' + ext]
    if len(candidates) != 1 or candidates[0].is_symlink():
        raise ValueError('Missing or ambiguous shortcut file')
    path = candidates[0]
    require_local(path)
    if path.stat().st_size > 256 * 1024:
        raise ValueError('Shortcut too large')
    raw = path.read_bytes()
    if ext == 'webloc':
        value = plistlib.loads(raw)
        return web_link(value.get('URL', '') if isinstance(value, dict) else '')
    text = raw.decode('utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig')
    match = re.search(r'(?im)^URL[ \t]*=[ \t]*(.+)$', text) if ext == 'url' else None
    return web_link(match[1] if match else text)


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    temporary.replace(path)


def scan(library):
    library = Path(library).resolve()
    if not (library / 'metadata.json').is_file():
        raise ValueError('Eagle library metadata is unavailable')
    items, failures, links, link_failures = [], [], [], []
    for metadata in sorted((library / 'images').glob('*.info/metadata.json')):
        try:
            require_local(metadata)
            data = json.loads(metadata.read_text())
            if data.get('isDeleted'):
                continue
            ext = (data.get('ext') or '').lower().lstrip('.')
            note = note_url(data)
            bookmark = ext in BOOKMARKS or (not data.get('url') and note)
            if bookmark or (note and note != data.get('url')):
                try:
                    url = bookmark_url(metadata, data, ext) if bookmark else web_link(note)
                    links.append({'id': data['id'], 'kind': 'link', 'url': url, 'sourceKey': source_key(url),
                                  'metadataSha256': digest(metadata), 'addedAt': data.get('btime', 0)})
                except (ValueError, TypeError, AttributeError, ExpatError) as error:
                    link_failures.append({'id': data.get('id'), 'error': str(error)})
            if bookmark:
                continue
            if ext not in IMAGES | VIDEOS:
                raise ValueError('Unsupported asset format: ' + ext)
            if not data.get('url'):
                raise ValueError('Missing original source URL')
            cms_content.safe_url(data['url'])
            path = (metadata.parent / (data['name'] + '.' + data['ext'])).resolve()
            if not path.is_relative_to(library) or not path.is_file():
                raise ValueError('Source asset is unavailable')
            items.append({'id': data['id'], 'name': data['name'], 'path': str(path),
                          'kind': 'video' if ext in VIDEOS else 'image', 'ext': ext,
                          'url': data['url'], 'sourceKey': source_key(data['url']),
                          'sha256': digest(path), 'metadataSha256': digest(metadata),
                          'addedAt': data.get('btime', 0)})
        except (ValueError, KeyError, OSError) as error:
            failures.append({'metadata': str(metadata), 'error': str(error)})
    items.sort(key=lambda item: (item['addedAt'], item['id']))
    links.sort(key=lambda item: (item['addedAt'], item['id']))
    return {'library': str(library), 'checkedAt': store.now_iso(), 'complete': not failures,
            'links': links, 'linkFailures': link_failures,
            'items': items, 'failures': failures}


def copy_media(items, key):
    folder = Path(store.MEDIA) / ('eagle-' + hashlib.sha256(key.encode()).hexdigest()[:16])
    folder.mkdir(parents=True, exist_ok=True)
    media_items = []
    for item in items:
        source = Path(item['path'])
        if digest(source) != item['sha256']:
            raise ValueError('Eagle asset changed during import: ' + item['id'])
        filename = item['id'] + '-' + item['sha256'][:10] + '.' + item['ext']
        target = folder / filename
        if not target.exists():
            shutil.copy2(source, target)
        if digest(target) != item['sha256']:
            raise ValueError('Copied media checksum mismatch')
        entry = {'kind': item['kind'], 'url': '/media/' + folder.name + '/' + filename}
        if item['kind'] == 'video':
            info = mediautil.probe(str(target))
            if not info.get('width') or not info.get('duration'):
                raise ValueError('Video is not playable: ' + item['id'])
            thumbnail = target.with_suffix('.jpg')
            if not thumbnail.exists():
                subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(min(1, info['duration']/2)),
                                '-i', str(target), '-frames:v', '1', '-vf', 'scale=1280:-2',
                                '-q:v', '3', '-y', str(thumbnail)], check=True)
            entry['thumbnail'] = '/media/' + folder.name + '/' + thumbnail.name
        else:
            from PIL import Image
            with Image.open(target) as image:
                image.verify()
        media_items.append(entry)
    first = media_items[0]
    media = {'kind': 'video' if len(items) == 1 and first['kind'] == 'video' else 'images',
             'thumbnail': first.get('thumbnail', first['url'])}
    if media['kind'] == 'video':
        media['video'] = first['url']
        info = mediautil.probe(str(folder / Path(first['url']).name))
        media['specs'] = {'resolution': f"{info['width']}×{info['height']}", 'duration_s': info['duration']}
    elif all(item['kind'] == 'image' for item in items):
        media['images'] = [item['url'] for item in media_items]
    else:
        media['items'] = media_items
    return media


def editorial_type(fields, items, previous):
    """Use the editor's decision, retaining compatibility with older manifests."""
    decision = fields.get('type') or (previous or {}).get('autoType')
    if decision:
        if decision not in ('showcase', 'graphic'):
            raise ValueError('Eagle fields.type must be showcase or graphic')
        return decision
    if all(item['kind'] == 'image' for item in items):
        return 'graphic'
    if len(items) == 1:
        return 'showcase'
    raise ValueError('Review this collection and set fields.type to showcase or graphic')


def linked_asset(entry, root):
    """Only reviewed, locally staged assets can enter the existing media pipeline."""
    if root.is_symlink() or Path(entry['path']).is_absolute():
        raise ValueError('Invalid staged link media')
    path = (root / entry['path']).resolve(strict=True)
    ext = path.suffix.lower().lstrip('.')
    if not path.is_relative_to(root.resolve()) or not path.is_file() or ext not in IMAGES | VIDEOS:
        raise ValueError('Invalid staged link media')
    checksum = digest(path)
    if checksum != entry['sha256']:
        raise ValueError('Linked media changed since review')
    return {'id': 'link-' + checksum, 'sha256': checksum, 'path': str(path), 'ext': ext,
            'kind': 'video' if ext in VIDEOS else 'image'}


def require_evidence(group):
    evidence = [Path(path) for path in group.get('evidence', [])]
    if not evidence or not all(path.is_file() and path.stat().st_size for path in evidence):
        raise ValueError('Saved original-post evidence is required')


def apply_manifest(inventory, manifest, state_path, media_root=None):
    if inventory.get('failures') or inventory.get('complete') is False:
        return [{'sourceKey': source_key(group['sourceUrl']), 'status': 'failed',
                 'error': 'Source scan is incomplete; preserve existing CMS media and retry after source files are available.'}
                for group in manifest['groups']]
    state = json.loads(state_path.read_text()) if state_path.exists() else {'version': 1, 'groups': {}}
    lookup = {item['id']: item for item in inventory['items']}
    bookmarks = {item['id']: item for item in inventory.get('links', [])}
    result = []
    for group in manifest['groups']:
        key = source_key(group['sourceUrl'])
        try:
            ordered = [lookup[item_id] for item_id in group.get('eagleIds', [])]
            links = group.get('links', {})
            if links:
                web_link(group['sourceUrl'])
                for link_id, url in links.items():
                    if bookmarks[link_id]['url'] != url:
                        raise ValueError('Bookmark changed since review')
                if not group.get('classificationReason') or group.get('fields', {}).get('type') not in ('graphic', 'showcase'):
                    raise ValueError('Review the linked work and set its section and reason')
                for entry in group.get('linkedMedia', []):
                    position = entry.get('position', len(ordered))
                    if not 0 <= position <= len(ordered):
                        raise ValueError('Linked media position is out of range')
                    ordered.insert(position, linked_asset(entry, media_root or state_path.parent / 'link-media'))
            elif group.get('linkedMedia') or group.get('onlineVideo'):
                raise ValueError('Missing reviewed Eagle bookmark')
            seen = set()
            items = [item for item in ordered if item['sha256'] not in seen and not seen.add(item['sha256'])]
            hashes = {item['id']: item['sha256'] for item in ordered}
            urls = [group['sourceUrl'], *links.values(), *(item['url'] for item in ordered if 'url' in item)]
            aliases = {source_key(url) for url in urls}
            existing = [c for c in store.load_cases() if source_key(c.get('source', {}).get('url')) in aliases]
            previous = state['groups'].get(key)
            if len(existing) > 1:
                raise ValueError('Multiple existing CMS records for this source; preserve them for reconciliation')
            rejected = set(store.load_rejected())
            if any(store.norm_url(url) in rejected for url in urls):
                result.append({'sourceKey': key, 'status': 'skipped_rejected'})
                continue
            if links:
                require_evidence(group)
            if existing and previous and (links or previous.get('links')):
                # A bookmark for an existing post is not a replacement gallery.
                old_hashes = previous.get('hashes', {})
                if not set(hashes.values()) - set(old_hashes.values()):
                    hashes = old_hashes
                elif not set(old_hashes.values()) <= set(hashes.values()):
                    raise ValueError('Include all existing assets before adding linked media')
            if len(items) > 30 or (not items and not (links and existing)):
                raise ValueError('A source group must contain 1–30 distinct assets')
            link_map = {**(previous or {}).get('links', {}), **links}
            link_fields = {'links': link_map} if link_map else {}
            if existing and previous and previous.get('ownership') == 'eagle' and not previous.get('publishedAt') and previous.get('hashes') == hashes:
                current = cms_content.admin_view(existing[0])
                if current['status'] == 'draft':
                    current = cms_content.change(current['id'], 'submit', {'_version': current['_version']})
                if current['status'] == 'pending':
                    current = cms_content.change(current['id'], 'approve', {'_version': current['_version']})
                if current['status'] != 'published':
                    raise ValueError('Interrupted import no longer has a publishable status')
                previous['publishedAt'] = current['published_at']
                save(state_path, state)
                result.append({'sourceKey': key, 'status': 'published', 'cmsId': current['id'], 'resumed': True})
                continue
            if existing and (not previous or previous.get('ownership') != 'eagle' or previous.get('hashes') == hashes):
                state['groups'][key] = {**(previous or {}), **link_fields, 'cmsId': existing[0]['id'], 'hashes': hashes,
                                        'aliases': sorted(aliases.union((previous or {}).get('aliases', []))),
                                        'ownership': (previous or {}).get('ownership', 'existing'),
                                        'checkedAt': store.now_iso()}
                save(state_path, state)
                result.append({'sourceKey': key, 'status': 'skipped_existing', 'cmsId': existing[0]['id']})
                continue
            if previous and not existing:
                raise ValueError('Previously imported CMS record is missing; do not recreate automatically')
            if not existing:
                duplicate = next((g for k, g in state['groups'].items() if k != key and set(hashes.values()).issubset(set(g.get('hashes', {}).values()))), None)
                if duplicate:
                    result.append({'sourceKey': key, 'status': 'skipped_same_media', 'cmsId': duplicate['cmsId']})
                    continue
            if existing and (existing[0].get('revision') or existing[0]['status'] != 'published'):
                raise ValueError('Existing record has an unpublished revision or status; preserve it')
            if not links:
                require_evidence(group)
            fields = cms_content.validate(group['fields'])
            if not all(fields.get(k) for k in ('title', 'description', 'category', 'tags')) or not fields.get('source', {}).get('author'):
                raise ValueError('Title, description, category, tags and verified author are required')
            fields['source']['url'] = group['sourceUrl']
            fields['type'] = editorial_type(fields, items, previous)
            if group.get('onlineVideo') and (not media_delivery.provider(group['sourceUrl'])
                    or len(items) != 1 or items[0]['kind'] != 'image'):
                raise ValueError('An original video player requires a supported source and one verified cover')
            fields['media'] = copy_media(items, key)
            if group.get('onlineVideo'):
                fields['media'] = {'kind': 'video', 'embed': 'remote', 'thumbnail': fields['media']['thumbnail']}
            if group.get('remoteVideo') and fields['type'] == 'showcase' and fields['media'].get('video'):
                cms_content.safe_url(group['remoteVideo'])
                fields['media']['remote_video'] = group['remoteVideo']
            if existing:
                # Preserve manual moves even when a later scan adds or replaces media.
                patch = {'media': fields['media'], '_version': existing[0]['_version']}
                if existing[0]['type'] == previous.get('autoType'):
                    patch['type'] = fields['type']
                else:
                    # Remember the last automated choice, even if today's suggestion
                    # happens to agree with a manual move.
                    fields['type'] = previous.get('autoType')
                current = cms_content.change(existing[0]['id'], 'edit', patch)
            else:
                current = cms_content.create(fields)
            # Record the ID before lifecycle transitions so a retry cannot duplicate it.
            state['groups'][key] = {**link_fields, 'cmsId': current['id'], 'hashes': hashes,
                                    'aliases': sorted(aliases.union((previous or {}).get('aliases', []))),
                                    'ownership': 'eagle', 'autoType': fields['type'],
                                    'sourceUrl': group['sourceUrl'], 'checkedAt': store.now_iso()}
            save(state_path, state)
            current = cms_content.change(current['id'], 'submit', {'_version': current['_version']})
            current = cms_content.change(current['id'], 'approve', {'_version': current['_version']})
            state['groups'][key]['publishedAt'] = current['published_at']
            save(state_path, state)
            result.append({'sourceKey': key, 'status': 'updated' if existing else 'published',
                           'cmsId': current['id'], 'type': current['type'], 'title': current['title'], 'assets': len(items)})
        except Exception as error:
            result.append({'sourceKey': key, 'status': 'failed', 'error': str(error)})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('library', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--apply', type=Path)
    parser.add_argument('--state', type=Path, default=ROOT/'output/eagle-intake/state.json')
    args = parser.parse_args()
    inventory = scan(args.library)
    # A partial scan must never replace the last complete source inventory.
    save(args.output/('inventory.json' if inventory['complete'] else 'inventory.partial.json'), inventory)
    if args.apply:
        result = apply_manifest(inventory, json.loads(args.apply.read_text()), args.state, args.apply.parent / 'link-media')
        save(args.output/'result.json', result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(not inventory['complete'] or any(item['status'] == 'failed' for item in result))
    print(json.dumps({'items': len(inventory['items']), 'sources': len({i['sourceKey'] for i in inventory['items']}),
                      'links': len(inventory['links']), 'linkFailures': inventory['linkFailures'],
                      'failures': inventory['failures']}, ensure_ascii=False))
    return 0 if inventory['complete'] else 2


if __name__ == '__main__':
    sys.exit(main())
