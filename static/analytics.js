/* First-party counters. No form values, full URLs, IPs, credentials or fingerprinting. */
(()=>{
  'use strict';
  if(window.VISION_ANALYTICS_DISABLED||navigator.doNotTrack==='1'||window.doNotTrack==='1')return;
  try{if(localStorage.getItem('vision-analytics-opt-out')==='1')return;}catch{}
  const site=window.VisionSite;if(!site||site.assetRedirect)return;
  const key='vision-analytics-v1', queueKey=key+'-queue', sessionKey=key+'-session';
  const allowed=new Set(['page_view','download_click','outbound_click','copy','search','filter','video_play','video_complete','player_open','upload_start','upload_complete','upload_error','tool_run','tool_success','tool_error','asset_preview','network_error','request_timeout','media_error']);
  const targets=new Set(['','download','prompt','share','search','filter','native_video','external_player','video_library','video_upload','submission','image_slicer','playground','brand_assets','design_assets','design_files','preview','image','video']);
  const routes=new Set(['/','/journal','/motion-log','/academy','/guide','/submit','/tools/ai-nav','/tools/ai-models','/tools/image-slicer','/tools/playground','/assets/brand','/assets/design','/assets/files']);
  let visitor,session,queue=[],timer,busy=false,backoff=3000,lastRoute='',endpoint;
  const uuid=()=>crypto.randomUUID();
  try{visitor=JSON.parse(localStorage.getItem(key)||'null');}catch{}
  if(!visitor||visitor.expires<Date.now()||!/^[-a-f0-9]{36}$/.test(visitor.id||''))visitor={id:uuid(),expires:Date.now()+90*86400000};
  try{localStorage.setItem(key,JSON.stringify(visitor));session=JSON.parse(sessionStorage.getItem(sessionKey)||'null');queue=JSON.parse(sessionStorage.getItem(queueKey)||'[]');}catch{}
  if(!Array.isArray(queue))queue=[];queue=queue.filter(e=>e&&e.at>Date.now()-86400000).slice(-100);
  function route(){
    const path=site.routePath().replace(/\/$/,'')||'/';
    if(/^\/c\/[\w.-]{1,120}$/.test(path))return path;
    if(!routes.has(path))return '';
    const query=new URLSearchParams(location.search);let k,v;
    if(path==='/'){k='tab';v=query.get(k);if(!['video','showcase','graphic','brand_skill','skill_repo'].includes(v))v='video';}
    if(path==='/assets/brand'){k='section';v=query.get(k);if(!/^(brand-guidelines|company-intro|visual-assets|product-assets|font-packages|product-ui)$/.test(v||''))v='';}
    if(path==='/journal'){k='vol';v=query.get(k);if(!/^\d{1,4}$/.test(v||''))v='';}
    if(path==='/motion-log'){k='id';v=query.get(k);if(!/^\d{4}-\d{2}-\d{2}-[\w-]{1,120}$/.test(v||''))v='';}
    return path+(v?'?'+k+'='+encodeURIComponent(v):'');
  }
  function save(){try{sessionStorage.setItem(queueKey,JSON.stringify(queue));}catch{}}
  function track(name,target=''){
    const current=route();if(!current||!allowed.has(name))return;
    if(!targets.has(target)&&!(name==='outbound_click'&&/^(?:[a-z0-9-]+\.)+[a-z]{2,20}$/.test(target)&&target.length<=120))target='';
    if(!session||!session.id||session.at<Date.now()-1800000)session={id:uuid()};session.at=Date.now();
    try{sessionStorage.setItem(sessionKey,JSON.stringify(session));}catch{}
    let referrer='';try{const u=new URL(document.referrer);if(u.origin!==location.origin)referrer=u.hostname;}catch{}
    queue.push({id:uuid(),at:Date.now(),visitor:visitor.id,session:session.id,name,target,route:current,referrer,
      device:matchMedia('(max-width:600px)').matches?'mobile':matchMedia('(max-width:1024px)').matches?'tablet':'desktop'});
    queue=queue.slice(-100);save();schedule(3000);
  }
  const nativeFetch=window.fetch.bind(window);
  async function getEndpoint(){
    if(!site.staticMode)return '/api/analytics/events';
    if(!endpoint){const r=await nativeFetch(site.path('/static/video-library-config.json'),{signal:AbortSignal.timeout(8000),credentials:'omit'});if(!r.ok)throw Error();const c=await r.json();const u=new URL(c.apiUrl);if(u.protocol!=='https:'&&!['127.0.0.1','localhost'].includes(u.hostname))throw Error();endpoint=u.origin+'/events';}
    return endpoint;
  }
  function schedule(delay){if(!timer)timer=setTimeout(()=>{timer=null;flush();},delay);}
  async function flush(){
    if(busy||!queue.length||navigator.onLine===false)return;busy=true;
    const batch=queue.slice(0,20);
    try{
      const url=await getEndpoint();const r=await nativeFetch(url,{method:'POST',body:JSON.stringify({events:batch}),headers:{'Content-Type':'text/plain'},credentials:'omit',referrerPolicy:'no-referrer',keepalive:true,signal:AbortSignal.timeout(8000)});
      if(!r.ok){if([400,403,413,429].includes(r.status)){const ids=new Set(batch.map(e=>e.id));queue=queue.filter(e=>!ids.has(e.id));save();}throw Error();}
      const ids=new Set(batch.map(e=>e.id));queue=queue.filter(e=>!ids.has(e.id));save();backoff=3000;
    }catch{backoff=Math.min(60000,backoff*2);}finally{busy=false;if(queue.length)schedule(backoff);}
  }
  const errorTimes=new Map();
  function error(err,target){if(err?.name==='AbortError')return;const name=err?.name==='TimeoutError'?'request_timeout':'network_error';const k=name+target;if(Date.now()-(errorTimes.get(k)||0)<30000)return;errorTimes.set(k,Date.now());track(name,target);}
  window.VisionAnalytics={track,error,flush};
  // Only public data requests, never admin, auth, generation prompts or event requests.
  window.fetch=async function(input,options){
    let target='';try{const u=new URL(typeof input==='string'||input instanceof URL?input:input.url,location.href);const method=options?.method||input?.method||'GET';if(method==='GET'&&(/\/(api\/(cases|journal|motion-log)|videos)$/.test(u.pathname)))target=u.pathname.endsWith('/videos')?'video_library':'preview';}catch{}
    try{const r=await nativeFetch(input,options);if(target&&r.status>=500)error({},target);return r;}catch(e){if(target)error(e,target);throw e;}
  };
  function visit(){const current=route();if(current!==lastRoute){lastRoute=current;if(current)track('page_view');}}
  for(const method of ['pushState','replaceState']){const native=history[method];history[method]=function(...args){const value=native.apply(this,args);queueMicrotask(visit);return value;};}
  addEventListener('popstate',visit);addEventListener('online',()=>schedule(1));
  document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='hidden')flush();});addEventListener('pagehide',flush);
  document.addEventListener('click',event=>{
    const el=event.target.closest?.('a,button,[role=tab]');if(!el)return;
    if(el.matches('[download]')||el.matches('a')&&/[?&]download(?:=|&|$)/.test(el.getAttribute('href')||''))track('download_click','download');
    else if(el.matches('a[href]')){try{const u=new URL(el.href);if(u.protocol==='https:'&&u.origin!==location.origin)track('outbound_click',u.hostname);}catch{}}
    if(el.matches('button.chip,button.tab,[role=tab],[role=menuitemradio]'))track('filter','filter');
    if(el.matches('[data-preview],[data-document-preview],.brand-logo-preview'))track('asset_preview','preview');
  },true);
  let searchTimer;document.addEventListener('input',event=>{if(event.target.matches('input[type=search]')){clearTimeout(searchTimer);searchTimer=setTimeout(()=>track('search','search'),900);}},true);
  document.addEventListener('change',event=>{if(event.target.matches('select'))track('filter','filter');},true);
  document.addEventListener('copy',()=>track('copy','share'));
  const played=new WeakSet(),ended=new WeakSet();
  const detailVideo=el=>el instanceof HTMLVideoElement&&el.closest('#overlay,dialog,.motion-detail,.motion-player,.journal-article');
  document.addEventListener('play',event=>{const el=event.target;if(detailVideo(el)&&!played.has(el)){played.add(el);track('video_play','native_video');}},true);
  document.addEventListener('ended',event=>{const el=event.target;if(detailVideo(el)&&!ended.has(el)){ended.add(el);track('video_complete','native_video');}},true);
  document.addEventListener('error',event=>{if(event.target instanceof HTMLImageElement||event.target instanceof HTMLVideoElement)error({},event.target instanceof HTMLVideoElement?'video':'image');},true);
  const frames=new WeakSet();new MutationObserver(()=>{for(const el of document.querySelectorAll('#overlay iframe,dialog iframe,.journal-article iframe,.motion-player iframe'))if(!frames.has(el)){frames.add(el);track('player_open','external_player');}}).observe(document.body,{childList:true,subtree:true});
  visit();if(queue.length)schedule(3000);
})();
