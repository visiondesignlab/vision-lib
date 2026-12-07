"""Exercise the generated Pages build without loading article maps on normal routes."""
import functools
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import quote, urlsplit

from PIL import Image
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from asset_storage import AssetStorage
from scripts.build_pages import build

BASE_PATH = '/vision-lib'


class PagesHandler(SimpleHTTPRequestHandler):
    def translate_path(self, path):
        path = urlsplit(path).path.removeprefix(BASE_PATH)
        return super().translate_path(path or '/')

    def do_GET(self):
        if not Path(self.translate_path(self.path)).exists():
            body = (Path(self.directory) / '404.html').read_bytes()
            self.send_response(404)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def log_message(self, *_):
        pass


def verify(browser, base, width, storage, png):
    context = browser.new_context(viewport={'width': width, 'height': 900})
    requests, errors = [], []
    context.route('https://**/*', lambda route: route.abort())
    context.route(storage.base + '/**', lambda route: route.fulfill(content_type='image/png', body=png))
    page = context.new_page()
    page.on('request', lambda request: requests.append(request.url))
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(base + BASE_PATH + '/motion-log/')
    first = page.locator('.motion-card').first
    expect(first).to_be_visible()
    expect(first.locator('img')).to_have_attribute('src', re.compile(re.escape(storage.base)))
    page.wait_for_function("document.querySelector('.motion-card img').naturalWidth > 0")
    assert page.evaluate("Object.keys(VISION_ASSETS).every(p=>!p.startsWith('/static/motion-log/'))")
    first.click()
    expect(page.locator('.motion-report')).to_be_visible()
    frames = page.locator('.motion-report img[data-motion-asset]')
    assert frames.count() > 0
    assert frames.evaluate_all('(images)=>images.every(i=>i.src.startsWith("https://"))')
    frames.first.scroll_into_view_if_needed()
    expect(frames.first).to_be_visible()
    page.wait_for_function("document.querySelector('.motion-report img[data-motion-asset]').naturalWidth>0")

    page.goto(base + BASE_PATH + '/journal/')
    expect(page.locator('.journal-latest')).to_be_visible()
    page.wait_for_function("document.querySelector('.journal-latest img').naturalWidth > 0")
    page.locator('.journal-latest').click()
    expect(page.locator('.journal-article')).to_be_visible()
    assert page.locator('.journal-article img').count() > 0
    assert page.locator('.journal-article img').evaluate_all('(images)=>images.every(i=>i.src.startsWith("https://"))')
    assert not [url for url in requests if '/static/asset-maps/' in url], 'Normal routes loaded a legacy map'

    for prefix in ('/static/motion-log/', '/static/journal/'):
        legacy = next(path for path in storage.entries if path.startswith(prefix) and path.endswith('.jpg'))
        before = len([url for url in requests if '/static/asset-maps/' in url])
        page.goto(base + BASE_PATH + quote(legacy) + '?download=1#frame', wait_until='commit')
        expect(page).to_have_url(storage.url(legacy) + '?download=1#frame')
        assert len([url for url in requests if '/static/asset-maps/' in url]) == before + 1
    assert not errors, errors
    context.close()
    print(f'{width}px: direct article images, no normal-route shards, and legacy image bookmarks passed.', flush=True)


def main():
    storage = AssetStorage(ROOT)
    if not storage.enabled:
        raise RuntimeError('This delivery regression requires the public OSS manifest')
    png = io.BytesIO()
    Image.new('RGB', (32, 18), '#dee7eb').save(png, 'PNG')
    with tempfile.TemporaryDirectory(prefix='vision-asset-delivery-') as directory:
        output = Path(directory) / 'site'
        build(output, BASE_PATH)
        server = ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(PagesHandler, directory=str(output)))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel=os.getenv('BROWSER_CHANNEL') or None)
                for width in (390, 1440):
                    verify(browser, f'http://127.0.0.1:{server.server_port}', width, storage, png.getvalue())
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    main()
