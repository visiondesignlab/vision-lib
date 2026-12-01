import {toolSearch} from '../tools/tool-search.js';

const {icon, path: sitePath, emptyState} = window.VisionSite;
const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const names = {figma:'Figma Design', figjam:'FigJam', slides:'Figma Slides'};
const nodeNames = {FRAME:'画板', SECTION:'分区', COMPONENT:'组件', COMPONENT_SET:'组件集', GROUP:'分组', SLIDE:'幻灯片'};
const date = (value, time = false) => {
  if (!value || !Number.isFinite(Date.parse(value))) return '未提供';
  return new Intl.DateTimeFormat('zh-CN', {timeZone:'Asia/Shanghai', year:'numeric', month:'2-digit', day:'2-digit', ...(time ? {hour:'2-digit', minute:'2-digit', hour12:false} : {})}).format(new Date(value));
};
const nodeURL = (file, id) => {
  const url = new URL(file.url);
  url.searchParams.set('node-id', id.replaceAll(':', '-'));
  return url.href;
};
const external = (url, label, cls = '') => `<a class="${cls}" href="${escape(url)}" target="_blank" rel="noopener noreferrer">${escape(label)}${icon('external')}</a>`;
async function readJSON(path) {
  const response = await fetch(sitePath(path));
  if (!response.ok) throw new Error('目录读取失败');
  return response.json();
}

export async function createDesignFiles({copy, notify}) {
  const data = await readJSON('/static/design-files/catalog.json');
  const fileByKey = new Map(data.files.map(file => [file.key, file]));
  const folderById = new Map(data.folders.map(folder => [folder.id, folder]));
  const detailCache = new Map();
  const view = document.createElement('section');
  view.className = 'design-files';
  let state, limit = 40, detailRequest = 0, detailTab = 'overview', active = false;
  const collapsed = new Set();
  function editorHTML(editors, missing = '编辑者未提供') {
    if (!editors.length) return `<span>${escape(missing)}</span>`;
    return `<span class="df-editors">${editors.map(name => {
      const user = data.users?.[name];
      const initial = Array.from(name.trim())[0]?.toLocaleUpperCase() || '?';
      const isFigma = name === 'Figma';
      const avatarUrl = isFigma ? sitePath('/static/icons/figma.svg') : user?.avatarUrl;
      return `<span class="df-editor"><span class="df-avatar${isFigma ? ' df-avatar-brand' : ''}" aria-hidden="true"><span>${escape(initial)}</span>${avatarUrl ? `<img data-editor-avatar src="${escape(avatarUrl)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">` : ''}</span><span>${escape(name)}</span></span>`;
    }).join('')}</span>`;
  }
  // Retain the initials beneath unavailable or expired remote avatar images.
  view.addEventListener('error', event => {
    if (event.target instanceof HTMLImageElement && event.target.hasAttribute('data-editor-avatar')) event.target.hidden = true;
  }, true);
  const children = id => data.folders.filter(folder => folder.parentId === id);
  function within(file, folderId) {
    let folder = folderById.get(file.folderId);
    while (folder) {
      if (folder.id === folderId) return true;
      folder = folderById.get(folder.parentId);
    }
    return false;
  }
  const searchText = file => [file.name, file.folderPath, ...file.pages.map(p => p.name)].join(' ').toLocaleLowerCase();
  function filteredFiles() {
    const words = state.q.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
    return data.files.filter(file => (!state.folder || within(file, state.folder)) && words.every(word => searchText(file).includes(word)))
      .sort((a, b) => state.sort === 'name' ? a.name.localeCompare(b.name, 'zh-CN') : (Date.parse(b.modifiedAt) || 0) - (Date.parse(a.modifiedAt) || 0) || a.name.localeCompare(b.name, 'zh-CN'));
  }
  function updateURL() {
    const url = new URL(location.href);
    url.searchParams.delete('scope');
    for (const key of ['folder','q','sort','view','file']) {
      const value = state[key];
      if (!value || value === ({sort:'modified', view:'files'}[key])) url.searchParams.delete(key);
      else url.searchParams.set(key, value);
    }
    history.replaceState(null, '', url);
  }
  function setFilter(key, value) {
    state[key] = value; limit = 40;
    updateURL(); renderTree(); renderResults();
  }
  view.innerHTML = `<header class="head"><h1>设计文件</h1><span class="sub">团队的 Figma 目录、页面与画板</span><div class="right">${external(data.source.url, '打开 Figma', 'pill-btn shadow')}</div></header>
    <div class="df-toolbar"><nav class="chips" aria-label="目录视图"><button type="button" class="chip" data-view="files">全部文件 <span class="n">${data.totals.files}</span></button><button type="button" class="chip" data-view="history">变更记录</button></nav><div class="df-filters"><div data-search></div><span data-sort-control><select aria-label="文件排序"><option value="modified">最近修改</option><option value="name">文件名称</option></select></span></div></div>
    <div class="df-layout"><aside class="df-sidebar" aria-label="设计文件夹"><div class="df-directory-heading">资源目录<span>${data.totals.roots} 大类</span></div><nav class="df-tree" aria-label="文件夹筛选"></nav></aside><div class="df-results" aria-live="polite" aria-atomic="false"></div></div>
    <footer class="df-source"><span>${escape(data.source.label)} · 快照 ${date(data.source.metadataAsOf, true)} · 上海时间</span><span>内部设计文件 · 打开源文件需 Figma 访问权限</span></footer>
    <dialog class="df-dialog" aria-labelledby="df-detail-title"><div class="df-dialog-top"><span>文件详情</span><button type="button" class="ibtn" aria-label="关闭文件详情">${icon('close')}</button></div><div class="df-detail"></div></dialog>`;
  const results = view.querySelector('.df-results'), tree = view.querySelector('.df-tree');
  const dialog = view.querySelector('dialog'), detail = view.querySelector('.df-detail');
  const search = toolSearch('搜索设计文件', '搜索文件、页面或目录', '', q => setFilter('q', q));
  view.querySelector('[data-search]').append(search.field);
  const sort = view.querySelector('[aria-label="文件排序"]');
  sort.onchange = () => setFilter('sort', sort.value);
  const syncSort = window.VisionMenu.enhanceSelect(sort, '文件排序');
  view.querySelectorAll('[data-view]').forEach(button => button.onclick = () => setFilter('view', button.dataset.view));
  view.querySelector('.df-dialog-top button').onclick = () => dialog.close();
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const r = dialog.getBoundingClientRect();
    if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) dialog.close();
  });
  dialog.addEventListener('close', () => {
    detailRequest++;
    if (!active || !view.isConnected) return;
    state.file = ''; updateURL();
  });

  function renderTree() {
    const files = data.files;
    function folderHTML(folder) {
      const count = files.filter(file => within(file, folder.id)).length;
      const childFolders = children(folder.id);
      const selected = state.folder === folder.id;
      const button = `<button type="button" class="df-folder${selected ? ' on' : ''}" data-folder="${escape(folder.id)}" aria-pressed="${selected}" title="${escape(folder.path)}">${icon('folder')}<span>${escape(folder.name.replace(/^@\s*/, ''))}</span><span class="df-count">${count}</span></button>`;
      if (!childFolders.length) return `<li>${button}</li>`;
      const expanded = !collapsed.has(folder.id);
      return `<li><div class="df-folder-branch"><button type="button" class="df-expand" data-expand="${escape(folder.id)}" aria-expanded="${expanded}" aria-label="${expanded ? '收起' : '展开'} ${escape(folder.name)}">${icon('caret')}</button>${button}</div><ul ${expanded ? '' : 'hidden'}>${childFolders.map(folderHTML).join('')}</ul></li>`;
    }
    tree.innerHTML = `<button type="button" class="df-folder${!state.folder ? ' on' : ''}" data-folder="" aria-pressed="${!state.folder}">${icon('folder')}<span>全部文件</span><span class="df-count">${files.length}</span></button><ul>${data.roots.map(root => folderById.get(root.id)).filter(Boolean).map(folderHTML).join('')}</ul>`;
    tree.querySelectorAll('[data-folder]').forEach(button => button.onclick = () => { const id = button.dataset.folder; setFilter('folder', id); tree.querySelector(`[data-folder="${id}"]`)?.focus({preventScroll:true}); });
    tree.querySelectorAll('[data-expand]').forEach(button => button.onclick = () => {
      const id = button.dataset.expand;
      if (collapsed.has(id)) collapsed.delete(id); else collapsed.add(id);
      renderTree(); tree.querySelector(`[data-expand="${id}"]`)?.focus();
    });
  }
  function historyHTML(rows, withFile = false) {
    return `<ol class="df-history">${rows.map(row => {
      const file = fileByKey.get(row.fileKey);
      return `<li><div class="df-history-top"><span class="df-change-type">${escape(row.type)}</span><time datetime="${escape(row.detectedAt)}">${date(row.detectedAt, true)} 检测</time></div>
        ${withFile ? file ? `<button type="button" class="df-file-link" data-file="${escape(row.fileKey)}">${escape(file.name)}</button>` : `<div class="df-history-bottom">${escape(row.path)} · 已移出当前目录</div>` : ''}
        <p>${escape(row.objectType)} · ${external(row.url, row.name)}</p>
        ${[row.before, row.after].some(value => value && value !== '—') ? `<div class="df-change-values"><span>${escape(row.before || '—')}</span>${icon('forward')}<span>${escape(row.after || '—')}</span></div>` : ''}
        <div class="df-history-bottom df-editor-line">${editorHTML(row.editors)}${row.editedAt ? `<span class="df-edit-time">· ${date(row.editedAt, true)} 编辑</span>` : ''}</div></li>`;
    }).join('')}</ol>`;
  }
  function bindFileButtons(host) {
    host.querySelectorAll('[data-file]').forEach(button => button.onclick = () => openFile(button.dataset.file));
  }
  function renderResults() {
    view.querySelector('[data-sort-control]').hidden = state.view === 'history';
    search.input.placeholder = state.view === 'history' ? '搜索文件、页面或变更' : '搜索文件、页面或目录';
    view.querySelectorAll('[data-view]').forEach(button => {
      const on = button.dataset.view === state.view;
      button.classList.toggle('on', on); button.setAttribute('aria-pressed', on);
    });
    const files = filteredFiles();
    const folder = folderById.get(state.folder);
    const words = state.q.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
    const rows = state.view === 'history' ? data.history.filter(row => {
      const file = fileByKey.get(row.fileKey);
      if (folder && !(file ? within(file, folder.id) : row.path === folder.path || row.path.startsWith(folder.path + ' / '))) return false;
      const text = [file ? searchText(file) : '', row.type, row.name, row.path, row.before, row.after].join(' ').toLocaleLowerCase();
      return words.every(word => text.includes(word));
    }) : files;
    const label = state.view === 'history' ? '条记录' : '份文件';
    const title = folder?.name.replace(/^@\s*/, '') || (state.view === 'history' ? '全部目录变更' : '全部设计文件');
    results.innerHTML = `<div class="df-results-heading"><h2>${escape(title)}</h2><span>${rows.length} ${label}${state.view === 'files' ? ` · ${files.reduce((sum, file) => sum + file.pages.length, 0)} 个页面` : ''}</span></div>`;
    if (!rows.length) {
      results.insertAdjacentHTML('beforeend', emptyState({icon:'search', title:'没有匹配的内容', description:'试试其他关键词，或清除当前筛选。', actionsHTML:'<button type="button" class="pill-btn shadow" data-reset>清除筛选</button>'}));
      results.querySelector('[data-reset]').onclick = () => { state.q = ''; state.folder = ''; search.input.value = ''; search.sync(); setFilter('folder',''); };
      return;
    }
    if (state.view === 'history') {
      results.insertAdjacentHTML('beforeend', '<p class="df-note">记录 Figma 账户目录快照中检测到的新增、重命名和结构调整；编辑时间来自可读取的 Figma 版本记录。此处不代表完整操作历史。</p>' + historyHTML(rows.slice(0,limit), true));
    } else {
      results.insertAdjacentHTML('beforeend', `<div class="df-column-head" aria-hidden="true"><span>文件</span><span>页面</span><span>最近修改</span><span></span></div><ul class="df-file-list">${files.slice(0, limit).map(file => `<li><button type="button" class="df-file-row" data-file="${escape(file.key)}"><span class="df-file-title"><span class="df-file-icon">${icon(file.type === 'slides' ? 'image' : 'folder')}</span><span><strong>${escape(file.name)}</strong><small>${escape(file.folderPath.replaceAll('@ ', ''))}</small></span></span><span class="df-page-count">${file.pages.length}<span> 页</span></span><time datetime="${escape(file.modifiedAt || '')}">${date(file.modifiedAt)}</time>${icon('next')}</button></li>`).join('')}</ul>`);
    }
    if (rows.length > limit) {
      results.insertAdjacentHTML('beforeend', `<div class="df-more"><button type="button" class="pill-btn shadow">加载更多</button><span>已展示 ${Math.min(limit,rows.length)} / ${rows.length}</span></div>`);
      results.querySelector('.df-more button').onclick = () => { limit += 40; renderResults(); };
    }
    bindFileButtons(results);
  }
  async function openFile(key) {
    const file = fileByKey.get(key);
    if (!file) return;
    state.file = key; updateURL(); detailTab = 'overview';
    const request = ++detailRequest;
    detail.innerHTML = `<h2 id="df-detail-title">${escape(file.name)}</h2>${emptyState({icon:'time', title:'正在读取文件信息', description:'请稍候，正在准备页面与画板目录。', busy:true})}`;
    if (!dialog.open) dialog.showModal();
    try {
      let content = detailCache.get(key);
      if (!content) {
        content = await readJSON(`/static/design-files/files/${encodeURIComponent(key)}.json`);
        detailCache.set(key, content);
      }
      if (request !== detailRequest || !dialog.open || !view.isConnected) return;
      renderDetail(file, content);
    } catch {
      if (request !== detailRequest || !dialog.open) return;
      detail.innerHTML = `<h2 id="df-detail-title">${escape(file.name)}</h2>${emptyState({icon:'folder', title:'文件信息暂时无法加载', description:'请检查网络连接后重试。', actionsHTML:'<button type="button" class="pill-btn shadow">重新加载</button>'})}`;
      detail.querySelector('button').onclick = () => openFile(key);
    }
  }
  function renderDetail(file, content) {
    detail.innerHTML = `<header class="df-file-header"><p>${escape(file.folderPath.replaceAll('@ ', ''))}</p><h2 id="df-detail-title">${escape(file.name)}</h2><div><span>${escape(names[file.type] || file.type)} · ${file.pages.length} 个页面${file.boardCount != null ? ` · ${file.boardCount} 个画板 / 组件` : ''}</span><div class="df-file-actions">${external(file.url, '打开 Figma', 'pill-btn dark')}<button type="button" class="pill-btn shadow" data-copy-file>${icon('copy')}复制链接</button></div></div></header>
      <nav class="chips df-detail-tabs" aria-label="文件信息"><button type="button" class="chip" data-tab="overview">概览</button><button type="button" class="chip" data-tab="pages">页面与画板</button><button type="button" class="chip" data-tab="history">变更记录 <span class="n">${content.history.length}</span></button></nav><div class="df-detail-content"></div>`;
    detail.querySelector('[data-copy-file]').onclick = async () => {
      if (await copy(file.url)) return notify('Figma 文件链接已复制');
      let input = detail.querySelector('.df-copy-fallback');
      if (!input) { input = document.createElement('input'); input.className = 'df-copy-fallback'; input.readOnly = true; input.setAttribute('aria-label','Figma 文件链接'); input.value = file.url; detail.querySelector('.df-file-header').append(input); }
      input.focus(); input.select(); notify('请复制选中的文件链接');
    };
    detail.querySelectorAll('[data-tab]').forEach(button => button.onclick = () => { detailTab = button.dataset.tab; renderDetailTab(file, content); });
    renderDetailTab(file, content);
  }
  function renderDetailTab(file, content) {
    detail.querySelectorAll('[data-tab]').forEach(button => {
      const on = button.dataset.tab === detailTab;
      button.classList.toggle('on', on); button.setAttribute('aria-pressed', on);
    });
    const body = detail.querySelector('.df-detail-content');
    if (detailTab === 'overview') {
      body.innerHTML = `<dl class="df-properties"><div><dt>最近修改</dt><dd>${date(file.modifiedAt, true)}<small>文件信息同步于 ${date(file.metadataAsOf, true)}</small></dd></div><div><dt>创建时间</dt><dd>未提供<small>${escape(data.availability.createdAt)}</small></dd></div><div><dt>创建人</dt><dd>未提供<small>${escape(data.availability.creator)}</small></dd></div><div><dt>访问者</dt><dd>未提供<small>${escape(data.availability.visitors)}</small></dd></div><div><dt>编辑记录中的参与者</dt><dd>${editorHTML(file.editors, '未提供')}<small>来自已收录变更的版本记录，不代表所有协作者。</small></dd></div><div><dt>结构核对</dt><dd>${file.structureStatus === 'verified' ? date(file.verifiedAt, true) : '目录快照'}<small>${file.structureStatus === 'verified' ? '已从 Figma 核对页面与画板结构。' : '页面列表来自 Figma 文件快照；当前未取得画板结构。'}</small></dd></div></dl>`;
    } else if (detailTab === 'history') {
      body.innerHTML = `<p class="df-note">目录变更记录 · 检测时间和实际编辑时间分别展示，不代表完整操作历史。</p>` + (content.history.length ? historyHTML(content.history) : emptyState({icon:'time',title:'暂无变更记录',description:'当前索引尚未收录这份文件的变更。'}));
    } else {
      body.innerHTML = `<p class="df-note">${escape(content.structureNote)} ${file.structureStatus === 'verified' ? `核对于 ${date(file.verifiedAt, true)}。` : '当前仅有页面目录，可打开 Figma 查看画板。'}</p><div class="df-page-browser"><nav class="df-pages" aria-label="文件页面"></nav><section class="df-artboards" aria-label="页面画板"></section></div>`;
      const pages = body.querySelector('.df-pages'), boards = body.querySelector('.df-artboards');
      pages.innerHTML = content.pages.map((page, i) => `<button type="button" data-page="${escape(page.id)}" aria-pressed="false"><span>${String(i + 1).padStart(2,'0')}</span><span>${escape(page.name)}</span></button>`).join('');
      function selectPage(page) {
        pages.querySelectorAll('[data-page]').forEach(button => { const on = button.dataset.page === page.id; button.classList.toggle('on', on); button.setAttribute('aria-pressed', on); });
        const nodes = content.nodes.filter(node => node.pageId === page.id);
        const ids = new Set(nodes.map(node => node.id));
        const nested = new Map();
        for (const node of nodes) {
          const parent = ids.has(node.parentId) ? node.parentId : page.id;
          if (!nested.has(parent)) nested.set(parent, []);
          nested.get(parent).push(node);
        }
        function branch(id) {
          return `<ul>${(nested.get(id) || []).map(node => `<li>${external(nodeURL(file, node.id), node.name, 'df-node-link')}<span class="df-node-type">${escape(nodeNames[node.type] || node.type)}</span>${nested.has(node.id) ? branch(node.id) : ''}</li>`).join('')}</ul>`;
        }
        boards.innerHTML = `<div class="df-page-heading"><h3>${escape(page.name)}</h3>${external(nodeURL(file, page.id), '打开页面', 'pill-btn shadow')}</div>` + (nodes.length ? branch(page.id) : `<p class="df-note">${file.type === 'slides' ? '打开页面，在 Figma 中查看这张幻灯片。' : file.structureStatus === 'verified' ? '此页没有可列出的画板或分区。' : '画板结构尚未取得，请打开源页面查看。'}</p>`);
      }
      pages.querySelectorAll('[data-page]').forEach(button => button.onclick = () => selectPage(content.pages.find(page => page.id === button.dataset.page)));
      if (content.pages.length) selectPage(content.pages[0]);
      else boards.innerHTML = '<p class="df-note">暂无页面信息。</p>';
    }
  }
  function render(url = new URL(location.href)) {
    state = {folder:url.searchParams.get('folder') || '', q:url.searchParams.get('q') || '', sort:url.searchParams.get('sort') === 'name' ? 'name' : 'modified', view:url.searchParams.get('view') === 'history' ? 'history' : 'files', file:url.searchParams.get('file') || ''};
    if (!folderById.has(state.folder)) state.folder = '';
    limit = 40; sort.value = state.sort; syncSort();
    if (url.searchParams.has('scope')) updateURL();
    search.input.value = state.q; search.sync(); renderTree(); renderResults();
  }
  return {element:view, render, activate() { active = true; if (state.file) openFile(state.file); }, deactivate() { active = false; detailRequest++; if (dialog.open) dialog.close(); }};
}
