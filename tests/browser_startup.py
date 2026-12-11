"""Cold-start contracts: optional services never gate content; failures recover.

Uses a generated Pages build and isolated browser contexts, never the real CMS.
Pass --site to compare an already generated build with the same fault scenarios.
"""
import argparse
import asyncio
import functools
import json
import os
from pathlib import Path
import sys
import tempfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import monotonic

from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.build_pages import build


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            pass  # Fault scenarios intentionally abort in-flight requests.


async def checks(site, base, baseline=False):
    cases = json.loads((site / 'public/cases.json').read_text())['cases']
    case = next(c for c in cases if c['type'] == 'graphic')
    results = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.getenv('BROWSER_CHANNEL') or None)

        async def run(name, check):
            context = await browser.new_context(viewport={'width':390,'height':844})
            gate = asyncio.Event()

            async def hold(route):
                await gate.wait()
                await route.abort()

            await context.route('https://**/*', lambda route: route.abort())
            await context.route('https://fonts.googleapis.com/**', hold)
            await context.route('**/static/video-library-config.json', hold)
            page = await context.new_page()
            start = monotonic()
            try:
                await check(page, context, hold)
                results.append({'check':name,'passed':True,'seconds':round(monotonic()-start,3)})
            except Exception as error:
                results.append({'check':name,'passed':False,'error':str(error),'seconds':round(monotonic()-start,3)})
            finally:
                gate.set()
                await context.close()
            print(json.dumps(results[-1], ensure_ascii=False), flush=True)

        async def gallery(page, context, hold):
            await page.goto(base + '/c/' + case['id'] + '/', wait_until='commit')
            await expect(page.locator('.phead h3')).to_have_text(case['title'], timeout=5000)
            assert await page.locator('.stage').count() == 1
            assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        await run('published-detail-with-font-and-upload-config-stalled', gallery)
        if baseline:
            await browser.close()
            return results

        async def standalone(page, context, hold):
            await context.route('**/public/cases.json', hold)
            for path, selector in [('/motion-log/', '.motion-card'),('/journal/', '.journal-latest'),('/tools/ai-models/', 'tbody tr')]:
                await page.goto(base + path, wait_until='commit')
                await expect(page.locator(selector).first).to_be_visible(timeout=5000)
        await run('standalone-pages-with-catalog-and-upload-service-stalled', standalone)

        async def retry(page, context, hold):
            attempts = 0

            async def transient(route):
                nonlocal attempts
                attempts += 1
                if attempts == 1:
                    await route.fulfill(status=503, body='Temporary failure')
                else:
                    await route.continue_()
            await context.route('**/public/cases.json', transient)
            await page.goto(base + '/c/' + case['id'] + '/', wait_until='commit')
            await expect(page.locator('.phead h3')).to_have_text(case['title'], timeout=5000)
            assert attempts == 2, attempts
        await run('one-retry-recovers-public-catalog', retry)

        async def startup_failure(page, context, hold):
            pattern = '**/static/startup.js*'
            await context.route(pattern, lambda route: route.abort())
            await page.goto(base + '/c/' + case['id'] + '/', wait_until='commit')
            await expect(page.get_by_role('button', name='重新加载', exact=True)).to_be_visible(timeout=5000)
            await context.unroute(pattern)
            await page.get_by_role('button', name='重新加载', exact=True).click()
            await expect(page.locator('.phead h3')).to_have_text(case['title'], timeout=5000)
        await run('failed-startup-shows-working-reload', startup_failure)

        async def community(page, context, hold):
            item = {**case,'id':'community-12345678-1234-1234-1234-123456789012',
                    'type':'video','title':'Cold start team upload','cloud_upload':True}
            pending = asyncio.Event()
            await context.unroute('**/static/video-library-config.json')
            await context.route('**/static/video-library-config.json', lambda route: route.fulfill(json={'apiUrl':'https://uploads.example.test'}))

            async def uploads(route):
                await pending.wait()
                await route.fulfill(json={'cases':[item]})
            await context.route('https://uploads.example.test/videos', uploads)
            await page.goto(base + '/?tab=video', wait_until='commit')
            await expect(page.locator('.card').first).to_be_visible(timeout=5000)
            await page.evaluate('id=>{history.pushState({}, "", "/c/"+id);dispatchEvent(new PopStateEvent("popstate"));}', item['id'])
            await expect(page.get_by_text('正在读取团队作品', exact=True)).to_be_visible(timeout=5000)
            pending.set()
            await expect(page.locator('.phead h3')).to_have_text(item['title'], timeout=5000)
        await run('team-upload-detail-resolves-after-background-response', community)

        async def background_detail(page, context, hold):
            item = {**case, 'id':'community-12345678-1234-1234-1234-123456789012',
                    'type':'video', 'title':'Background team detail', 'cloud_upload':True}
            await page.add_init_script("window.hiddenForTest=true;Object.defineProperty(document,'hidden',{get:()=>window.hiddenForTest});")
            await context.unroute('**/static/video-library-config.json')
            await context.route('**/static/video-library-config.json', lambda route: route.fulfill(json={'apiUrl':'https://uploads.example.test'}))
            received = asyncio.Event()
            async def uploads(route):
                await route.fulfill(json={'cases':[item]})
                received.set()
            await context.route('https://uploads.example.test/videos', uploads)
            await context.route(base + '/c/' + item['id'], lambda route: route.fulfill(status=404, content_type='text/html', body=(site / '404.html').read_text()))
            await page.goto(base + '/c/' + item['id'], wait_until='commit')
            await asyncio.wait_for(received.wait(), timeout=5)
            await page.evaluate("window.hiddenForTest=false;document.dispatchEvent(new Event('visibilitychange'));")
            await expect(page.locator('.phead h3')).to_have_text(item['title'], timeout=5000)
        await run('background-tab-team-detail-resumes-on-visibility', background_detail)
        await browser.close()
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--site', type=Path)
    parser.add_argument('--baseline', action='store_true')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='vision-startup-') as tmp:
        site = args.site.resolve() if args.site else Path(tmp) / 'pages'
        if not args.site:
            build(site, '')
        server = ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Handler, directory=str(site)))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            results = asyncio.run(checks(site, f'http://127.0.0.1:{server.server_port}', args.baseline))
            if not all(r['passed'] for r in results):
                raise SystemExit(1)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    main()
