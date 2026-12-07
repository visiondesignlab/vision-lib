"""Exercise upload, post-upload navigation, guest viewing and withdrawal without production writes."""
import json
import os
from pathlib import Path
import tempfile
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright
from browser_routes import fixture, PASSWORD, offline_static_assets


def verify(base, pw, width):
    browser = pw.chromium.launch(channel=os.getenv('BROWSER_CHANNEL') or None)
    api = 'https://upload.invalid'
    uid = '11111111-1111-4111-8111-111111111111'
    case = dict(id='community-' + uid, cloud_upload=True, type='video', status='published',
                category='团队习作', title='Upload QA', subtitle='Team', description='', added_at='2026-12-02',
                source={}, version=1, tags=['团队习作'], media={'video': api + '/media/' + uid + '/video.mp4'})
    state = {'ready': False, 'parts': 0, 'errors': []}
    with urlopen(base + '/media/ambi-2114733804535377947/web.mp4') as response:
        clip = response.read()

    def handle(route):
        req = route.request
        path = req.url.removeprefix(api)
        status, body = 200, {}
        if path.startswith('/media/'):
            route.fulfill(status=200, content_type='video/mp4', body=clip)
            return
        if path == '/videos':
            body = {'cases': [case] if state['ready'] else []}
        elif path == '/events':
            body = {'ok': True}
        elif path == '/uploads':
            assert req.post_data_json['title'] == 'Upload QA'
            body = {'id': uid, 'token': 'qa-token', 'partBytes': 8 * 1024 * 1024}
        else:
            assert req.headers.get('authorization') == 'Bearer qa-token'
            if '/parts/' in path:
                state['parts'] += 1
                assert req.post_data_buffer == clip
                if state['parts'] == 1:
                    status, body = 503, {'error': 'Temporary network failure'}
            elif path.endswith('/complete'):
                state['ready'] = True
                body = {'case': case}
            elif req.method == 'DELETE':
                state['ready'] = False
        route.fulfill(status=status, content_type='application/json', body=json.dumps(body))

    def context():
        ctx = browser.new_context(viewport={'width': width, 'height': 900})
        ctx.route('https://**/*', lambda r: r.abort())
        offline_static_assets(ctx)
        ctx.route(api + '/**', handle)
        ctx.route('**/static/video-library-config.json', lambda r: r.fulfill(
            content_type='application/json', body=json.dumps({'apiUrl': api})))
        def admin(route):
            assert route.request.headers.get('x-csrf-token')
            assert 'vision_cms_session=' in route.request.headers.get('cookie', '')
            if route.request.method == 'PUT':
                body = route.request.post_data_json
                assert body['version'] == case['version']
                case.update(title=body['title'], description=body['description'], version=case['version'] + 1)
                case['source']['author'] = body['author']
            else:
                state['ready'] = False
            route.fulfill(content_type='application/json', body=json.dumps({'case': case, 'ok': True}))
        ctx.route(base + '/api/admin/community-videos/**', admin)
        ctx.on('page', lambda page: page.on('pageerror', lambda e: state['errors'].append(str(e))))
        return ctx

    with context() as owner, context() as visitor, context() as manager, tempfile.TemporaryDirectory() as directory:
        filename = Path(directory) / 'upload.mp4'
        filename.write_bytes(clip)
        page = owner.new_page()
        page.goto(base + '/?tab=video')
        page.locator('#uploadVideo').click()
        dialog = page.locator('dialog[open]')
        expect(dialog.locator('[type=submit]')).to_be_disabled()
        page.click('dialog [data-close]')
        page.evaluate('''async()=>{
          const bytes=await (await fetch('/media/ambi-2114733804535377947/web.mp4')).arrayBuffer();
          window.qaVideoDrag=new DataTransfer();qaVideoDrag.items.add(new File([bytes],'upload.mp4',{type:'video/mp4'}));
          document.body.dispatchEvent(new DragEvent('dragenter',{bubbles:true,dataTransfer:qaVideoDrag}));
        }''')
        expect(page.locator('.video-page-drop')).to_be_visible()
        page.evaluate("document.body.dispatchEvent(new DragEvent('drop',{bubbles:true,dataTransfer:qaVideoDrag}));delete window.qaVideoDrag")
        expect(page.locator('.video-page-drop')).to_have_count(0)
        expect(dialog.locator('[type=submit]')).to_be_enabled()
        expect(dialog.locator('.video-upload-drop')).to_be_hidden()
        assert dialog.locator('input[name=title]').evaluate('e=>e.getBoundingClientRect().height') == 32
        page.fill('dialog input[name=title]', 'Upload QA')
        page.click('dialog [type=submit]')
        expect(dialog.locator('.video-upload-success')).to_be_visible()
        assert state['parts'] == 2  # A failed part was retried, without a second upload session.
        page.click('dialog [data-view]')
        expect(page).to_have_url(base + '/c/' + case['id'])
        expect(page.locator('.stage video')).to_be_visible()
        expect(page.locator('#removeOwnUpload')).to_be_visible()
        guest = visitor.new_page()
        guest.goto(base + '/c/' + case['id'])
        expect(guest.locator('.stage video')).to_be_visible()
        expect(guest.locator('#removeOwnUpload')).to_have_count(0)
        expect(guest.locator('[data-cloud-edit]')).to_have_count(0)
        admin = manager.new_page()
        admin.goto(base + '/review')
        admin.fill('#password', PASSWORD)
        admin.click('.login-form [type=submit]')
        expect(admin).to_have_url(base + '/cms')
        admin.goto(base + '/cms/team-videos')
        expect(admin.locator('[data-team-table] tbody tr')).to_have_count(1)
        admin.locator('[data-team-table] .row-actions [data-edit]').click()
        admin.fill('dialog input[name=title]', 'Admin edited video')
        admin.click('dialog [type=submit]')
        expect(admin.locator('[data-team-table]')).to_contain_text('Admin edited video')
        admin.goto(base + '/c/' + case['id'])
        expect(admin.locator('#overlay > .detail-admin-tools [data-cloud-edit]')).to_be_visible()
        expect(admin.locator('.phead h3')).to_have_text('Admin edited video')
        page.locator('#removeOwnUpload').click()
        page.locator('dialog [data-remove]').click()
        expect(page).to_have_url(base + '/?tab=video')
        expect(page.locator('[data-id="' + case['id'] + '"]')).to_have_count(0)
        assert not state['ready']
        state['ready'] = True  # A separate fixture upload can also be deleted by an administrator.
        admin.reload()
        admin.locator('[data-cloud-delete]').click()
        admin.locator('dialog [data-remove]').click()
        expect(admin).to_have_url(base + '/?tab=video')
        assert not state['ready']
        assert not state['errors'], state['errors']
    browser.close()
    print(f'{width} px: anonymous upload, retry, guest playback entry and withdrawal passed.')


if __name__ == '__main__':
    with fixture() as base, sync_playwright() as pw:
        for width in (390, 1440):
            verify(base, pw, width)
