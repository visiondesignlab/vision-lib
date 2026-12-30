#!/usr/bin/env python3
"""Build a backend-free Pages site, preserving project paths and deep links."""
import argparse
import hashlib
import json
import os
from urllib.parse import urlsplit, urljoin
from pathlib import Path
import re
import shutil
import urllib.request
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from media_delivery import excluded_backups
from scripts.design_tools_release import install as install_design_tools
from scripts.pages_motion_images import optimize_motion_images
from scripts.pages_journal_images import optimize_journal_images
from asset_storage import AssetStorage, eligible
from scripts.check_public_credentials import assert_clean, local_secrets
PRIVATE = {'discovery', 'revision', 'review_log', 'notes', '_version', 'origin'}


def prefix(value, base):
    if isinstance(value, dict):
        return {k: prefix(v, base) for k, v in value.items()}
    if isinstance(value, list):
        return [prefix(v, base) for v in value]
    if isinstance(value, str) and value.startswith(('/media/', '/static/', '/brand_skills/')):
        return base + value
    return value


def rebase_text(text, base):
    # Only root-relative HTML attributes and CSS URLs, not external URLs or JS.
    text = re.sub(r'((?:href|src)=[\"\'])(/(?!/))', lambda m: m[1] + base + m[2], text)
    return re.sub(r'(url\([\"\']?)(/(?!/))', lambda m: m[1] + base + m[2], text)


def check_media(value, output, storage=None):
    if isinstance(value, dict):
        for child in value.values():
            check_media(child, output, storage)
    elif isinstance(value, list):
        for child in value:
            check_media(child, output, storage)
    elif isinstance(value, str) and value.startswith(('/media/', '/brand_skills/')):
        if storage and storage.mapped(urlsplit(value).path):
            return
        target = (output / value.lstrip('/')).resolve()
        if not target.is_relative_to(output) or not target.is_file():
            raise ValueError(f'Missing published asset: {value}')


def bundle_shell(shell, output, base, storage):
    """Keep CSS order/relative URLs while avoiding one round trip per stylesheet.

    The asset map and its classic consumers execute together before the module
    entrypoint. No external font, analytics, or upload service gates the shell.
    """
    styles = []
    def css_link(match):
        tag = match[0]
        href = re.search(r'href=["\']([^"\']+)["\']', tag)
        if not href or 'rel="stylesheet"' not in tag or not href[1].startswith(base + '/static/'):
            return tag
        source = output / href[1][len(base):].lstrip('/')
        if not source.is_file():
            return tag
        parent = href[1].rsplit('/', 1)[0] + '/'
        css = re.sub(r'(url\(\s*["\']?)([^)"\']+)(["\']?\s*\))',
                     lambda m: m[1] + urljoin(parent, m[2]) + m[3] if not m[2].startswith('#') else m[0], source.read_text())
        styles.append(css)
        return '__VISION_STYLES__' if len(styles) == 1 else ''
    shell = re.sub(r'<link\b[^>]*>', css_link, shell)
    if styles:
        css = '\n'.join(styles)
        (output / 'static/site.css').write_text(css)
        version = hashlib.sha256(css.encode()).hexdigest()[:12]
        shell = shell.replace('__VISION_STYLES__', f'<link rel="stylesheet" href="{base}/static/site.css?v={version}">')
    scripts = []
    if storage.enabled:
        scripts.append((output / 'static/asset-map.js').read_text())
    added = False
    def classic_script(match):
        nonlocal added
        if match[1] not in (base + '/static/site.js', base + '/static/menu.js'):
            return match[0]
        scripts.append((output / match[1][len(base):].lstrip('/')).read_text())
        if added:
            return ''
        added = True
        return '__VISION_STARTUP__'
    shell = re.sub(r'<script\b[^>]*\bsrc=["\']([^"\']+)["\'][^>]*>\s*</script>', classic_script, shell)
    if added:
        code = '\n;\n'.join(scripts)
        (output / 'static/startup.js').write_text(code)
        version = hashlib.sha256(code.encode()).hexdigest()[:12]
        shell = shell.replace('__VISION_STARTUP__', f'<script defer data-startup src="{base}/static/startup.js?v={version}"></script>')
    return shell


def build(output, base, prepare_assets=False, preview_oss=False):
    base = '/' + base.strip('/') if base.strip('/') else ''
    if not re.fullmatch(r'(?:/[A-Za-z0-9._-]+)*', base):
        raise ValueError('Invalid project base path')
    output = output.resolve()
    if output == ROOT or ROOT.is_relative_to(output) or output in (ROOT / 'static', ROOT / 'publish'):
        raise ValueError('Unsafe output directory')
    if output.exists():
        if not (output / '.vision-pages-build').exists():
            raise ValueError('Output exists and is not an owned Pages build directory')
        shutil.rmtree(output)
    output.mkdir(parents=True)
    (output / '.vision-pages-build').touch()
    snapshot = json.loads((ROOT / 'publish/cases.json').read_text())
    cases = snapshot['cases']
    ids = set()
    storage = AssetStorage(ROOT, force=prepare_assets or preview_oss)
    for case in cases:
        if case.get('status') != 'published' or PRIVATE.intersection(case):
            raise ValueError('Snapshot contains non-public content')
        cid = case['id']
        if not re.fullmatch(r'[\w.-]+', cid) or cid in ids:
            raise ValueError('Invalid or duplicate case ID')
        ids.add(cid)
    # Never copy the private store, logs, backups, credentials or arbitrary media.
    excluded = {'README.md', 'cms.html', '.DS_Store'}
    external = excluded_backups(ROOT)
    def ignore_backups(directory, names):
        ignored = set()
        for name in names:
            source = Path(directory) / name
            relative = source.relative_to(ROOT).as_posix()
            public_path = '/' + relative.removeprefix('publish/')
            if name in excluded or relative in external:
                ignored.add(name)
            elif source.is_file() and storage.mapped(public_path):
                if storage.source_matches(public_path, source):
                    ignored.add(name)
                elif not prepare_assets:
                    raise ValueError(f'Changed asset requires OSS synchronization: {public_path}')
        return ignored
    shutil.copytree(ROOT / 'static', output / 'static', ignore=ignore_backups)
    motion_images = optimize_motion_images(output)
    journal_images = optimize_journal_images(output)
    for directory in ('media', 'brand_skills'):
        if (ROOT / 'publish' / directory).exists():
            shutil.copytree(ROOT / 'publish' / directory, output / directory, ignore=ignore_backups)
    check_media(cases, output, storage)
    for asset in json.loads((ROOT / 'publish/large-assets.json').read_text()):
        if asset['path'] in external:
            continue
        if storage.mapped('/' + asset['path']):
            continue
        target = output / asset['path']
        if not target.resolve().is_relative_to(output):
            raise ValueError('Invalid release asset path')
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            print(f"Downloading {asset['name']}", flush=True)
            with urllib.request.urlopen(asset['url'], timeout=120) as response, target.open('wb') as dest:
                shutil.copyfileobj(response, dest)
        if target.stat().st_size != asset['bytes'] or hashlib.sha256(target.read_bytes()).hexdigest() != asset['sha256']:
            raise ValueError(f"Release asset integrity check failed: {asset['name']}")
    # Rewrite original URLs before adding an optional GitHub project prefix.
    # Preparation builds only supply new assets; never deploy them.
    if storage.enabled and not prepare_assets:
        storage.apply_build(output)
    manifest = output / 'static/assets/viaim/manifest.json'
    manifest.write_text(json.dumps(prefix(json.loads(manifest.read_text()), base), ensure_ascii=False, indent=2))
    for target in (output / 'static').rglob('*'):
        if target.suffix in ('.css', '.html'):
            target.write_text(rebase_text(target.read_text(), base))
    # Version ES module dependencies too: a fresh app must not import an older CMS module.
    script_root = (output / 'static').resolve()
    versions, visiting = {}, set()
    module_ref = re.compile(r"([\"'])([./][^\"'\n?]*\.m?js)\1")
    def version_script(target):
        target = target.resolve()
        if target in versions:
            return versions[target]
        if target in visiting:
            return hashlib.sha256(target.read_bytes()).hexdigest()[:12]
        visiting.add(target)
        def replace_ref(match):
            value = match.group(2)
            dependency = (output / value.lstrip('/')).resolve() if value.startswith('/static/') else (target.parent / value).resolve()
            if not dependency.is_relative_to(script_root) or not dependency.is_file():
                return match.group(0)
            return match.group(1) + value + '?v=' + version_script(dependency) + match.group(1)
        target.write_text(module_ref.sub(replace_ref, target.read_text()))
        visiting.remove(target)
        versions[target] = hashlib.sha256(target.read_bytes()).hexdigest()[:12]
        return versions[target]
    for script in (output / 'static').rglob('*.js'):
        version_script(script)
    shell = (output / 'static/index.html').read_text()
    if not prepare_assets:
        shell = bundle_shell(shell, output, base, storage)
    # Preloaded modules and their script tags must use exactly the same version.
    for filename in ('analytics.js', 'app.js', 'submissions.js', 'video-library.js'):
        target = output / 'static' / filename
        if target.is_file():
            version = hashlib.sha256(target.read_bytes()).hexdigest()[:12]
            shell = shell.replace('/static/' + filename + '"', '/static/' + filename + '?v=' + version + '"')
    intake = os.getenv('VISION_INTAKE_URL','').strip().rstrip('/')
    if intake and (urlsplit(intake).scheme!='https' or not urlsplit(intake).hostname or
                   urlsplit(intake).username or urlsplit(intake).password or urlsplit(intake).query or urlsplit(intake).fragment):
        raise ValueError('VISION_INTAKE_URL must be a public HTTPS service URL')
    config = json.dumps({'staticMode': True, 'basePath': base, 'intakeUrl':intake}, ensure_ascii=False)
    shell = shell.replace('<script', '<script>window.VISION_CONFIG = ' + config + ';</script>\n<script', 1)
    (output / 'index.html').write_text(shell)
    (output / '404.html').write_text(shell)
    (output / 'static/index.html').unlink()
    routes = ['tools/ai-nav', 'tools/ai-models', 'tools/image-slicer', 'tools/playground', 'assets/brand', 'assets/design', 'assets/files', 'review', 'cms', 'cms/team-videos', 'cms/analytics', 'cms/content', 'cms/new', 'cms/settings', 'cms/ai-nav', 'cms/submissions', 'guide', 'submit', 'journal', 'motion-log', 'academy', *('c/' + cid for cid in sorted(ids))]
    for route in routes:
        target = output / route / 'index.html'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(shell)
    public = output / 'public'
    public.mkdir()
    public_snapshot = storage.rewrite_data(snapshot) if not prepare_assets else snapshot
    (public / 'cases.json').write_text(json.dumps(prefix(public_snapshot, base), ensure_ascii=False, separators=(',', ':')))
    catalog = ROOT / 'publish/ai-directory.json'
    if not catalog.exists():
        catalog = ROOT / 'catalog/ai-directory.json'
    db = json.loads(catalog.read_text())
    (public / 'ai-directory.json').write_text(json.dumps({key: db[key] for key in ('categories', 'entries')}, ensure_ascii=False))
    guide = (ROOT / 'docs/pages-guide.md').read_text()
    (output / 'static/README.md').write_text(guide)
    # Legacy bookmarks use the same shell; the router canonicalizes to /guide.
    manual = output / 'static/README.html'
    manual.write_text(shell)
    design_tools = install_design_tools(ROOT, output / 'tools') if not prepare_assets else None
    if not prepare_assets and 'data-tab="design-tools"' in shell and design_tools is None:
        raise ValueError('Design tools navigation requires a pinned, verified release')
    (output / '.nojekyll').touch()
    assert_clean(output.rglob('*'), local_secrets(ROOT))
    total = sum(p.stat().st_size for p in output.rglob('*') if p.is_file())
    if total >= 1024 ** 3 and not prepare_assets:
        raise ValueError(f'Pages output exceeds 1 GiB: {total} bytes')
    report = {'cases': len(cases), 'basePath': base, 'bytes': total, 'routes': len(routes),
              'motionImages': motion_images, 'journalImages': journal_images,
              'assetStorage': 'oss' if storage.enabled and not prepare_assets else 'local',
              'assetPaths': len(storage.entries) if storage.enabled else 0,
              'preparationOnly': prepare_assets, 'designTools': design_tools}
    (output / 'build-info.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT / 'dist')
    parser.add_argument('--base-path', default='')
    parser.add_argument('--prepare-assets', action='store_true', help='Build new asset payloads only; this output is not publishable')
    parser.add_argument('--preview-oss', action='store_true', help='Verify the staged OSS mapping before enabling publication')
    args = parser.parse_args()
    build(args.output, args.base_path, args.prepare_assets, args.preview_oss)
