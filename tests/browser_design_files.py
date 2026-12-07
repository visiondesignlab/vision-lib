"""Exercise the Figma directory without modifying the live catalog or Figma."""
import json
import os
import base64
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from browser_routes import fixture, offline_static_assets

ROOT = Path(__file__).resolve().parents[1]
catalog = json.loads((ROOT / 'static/design-files/catalog.json').read_text())
sample = next(f for f in catalog['files'] if f['key'] == 'TGlemFOcI6gg57OO9alGEO')
artboard_sample = next(f for f in catalog['files'] if f['nodeCount'] and f['pages'])


def exercise(page, base, width):
    # Keep fixtures independent of Figma's CDN. Test the actual CDN separately
    # in the live local app; one failed avatar below exercises the fallback.
    pixel = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jGDkAAAAASUVORK5CYII=')
    for user in catalog['users'].values():
        if user['avatarUrl']:
            page.route(user['avatarUrl'], lambda route: route.fulfill(content_type='image/png', body=pixel))
    page.set_viewport_size({'width': width, 'height': 1000})
    page.goto(base + '/assets/files')
    expect(page.locator('.df-file-row')).to_have_count(40)
    expect(page.locator('.df-results-heading')).to_contain_text(f"{len(catalog['files'])} 份文件")
    page.get_by_role('button', name='加载更多', exact=True).click()
    expect(page.locator('.df-file-row')).to_have_count(80)
    expect(page.locator('.design-files>.head a')).to_have_attribute('href', catalog['source']['url'])
    expect(page.locator('.df-source')).to_contain_text('Figma 账户目录')
    page.locator('[data-folder="611779334"]').click()
    scoped = [f for f in catalog['files'] if f['rootId'] == '611779334']
    expect(page.locator('.df-file-row')).to_have_count(len(scoped))
    assert page.locator('.df-file-row').evaluate_all('rows=>rows.map(r=>r.dataset.file)') == [
        f['key'] for f in sorted(scoped, key=lambda f: f['modifiedAt'] or '', reverse=True)
    ]
    search = page.get_by_role('searchbox', name='搜索设计文件')
    search.fill('no-matching-file-qa')
    expect(page.get_by_text('没有匹配的内容', exact=True)).to_be_visible()
    search.fill(sample['name'])
    expect(page.locator('.df-file-row')).to_have_count(1)
    page.locator('.df-file-row').click()
    expect(page.locator('dialog[open] .df-properties')).to_be_visible()
    expect(page.locator('.df-properties')).to_contain_text('访问者')
    expect(page.locator('.df-properties')).to_contain_text('未提供')
    expect(page.locator('.df-file-actions a')).to_have_attribute('href', sample['url'])
    page.locator('.df-detail-tabs [data-tab=history]').click()
    expect(page.locator('dialog .df-history>li')).to_have_count(sample['changeCount'])
    assert page.locator('dialog').evaluate('e=>e.scrollWidth<=e.clientWidth+1')
    page.keyboard.press('Escape')

    expect(page.locator('dialog')).not_to_be_visible()
    page.wait_for_url(lambda url: 'file=' not in url)
    page.reload()
    expect(search).to_have_value(sample['name'])
    expect(page.locator('.df-file-row')).to_have_count(1)

    # Retired board-specific URLs should show the account inventory, not a
    # stale or silently limited subset.
    page.goto(base + '/assets/files?scope=board')
    expect(page.locator('.df-results-heading')).to_contain_text(f"{len(catalog['files'])} 份文件")
    page.wait_for_url(lambda url: 'scope=' not in url)

    page.goto(base + '/assets/files?file=' + artboard_sample['key'])
    expect(page.locator('dialog[open] .df-properties')).to_be_visible()
    page.locator('.df-detail-tabs [data-tab=pages]').click()
    expect(page.locator('[data-page]')).to_have_count(len(artboard_sample['pages']))
    content = json.loads((ROOT / 'static/design-files/files' / (artboard_sample['key'] + '.json')).read_text())
    page_id = content['nodes'][0]['pageId']
    page.locator(f'[data-page="{page_id}"]').click()
    expect(page.locator('.df-node-link').first).to_be_visible()
    href = page.locator('.df-node-link').first.get_attribute('href')
    assert artboard_sample['key'] in href and 'node-id=' in href
    assert page.locator('dialog').evaluate('e=>e.scrollWidth<=e.clientWidth+1')
    assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
    page.get_by_role('button', name='关闭文件详情').click()
    page.locator('[data-view=history]').click()
    expect(page.locator('.df-results .df-history>li')).to_have_count(40)

    # A failed detail fetch is retryable and closing a pending dialog stays closed.
    missing = next(f for f in catalog['files'] if f['key'] not in [sample['key'],artboard_sample['key']])
    url = '**/static/design-files/files/' + missing['key'] + '.json'
    page.route(url, lambda route: route.fulfill(status=503, body='unavailable'))
    page.goto(base + '/assets/files?file=' + missing['key'])
    expect(page.get_by_text('文件信息暂时无法加载', exact=True)).to_be_visible()
    page.unroute(url)
    page.get_by_role('button', name='重新加载', exact=True).click()
    expect(page.locator('dialog[open] .df-properties')).to_be_visible()
    page.keyboard.press('Escape')

    # The large UI inventory and Slides use different Figma structure readers.
    # Verify every imported item on a populated page is reachable in the UI.
    for key in ['bkDoCeIiqjo7exhJGzVttv', 'DXtfjgtanRbCsNuVVDe0n1']:
        record = next(file for file in catalog['files'] if file['key'] == key)
        payload = json.loads((ROOT / 'static/design-files/files' / (key + '.json')).read_text())
        page.goto(base + '/assets/files?file=' + key)
        expect(page.locator('dialog[open] .df-properties')).to_be_visible()
        page.locator('.df-detail-tabs [data-tab=pages]').click()
        expect(page.locator('[data-page]')).to_have_count(len(record['pages']))
        chosen = max(record['pages'], key=lambda p: sum(n['pageId'] == p['id'] for n in payload['nodes']))
        page.locator(f'[data-page="{chosen["id"]}"]').click()
        expect(page.locator('.df-node-link')).to_have_count(sum(n['pageId'] == chosen['id'] for n in payload['nodes']))
        assert 'node-id=' in page.locator('.df-page-heading a').get_attribute('href')
        assert page.locator('dialog').evaluate('e=>e.scrollWidth<=e.clientWidth+1')
        page.keyboard.press('Escape')

    # Both overview and history use the same editor identity treatment, with
    # a readable fallback when an avatar fails and no horizontal overflow.
    failed_avatar = catalog['users']['Xiao Zhi']['avatarUrl']
    page.route(failed_avatar, lambda route: route.fulfill(status=404, body='not found'))
    page.goto(base + '/assets/files?file=n62qRNT5wbASCZhUhzEsUQ')
    expect(page.locator('dialog[open] .df-properties')).to_be_visible()
    expect(page.locator('.df-properties .df-editor')).to_have_count(2)
    expect(page.locator('.df-properties .df-editor').first).to_contain_text('Zhuangyufan')
    expect(page.locator('.df-properties img[data-editor-avatar][hidden]')).to_have_count(1)
    assert page.locator('.df-avatar').first.evaluate('e=>e.offsetWidth===20&&e.offsetHeight===20')
    page.locator('.df-detail-tabs [data-tab=history]').click()
    expect(page.locator('.df-history .df-editor').first).to_be_visible()
    assert page.locator('dialog').evaluate('e=>e.scrollWidth<=e.clientWidth+1')
    page.keyboard.press('Escape')


if __name__ == '__main__':
    with fixture() as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get('BROWSER_CHANNEL') or None, headless=True)
        for width in [1440, 390]:
            page = browser.new_page()
            offline_static_assets(page.context)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            exercise(page, base, width)
            assert not errors, errors
            print(f'Design directory browser checks passed at {width}px')
            page.close()
        browser.close()
