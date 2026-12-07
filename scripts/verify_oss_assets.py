#!/usr/bin/env python3
"""Public read-only release gate: object presence, integrity headers and CORS."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import threading
from urllib.parse import quote

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from asset_storage import AssetStorage

ORIGINS = ('https://design.viaim.cn', 'https://visiondesignlab.github.io',
           'http://127.0.0.1:8787', 'http://localhost:8787')


def verify(force=False, all_objects=True):
    storage = AssetStorage(ROOT, force=force)
    if not storage.enabled:
        print('OSS cutover disabled; current local delivery is unchanged.')
        return {'enabled': False}
    unique = {item['key']: item for item in storage.entries.values()}
    if not unique:
        raise ValueError('Cannot enable OSS without a verified asset manifest')
    local = threading.local()

    def session():
        if not hasattr(local, 'http'):
            local.http = requests.Session()
            local.http.mount('https://', HTTPAdapter(max_retries=Retry(total=3, backoff_factor=1,
                status_forcelist=[429, 500, 502, 503, 504])))
        return local.http

    def url(key):
        return storage.base + '/' + quote(key, safe='/@-._~')

    def head(pair):
        key, item = pair
        response = session().head(url(key), timeout=(20, 40))
        if response.status_code != 200 or int(response.headers.get('Content-Length', -1)) != item['bytes'] or response.headers.get('x-oss-meta-sha256') != item['sha256']:
            raise ValueError(f'Public object verification failed ({response.status_code}): {key}')

    # Verify CORS on an actual binary object, including a Range response.
    key, item = min(unique.items(), key=lambda pair: pair[1]['bytes'])
    cors = []
    for origin in ORIGINS:
        headers = {'Origin': origin, 'Range': 'bytes=0-15'}
        response = session().get(url(key), headers=headers, timeout=(20, 40))
        allow = response.headers.get('Access-Control-Allow-Origin')
        exposed = {s.strip().lower() for s in response.headers.get('Access-Control-Expose-Headers', '').split(',')}
        preflight = session().options(url(key), headers={'Origin': origin,
            'Access-Control-Request-Method': 'GET', 'Access-Control-Request-Headers': 'Range'}, timeout=(20, 40))
        methods = {s.strip().upper() for s in preflight.headers.get('Access-Control-Allow-Methods', '').split(',')}
        headers = {s.strip().lower() for s in preflight.headers.get('Access-Control-Allow-Headers', '').split(',')}
        if (response.status_code != 206 or allow not in (origin, '*')
                or not {'content-range', 'content-length', 'etag', 'accept-ranges'} <= exposed
                or preflight.status_code not in (200, 204)
                or preflight.headers.get('Access-Control-Allow-Origin') not in (origin, '*')
                or not {'GET', 'HEAD'} <= methods or not ({'range', '*'} & headers)):
            raise ValueError(f'OSS CORS not ready for {origin}; read={response.status_code}, preflight={preflight.status_code}')
        cors.append(origin)
    if all_objects:
        with ThreadPoolExecutor(max_workers=16) as pool:
            list(pool.map(head, unique.items()))
    result = {'enabled': True, 'checkedObjects': len(unique) if all_objects else 1, 'corsOrigins': cors}
    print(json.dumps(result))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--staged', action='store_true', help='Check the proposed mapping before cutover')
    parser.add_argument('--cors-only', action='store_true')
    args = parser.parse_args()
    verify(args.staged, not args.cors_only)
