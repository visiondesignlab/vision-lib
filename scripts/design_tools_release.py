"""Install the independently versioned design workbench without touching host routes."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tempfile
from urllib.parse import urlsplit
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RESERVED = {'ai-nav', 'ai-models', 'image-slicer', 'playground'}
FILES = {'index.html', 'product-ui.html', 'studio.html', 'docs.html', 'corner-lab.html',
         'release.json', 'README.md', 'browser.css', 'corner-lab.css', 'docs.css',
         'icon-detail.css', 'product-ui.css', 'site.css', 'studio.css'}
DIRECTORIES = {'src', 'assets', 'vendor', 'svg', 'review', 'design'}
MAX_BYTES = 128 * 1024 * 1024
MAX_FILES = 20000


def read_pin(root):
    path = root / 'catalog/design-tools-release.json'
    if not path.exists():
        return None
    pin = json.loads(path.read_text())
    if pin is None:
        return None
    url = urlsplit(pin.get('url', ''))
    if (url.scheme != 'https' or url.netloc != 'github.com' or url.query or url.fragment
            or not re.fullmatch(r'/visiondesignlab/viaim-icons-ui/releases/download/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+\.zip', url.path)):
        raise ValueError('Design tools must use a fixed viaim-icons-ui GitHub Release ZIP')
    if not re.fullmatch(r'[a-f0-9]{64}', pin.get('sha256', '')):
        raise ValueError('Invalid design tools SHA-256')
    if not re.fullmatch(r'[a-f0-9]{40}', pin.get('sourceCommit', '')) or not pin.get('version'):
        raise ValueError('Design tools version and full sourceCommit are required')
    return pin


def cached_archive(root, pin):
    cache = root / 'output/design-tools-cache'
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / (pin['sha256'] + '.zip')
    if target.is_file() and target.stat().st_size <= MAX_BYTES and hashlib.sha256(target.read_bytes()).hexdigest() == pin['sha256']:
        return target
    with tempfile.TemporaryDirectory(dir=cache) as temp:
        download = Path(temp) / 'release.zip'
        subprocess.run(['curl', '--fail', '--location', '--silent', '--show-error',
                        '--proto', '=https', '--proto-redir', '=https', '--retry', '3',
                        '--connect-timeout', '15', '--max-time', '180',
                        '--max-filesize', str(MAX_BYTES), '--output', str(download), pin['url']], check=True)
        if download.stat().st_size > MAX_BYTES or hashlib.sha256(download.read_bytes()).hexdigest() != pin['sha256']:
            raise ValueError('Design tools archive SHA-256 mismatch')
        download.replace(target)
    return target


def extract_release(archive, destination, pin):
    """Validate every member before writing; never overwrite host-owned paths."""
    if archive.stat().st_size > MAX_BYTES or hashlib.sha256(archive.read_bytes()).hexdigest() != pin['sha256']:
        raise ValueError('Design tools archive SHA-256 mismatch')
    with zipfile.ZipFile(archive) as bundle:
        members = bundle.infolist()
        if len(members) > MAX_FILES or sum(m.file_size for m in members) > MAX_BYTES:
            raise ValueError('Design tools archive exceeds extraction limits')
        names = set()
        for member in members:
            raw = member.filename.rstrip('/')
            path = PurePosixPath(raw)
            if (not raw or '\\' in raw or path.is_absolute() or '..' in path.parts
                    or path.as_posix() != raw or any(ord(c) < 32 for c in raw)):
                raise ValueError('Unsafe design tools archive path')
            mode = member.external_attr >> 16
            if stat.S_ISLNK(mode) or (stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR)):
                raise ValueError('Design tools archive contains a special file')
            top = path.parts[0]
            if top in RESERVED or (top not in DIRECTORIES and (top not in FILES or len(path.parts) != 1 or member.is_dir())):
                raise ValueError('Design tools archive contains an unowned path: ' + raw)
            if raw.casefold() in names:
                raise ValueError('Duplicate design tools archive path')
            names.add(raw.casefold())
            target = destination / raw
            if not target.resolve().is_relative_to(destination.resolve()) or (target.exists() and not (member.is_dir() and target.is_dir())):
                raise ValueError('Design tools would overwrite an existing path: ' + raw)
        for required in ('index.html', 'product-ui.html', 'release.json', 'assets/product-ui/catalog.json'):
            if required not in bundle.namelist():
                raise ValueError('Missing design tools release file: ' + required)
        release = json.loads(bundle.read('release.json'))
        for key in ('version', 'sourceCommit'):
            if release.get(key) != pin[key]:
                raise ValueError('Design tools release metadata mismatch: ' + key)
        if (release.get('basePath') != '/tools/' or release.get('siteUrl') != 'https://design.viaim.cn/tools/'
                or release.get('assetPrefix') != 'design-tools/product-ui/'):
            raise ValueError('Design tools release deployment metadata mismatch')
        # ZIP entries are validated above; copy streams explicitly (no extractall).
        for member in members:
            target = destination / member.filename
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(member) as source, target.open('xb') as out:
                    shutil.copyfileobj(source, out)
    return {**release, 'archiveSha256': pin['sha256'], 'archiveUrl': pin['url']}


def install(root, destination):
    pin = read_pin(root)
    if pin is None:
        return None
    archive = cached_archive(root, pin)
    # Validate and unpack in isolation, then merge only owned, nonconflicting files.
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        staging = Path(temp) / 'tools'
        report = extract_release(archive, staging, pin)
        for child in staging.iterdir():
            if (destination / child.name).exists():
                raise ValueError('Design tools destination already owns: ' + child.name)
        destination.mkdir(parents=True, exist_ok=True)
        for child in staging.iterdir():
            shutil.move(str(child), destination / child.name)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='Fresh directory for local tools preview')
    args = parser.parse_args()
    print(json.dumps(install(ROOT, args.output.resolve()), ensure_ascii=False))
