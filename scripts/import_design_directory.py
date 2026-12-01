"""Build the design-file directory from read-only Figma evidence.

The authenticated account folder inventory owns membership and file metadata.
Account snapshot diffs and version records own detected changes. Fresh Figma
Plugin API reads own page/artboard structure. Missing
creation/access metadata is deliberately null; an editor is never a visitor.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text())


def safe_url(value):
    url = urlsplit(value or '')
    if url.scheme != 'https' or url.hostname not in ('figma.com', 'www.figma.com') or url.username:
        raise ValueError(f'Unexpected Figma link: {value!r}')
    return value


def safe_avatar_url(value):
    url = urlsplit(value or '')
    if url.scheme != 'https' or url.username or url.port or url.hostname not in ('s3-alpha.figma.com', 'www.gravatar.com', 'gravatar.com'):
        raise ValueError(f'Unexpected Figma avatar link: {value!r}')
    return value


def editor_profiles(names, evidence):
    profile_path = evidence / 'users.json'
    source = read(profile_path) if profile_path.exists() else {}
    profiles = {}
    for name in sorted(names):
        # Historical editor records only contain names. Use an exact unique
        # match; never guess identities from aliases or similar names.
        matches = {u['id']: u for u in source.get('users', []) if u['name'] == name}
        profile = next(iter(matches.values())) if len(matches) == 1 else None
        profiles[name] = dict(id=profile['id'] if profile else None, name=name,
                              avatarUrl=safe_avatar_url(profile['avatarUrl']) if profile and profile.get('avatarUrl') else None,
                              verifiedAt=source.get('generatedAt') if profile else None,
                              source=source.get('source') if profile else None)
    return profiles


def file_key(url):
    match = re.search(r'figma\.com/(?:design|file|board|slides)/([A-Za-z0-9]+)', url or '')
    return match[1] if match else ''


def iso_date(text):
    if not text or text in ('—', '暂无数据', '未提供'):
        return None
    datetime.strptime(text, '%Y-%m-%d %H:%M')
    return text.replace(' ', 'T') + ':00+08:00'


def clean_label(value):
    return re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', value).strip()


def import_catalog(source, evidence, output):
    # The collector's historical filenames describe its former output target.
    # This inventory is read from authenticated /v2/folders APIs, not a board.
    inventory = read(source / 'figjam-navigation-folder-discovery.json')
    live = read(source / 'figjam-navigation-live.json')
    page_snapshots = {item['key']: item for item in live['files']}
    changes = read(source / 'figjam-navigation-changelog-source.json')
    editors = read(source / 'figjam-navigation-editors-supplement.json')
    history = []
    # 'public' is the collector's full seven-root scope; 'internal' was only
    # the board's e-commerce subset. Never derive scope from a FigJam table.
    for item in changes['public']:
        key = file_key(item.get('link'))
        values = item['values']
        if not key or values[1] == '校验完成':
            continue
        change_type = values[1]
        # One historical source label is damaged, but its explicit ordinal
        # before/after values still unambiguously identify an order change.
        if '\ufffd' in change_type and all(re.fullmatch(r'序号\s+\d+', values[column]) for column in (5, 6)):
            change_type = '排序变化'
        entry = editors['scopes']['public']['entries'].get(f'{values[0]}::{key}', {})
        history.append(dict(fileKey=key, detectedAt=iso_date(values[0]), editedAt=entry.get('latestEditAt'),
                            editors=entry.get('editors', []), type=change_type, path=values[2],
                            objectType=values[3], name=clean_label(values[4]), before=values[5], after=values[6],
                            url=safe_url(item['link']), source='figma-account-diff'))
    unique = {}
    for row in history:
        signature = tuple(row[key] for key in ('fileKey', 'detectedAt', 'type', 'path', 'objectType', 'name', 'before', 'after'))
        unique.setdefault(signature, row)
    history = sorted(unique.values(), key=lambda row: row['detectedAt'] or '', reverse=True)
    output.mkdir(parents=True, exist_ok=True)
    (output / 'files').mkdir(exist_ok=True)
    files = []
    for original in inventory['files']:
        key = original['key']
        if not re.fullmatch(r'[A-Za-z0-9]+', key):
            raise ValueError('Invalid file key')
        capture_path = evidence / 'files' / f'{key}.json'
        capture = read(capture_path) if capture_path.exists() else {}
        if capture and (capture.get('fileKey') != key or not capture.get('verifiedAt')):
            raise ValueError(f'Figma evidence is missing its file identity or capture time: {key}')
        pages = capture.get('pages', page_snapshots.get(key, {}).get('pages', []))
        nodes = capture.get('nodes', [])
        if capture and (capture.get('nextOffset') is not None or len(nodes) != capture['totalNodes']):
            raise ValueError(f'Incomplete Figma structure: {key}')
        slides = [n for n in nodes if n['type'] == 'SLIDE'] if original['editorType'] == 'slides' else []
        if slides:
            # Slides exposes one canvas through the Plugin API; its slide nodes
            # are the navigable pages used by the team's source index.
            pages = slides
            nodes = []
        file_history = [row for row in history if row['fileKey'] == key]
        people = list(dict.fromkeys(user for row in file_history for user in row['editors']))
        record = dict(key=key, name=original['name'], type=original['editorType'],
                      folderId=original['folderId'], folderPath=original['folderPath'], rootId=original['rootId'],
                      url=safe_url(f'https://www.figma.com/{dict(figjam="board", slides="slides").get(original["editorType"], "design")}/{key}'),
                      modifiedAt=original.get('lastModified') or None,
                      metadataAsOf=inventory['generatedAt'], verifiedAt=capture.get('verifiedAt'),
                      creator=None, createdAt=None, visitors=None,
                      editors=people, changeCount=len(file_history),
                      pages=[dict(id=p['id'], name=p['name'], order=i) for i, p in enumerate(pages)],
                      nodeCount=len(nodes) if capture else None,
                      boardCount=len(slides) or (sum(n['type'] in ('FRAME', 'COMPONENT', 'COMPONENT_SET', 'SLIDE') for n in nodes) if capture else None),
                      structureStatus='verified' if capture else 'snapshot')
        detail = dict(fileKey=key, verifiedAt=record['verifiedAt'], pages=record['pages'], nodes=nodes,
                      history=file_history,
                      structureNote='幻灯片按演示顺序列出，可直接打开 Figma Slides 对应页面。' if slides else '画板与分区包括页面及分组内的画板、组件和分区，不展开画板内部图层。')
        (output / 'files' / f'{key}.json').write_text(json.dumps(detail, ensure_ascii=False, separators=(',', ':')))
        files.append(record)
    if len({f['key'] for f in files}) != len(files):
        raise ValueError('Source file inventory is incomplete or contains duplicates')
    catalog = dict(schemaVersion=2, generatedAt=datetime.now(timezone.utc).isoformat(),
                   source=dict(kind='figma-account', label='Figma 账户目录', url='https://www.figma.com/files',
                               metadataAsOf=inventory['generatedAt'],
                               inventoryMethod='authenticated-folder-api',
                               digest=hashlib.sha256(json.dumps(inventory, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
                               historyMethod='account-snapshot-diff', historyAsOf=changes['generatedAt'],
                               editorsMethod='figma-file-versions', editorsAsOf=editors['generatedAt']),
                   availability=dict(createdAt='当前数据源未提供文件创建时间。',
                                     creator='当前数据源未提供文件创建人。',
                                     visitors='当前数据源未提供完整访问者名单或访问日志；编辑记录不能代表访问记录。'),
                   roots=inventory['roots'],
                   folders=[dict(id=f['id'], name=f['name'], parentId=f['parentFolderId'],
                                 rootId=f['rootId'], path=f['path'], url=f'https://www.figma.com/files/folder/{f["id"]}')
                            for f in inventory['folders']],
                   files=files, history=history,
                   users=editor_profiles({name for row in history for name in row['editors']}, evidence),
                   totals=dict(files=len(files), folders=len(inventory['folders']), roots=len(inventory['roots']),
                               pages=sum(len(f['pages']) for f in files),
                               verifiedFiles=sum(f['structureStatus'] == 'verified' for f in files)))
    (output / 'catalog.json').write_text(json.dumps(catalog, ensure_ascii=False, separators=(',', ':')))
    return catalog['totals']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-state', required=True, type=Path)
    parser.add_argument('--evidence', required=True, type=Path)
    parser.add_argument('--output', type=Path, default=ROOT / 'static/design-files')
    args = parser.parse_args()
    print(json.dumps(import_catalog(args.source_state, args.evidence, args.output), ensure_ascii=False))
