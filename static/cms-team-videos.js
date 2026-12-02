import {managedVideos,editManagedVideo,deleteManagedVideo} from './video-library.js';
const {path,icon,emptyState}=window.VisionSite;
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

// Shared by the local CMS and the online, authenticated team-video workspace.
export function teamVideoManager(root,{onChange=()=>{},onUnauthorized=()=>{}}={}) {
  let active=true,rows=[],query='',revision=0;
  const current=()=>active&&root.isConnected;
  async function load() {
    const seq=++revision;
    root.innerHTML=emptyState({icon:'time',title:'正在读取团队习作',description:'请稍候。',busy:true});
    try{rows=await managedVideos();if(current()&&seq===revision)render();}
    catch(error){if(!current()||seq!==revision)return;if(error.status===401)return onUnauthorized();
      root.innerHTML=emptyState({icon:'folder',title:'团队习作暂时无法加载',description:error.message,actionsHTML:'<button class="btn" data-retry>重新加载</button>'});root.querySelector('[data-retry]').onclick=load;}
  }
  function changed() {onChange();if(current())load();}
  function render() {
    root.innerHTML=`<div class="page-head"><div><h1>团队习作</h1><p>管理团队上传的视频。修改和删除会立即同步到公开页面。</p></div><button class="btn" data-refresh>刷新</button></div>
      <section class="panel"><div class="filters"><span class="muted">共 ${rows.length} 条视频</span><div class="search"><input type="search" aria-label="搜索团队习作" placeholder="搜索标题、作者…" value="${esc(query)}"></div></div><div data-team-table></div></section>`;
    root.querySelector('[data-refresh]').onclick=load;
    root.querySelector('input').oninput=e=>{query=e.target.value;table();};table();
  }
  function table() {
    const target=root.querySelector('[data-team-table]'),q=query.trim().toLowerCase();
    const visible=rows.filter(c=>[c.title,c.source?.author,c.description].join(' ').toLowerCase().includes(q));
    target.innerHTML=visible.length?`<div class="table-wrap"><table><thead><tr><th>内容</th><th>上传时间</th><th>最近修改</th><th>操作</th></tr></thead><tbody>${visible.map(c=>`<tr data-id="${esc(c.id)}"><td><div class="title-cell"><span class="thumb"><img src="${esc(c.media?.thumbnail||path('/static/cms-placeholder.svg'))}" alt="" loading="lazy"></span><div class="title-text"><button data-edit>${esc(c.title)}</button><small>${esc(c.source?.author||'未填写作者')}</small></div></div></td><td data-label="上传时间" class="muted">${esc(date(c.added_at))}</td><td data-label="最近修改" class="muted">${esc(date(c.updated_at))}</td><td><div class="row-actions"><a class="btn small" href="${path('/c/'+c.id)}" data-link>查看</a><button class="btn small" data-edit>编辑</button><button class="btn small danger" data-delete>删除</button></div></td></tr>`).join('')}</tbody></table></div>`:
      emptyState({icon:q?'search':'inbox',title:q?'没有匹配的视频':'暂无团队习作',description:q?'试试其他标题或作者。':'团队成员上传的视频会自动出现在这里。'});
    target.onclick=e=>{const button=e.target.closest('[data-edit],[data-delete]');if(!button)return;const c=rows.find(x=>x.id===button.closest('tr')?.dataset.id);if(!c)return;
      if(button.hasAttribute('data-edit'))editManagedVideo(c,changed);else deleteManagedVideo(c,changed);};
  }
  load();return()=>{active=false;++revision;};
}
function date(value){if(!value)return '—';const d=new Date(value);return Number.isNaN(+d)?value:new Intl.DateTimeFormat('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}).format(d);}
