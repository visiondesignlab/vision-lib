"""Outbound, authenticated relay to the existing CMS; no inbound tunnel or second store."""
import base64
import json
import hashlib
import hmac
import secrets
import re
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

import certifi
import cms_auth
import store
from cms_content import ContentError

MAX_BODY = 20 * 1024 * 1024


def sync_password(password):
    """Rotate cloud credentials before the local password, so old cloud access is revoked."""
    if not isinstance(password, str) or not 12 <= len(password) <= 256:
        raise ContentError('密码需为 12–256 个字符')
    config = store._read(str(Path(store.DATA) / 'video_service_admin.json'), {})
    if config.get('cms_relay') is not True:
        return
    if config.get('api_url', '').rstrip('/') != 'https://vision-lab-videos.neoedon-396.workers.dev':
        raise ContentError('云端密码服务配置无效，密码未修改。', 503)
    salt = secrets.token_hex(16)
    value = hmac.new(config['key'].encode(), password.encode(), hashlib.sha256).digest()
    hashed = hashlib.pbkdf2_hmac('sha256', value, bytes.fromhex(salt), 100000).hex()
    request = urllib.request.Request(config['api_url'].rstrip('/') + '/admin/cms-relay/password', method='POST',
        data=json.dumps({'salt': salt, 'iterations': 100000, 'hash': hashed}).encode(),
        headers={'Authorization': 'Bearer ' + config['key'], 'Origin': 'http://127.0.0.1:8787',
                 'Content-Type': 'application/json', 'User-Agent': 'VisionLab/1.0'})
    try:
        with urllib.request.urlopen(request, timeout=30, context=ssl.create_default_context(cafile=certifi.where())) as response:
            if not json.load(response).get('ok'):
                raise ValueError('Password rotation rejected')
    except (OSError, ValueError):
        raise ContentError('无法同步云端管理密码，密码未修改，请稍后重试。', 503) from None


def allowed(path, method):
    parsed = urlsplit(path)
    if parsed.scheme or parsed.netloc or parsed.fragment or '\\' in path:
        return False
    p = parsed.path
    if method == 'GET':
        return bool(re.fullmatch(r'/api/admin/(cases(?:/[\w.-]+)?|ai-directory|submissions)', p))
    if method == 'PUT':
        return bool(re.fullmatch(r'/api/admin/cases/[\w.-]+', p))
    if method == 'POST':
        if p == '/api/auth/password':
            return True
        return bool(re.fullmatch(r'/api/admin/(cases(?:/[\w.-]+/(?:submit|approve|reject|unpublish|delete))?|ai-directory|submissions(?:/sync|/[0-9a-f]{32})?|video-migration|uploads)', p))
    return False


def execute(job, port):
    """Use the original API's validation, version checks and CSRF protection."""
    path, method = job.get('path', ''), job.get('method', '')
    if not allowed(path, method):
        return {'status': 403, 'data': {'error': '不支持的内容管理请求。'}}
    headers = job.get('headers') or {}
    body = base64.b64decode(job.get('binary', ''), validate=True) if 'binary' in job else json.dumps(job.get('body', {})).encode()
    if len(body) > MAX_BODY:
        return {'status': 413, 'data': {'error': '公网素材上传支持 20 MB 以内的文件；较大素材请从本机后台上传。'}}
    token, session = cms_auth.create_session()
    origin = f'http://127.0.0.1:{port}'
    auth = {'Cookie': f'{cms_auth.COOKIE}={token}', 'X-CSRF-Token': session['csrf'], 'Origin': origin,
            'Content-Type': 'application/octet-stream' if 'binary' in job else 'application/json'}
    for name in ('X-Upload-Kind', 'X-File-Name'):
        if name in headers:
            auth[name] = headers[name]
    request = urllib.request.Request(origin + path, method=method, headers=auth, data=body if method != 'GET' else None)
    try:
        try:
            response = urllib.request.urlopen(request, timeout=90)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            return {'status': response.status, 'data': json.load(response)}
    finally:
        cms_auth.logout(auth)


def start(port):
    config_file = Path(store.DATA) / 'video_service_admin.json'
    if not config_file.exists():
        return
    config = json.loads(config_file.read_text())
    if config.get('cms_relay') is not True:
        return
    base = config['api_url'].rstrip('/')
    if base != 'https://vision-lab-videos.neoedon-396.workers.dev':
        return
    context = ssl.create_default_context(cafile=certifi.where())

    def request(path, data=None):
        req = urllib.request.Request(base + path, data=None if data is None else json.dumps(data).encode(),
            headers={'Authorization': 'Bearer ' + config['key'], 'Origin': 'http://127.0.0.1:8787',
                     'Content-Type': 'application/json', 'User-Agent': 'VisionLab/1.0', 'Accept': 'application/json'}, method='GET' if data is None else 'POST')
        with urllib.request.urlopen(req, timeout=40, context=context) as response:
            return json.load(response)

    def run():
        while True:
            try:
                result = request('/admin/cms-relay/poll')
                for job in result.get('jobs', []):
                    try:
                        reply = execute(job, port)
                    except Exception:
                        reply = {'status': 502, 'data': {'error': '内容服务未完成操作，请刷新列表核对后再试。'}}
                    request('/admin/cms-relay/reply', {'id': job['id'], **reply})
            except Exception:
                time.sleep(5)
    threading.Thread(target=run, name='cms-cloud-relay', daemon=True).start()
