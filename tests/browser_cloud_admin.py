"""Public Pages login and team management, with disposable API data only."""
import json
import mimetypes
import os
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect
from browser_routes import fixture, ROOT


def verify(base, pw, width):
    browser=pw.chromium.launch(channel=os.getenv('BROWSER_CHANNEL') or None)
    ctx=browser.new_context(viewport={'width':width,'height':900})
    api='https://upload.invalid'
    case=dict(id='community-11111111-1111-4111-8111-111111111111',cloud_upload=True,type='video',
              status='published',category='团队习作',title='Team upload',source={'author':'Teammate'},
              added_at='2026-12-02T01:00:00Z',version=1,media={},tags=[])
    state={'signed':False,'present':True,'edits':0,'deleted':False,'errors':[]}
    shell=(ROOT/'static/index.html').read_text().replace('href="/','href="/vision-lib/').replace('src="/','src="/vision-lib/')
    shell=shell.replace('<script src=', '<script>window.VISION_CONFIG={staticMode:true,basePath:"/vision-lib"};</script><script src=',1)

    def site(route):
        path=urlsplit(route.request.url).path.removeprefix('/vision-lib')
        if path=='/public/cases.json':
            route.fulfill(content_type='application/json',body='{"cases":[]}');return
        if path=='/static/video-library-config.json':
            route.fulfill(content_type='application/json',body=json.dumps({'apiUrl':api}));return
        if path.startswith('/static/'):
            file=ROOT/path.lstrip('/')
            if file.is_file():route.fulfill(body=file.read_bytes(),content_type=mimetypes.guess_type(path)[0] or 'application/octet-stream')
            else:route.fulfill(status=404,body='not found')
            return
        route.fulfill(content_type='text/html',body=shell)

    def cloud(route):
        request=route.request;path=request.url.removeprefix(api);status=200;body={}
        authenticated=state['signed'] and request.headers.get('authorization')=='Bearer temporary-session'
        if path=='/auth/login':
            if request.post_data_json['password']=='correct-test-password':
                state['signed']=True;body={'token':'temporary-session','expires':9999999999999}
            else:status=401;body={'error':'密码不正确，请重新输入。'}
        elif path.startswith(('/auth/','/admin/')) and not authenticated:status=401;body={'error':'请先登录管理员账号。'}
        elif path=='/auth/session':body={'expires':9999999999999}
        elif path=='/auth/logout':state['signed']=False
        elif path in ('/videos','/admin/videos'):body={'cases':[case] if state['present'] else []}
        elif path.startswith('/admin/videos/'):
            if request.method=='PUT':
                data=request.post_data_json;assert data['version']==case['version'];case.update(title=data['title'],version=case['version']+1);state['edits']+=1;body={'case':case}
            elif request.method=='DELETE':state['present']=False;state['deleted']=True
        else:raise AssertionError(path)
        route.fulfill(status=status,content_type='application/json',body=json.dumps(body))

    ctx.route('https://**/*',lambda r:r.abort())
    ctx.route(api+'/**',cloud)
    ctx.route(base+'/vision-lib/**',site)
    page=ctx.new_page();page.on('pageerror',lambda e:state['errors'].append(str(e)))
    page.goto(base+'/vision-lib/?tab=video')
    expect(page.locator('#reviewBtn')).to_have_text('管理员登录')
    expect(page.locator('[data-admin-control]')).to_have_count(0)
    if width<900:page.click('#openNav')
    page.locator('#reviewBtn').click();page.fill('#password','wrong');page.click('.login-form [type=submit]')
    expect(page.locator('#login-error')).to_contain_text('密码不正确')
    page.fill('#password','correct-test-password');page.click('.login-form [type=submit]')
    expect(page.locator('[data-team-table] tbody tr')).to_have_count(1)
    page.locator('[data-team-table] .row-actions [data-edit]').click()
    page.fill('dialog input[name=title]','Edited from CMS');page.click('dialog [type=submit]')
    expect(page.locator('[data-team-table]')).to_contain_text('Edited from CMS')
    page.locator('[data-team-table] .row-actions a').click()
    tools=page.locator('#overlay > .detail-admin-tools [data-cloud-edit]')
    expect(tools).to_be_visible()
    box=tools.bounding_box();assert 0<=box['x']<width and 0<=box['y']<900,box
    tools.click();page.fill('dialog input[name=title]','Edited from detail');page.click('dialog [type=submit]')
    expect(page.locator('.phead h3')).to_have_text('Edited from detail')
    page.reload();expect(page.locator('#overlay > .detail-admin-tools [data-cloud-edit]')).to_be_visible()
    page.locator('#overlay .detail-admin-tools a').click()
    page.locator('[data-team-table] [data-delete]').click();page.click('dialog [data-remove]')
    expect(page.locator('[data-team-table]')).to_contain_text('暂无团队习作')
    assert state['deleted'] and state['edits']==2
    page.click('#cms-logout');expect(page.locator('#password')).to_be_visible()
    page.goto(base+'/vision-lib/?tab=video');expect(page.locator('[data-admin-control]')).to_have_count(0)
    assert page.evaluate("sessionStorage.getItem('vision-cloud-admin-session')") is None
    assert 'correct-test-password' not in page.evaluate('JSON.stringify({...localStorage,...sessionStorage})')
    assert not state['errors'],state['errors']
    browser.close();print(f'{width}px: public login, CMS/detail editing, deletion, reload and logout passed.')


if __name__=='__main__':
    with fixture() as base,sync_playwright() as pw:
        for width in (390,1440):verify(base,pw,width)
