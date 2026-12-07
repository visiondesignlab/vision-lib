#!/usr/bin/env python3
"""Copy only an owned public build to OSS, verify every object, then save its map.

Reads OSS_ACCESS_KEY_ID/OSS_ACCESS_KEY_SECRET or --credentials-csv locally.
Never deletes bucket objects. Existing content-addressed objects are downloaded
and verified; failed uploads never enter the publishable manifest.
"""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import email.utils
import hashlib
import hmac
import json
import mimetypes
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import threading
import time
from types import SimpleNamespace
from urllib.parse import quote

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from asset_storage import AssetStorage, digest, eligible


class OSS:
    def __init__(self, config, csv_path=None, transport=None):
        self.config = config
        self.transport = transport or 'requests'
        csv_path = csv_path or os.getenv('VISION_OSS_CREDENTIALS_CSV')
        local_config = ROOT / 'data/oss-storage.json'
        if not csv_path and not os.getenv('OSS_ACCESS_KEY_ID') and local_config.exists():
            local_settings = json.loads(local_config.read_text())
            csv_path = local_settings.get('credentialsCsv')
            self.transport = transport or local_settings.get('transport', 'requests')
        if csv_path:
            with Path(csv_path).open(encoding='utf-8-sig') as stream:
                row = next(csv.DictReader(stream))
            self.key, self.secret = row['AccessKey ID'], row['AccessKey Secret']
        else:
            self.key, self.secret = os.getenv('OSS_ACCESS_KEY_ID'), os.getenv('OSS_ACCESS_KEY_SECRET')
        if not self.key or not self.secret:
            raise ValueError('Provide OSS credentials through environment variables or --credentials-csv.')
        self.local = threading.local()
        endpoint = config['endpoint'].removeprefix('https://')
        if config['bucket'] != 'viaim-design' or endpoint != 'oss-ap-southeast-1.aliyuncs.com':
            raise ValueError('Unexpected migration destination')
        self.base = 'https://' + config['bucket'] + '.' + endpoint

    def session(self):
        if not hasattr(self.local, 'session'):
            self.local.session = requests.Session()
            self.local.session.mount('https://', HTTPAdapter(max_retries=Retry(total=4, backoff_factor=1,
                status_forcelist=[429, 500, 502, 503, 504], allowed_methods=['GET', 'HEAD', 'PUT'])))
        return self.local.session

    def request(self, method, key, data=None, headers=None, public=False):
        headers = dict(headers or {})
        if not public:
            headers['Date'] = email.utils.formatdate(usegmt=True)
            canonical = ''.join(k.lower() + ':' + v + '\n' for k, v in sorted(headers.items()) if k.lower().startswith('x-oss-'))
            value = method + '\n' + headers.get('Content-MD5', '') + '\n' + headers.get('Content-Type', '') + '\n' + headers['Date'] + '\n' + canonical + '/' + self.config['bucket'] + '/' + key
            signature = base64.b64encode(hmac.new(self.secret.encode(), value.encode(), hashlib.sha1).digest()).decode()
            headers['Authorization'] = 'OSS ' + self.key + ':' + signature
        url = self.base + '/' + quote(key, safe='/@-._~')
        if self.transport == 'curl':
            with tempfile.TemporaryDirectory(prefix='vision-oss-') as tmp:
                folder = Path(tmp)
                command = ['curl', '--config', '-', '--silent', '--show-error', '--connect-timeout', '10',
                           '--max-time', '120', '--retry', '3', '--retry-all-errors', '--retry-delay', '1',
                           '--request', method, '--dump-header', str(folder/'headers'),
                           '--output', str(folder/'response'), '--write-out', '%{http_code}', url]
                if data is not None:
                    (folder/'body').write_bytes(data)
                    command += ['--data-binary', '@' + str(folder/'body')]
                if method == 'HEAD': command += ['--head']
                # Headers go through stdin, never process arguments or terminal output.
                settings = ''.join('header = ' + json.dumps(k + ': ' + v) + '\n' for k,v in headers.items())
                result = subprocess.run(command, input=settings, capture_output=True, text=True, timeout=520)
                if result.returncode:
                    raise RuntimeError(f'OSS connection failed (curl {result.returncode})')
                parsed = requests.structures.CaseInsensitiveDict()
                for line in (folder/'headers').read_text().splitlines():
                    if line.startswith('HTTP/'): parsed.clear()
                    elif ':' in line:
                        k,v=line.split(':',1);parsed[k.strip()]=v.strip()
                return SimpleNamespace(status_code=int(result.stdout[-3:]),headers=parsed,
                                       content=(folder/'response').read_bytes())
        return self.session().request(method, url,
                                      data=data, headers=headers, timeout=(20, 120))

    def batch(self, batch):
        """Reuse TLS connections for many small objects with curl's transfer pool."""
        with tempfile.TemporaryDirectory(prefix='vision-oss-batch-') as tmp:
            folder = Path(tmp)
            def run(method, selected):
                configs = []
                for index, (path, item) in selected:
                    key = item['key']
                    lines = ['url = ' + json.dumps(self.base + '/' + quote(key, safe='/@-._~')),
                             'request = ' + json.dumps(method), 'connect-timeout = 8',
                             'max-time = ' + str(120 if item['bytes'] > 3000000 else 30),
                             'retry = 3', 'retry-all-errors', 'retry-delay = 1',
                             'output = ' + json.dumps(str(folder / (method + str(index)))),
                             'write-out = ' + json.dumps(str(index) + ' %{http_code}\\n')]
                    if method == 'PUT':
                        data=path.read_bytes()
                        if hashlib.sha256(data).hexdigest()!=item['sha256']:
                            raise ValueError('Build changed during synchronization')
                        headers={'Content-Type':mimetypes.guess_type(path.name)[0] or 'application/octet-stream',
                            'Content-MD5':base64.b64encode(hashlib.md5(data).digest()).decode(),
                            'Date':email.utils.formatdate(usegmt=True),
                            'Cache-Control':'public, max-age=31536000, immutable',
                            'x-oss-forbid-overwrite':'true','x-oss-meta-sha256':item['sha256']}
                        canonical=''.join(k+':'+v+'\n' for k,v in sorted(headers.items()) if k.startswith('x-oss-'))
                        value='PUT\n'+headers['Content-MD5']+'\n'+headers['Content-Type']+'\n'+headers['Date']+'\n'+canonical+'/'+self.config['bucket']+'/'+key
                        signature=base64.b64encode(hmac.new(self.secret.encode(),value.encode(),hashlib.sha1).digest()).decode()
                        headers['Authorization']='OSS '+self.key+':'+signature
                        lines += ['header = '+json.dumps(k+': '+v) for k,v in headers.items()]
                        lines.append('upload-file = '+json.dumps(str(path.resolve())))
                    configs.append('\n'.join(lines))
                if not configs:return {}
                result=subprocess.run(['curl','--parallel','--parallel-max','16','--silent','--show-error','--config','-'],
                    input='\nnext\n'.join(configs)+'\n',text=True,capture_output=True,timeout=900)
                statuses={}
                for line in result.stdout.replace('\\n','\n').splitlines():
                    parts=line.split()
                    if len(parts)==2 and all(p.isdigit() for p in parts):statuses[int(parts[0])]=int(parts[1])
                return statuses
            selected=list(enumerate(batch))
            writes=run('PUT',selected)
            readable=[pair for pair in selected if writes.get(pair[0]) in (200,409)]
            reads=run('GET',readable)
            results=[]
            for index,(path,item) in selected:
                downloaded=folder/('GET'+str(index))
                ok=(reads.get(index)==200 and downloaded.exists() and downloaded.stat().st_size==item['bytes']
                    and digest(downloaded)==item['sha256'])
                results.append((item,ok,{'upload':writes.get(index),'download':reads.get(index)}))
            return results

    def sync(self, path, item):
        key = item['key']
        if not key.startswith('vision-lib/assets/'):
            raise ValueError('Refusing to write outside project prefix')
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != item['sha256']:
            raise ValueError('Build changed while uploading: ' + str(path))
        mime = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        response = self.request('PUT', key, content, {'Content-Type': mime,
            'Content-MD5': base64.b64encode(hashlib.md5(content).digest()).decode(),
            'Cache-Control': 'public, max-age=31536000, immutable',
            'x-oss-forbid-overwrite': 'true', 'x-oss-meta-sha256': item['sha256']})
        if response.status_code not in (200, 409):
            raise RuntimeError(f'OSS upload failed ({response.status_code}): {key}')
        uploaded = response.status_code == 200
        response = self.request('GET', key, public=True)
        if response.status_code != 200 or len(response.content) != item['bytes'] or hashlib.sha256(response.content).hexdigest() != item['sha256']:
            raise RuntimeError('Anonymous download integrity check failed: ' + key)
        return uploaded


def inventory(build, root=ROOT):
    build = Path(build).resolve()
    if not (build / '.vision-pages-build').is_file() or not (build / 'public/cases.json').is_file():
        raise ValueError('Only an owned public Pages build can be synchronized')
    from scripts.build_pages import PRIVATE
    cases = json.loads((build / 'public/cases.json').read_text())['cases']
    if any(c.get('status') != 'published' or PRIVATE.intersection(c) for c in cases):
        raise ValueError('Build contains non-public cases')
    assets, files = {}, {}
    for path in sorted(build.rglob('*')):
        relative = '/' + path.relative_to(build).as_posix()
        if not path.is_file() or not eligible(relative):
            continue
        sha = digest(path)
        item = {'key': 'vision-lib/assets/' + sha[:2] + '/' + sha + '/' + path.name,
                'sha256': sha, 'bytes': path.stat().st_size}
        assets[relative] = item
        files[item['key']] = (path, item)
        source = root / (('publish/' if relative.startswith(('/media/', '/brand_skills/')) else '') + relative.lstrip('/'))
        if source.is_file():
            item['sourceSha256'] = digest(source)
        # Preserve original URLs, while delivering the already-approved web variants.
        alias = None
        if relative.startswith('/static/motion-log/') and relative.endswith('.webp'):
            alias = relative[:-5] + '.jpg'
        elif relative.startswith('/static/journal/') and relative.endswith('.lossless.webp'):
            alias = relative[:-14] + '.png'
        if alias and (root / alias.lstrip('/')).is_file() and not (build / alias.lstrip('/')).exists():
            assets[alias] = {**item, 'sourceSha256': digest(root / alias.lstrip('/'))}
    return assets, files


def sync(build, csv_path=None, workers=12, transport=None):
    storage = AssetStorage(ROOT, force=True)
    assets, files = inventory(build)
    if not files:
        print('No new public assets require synchronization.', flush=True)
        return storage.entries
    client = OSS(storage.config, csv_path, transport)
    report_dir = ROOT / 'output/oss-migration'
    report_dir.mkdir(parents=True, exist_ok=True)
    verified_path = report_dir / 'verified-objects.json'
    verified = json.loads(verified_path.read_text()) if verified_path.exists() else {}
    # Resume only previous successful anonymous SHA-256 checks at the same destination.
    destination = client.base
    verified = verified if verified.get('destination') == destination else {'destination': destination, 'objects': {}}
    objects = verified.setdefault('objects', {})
    pending = [(path, item) for key, (path, item) in files.items() if objects.get(key) != item['sha256']]
    print(json.dumps({'assets': len(assets), 'objects': len(files), 'pending': len(pending),
                      'bytes': sum(item['bytes'] for _, item in files.values())}), flush=True)
    done = 0
    errors = []
    if client.transport == 'curl-batch':
        for start in range(0,len(pending),100):
            for item,ok,status in client.batch(pending[start:start+100]):
                if ok:
                    objects[item['key']]=item['sha256'];done+=1
                else:errors.append({'key':item['key'],**status})
            verified_path.write_text(json.dumps(verified))
            print(f'Verified {done}/{len(pending)} objects; {len(errors)} to retry',flush=True)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            tasks = {pool.submit(client.sync, path, item): item for path, item in pending}
            for task in as_completed(tasks):
                item = tasks[task]
                try:
                    task.result()
                except Exception as exc:
                    errors.append({'key': item['key'], 'error': type(exc).__name__, 'message':str(exc)})
                    print(f'Object failed; will be retried on resume: {item["key"]} ({type(exc).__name__})', flush=True)
                    continue
                objects[item['key']] = item['sha256']
                done += 1
                if done % 100 == 0:
                    verified_path.write_text(json.dumps(verified))
                    print(f'Verified {done}/{len(pending)} objects', flush=True)
    verified_path.write_text(json.dumps(verified))
    if errors:
        (report_dir / 'failed-objects.json').write_text(json.dumps(errors, indent=2))
        raise RuntimeError(f'{len(errors)} objects failed; manifest unchanged. Resume the same command.')
    merged = {**storage.entries, **assets}
    target = ROOT / 'catalog/oss-assets.json'
    temporary = target.with_suffix('.tmp')
    temporary.write_text(json.dumps({'version': 1, 'assets': merged}, ensure_ascii=False, indent=1) + '\n')
    temporary.replace(target)
    print(json.dumps({'verified': len(files), 'mappedPaths': len(merged), 'enabled': storage.config.get('enabled', False)}), flush=True)
    return merged


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--credentials-csv', type=Path, default=os.getenv('VISION_OSS_CREDENTIALS_CSV'))
    parser.add_argument('--workers', type=int, default=12)
    parser.add_argument('--transport', choices=['requests','curl','curl-batch'])
    args = parser.parse_args()
    sync(args.build, args.credentials_csv, max(1, min(args.workers, 24)), args.transport)
