const {path,icon}=window.VisionSite;
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let configPromise;
async function config() {
  if(!configPromise)configPromise=window.VisionSite.readJSON(path('/static/video-library-config.json'),{timeout:4000,retries:0}).then(c=>{
    const url=new URL(c.apiUrl);if(url.protocol!=='https:' && !['127.0.0.1','localhost'].includes(url.hostname))throw Error('视频服务地址无效。');
    return url.origin;
  }).catch(e=>{configPromise=null;throw e;});
  return configPromise;
}
async function request(route,{method='GET',token,body,signal}={}) {
  const endpoint=await config();
  const response=await fetch(endpoint+route,{method,credentials:'omit',referrerPolicy:'no-referrer',cache:'no-store',
    headers:{...(body?{'Content-Type':'application/json'}:{}),...(token?{Authorization:'Bearer '+token}:{})},
    body:body?JSON.stringify(body):undefined,signal:signal?AbortSignal.any([signal,AbortSignal.timeout(20000)]):AbortSignal.timeout(12000)});
  const data=await response.json();if(!response.ok)throw Object.assign(Error(data.error||'暂时无法连接视频服务。'),{status:response.status});return data;
}
const sessionKey='vision-cloud-admin-session';
let browserSession;
function saveSession(value) {
  browserSession=value;
  try{if(value)sessionStorage.setItem(sessionKey,JSON.stringify(value));else sessionStorage.removeItem(sessionKey);}catch{}
}
function currentSession() {
  try{browserSession=JSON.parse(sessionStorage.getItem(sessionKey)||'null')||browserSession;}catch{}
  if(!browserSession || browserSession.expires<=Date.now()){saveSession(null);return null;}return browserSession;
}
async function cloudAdminRequest(route,options={}) {
  const session=currentSession();
  if(!session)throw Object.assign(Error('请先登录管理员账号。'),{status:401});
  try{return await request(route,{...options,token:session.token});}
  catch(error){if(error.status===401){saveSession(null);document.dispatchEvent(new Event('cloud-admin-expired'));}throw error;}
}
export async function cloudAdminLogin(password) {
  const session=await request('/auth/login',{method:'POST',body:{password}});saveSession(session);return session;
}
export const cloudAdminSession=()=>cloudAdminRequest('/auth/session');
export async function cloudAdminLogout() {
  try{await cloudAdminRequest('/auth/logout',{method:'POST',body:{}});}
  catch(error){if(error.status!==401)throw error;}
  saveSession(null);
}
export async function cloudCMSRequest(apiPath,options={}) {
  if(apiPath==='/api/auth/login'){await cloudAdminLogin(JSON.parse(options.body).password);return {csrf:'cloud-session'};}
  if(apiPath==='/api/auth/session'){await cloudAdminSession();return {csrf:'cloud-session'};}
  if(apiPath==='/api/auth/logout'){await cloudAdminLogout();return {ok:true};}
  if(apiPath.startsWith('/api/admin/analytics?')){const q=new URL(apiPath,location.origin).searchParams;return cloudAdminRequest('/admin/analytics?days='+encodeURIComponent(q.get('days')||'7')+'&page='+encodeURIComponent(q.get('page')||'0'));}
  const session=currentSession();
  if(!session)throw Object.assign(Error('请先登录管理员账号。'),{status:401});
  const payload={path:apiPath,method:options.method||'GET',headers:options.headers||{}};
  if(options.body instanceof Blob){
    if(options.body.size>20*1024*1024)throw Error('公网素材上传支持 20 MB 以内的文件；较大素材请从本机后台上传。');
    payload.binary=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=reject;reader.readAsDataURL(options.body);});
  }else if(options.body)payload.body=JSON.parse(options.body);
  const response=await fetch((await config())+'/admin/cms',{method:'POST',credentials:'omit',cache:'no-store',referrerPolicy:'no-referrer',
    headers:{'Content-Type':'application/json',Authorization:'Bearer '+session.token},body:JSON.stringify(payload),signal:AbortSignal.timeout(110000)});
  const value=await response.json();
  if(!response.ok){if(response.status===401){saveSession(null);document.dispatchEvent(new Event('cloud-admin-expired'));}
    throw Object.assign(Error(value.error||'内容管理请求失败。'),{status:response.status});}
  return value;
}
export const managedVideos=()=>window.VisionSite.staticMode?cloudAdminRequest('/admin/videos').then(r=>r.cases):cloudVideos();
export async function cloudVideos() {
  const result=await request('/videos',{signal:AbortSignal.timeout(5000)});
  if(!Array.isArray(result.cases))throw Error('作品列表暂时不可用。');
  return result.cases.filter(c=>c.cloud_upload && /^community-[a-f0-9-]{36}$/.test(c.id) && c.type==='video');
}
function receipts() {try{return JSON.parse(localStorage.getItem('vision-video-uploads')||'{}');}catch{return {};}}
function saveReceipt(id,token) {try {const all=receipts();if(token)all[id]=token;else delete all[id];localStorage.setItem('vision-video-uploads',JSON.stringify(all));}catch{}}
export function ownsUpload(c) {return c?.cloud_upload && !!receipts()[c.id.replace('community-','')];}
function dialog(title,body) {
  const d=document.createElement('dialog');d.className='video-upload-dialog';d.setAttribute('aria-labelledby','video-upload-title');
  d.innerHTML=`<header><h2 id="video-upload-title">${title}</h2><button type="button" class="ibtn" data-close aria-label="关闭">${icon('close')}</button></header>${body}`;
  document.body.append(d);d.querySelector('[data-close]').onclick=()=>d.close();
  d.addEventListener('close',()=>{d.remove();document.dispatchEvent(new Event('video-upload-state'));});
  d.showModal();document.dispatchEvent(new Event('video-upload-state'));return d;
}
export function removeUpload(c,onRemoved) {
  if(!ownsUpload(c))return;
  const d=dialog('撤回上传',`<p>撤回「${esc(c.title)}」后，所有人将无法再从作品库查看这支视频。</p><p role="alert"></p><div class="video-upload-actions"><button type="button" class="pill-btn shadow" data-cancel>保留作品</button><button type="button" class="pill-btn dark" data-remove>撤回上传</button></div>`);
  d.querySelector('[data-cancel]').onclick=()=>d.close();
  d.querySelector('[data-remove]').onclick=async e=>{e.target.disabled=true;try{
    const id=c.id.replace('community-','');await request('/uploads/'+id,{method:'DELETE',token:receipts()[id]});saveReceipt(id,null);d.close();onRemoved(c.id);
  }catch(error){d.querySelector('[role=alert]').textContent=error.message;e.target.disabled=false;}};
}
async function adminRequest(c,body,remove=false) {
  if(window.VisionSite.staticMode)return cloudAdminRequest('/admin/videos/'+c.id.replace('community-',''),{method:remove?'DELETE':'PUT',body:remove?undefined:body});
  const session=await fetch('/api/auth/session',{credentials:'same-origin',cache:'no-store'});
  if(!session.ok)throw Error('请先登录管理员账号。');
  const {csrf}=await session.json(), id=c.id.replace('community-','');
  const response=await fetch('/api/admin/community-videos/'+id+(remove?'/delete':''),{
    method:remove?'POST':'PUT',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},
    body:JSON.stringify(body),signal:AbortSignal.timeout(35000)});
  const result=await response.json();if(!response.ok)throw Error(result.error||'操作失败，请重试。');return result;
}
export function editManagedVideo(c,onChanged) {
  const d=dialog('编辑团队视频',`<form><label>作品名称<input name="title" required maxlength="160" value="${esc(c.title)}"></label>
    <label>作者 <span class="muted">选填</span><input name="author" maxlength="80" value="${esc(c.source?.author||'')}"></label>
    <label>作品介绍 <span class="muted">选填</span><textarea name="description" maxlength="2000">${esc(c.description||'')}</textarea></label>
    <p role="alert" class="video-upload-error"></p><div class="video-upload-actions"><button type="button" class="pill-btn shadow" data-cancel>取消</button><button type="submit" class="pill-btn dark">保存修改</button></div></form>`);
  const form=d.querySelector('form');d.querySelector('[data-cancel]').onclick=()=>d.close();
  form.onsubmit=async e=>{e.preventDefault();const button=form.querySelector('[type=submit]');button.disabled=true;try{
    const data=await adminRequest(c,{title:form.elements.title.value,author:form.elements.author.value,
      description:form.elements.description.value,version:c.version});d.close();onChanged(data.case);
  }catch(error){form.querySelector('[role=alert]').textContent=error.message;button.disabled=false;}};
}
export function deleteManagedVideo(c,onRemoved) {
  const d=dialog('删除团队视频',`<p>删除「${esc(c.title)}」后，视频及封面将从作品库移除，所有人都无法继续查看。</p><p role="alert" class="video-upload-error"></p><div class="video-upload-actions"><button type="button" class="pill-btn shadow" data-cancel>取消</button><button type="button" class="pill-btn dark" data-remove>删除视频</button></div>`);
  d.querySelector('[data-cancel]').onclick=()=>d.close();d.querySelector('[data-remove]').onclick=async e=>{
    e.target.disabled=true;try{await adminRequest(c,{},true);d.close();onRemoved(c.id);}catch(error){d.querySelector('[role=alert]').textContent=error.message;e.target.disabled=false;}
  };
}
function put(route,blob,token,signal,progress) {
  return config().then(base=>new Promise((resolve,reject)=>{
    const xhr=new XMLHttpRequest();xhr.open('PUT',base+route);xhr.setRequestHeader('Authorization','Bearer '+token);
    xhr.setRequestHeader('Content-Type','application/octet-stream');xhr.timeout=600000;
    const abort=()=>xhr.abort();signal.addEventListener('abort',abort,{once:true});
    const clean=()=>signal.removeEventListener('abort',abort);
    xhr.upload.onprogress=e=>{if(e.lengthComputable)progress?.(e.loaded);};
    xhr.onload=()=>{clean();let data={};try{data=JSON.parse(xhr.responseText);}catch{}
      if(xhr.status>=200&&xhr.status<300)resolve(data);else reject(Error(data.error||'上传失败，请重试。'));};
    xhr.onerror=xhr.ontimeout=()=>{clean();reject(Error('网络连接中断，请重试。'));};
    xhr.onabort=()=>{clean();reject(new DOMException('已取消上传','AbortError'));};
    if(signal.aborted){clean();reject(new DOMException('已取消上传','AbortError'));return;}xhr.send(blob);
  }));
}
async function retry(fn,signal) {
  let error;for(let attempt=0;attempt<3;attempt++) {if(signal.aborted)throw new DOMException('已取消上传','AbortError');
    try{return await fn();}catch(e){error=e;if(e.name==='AbortError')throw e;}}
  throw error;
}
export function showVideoUpload({onPublished,onView,files}) {
  const d=dialog('上传视频',`<p class="video-upload-intro">分享团队习作。无需登录，上传完成后所有人都可以观看。</p>
    <form><input class="video-upload-file" type="file" accept="video/mp4,.mp4" aria-label="选择视频">
      <div class="video-upload-drop">${icon('plus')}<strong>拖入视频，或选择本地文件</strong><span>MP4 · 单个文件不超过 200 MB</span><button type="button" class="pill-btn shadow" data-pick>选择视频</button></div>
      <div class="video-upload-preview" hidden><video controls playsinline muted preload="metadata"></video><div><span data-file-name></span><button class="pill-btn shadow" type="button" data-change>更换视频</button></div></div>
      <label>作品名称<input type="text" name="title" required maxlength="160" placeholder="给这支视频起个名字"></label>
      <label>作者 <span class="muted">选填</span><input type="text" name="author" maxlength="80" placeholder="你的名字或团队名称"></label>
      <label>作品介绍 <span class="muted">选填</span><textarea name="description" rows="3" maxlength="2000" placeholder="创作思路、使用的工具或想分享的经验"></textarea></label>
      <div class="video-upload-progress" hidden><progress max="100" value="0" aria-label="视频上传进度"></progress><span role="status" aria-live="polite"></span></div>
      <p class="video-upload-error" role="alert"></p><div class="video-upload-actions"><span class="muted">请上传有权公开分享的作品</span><button type="submit" class="pill-btn dark" disabled>上传并展示 ${icon('forward')}</button></div>
    </form>`);
  const form=d.querySelector('form'), input=form.querySelector('[type=file]'), video=form.querySelector('video'),
    submit=form.querySelector('[type=submit]'), error=form.querySelector('[role=alert]'), progress=form.querySelector('progress'), status=form.querySelector('[role=status]');
  let file,objectURL,cover,meta,busy=false,active,controller,selection=0,published=false;
  function resetMedia(){video.pause();video.removeAttribute('src');video.load();if(objectURL)URL.revokeObjectURL(objectURL);objectURL=null;}
  function cancel(){controller?.abort();if(active&&!published)request('/uploads/'+active.id,{method:'DELETE',token:active.token}).catch(()=>{});resetMedia();}
  d.addEventListener('close',cancel,{once:true});
  const pick=()=>input.click();form.querySelector('[data-pick]').onclick=pick;form.querySelector('[data-change]').onclick=pick;
  form.addEventListener('dragover',e=>{e.preventDefault();if(!busy)form.classList.add('dragging');});
  form.addEventListener('dragleave',()=>form.classList.remove('dragging'));
  form.addEventListener('drop',e=>{e.preventDefault();form.classList.remove('dragging');if(!busy)choose(e.dataTransfer.files);});
  input.onchange=()=>choose(input.files);
  async function choose(files) {
    const version=++selection;error.textContent='';submit.disabled=true;meta=null;cover=null;file=null;
    if(files.length!==1){error.textContent='请一次选择一支视频。';return;}
    const candidate=files[0];
    if(!/\.mp4$/i.test(candidate.name) || candidate.size>200*1024*1024 || candidate.size<12){error.textContent='请选择 200 MB 以内的 MP4 视频。';return;}
    resetMedia();objectURL=URL.createObjectURL(candidate);video.src=objectURL;
    form.querySelector('.video-upload-preview').hidden=false;form.querySelector('.video-upload-drop').hidden=true;
    form.querySelector('[data-file-name]').textContent=candidate.name+' · '+(candidate.size/1024/1024).toFixed(1)+' MB';
    try {
      await new Promise((resolve,reject)=>{
        const timer=setTimeout(()=>{cleanup();reject(Error('无法读取视频，请使用 H.264 编码的 MP4。'));},12000);
        const cleanup=()=>{clearTimeout(timer);video.removeEventListener('loadeddata',loaded);video.removeEventListener('error',failed);};
        const loaded=()=>{cleanup();resolve();}, failed=()=>{cleanup();reject(Error('无法播放这支视频，请转换为 H.264 编码的 MP4。'));};
        video.addEventListener('loadeddata',loaded,{once:true});video.addEventListener('error',failed,{once:true});video.preload='auto';video.load();
      });
      if(version!==selection || !d.isConnected)return;
      if(!Number.isFinite(video.duration)||video.duration<=0||video.duration>3600)throw Error('视频时长需在 60 分钟以内。');
      meta={width:video.videoWidth,height:video.videoHeight,duration:video.duration};
      const canvas=document.createElement('canvas'), scale=Math.min(1,960/video.videoWidth);
      canvas.width=Math.round(video.videoWidth*scale);canvas.height=Math.round(video.videoHeight*scale);canvas.getContext('2d').drawImage(video,0,0,canvas.width,canvas.height);
      cover=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.8));
      if(version!==selection || !d.isConnected)return;
      file=candidate;if(!form.elements.title.value)form.elements.title.value=file.name.replace(/\.mp4$/i,'');submit.disabled=false;
    }catch(e){if(version===selection)error.textContent=e.message;}
  }
  form.onsubmit=async e=>{
    e.preventDefault();if(busy||!file||!meta)return;window.VisionAnalytics?.track('upload_start','video_upload');busy=true;error.textContent='';controller=new AbortController();published=false;
    const signal=controller.signal;video.pause();form.querySelector('.video-upload-progress').hidden=false;
    const controls=[...form.querySelectorAll('input,textarea,button')];controls.forEach(el=>el.disabled=true);
    const update=(percent,label)=>{progress.value=percent;status.textContent=label;};
    update(0,'正在准备上传…');
    try {
      if(active)await request('/uploads/'+active.id,{method:'DELETE',token:active.token});
      active=await request('/uploads',{method:'POST',body:{title:form.elements.title.value,author:form.elements.author.value,
        description:form.elements.description.value,bytes:file.size,type:'video/mp4',...meta},signal});
      const partSize=active.partBytes;
      for(let offset=0,n=1;offset<file.size;offset+=partSize,n++) {
        await retry(()=>put('/uploads/'+active.id+'/parts/'+n,file.slice(offset,offset+partSize),active.token,signal,loaded=>{
          const percent=Math.min(97,Math.round((offset+loaded)/file.size*97));update(percent,'正在上传 '+percent+'%');
        }),signal);
      }
      update(98,'正在保存封面…');
      if(cover&&cover.size<=512*1024)await retry(()=>put('/uploads/'+active.id+'/cover',cover,active.token,signal),signal);
      update(99,'正在展示作品…');
      const result=await retry(()=>request('/uploads/'+active.id+'/complete',{method:'POST',token:active.token,body:{},signal}),signal);
      published=true;window.VisionAnalytics?.track('upload_complete','video_upload');saveReceipt(active.id,active.token);onPublished(result.case);resetMedia();
      form.innerHTML=`<div class="video-upload-success">${icon('check')}<h3>上传完成</h3><p>「${esc(result.case.title)}」已公开展示，其他人可以直接观看。</p></div><div class="video-upload-actions"><button type="button" class="pill-btn shadow" data-another>继续上传</button><button type="button" class="pill-btn dark" data-view>查看作品 ${icon('forward')}</button></div>`;
      form.querySelector('[data-view]').onclick=()=>{d.close();onView(result.case);};
      form.querySelector('[data-another]').onclick=()=>{d.close();showVideoUpload({onPublished,onView});};
      form.querySelector('[data-view]').focus();
    }catch(e){if(e.name!=='AbortError'&&d.isConnected){window.VisionAnalytics?.track('upload_error','video_upload');error.textContent=e.message;status.textContent='上传未完成，可以重试。';controls.forEach(el=>el.disabled=false);}}
    finally{busy=false;}
  };
  if(files?.length)choose(files);
}
