/* Shared paths for the local server and GitHub Pages project sites. */
(() => {
  const config = window.VISION_CONFIG || {};
  const base = (config.basePath || '').replace(/\/$/, '');
  const designToolsUrl = new URL(base + '/tools/', location.origin).href;
  function productUIRedirect(value) {
    const url = new URL(value);
    if (!designToolsUrl || url.origin !== location.origin ||
        routePath(url.pathname) !== '/assets/brand' || url.searchParams.get('section') !== 'product-ui') return '';
    const target = new URL('product-ui.html', designToolsUrl), params = url.searchParams;
    const valid = (key, choices, fallback) => choices.includes(params.get(key)) ? params.get(key) : fallback;
    target.searchParams.set('locale', valid('locale', ['zh-Hans', 'en', 'ja'], 'zh-Hans'));
    // Use the current clean mockup default while preserving explicit export styles.
    target.searchParams.set('export', valid('export', ['raw', 'shadow', 'clean'], 'clean'));
    target.searchParams.set('scale', valid('scale', ['1', '2', '3'], '3'));
    const shot = params.get('shot');
    if (shot && /^P\d{3}\.[a-z]+$/.test(shot)) target.searchParams.set('shot', shot);
    if (params.get('q')) target.searchParams.set('q', params.get('q'));
    target.searchParams.set('device', 'iphone-air');
    target.searchParams.set('view', 'portrait');
    target.searchParams.set('color', 'space-black');
    return target.href;
  }
  function assetURL(value, relativeTo = location.href) {
    if (typeof value !== 'string' || !window.VISION_ASSETS) return value;
    try {
      const url = new URL(value, relativeTo);
      if (url.origin !== location.origin) return value;
      let key = decodeURIComponent(url.pathname);
      if (base && key.startsWith(base + '/')) key = key.slice(base.length);
      const remote = window.VISION_ASSETS[key];
      return remote ? remote + url.search + url.hash : value;
    } catch { return value; }
  }
  function path(value) {
    const remote = assetURL(value);
    if (remote !== value) return remote;
    if (!base || typeof value !== 'string' || !value.startsWith('/') || value.startsWith('//')) return value;
    if (value === base || value.startsWith(base + '/') || value.startsWith(base + '?')) return value;
    return base + value;
  }
  // Pages serves this shell for old asset bookmarks. Article image mappings are
  // fetched only for that legacy URL, never for normal gallery/report navigation.
  let assetRedirect = null;
  if (config.staticMode === true && window.VISION_ASSETS) {
    const migrated = assetURL(location.href);
    if (migrated !== location.href) {
      location.replace(migrated);
      assetRedirect = Promise.resolve(true);
    } else {
      try {
        const url = new URL(location.href);
        const key = decodeURIComponent(routePath(url.pathname));
        const group = key.match(/^\/static\/(motion-log|journal)\/([^/]+)\/.+\.(?:jpe?g|png|webp|avif|gif|mp4|webm|mov|mp3|wav|pdf|zip|pptx|otf|ttf|woff2?)$/i);
        if (group) assetRedirect = fetch(path('/static/asset-maps/' + group[1] + '/' + encodeURIComponent(group[2]) + '.json'))
          .then(response => response.ok ? response.json() : null)
          .then(mapping => {
            const object = mapping?.assets?.[key];
            if (!object || !mapping.base?.startsWith('https://')) return false;
            location.replace(mapping.base + object + url.search + url.hash);
            return true;
          }).catch(() => false);
      } catch { /* A malformed/unknown bookmark follows normal route handling. */ }
    }
  }
  function routePath(value = location.pathname) {
    if (base && (value === base || value.startsWith(base + '/'))) value = value.slice(base.length);
    return value.replace(/\/$/, '') || '/';
  }
  function icon(name) {
    return `<svg class="ui-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="${path('/static/icons/hugeicons.svg')}#${name}"></use></svg>`;
  }
  // Bound the entire response (including its body). Retry only idempotent reads;
  // a truncated/cached response gets one fresh request, never a replayed write.
  async function readResource(url, {timeout = 20000, maxDuration = timeout * 3, retries = 1, format = 'json', ...options} = {}) {
    if (options.method && options.method !== 'GET') throw new Error('Content reads only support GET');
    for (let attempt = 0; ; attempt++) {
      const controller = new AbortController();
      const abort = () => controller.abort(options.signal.reason);
      if (options.signal?.aborted) abort();
      else options.signal?.addEventListener('abort', abort, {once:true});
      let idleTimer;
      const progress = () => {clearTimeout(idleTimer);idleTimer=setTimeout(() => controller.abort(), timeout);};
      const totalTimer = setTimeout(() => controller.abort(), maxDuration);
      progress();
      try {
        const response = await fetch(url, {...options, ...(attempt ? {cache:'reload'} : {}), signal:controller.signal});
        if (!response.ok) {
          response.body?.cancel().catch(()=>{});
          throw Object.assign(new Error('内容暂时无法加载'), {status:response.status});
        }
        progress();
        // Slow but progressing transfers can finish; a silent or endless stream cannot hang the view.
        if (!response.body) return await response[format]();
        const reader=response.body.getReader(), decoder=new TextDecoder();
        let text='';
        try {
          for (;;) {
            const {done,value}=await reader.read();
            if(done)break;
            progress();text+=decoder.decode(value,{stream:true});
          }
          text+=decoder.decode();
          return format==='json' ? JSON.parse(text) : text;
        } finally {reader.releaseLock();}
      } catch (error) {
        if (options.signal?.aborted || attempt >= retries || (error.status && error.status < 500 && ![408,429].includes(error.status))) throw error;
      } finally {
        clearTimeout(idleTimer);clearTimeout(totalTimer);
        options.signal?.removeEventListener('abort', abort);
      }
    }
  }
  const readJSON = (url, options) => readResource(url, {...options,format:'json'});
  const readText = (url, options) => readResource(url, {...options,format:'text'});
  // actionsHTML is trusted UI markup authored by the caller, never content from a record.
  function emptyState({title, description, icon: symbol = 'inbox', actionsHTML = '', compact = false, busy = false}) {
    const escape = value => String(value ?? '').replace(/[&<>"']/g, character => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[character]));
    return `<div class="empty-state${compact ? ' empty-state--compact' : ''}${busy ? ' empty-state--loading' : ''}" role="status"${busy ? ' aria-busy="true"' : ''}>
      <span class="empty-state-icon" aria-hidden="true">${icon(symbol)}${busy ? '<span class="loading-dots"><i></i><i></i><i></i></span>' : ''}</span>
      <h2 class="empty-state-title">${escape(title)}</h2>
      <p class="empty-state-description">${escape(description)}</p>
      ${actionsHTML ? `<div class="empty-state-actions">${actionsHTML}</div>` : ''}
    </div>`;
  }
  function videoPlayer(src, poster, {detail=false}={}) {
    // Set media attributes inside an inert template. Only the mounted player can load or play.
    const template=document.createElement('template');
    template.innerHTML='<div class="video-surface"><video controls loop playsinline></video></div>';
    const video=template.content.querySelector('video');
    video.setAttribute('src',src);
    video.setAttribute('poster',poster || path('/static/cms-placeholder.svg'));
    if(!detail) {
      video.setAttribute('autoplay','');
      video.setAttribute('muted','');
    }
    return template.innerHTML;
  }
  function releaseVideo(video) {
    video.muted=true;
    video.pause();
    video.loop=false;
    video.autoplay=false;
    video.removeAttribute('src');
    video.load();
  }
  window.VisionSite = Object.freeze({path, assetURL, assetRedirect, routePath, designToolsUrl, productUIRedirect, icon, emptyState, readJSON, readText, videoPlayer, releaseVideo, staticMode: config.staticMode === true});
})();
