import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';

// Run the real origin gates without credentials, network calls or persisted data.
for (const [directory, file, path] of [
  ['video-service', 'worker.mjs', '/uploads'],
  ['playground-service', 'worker.js', '/connect'],
  ['intake', 'worker.js', '/submissions'],
]) {
  test(`${directory}: custom domain and legacy origin work; other origins are rejected`, async () => {
    const root = new URL(`../${directory}/`, import.meta.url);
    const config = JSON.parse(await readFile(new URL('wrangler.jsonc', root), 'utf8'));
    let code = await readFile(new URL(file, root), 'utf8');
    code = code.replace(/import \{DurableObject\} from ['"]cloudflare:workers['"];?/, 'class DurableObject {}');
    // Analytics uses the real local Worker contract suite; the origin-only loader needs no DO export.
    code = code.replace("export {SiteAnalytics} from './analytics.mjs';", '');
    if (directory === 'playground-service') {
      code = code.replace("import catalog from '../static/playground/catalog.json';", 'const catalog={models:[]};')
        .replaceAll("'../static/playground/protocol.js'", JSON.stringify(new URL('../static/playground/protocol.js', import.meta.url).href))
        .replaceAll("'../static/playground/mapper.js'", JSON.stringify(new URL('../static/playground/mapper.js', import.meta.url).href));
    }
    const {default: worker} = await import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'));
    const env = {...config.vars, INBOX: {idFromName: name => name, get: () => ({})}};
    for (const origin of ['https://design.viaim.cn', 'https://visiondesignlab.github.io',
      'https://design.viaim.cn.attacker.example', 'https://attacker.example', 'null', null]) {
      const response = await worker.fetch(new Request('https://service.test' + path, {
        method: 'OPTIONS', headers: origin === null ? {} : {Origin: origin},
      }), env);
      const permitted = ['https://design.viaim.cn', 'https://visiondesignlab.github.io'].includes(origin);
      assert.equal(response.status, permitted ? 204 : 403, origin);
      assert.equal(response.headers.get('Access-Control-Allow-Origin'), permitted ? origin : null, origin);
    }
  });
}
