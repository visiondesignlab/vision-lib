"""Exercise the actual CMS gate and gallery menus on a private, disposable server.

Run with: python tests/browser_routes.py
Use BROWSER_CHANNEL=chrome to test the system Chrome instead of bundled Chromium.
"""
import json
import os
import re
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from urllib.request import urlopen
from urllib.parse import unquote, urlsplit
from PIL import Image

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "qa-browser-password-12345"  # only used in the disposable test store


def offline_static_assets(context):
    """Stop missing fixture images before the server redirects them to OSS."""
    def local_asset(route):
        path = ROOT / unquote(urlsplit(route.request.url).path).lstrip('/')
        route.continue_() if path.is_file() else route.abort()
    context.route('**/static/**', local_asset)


def restore_public_asset(path, expected=None):
    """Restore a missing regression-test source using anonymous, verified reads."""
    import hashlib
    sys.path.insert(0, str(ROOT))
    from asset_storage import AssetStorage
    path = Path(path)
    if not path.is_file():
        storage = AssetStorage(ROOT)
        public = '/' + path.relative_to(ROOT).as_posix()
        remote = storage.url(public)
        expected = expected or storage.entries.get(public, {}).get('sha256')
        if remote == public or not expected:
            raise ValueError('Missing approved test asset: ' + public)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix('.tmp')
        subprocess.run(['curl', '--fail', '--silent', '--show-error',
            '--retry', '3', '--retry-all-errors', '--connect-timeout', '10',
            '--max-time', '60', '--output', str(temporary), remote],
            check=True, timeout=300)
        if hashlib.sha256(temporary.read_bytes()).hexdigest() != expected:
            raise ValueError('Test source integrity failed: ' + public)
        temporary.replace(path)
    if expected:
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected


@contextmanager
def fixture():
    for item in json.loads((ROOT / 'static/academy/catalog.json').read_text()):
        restore_public_asset(ROOT / item['icon'].lstrip('/'))
    with tempfile.TemporaryDirectory(prefix="vision-lab-qa-") as d:
        directory = Path(d)
        media = directory / "media"
        example = "ambi-2114733804535377947"
        (media / example).mkdir(parents=True)
        Image.new('RGB', (320, 180), '#c4d8ea').save(media / example / 'thumb.jpg')
        # Public snapshots now stream original-site videos. Keep playback QA
        # independent of those providers and of removed production MP4 files.
        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi",
            "-i", "testsrc2=size=320x180:rate=12", "-f", "lavfi",
            "-i", "sine=frequency=440:sample_rate=44100", "-t", "2",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-movflags", "+faststart", str(media / example / "web.mp4"),
        ], check=True)
        rows = [
            dict(id=f"qa-{i}", title=f"QA video {i}", category="QA", type="video",
                 tags=[], _version=1, status="pending" if i < 4 else "archived" if i < 6 else "published",
                 source={"url": f"https://example.org/video/{i}"},
                 media={"kind":"video", "video": f"/media/{example}/web.mp4",
                        "thumbnail": f"/media/{example}/thumb.jpg"} if i == 0 else {})
            for i in range(63)
        ]
        rows.extend(dict(id=f"skill-{n}", title=n, category="QA", type="skill_repo",
                         status="published", rank=rank, added_at=date, source={}, media={},
                         tags=["示例"] if n == "New" else [])
                    for n, rank, date in [("Old", 1, "2025-01-01"), ("New", 2, "2026-01-01")])
        rows.append(dict(id="qa-showcase", type="showcase", title="Handoff test", category="QA",
                         status="published", source={"url":"https://example.org/test"},
                         media=rows[0]["media"], description="示例 " * 150))
        rows.append(dict(id="qa-showcase-other", type="showcase", title="Keep in inspiration", category="QA",
                         status="published", source={"url":"https://example.org/other"}, media={}))
        rows.append(dict(id="qa-graphic", type="graphic", title="Grouped mixed media", category="QA",
                         status="published", source={}, media={'kind':'images', 'thumbnail':rows[0]['media']['thumbnail'],
                         'items':[{'kind':'image','url':rows[0]['media']['thumbnail']},
                                  {'kind':'video','url':rows[0]['media']['video']},
                                  {'kind':'image','url':rows[0]['media']['thumbnail']}]}))
        gallery = rows[-1]["media"]
        rows.append(dict(rows[-1], id="qa-showcase-mixed", type="showcase", title="Motion collection",
                         source={"url":"https://example.org/motion"},
                         media=dict(gallery, items=gallery["items"] + [gallery["items"][1]])))
        for width in (390,1440):
            for n in range(4):
                rows.append(dict(id=f"transfer-{width}-{n}", type="video", title=f"Clip {n}",
                                 category=f"Review-{width}", tags=["示例"], status="published",
                                 source={"url":f"https://example.org/review/{width}/{n}"}, media=rows[0]["media"]))
        rows.append(dict(id="qa-deck", type="brand_skill", status="published", title="QA PPT",
                         source={"repo":"fixture/deck","url":"https://example.org/deck"},
                         how_to=[], assets=[{"url":"https://example.org/deck.pptx"}],
                         brand_repository={"sha":"1234567","docs":[],"installation":[],
                                           "samples":[{"label":f"示例 {i+1}","url":rows[0]["media"]["thumbnail"]}
                                                      for i in range(30)]}))
        (directory / "cases.json").write_text(json.dumps(rows))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        env = dict(os.environ, CASELIB_DATA_DIR=d, CASELIB_MEDIA_DIR=str(media),
                   CASELIB_CMS_INITIAL_PASSWORD=PASSWORD)
        with (directory / "server.log").open("w") as log:
            process = subprocess.Popen([sys.executable, "server.py", "--host", "127.0.0.1", "--port", str(port)],
                                       cwd=ROOT, env=env, stdout=log, stderr=log)
            try:
                for _ in range(100):
                    if process.poll() is not None:
                        raise RuntimeError("Fixture server exited before startup")
                    try:
                        with urlopen(url + "/api/cases", timeout=1):
                            break
                    except OSError:
                        time.sleep(.1)
                else:
                    raise RuntimeError("Fixture server did not respond")
                yield url
            finally:
                process.terminate()
                process.wait(timeout=10)


def verify_detail_actions(page, base, width):
    gallery=f"{base}/?tab=video&cat=Review-{width}&tag=示例"
    page.goto(gallery,wait_until="domcontentloaded")
    cards=page.locator(".card")
    expect(cards).to_have_count(4)
    ids=cards.evaluate_all("cards=>cards.map(c=>c.dataset.id)")
    cards.first.click()
    player=page.locator(".stage video")
    page.wait_for_function("document.querySelector('.stage video')?.currentTime>0.05")
    assert player.evaluate("v=>!v.muted && v.volume===0.5")
    prior=player.element_handle()
    toolbar=page.locator("#overlay>.detail-admin-tools")

    def apply(action):
        toolbar.locator(f'[data-quick="{action}"]').click()
        form=page.locator("dialog[open] form")
        expect(form).to_be_visible()
        if action=="migrate":
            ack=form.locator('[name=acknowledge]')
            if ack.is_visible():
                ack.check()
        form.locator('[type=submit]').click()

    apply("migrate")
    expect(page).to_have_url(base+"/c/"+ids[1])
    assert prior.evaluate("v=>v.paused && v.muted && !v.isConnected && !v.getAttribute('src')")
    apply("unpublish")
    expect(page).to_have_url(base+"/c/"+ids[2])
    page.locator('.ptop [title="下一条"]').click()
    expect(page).to_have_url(base+"/c/"+ids[3])
    apply("delete")
    expect(page).to_have_url(base+"/c/"+ids[2])
    apply("unpublish")
    expect(page.locator("#overlay")).to_be_hidden()
    expect(page.locator(".card")).to_have_count(0)
    assert "tab=video" in page.url and f"cat=Review-{width}" in page.url and "tag=" in page.url


def verify_mobile_floating_video(page, base):
    page.goto(base + "/c/qa-showcase", wait_until="domcontentloaded")
    player = page.locator("#overlay .stage video")
    player.evaluate("v=>{v.muted=true;return v.play()}")
    page.wait_for_function("document.querySelector('#overlay video').currentTime>0.05")
    original = player.element_handle()
    original.evaluate("""v=>{
        v.qaReloads=0;
        for(const name of ['loadstart','emptied']) v.addEventListener(name,()=>v.qaReloads++);
    }""")
    overlay = page.locator("#overlay")
    stage = page.locator("#overlay>.stage")
    for width, height in [(390, 844), (430, 932)]:
        page.set_viewport_size({"width": width, "height": height})
        overlay.evaluate("e=>e.scrollTop=0")
        page.wait_for_function("document.querySelector('#overlay').scrollTop===0")
        overlay.evaluate("e=>e.scrollTop=420")
        page.wait_for_function("document.querySelector('#overlay').scrollTop>=300")
        assert stage.evaluate("e=>getComputedStyle(e).position") == "sticky"
        header = page.locator("#overlay>.ptop").bounding_box()
        box = player.bounding_box()
        assert box["y"] >= header["y"] + header["height"]
        assert box["y"] + box["height"] < height
        assert stage.bounding_box()["y"] <= header["height"] + 1
        before = original.evaluate("v=>v.currentTime")
        page.wait_for_function("t=>document.querySelector('#overlay video').currentTime!==t", arg=before)
        assert original.evaluate("v=>v===document.querySelector('#overlay video') && !v.paused && v.qaReloads===0")
        player.evaluate("v=>v.pause()")
        assert player.evaluate("v=>v.controls && v.paused")
        assert stage.bounding_box()["y"] <= header["height"] + 1
        player.evaluate("v=>v.play()")
    # Rotation keeps the existing side-by-side layout and the same playing element.
    page.set_viewport_size({"width": 844, "height": 390})
    assert overlay.evaluate("e=>getComputedStyle(e).display") == "grid"
    assert stage.evaluate("e=>getComputedStyle(e).position") == "relative"
    box, panel = stage.bounding_box(), page.locator("#overlay>.panel").bounding_box()
    assert box["x"] + box["width"] <= panel["x"] + 1
    assert original.evaluate("v=>v.isConnected && !v.paused && v.qaReloads===0")
    page.set_viewport_size({"width": 390, "height": 900})
    page.get_by_role("link", name="关闭详情", exact=True).click()
    expect(overlay).to_be_hidden()
    assert original.evaluate("v=>v.paused && v.muted && !v.isConnected && !v.getAttribute('src')")


def verify(base, pw, width):
    browser = pw.chromium.launch(channel=os.getenv("BROWSER_CHANNEL") or None)
    errors = []
    with browser.new_context(viewport={"width": width, "height": 900}) as ctx:
        ctx.route("https://**/*", lambda route: route.abort())
        offline_static_assets(ctx)
        # Exercise the online player lifecycle without a live provider/network dependency.
        ctx.route("https://www.youtube.com/iframe_api", lambda route: route.fulfill(content_type="application/javascript", body="""
          window.YT={Player:class {
            constructor(frame,{events}){this.frame=frame;window.testFilm=this;setTimeout(()=>events.onReady({target:this}),0);}
            setVolume(value){this.volume=value;} unMute(){this.muted=false;}
            playVideo(){this.playing=true;} destroy(){this.playing=false;this.destroyed=true;this.frame.remove();}
          }};window.onYouTubeIframeAPIReady();
        """))
        ctx.route("https://www.youtube.com/embed/**", lambda route: route.fulfill(content_type="text/html",body="<p>Online player fixture</p>"))
        page = ctx.new_page()
        page.on("pageerror", lambda err: errors.append(str(err)))
        def go(path):
            page.goto(base + path, wait_until="domcontentloaded")
        go("/?tab=skill_repo")
        menu = page.get_by_role("button", name="排序", exact=True)
        expect(menu).to_have_text("按排名")
        expect(page.locator("#sort")).to_be_hidden()
        menu.focus()
        page.keyboard.press("ArrowDown")
        expect(page.get_by_role("menuitemradio")).to_have_text(["按排名", "最新", "按热度"])
        page.get_by_role("menuitemradio", name="最新", exact=True).click()
        expect(page.locator(".card").first).to_have_attribute("data-id", "skill-New")
        expect(page.get_by_role("button", name="排序")).to_have_text("最新")
        go("/journal/")
        page.locator('.journal-card[href$="vol=14"]').click()
        back = page.get_by_role("link", name="全部期刊", exact=True)
        expect(back).to_be_visible()
        assert back.bounding_box()["height"] == 32
        page.locator('.journal-film').scroll_into_view_if_needed()
        page.wait_for_function("window.testFilm?.playing")
        film = page.locator('.journal-film iframe')
        expect(film).to_have_attribute('src', re.compile(r'^https://www.youtube.com/embed/ff6ZvCfHJrM'))
        assert page.evaluate("window.testFilm.volume === 50 && !window.testFilm.muted")
        old_film = film.element_handle()
        back.click()
        expect(page.locator(".journal-latest")).to_be_visible()
        assert old_film.evaluate("v=>!v.isConnected")
        page.wait_for_function("window.testFilm.destroyed && !window.testFilm.playing")
        # Migrated videos can have no authored prompt. They must still offer a usable handoff.
        go("/c/transfer-%s-0" % width)
        handoff = page.locator("#overlay > .ptop .split")
        expect(handoff.locator(".main")).to_have_text("使用 · Cursor")
        prompt = page.locator("#overlay .prompt").first.inner_text()
        assert "Clip 0" in prompt and "/web.mp4" in prompt and "逐镜头" in prompt
        if width == 390:
            tag = page.locator("#overlay .tags a.tag").first
            assert tag.evaluate("""el=>{
                const range = new Range(); range.selectNodeContents(el);
                const text = range.getBoundingClientRect(), chip = el.getBoundingClientRect();
                return Math.abs(text.x + text.width / 2 - chip.x - chip.width / 2) <= 1 &&
                       Math.abs(text.y + text.height / 2 - chip.y - chip.height / 2) <= 2;
            }""")
        handoff.locator(".caret").click()
        expect(page.get_by_role("menuitemradio", name="Codex", exact=True)).to_be_visible()
        page.keyboard.press("Escape")
        if width == 390:
            verify_mobile_floating_video(page, base)
            go("/c/qa-showcase")
            page.locator("#overlay .split .caret").click()
            page.get_by_role("menuitemradio", name="复制 Prompt").click()
            page.reload(wait_until="domcontentloaded")
            expect(page.locator("#overlay .split .main")).to_have_text("复制拉片 Prompt")
        go("/c/qa-deck")
        jump = page.get_by_role("button", name="跳至页面")
        jump.click()
        options = page.get_by_role("menuitemradio")
        expect(options).to_have_count(30)
        page.keyboard.press("End")
        page.keyboard.press("Enter")
        expect(jump).to_have_text("30 · 示例 30")
        page.locator("[data-sample-prev]").click()
        expect(jump).to_have_text("29 · 示例 29")
        jump.click()
        expect(options.nth(28)).to_have_attribute("aria-checked", "true")
        page.keyboard.press("Escape")
        expect(jump).to_be_focused()
        go("/submit")
        public_form=page.locator(".submission-form").first
        public_form.get_by_label("作品链接").fill("https://example.org/test")
        public_form.get_by_label("作品名称").fill("私密来稿")
        public_form.get_by_label("制作线索").fill("仅供审核的投稿备注")
        public_form.get_by_role("button",name="提交作品").click()
        expect(page.get_by_text("已收到投稿")).to_be_visible()
        assert page.request.get(base+"/api/admin/submissions").status == 401
        assert "私密来稿" not in page.request.get(base+"/api/cases").text()
        go("/review")
        expect(page.locator("#password")).to_be_visible()
        expect(page.get_by_text("输入管理员 token")).to_have_count(0)
        page.fill("#password", PASSWORD)
        page.get_by_role("button", name="登录工作台").click()
        expect(page.get_by_role("heading", name="内容工作台")).to_be_visible()
        go("/cms/submissions")
        expect(page.locator(".submission-list article").filter(has_text="私密来稿")).to_contain_text("已有相同来源")
        go("/cms/content?type=showcase")
        row = page.locator('tr[data-id="qa-showcase"]')
        box = page.locator('input[data-all]')
        box.click()
        expect(box).to_be_checked()
        assert box.evaluate("e=>getComputedStyle(e).outlineStyle") == "none"
        row.get_by_role("button", name="预览", exact=True).click()
        close = page.locator("dialog .preview-close")
        expect(close).to_be_visible()
        close.evaluate("e=>Promise.all(e.closest('dialog').getAnimations().map(a=>a.finished))")
        canvas, icon = close.evaluate("e=>[e,e.querySelector('svg')].map(i=>i.getBoundingClientRect().toJSON())")
        assert canvas['width'] == canvas['height'] == 32
        for coord, size in [('x','width'), ('y','height')]:
            assert abs(canvas[coord] + 16 - icon[coord] - icon[size]/2) < 0.5
        close.click()
        expect(page.locator("dialog")).to_have_count(0)
        page.locator('[data-move=video]').click()
        form = page.locator("dialog form")
        master = form.get_by_role("checkbox", name="全选", exact=True)
        master.uncheck()
        expect(form.get_by_role("button", name="确认迁移")).to_be_disabled()
        expect(form.locator("[data-count]")).to_have_text("已选 0 / 3 条")
        form.locator('[data-pick="qa-showcase"]').check()
        expect(form.locator("[data-count]")).to_have_text("已选 1 / 3 条")
        expect(form.get_by_text("疑似重复", exact=True)).to_be_visible()
        form.get_by_text("疑似重复", exact=True).click()
        expect(form.get_by_role("link", name="QA video 0")).to_be_visible()
        category = form.get_by_role("button",name="目标分类")
        category.click()
        page.get_by_role("menuitemradio", name="待分类", exact=True).click()
        expect(category).to_have_text("待分类")
        form.get_by_role("checkbox", name="已核对", exact=False).check()
        form.get_by_role("button", name="确认迁移").click()
        expect(row).to_have_count(0)
        expect(page.locator('tr[data-id="qa-showcase-other"]')).to_be_visible()
        go("/cms/content?type=video")
        page.locator('#search').fill("Handoff test")
        row = page.locator('tr[data-id="qa-showcase"]')
        expect(row).to_contain_text("待分类")
        row.locator("input").check()
        page.locator('[data-move=showcase]').click()
        category.click()
        page.get_by_role('menuitemradio', name='自定义分类…').click()
        custom = form.get_by_label('新分类名称')
        expect(custom).to_be_focused()
        custom.fill('QA')
        form.get_by_role("button",name="确认迁移").click()
        expect(row).to_have_count(0)
        expect(page.locator("#stats")).to_contain_text("管理库共")
        go("/?tab=skill_repo")
        expect(page.get_by_text("管理本栏目", exact=True).first).to_be_visible()
        page.locator(".card").first.click()
        edit = page.locator("#overlay").get_by_role("link", name="编辑内容")
        expect(edit).to_be_visible()
        edit.click()
        expect(page).to_have_url(base + "/cms/edit/skill-Old")
        page.get_by_role("button",name="内容类型",exact=True).click()
        expect(page.get_by_role("menuitemradio",name="Skill 仓库")).to_have_attribute("aria-checked","true")
        page.keyboard.press("Escape")
        page.get_by_role("button",name="添加已有标签").click()
        expect(page.get_by_role("menuitemradio",name="示例",exact=True)).to_be_visible()
        page.keyboard.press("Escape")
        go("/cms/ai-nav")
        page.get_by_role("button",name="筛选目录分类").click()
        page.get_by_role("menuitemradio",name="UI 设计",exact=True).click()
        page.get_by_role("button",name="新建入口").click()
        form = page.locator("dialog[open]")
        form.get_by_role("button",name="选择入口分类").click()
        expect(form.get_by_role("menuitemradio", name="UI 设计",exact=True)).to_be_visible()
        page.keyboard.press("Escape")
        expect(form).to_be_visible()
        form.get_by_role("button",name="取消").click()
        go("/tools/ai-nav")
        expect(page.locator(".ai-link").first).to_be_visible()
        if width == 390:
            page.get_by_role("button", name="选择分类").click()
            page.get_by_role("menuitemradio", name="UI 设计", exact=True).click()
            expect(page.get_by_role("heading", name="UI 设计", exact=False)).to_be_visible()
        go("/tools/ai-nav?category=model-rankings")
        expect(page).to_have_url(base + "/tools/ai-models")
        tabs = page.get_by_role("navigation", name="榜单类型")
        assert tabs.get_by_role("link").evaluate_all("links=>links.every(a=>a.getBoundingClientRect().height===32)")
        for label in ("语言模型", "图像", "视频", "语音"):
            tabs.get_by_role("link", name=label, exact=True).click()
            expect(tabs.locator('[aria-current="page"]')).to_have_text(label)
            expect(page.locator(".ai-ranking tbody tr").first).to_be_visible()
            assert page.locator(".ai-ranking tbody tr").count() >= 30
            scroller = page.locator(".ai-ranking-scroll")
            headers = page.locator(".ai-ranking thead th")
            tops = headers.evaluate_all("cells=>cells.map(e=>e.getBoundingClientRect().top)")
            model = page.locator('.ai-ranking tbody tr').first.locator('th[scope="row"]')
            model_left = model.evaluate("e=>e.getBoundingClientRect().left")
            assert scroller.evaluate("e=>{e.scrollTop=e.scrollHeight;e.scrollLeft=e.scrollWidth;return e.scrollTop}") > 0
            after_tops = headers.evaluate_all("cells=>cells.map(e=>e.getBoundingClientRect().top)")
            assert all(abs(before-after) < 1 for before, after in zip(tops, after_tops))
            if width == 390:
                assert abs(model.evaluate("e=>e.getBoundingClientRect().left") - model_left) < 1
            assert page.evaluate("scrollY===0")
        search = page.get_by_role("searchbox", name="搜索模型或开发商")
        search.fill("qa-missing-model")
        expect(page.get_by_text("没有匹配的模型", exact=True)).to_be_visible()
        page.locator(".ai-search-clear").click()
        expect(search).to_be_focused()
        expect(page).to_have_url(base + "/tools/ai-models?type=speech")
        verify_detail_actions(page,base,width)
        for section in ('graphic', 'showcase'):
            go('/c/qa-graphic' if section == 'graphic' else '/c/qa-showcase-mixed')
            if section == 'showcase':
                expect(page.locator('#overlay .prompt')).to_contain_text('素材 2 视频地址')
                expect(page.locator('#overlay .prompt')).to_contain_text('素材 4 视频地址')
                expect(page.locator('#overlay .prompt')).not_to_contain_text('素材 1 视频地址')
            stack = page.locator('#overlay .stage.is-gallery')
            assert stack.evaluate('e=>getComputedStyle(e).position') != 'sticky'
            expect(stack.locator('figure')).to_have_count(4 if section == 'showcase' else 3)
            expect(stack.locator('video')).to_have_count(2 if section == 'showcase' else 1)
            stack.locator('img').evaluate_all("images=>images.forEach(i=>i.loading='eager')")
            page.wait_for_function("[...document.querySelectorAll('.media-stack img')].every(i=>i.naturalWidth>0)")
            assert stack.evaluate('e=>e.scrollHeight>e.clientHeight')
            stack.evaluate('e=>e.scrollTop=e.scrollHeight')
            assert stack.evaluate('e=>e.scrollTop>0')
            players = stack.locator('video').element_handles()
            for player in players:
                player.evaluate('v=>{v.muted=true;return v.play()}')
                page.wait_for_function("v=>v.currentTime>0", arg=player)
                assert all(other.evaluate('v=>v.paused') for other in players if other != player)
            page.locator('#overlay a[aria-label="关闭详情"]').click()
            expect(page.locator('#overlay')).to_be_hidden()
            # Muted list previews may autoplay after closing the detail on mobile.
            assert all(player.evaluate('v=>v.paused') for player in players)
        go("/guide")
        expect(page.get_by_role("heading", name="常见问题")).to_be_visible()
        expect(page.locator("body")).not_to_contain_text("输入管理员 token")
        go("/academy")
        expect(page.get_by_role("heading", name="AI 学堂", exact=True)).to_be_visible()
        expect(page.locator("#primaryNav [data-tab=academy]")).to_have_class("on")
        academy = page.locator(".academy-card")
        academy_catalog = json.loads((ROOT / "static/academy/catalog.json").read_text())
        assert academy_catalog, "Academy catalog must contain published learning resources"
        expect(academy).to_have_count(len(academy_catalog))
        assert academy.evaluate_all("links=>links.map(a=>a.href)") == [
            item["url"] for item in academy_catalog]
        for item in academy_catalog:
            expect(academy.filter(has_text=item["name"])).to_have_count(1)
        page.wait_for_function("Array.from(document.querySelectorAll('.academy-card img')).every(img=>img.complete && img.naturalWidth>0)")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        go("/assets/design")
        expect(page.get_by_role("heading", name="设计资产")).to_be_visible()
        expect(page.get_by_text("含新品 · 谨慎公开", exact=True)).to_be_visible()
        air = page.get_by_role("link", name="打开 Air", exact=True)
        ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=base)
        page.get_by_role("button", name="复制链接").click()
        expect(page.locator("#toast")).to_have_text("设计资源包链接已复制")
        assert page.evaluate("navigator.clipboard.readText()") == air.get_attribute("href")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    browser.close()
    assert not errors, errors
    print(f"{width} px: menus, PPT navigation, login, media, content management, AI tools and guide passed.")


if __name__ == "__main__":
    with sync_playwright() as pw:
        for width in (390, 1440):
            with fixture() as base:
                verify(base, pw, width)
