import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import test from 'node:test';

const runtime = readFileSync(new URL('../static/site.js', import.meta.url), 'utf8');
function site(config = {}) {
  const context = {window:{VISION_CONFIG:config}, URL,
    location:new URL('https://design.viaim.cn/assets/brand')};
  runInNewContext(runtime, context);
  return context.window.VisionSite;
}
const destination = 'https://design.viaim.cn/tools/';

test('workbench stays on the deployed origin and respects the Pages base path', () => {
  assert.equal(site().designToolsUrl, destination);
  assert.equal(site({basePath:'/vision-lib'}).designToolsUrl, 'https://design.viaim.cn/vision-lib/tools/');
  assert.equal(site({designToolsUrl:'https://unrelated.example/'}).designToolsUrl, destination);
});

test('only the exact retired brand section redirects, including Pages subdirectories', () => {
  for (const basePath of ['', '/vision-lib']) {
    const runtime = site({basePath});
    for (const path of ['/assets/brand?section=visual-assets', '/assets/brand?section=font-packages',
      '/assets/brand?section=company-intro', '/assets/brand', '/tools/ai-nav?section=product-ui',
      '/assets/brand/other?section=product-ui']) {
      assert.equal(runtime.productUIRedirect('https://design.viaim.cn' + basePath + path), '');
    }
    assert.equal(runtime.productUIRedirect('https://other.example/assets/brand?section=product-ui'), '');
    assert.equal(new URL(runtime.productUIRedirect('https://design.viaim.cn' + basePath + '/assets/brand/?section=product-ui')).pathname, basePath + '/tools/product-ui.html');
  }
});

test('legacy screenshot settings survive with the original Air device and no unrelated parameters', () => {
  const runtime = site();
  assert.equal(runtime.designToolsUrl, destination);
  for (const shot of ['P029.home','P037.recording','P038.translation','P043.editor','P066.tasks','P074.now']) {
    for (const locale of ['zh-Hans','en','ja']) for (const mode of ['raw','clean','shadow']) for (const scale of ['1','2','3']) {
      const source = new URL('https://design.viaim.cn/assets/brand');
      source.search = new URLSearchParams({section:'product-ui',shot,locale,export:mode,scale,q:'录音 & 翻译',
        device:'wrong',view:'landscape',color:'wrong',token:'do-not-forward'}).toString();
      const actual = new URL(runtime.productUIRedirect(source));
      assert.equal(actual.origin + actual.pathname, destination + 'product-ui.html');
      assert.deepEqual(Object.fromEntries(actual.searchParams), {locale,export:mode,scale,shot,q:'录音 & 翻译',
        device:'iphone-air',view:'portrait',color:'space-black'});
    }
  }
});

test('missing or invalid settings use the clean mockup @3x Chinese default', () => {
  const runtime = site();
  for (const suffix of ['', '&export=invalid&locale=invalid&scale=4&shot=../invalid']) {
    const actual = new URL(runtime.productUIRedirect('https://design.viaim.cn/assets/brand?section=product-ui' + suffix));
    assert.deepEqual(Object.fromEntries(actual.searchParams), {locale:'zh-Hans',export:'clean',scale:'3',
      device:'iphone-air',view:'portrait',color:'space-black'});
  }
});
