"""Authenticated CMS bridge to the cloud library. The service key never reaches the browser."""
import json
from pathlib import Path
import re
import ssl
import urllib.error
import urllib.request
from urllib.parse import urlparse

import store
import certifi
from cms_content import ContentError


def change(video_id, action, body):
    if not re.fullmatch(r'[a-f0-9-]{36}', video_id):
        raise ContentError('视频不存在', 404)
    return cloud_request('/admin/videos/' + video_id, method='DELETE' if action=='delete' else 'PUT', body=None if action=='delete' else body)


def cloud_request(route, method='GET', body=None):
    if not re.fullmatch(r'/admin/(?:videos/[a-f0-9-]{36}|analytics(?:/audit)?(?:\?days=(?:1|7|30|90)&page=\d{1,5})?)',route):
        raise ContentError('不支持的云端管理请求',400)
    try:
        config = json.loads((Path(store.DATA) / 'video_service_admin.json').read_text())
        base = config['api_url'].rstrip('/')
        parsed = urlparse(base)
        if parsed.scheme != 'https' or parsed.hostname != 'vision-lab-videos.neoedon-396.workers.dev':
            raise ValueError('Unexpected service URL')
        key = config['key']
    except (OSError, KeyError, ValueError):
        raise ContentError('云端视频管理尚未连接，请联系站点维护者。', 503) from None
    request = urllib.request.Request(base + route, method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={'Authorization': 'Bearer ' + key, 'Origin': 'http://127.0.0.1:8787', 'Content-Type': 'application/json',
                 'User-Agent': 'VisionLab/1.0', 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=30, context=ssl.create_default_context(cafile=certifi.where())) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        with error:
            try:
                message = json.load(error).get('error', '云端视频操作失败。')
            except (ValueError, AttributeError):
                message = '云端视频操作失败。'
        if error.code in (400, 404, 409):
            raise ContentError(message, error.code) from None
        raise ContentError('云端视频管理连接异常，请稍后重试。', 502) from None
    except (OSError, ValueError):
        raise ContentError('暂时无法连接云端视频服务，请稍后重试。', 503) from None
