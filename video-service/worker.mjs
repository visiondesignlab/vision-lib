import {DurableObject} from 'cloudflare:workers';
export {SiteAnalytics} from './analytics.mjs';

const MAX_FILE = 200 * 1024 * 1024, PART = 8 * 1024 * 1024, COVER = 512 * 1024;
const CAPACITY = 8 * 1024 ** 3, TTL = 2 * 3600 * 1000;
const uuid = /^[a-f0-9-]{36}$/;
const json = (body, status=200) => Response.json(body, {status, headers:{'Cache-Control':'no-store'}});
class UserError extends Error { constructor(message,status=400) {super(message);this.status=status;} }
const fail = (message,status=400) => {throw new UserError(message,status);};
const sha = async value => [...new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(value)))].map(b=>b.toString(16).padStart(2,'0')).join('');
const hex = buffer => [...new Uint8Array(buffer)].map(b=>b.toString(16).padStart(2,'0')).join('');
async function passwordHash(password,config,pepper) {
  const encoder=new TextEncoder();
  const key=await crypto.subtle.importKey('raw',encoder.encode(pepper),{name:'HMAC',hash:'SHA-256'},false,['sign']);
  const input=await crypto.subtle.sign('HMAC',key,encoder.encode(password));
  const material=await crypto.subtle.importKey('raw',input,'PBKDF2',false,['deriveBits']);
  return hex(await crypto.subtle.deriveBits({name:'PBKDF2',hash:'SHA-256',iterations:config.iterations,
    salt:Uint8Array.from(config.salt.match(/../g),x=>parseInt(x,16))},material,256));
}
function field(value,max,required=false) {
  if(typeof value!=='string' || value.length>max || /[\u0000-\u0008\u000b\u000c\u000e-\u001f]/.test(value)) fail('请检查标题和说明的长度。');
  const text=value.trim(); if(required && !text)fail('请填写作品名称。'); return text;
}
function metadata(body) {
  if(!Number.isSafeInteger(body.bytes) || body.bytes<12 || body.bytes>MAX_FILE)fail('视频需为 200 MB 以内的 MP4。',413);
  if(body.type!=='video/mp4')fail('请上传 MP4 视频。',415);
  const dimensions=['width','height'].map(key=>Number(body[key]));
  if(dimensions.some(x=>!Number.isInteger(x)||x<1||x>16384) || !Number.isFinite(body.duration) || body.duration<=0 || body.duration>3600)fail('无法读取视频，请检查格式和时长（最长 60 分钟）。');
  return {title:field(body.title,160,true),author:field(body.author||'',80),description:field(body.description||'',2000),
    bytes:body.bytes,width:dimensions[0],height:dimensions[1],duration:body.duration};
}
async function bounded(request,limit) {
  const declared=Number(request.headers.get('Content-Length'));
  if(declared>limit)fail('上传内容超过大小限制。',413);
  const reader=request.body?.getReader(); if(!reader)fail('上传内容为空。');
  const chunks=[]; let size=0;
  for(;;) {const {done,value}=await reader.read(); if(done)break; size+=value.length;
    if(size>limit){await reader.cancel();fail('上传内容超过大小限制。',413);} chunks.push(value);}
  const bytes=new Uint8Array(size); let at=0; for(const chunk of chunks){bytes.set(chunk,at);at+=chunk.length;} return bytes;
}
const allowed = (origin,env) => !!origin && [env.SITE_ORIGIN,...(env.ADDITIONAL_SITE_ORIGINS||'').split(',').map(s=>s.trim()),'http://127.0.0.1:8787','http://localhost:8787',
  'http://127.0.0.1:8792','http://127.0.0.1:8794'].includes(origin);

export class VideoLibrary extends DurableObject {
  constructor(ctx,env) {
    super(ctx,env); this.sql=ctx.storage.sql;
    this.sql.exec(`CREATE TABLE IF NOT EXISTS videos(id TEXT PRIMARY KEY, token TEXT, metadata TEXT, created TEXT,
      expires INTEGER, state TEXT, upload TEXT, parts TEXT DEFAULT '{}', cover INTEGER DEFAULT 0, bytes INTEGER)`);
    this.sql.exec('CREATE TABLE IF NOT EXISTS limits(bucket TEXT PRIMARY KEY, count INTEGER, expires INTEGER)');
    this.sql.exec('CREATE TABLE IF NOT EXISTS admin_sessions(token TEXT PRIMARY KEY, expires INTEGER, credential TEXT)');
    this.sql.exec('CREATE TABLE IF NOT EXISTS cms_settings(name TEXT PRIMARY KEY, value TEXT)');
    this.sql.exec('CREATE TABLE IF NOT EXISTS audit_outbox(id TEXT PRIMARY KEY,event TEXT)');
    this.cmsJobs=new Map();this.cmsPoll=null;this.cmsSeen=0;
  }
  audit(action,target='',actor='admin') {
    const event={id:crypto.randomUUID(),at:Date.now(),action,target,actor,source:'cloud'};
    this.sql.exec('INSERT INTO audit_outbox VALUES(?,?)',event.id,JSON.stringify(event));
    this.ctx.waitUntil(this.flushAudit().catch(()=>{}));
    this.ctx.waitUntil((async()=>{const next=await this.ctx.storage.getAlarm();if(!next||next>Date.now()+60000)await this.ctx.storage.setAlarm(Date.now()+60000);})());
  }
  async flushAudit() {
    if(!this.env.ANALYTICS)return;
    const rows=this.sql.exec('SELECT * FROM audit_outbox LIMIT 20').toArray();if(!rows.length)return;
    const response=await this.env.ANALYTICS.get(this.env.ANALYTICS.idFromName('site')).fetch(new Request('https://analytics.internal/audit',{method:'POST',body:JSON.stringify({events:rows.map(row=>JSON.parse(row.event))})}));
    if(response.ok && (await response.json()).ok)for(const row of rows)this.sql.exec('DELETE FROM audit_outbox WHERE id=?',row.id);
  }
  async passwordConfig() {
    const saved=this.sql.exec("SELECT value FROM cms_settings WHERE name='password'").toArray()[0];
    const override=saved?JSON.parse(saved.value):null;
    return override?.source===await sha(this.env.ADMIN_PASSWORD_HASH||'')?override.config:JSON.parse(this.env.ADMIN_PASSWORD_HASH||'null');
  }
  get(id) {return this.sql.exec('SELECT * FROM videos WHERE id=?',id).toArray()[0];}
  async session(request) {
    const bearer=request.headers.get('Authorization')||'';
    if(!bearer.startsWith('Bearer ') || bearer.length>200)return null;
    const token=await sha(bearer.slice(7));
    const row=this.sql.exec('SELECT * FROM admin_sessions WHERE token=?',token).toArray()[0];
    if(!row || row.expires<=Date.now() || row.credential!==await sha(JSON.stringify(await this.passwordConfig())))return null;
    return row;
  }
  async authenticate(request,path) {
    if(path==='/auth/login' && request.method==='POST') {
      if(!this.env.ADMIN_PASSWORD_HASH || !this.env.ADMIN_KEY)fail('管理员登录尚未配置。',503);
      const now=Date.now(),bucket='login:'+request.headers.get('X-Upload-Client');
      this.sql.exec('DELETE FROM limits WHERE expires<?',now);
      if(this.sql.exec('SELECT count FROM limits WHERE bucket=?',bucket).toArray()[0]?.count>=5)fail('尝试次数过多，请 5 分钟后重试。',429);
      this.sql.exec('INSERT INTO limits VALUES(?,1,?) ON CONFLICT(bucket) DO UPDATE SET count=count+1',bucket,now+300000);
      let body;try{body=await request.json();}catch{fail('提交内容格式有误。');}
      const config=await this.passwordConfig();
      if(typeof body.password!=='string' || body.password.length>256 ||
        await sha(await passwordHash(body.password,config,this.env.ADMIN_KEY))!==await sha(config.hash))fail('密码不正确，请重新输入。',401);
      this.sql.exec('DELETE FROM limits WHERE bucket=?',bucket);
      this.sql.exec('DELETE FROM admin_sessions WHERE expires<?',now);
      const token=crypto.randomUUID()+crypto.randomUUID(),expires=now+12*3600000;
      this.sql.exec('INSERT INTO admin_sessions VALUES(?,?,?)',await sha(token),expires,await sha(JSON.stringify(config)));
      this.audit('account.login');return json({token,expires});
    }
    const session=await this.session(request);if(!session)fail('请先登录管理员账号。',401);
    if(path==='/auth/session' && request.method==='GET')return json({expires:session.expires});
    if(path==='/auth/logout' && request.method==='POST'){
      this.sql.exec('DELETE FROM admin_sessions WHERE token=?',session.token);this.audit('account.logout');return json({ok:true});
    }
    return json({error:'入口不存在。'},404);
  }
  case(row,origin) {
    const m=JSON.parse(row.metadata), id='community-'+row.id, base=origin+'/media/'+row.id;
    return {id,type:'video',status:'published',cloud_upload:true,title:m.title,subtitle:m.author?m.author+' 的习作':'团队习作',
      category:'团队习作',description:m.description,added_at:row.created,updated_at:m.updated_at||row.created,version:m.version||1,trust:'社区',tags:['团队习作'],
      source:{platform:'团队投稿',author:m.author,date:row.created.slice(0,10),note:'由投稿人直接上传，署名由投稿人填写。'},
      media:{video:base+'/video.mp4',thumbnail:row.cover?base+'/cover.jpg':'',specs:{resolution:m.width+'×'+m.height,duration_s:Math.round(m.duration)}},
      assets:[{name:'下载视频',url:base+'/video.mp4?download=1'}]};
  }
  async fetch(request) {
    if(new URL(request.url).pathname.startsWith('/admin/cms')) {
      // Relay replies must be able to enter while the browser request is waiting.
      // They must never be held behind the video mutation concurrency gate.
      try{return await this.cmsRelay(request);}catch(error){return json({error:error instanceof UserError?error.message:'内容服务暂时不可用，请重试。'},error.status||503);}
    }
    // The Worker buffers each bounded part first. Serialize R2 mutations and their SQL
    // records together so completion/cancellation cannot race with an in-flight part.
    return this.ctx.blockConcurrencyWhile(async()=>{
      try {return await this.handle(request);}
      catch(error) {return json({error:error instanceof UserError?error.message:'上传服务暂时不可用，请重试。'},error.status||503);}
    });
  }
  async cmsRelay(request) {
    const path=new URL(request.url).pathname,master=request.headers.get('X-Video-Admin')==='1';
    if(path.startsWith('/admin/cms-relay/')) {
      if(!master)fail('无权连接内容服务。',403);
      if(path==='/admin/cms-relay/password' && request.method==='POST') {
        const config=await request.json();
        if(config.iterations!==100000 || !/^[a-f0-9]{32}$/.test(config.salt) || !/^[a-f0-9]{64}$/.test(config.hash))fail('密码配置无效。');
        this.sql.exec("INSERT OR REPLACE INTO cms_settings VALUES('password',?)",JSON.stringify({source:await sha(this.env.ADMIN_PASSWORD_HASH),config}));
        this.sql.exec('DELETE FROM admin_sessions');return json({ok:true});
      }
      if(path==='/admin/cms-relay/poll' && request.method==='GET') {
        this.cmsSeen=Date.now();
        const take=()=>{const job=[...this.cmsJobs.values()].find(x=>!x.sent);if(job){job.sent=true;return [job.request];}return [];};
        const jobs=take();if(jobs.length)return json({jobs});
        if(this.cmsPoll)return json({jobs:[]},409);
        return new Promise(resolve=>{
          const timer=setTimeout(()=>{this.cmsPoll=null;resolve(json({jobs:[]}));},25000);
          this.cmsPoll=()=>{clearTimeout(timer);this.cmsPoll=null;resolve(json({jobs:take()}));};
        });
      }
      if(path==='/admin/cms-relay/reply' && request.method==='POST') {
        const body=await request.json(),job=this.cmsJobs.get(body.id);
        if(!job)return json({ok:false},410);
        if(!Number.isInteger(body.status)||body.status<200||body.status>599)fail('响应格式不正确。');
        this.cmsJobs.delete(body.id);clearTimeout(job.timer);
        job.resolve(json(body.data,body.status));return json({ok:true});
      }
      return json({error:'入口不存在。'},404);
    }
    if(!await this.session(request))fail('请先登录管理员账号。',401);
    if(path!=='/admin/cms' || request.method!=='POST')fail('入口不存在。',404);
    const body=await request.json();
    const patterns={GET:/^\/api\/admin\/(?:cases(?:\/[\w.-]+)?|ai-directory|submissions)(?:\?[^#]*)?$/,
      PUT:/^\/api\/admin\/cases\/[\w.-]+$/,
      POST:/^\/api\/(?:admin\/(?:cases(?:\/[\w.-]+\/(?:submit|approve|reject|unpublish|delete))?|ai-directory|submissions(?:\/sync|\/[0-9a-f]{32})?|video-migration|uploads)|auth\/password)$/};
    if(typeof body.path!=='string' || body.path.includes('\\') || !patterns[body.method]?.test(body.path))fail('不支持的内容管理请求。',403);
    if(Date.now()-this.cmsSeen>40000)fail('原有内容服务暂未连接，请保持本机服务运行后重试。团队习作仍可正常管理。',503);
    if(this.cmsJobs.size>=20)fail('内容管理正在处理其他操作，请稍后再试。',429);
    if(body.path==='/api/auth/password') {
      const config=await this.passwordConfig(),data=body.body||{};
      if(typeof data.new_password!=='string'||data.new_password.length<12||data.new_password.length>256)fail('密码需为 12–256 个字符。');
      if(typeof data.current_password!=='string'||data.current_password.length>256 || await sha(await passwordHash(data.current_password,config,this.env.ADMIN_KEY))!==await sha(config.hash))fail('当前密码不正确。',401);
    }
    const id=crypto.randomUUID();
    return new Promise(resolve=>{
      const timer=setTimeout(()=>{this.cmsJobs.delete(id);resolve(json({error:'内容服务响应超时，请刷新列表核对操作结果。'},504));},100000);
      this.cmsJobs.set(id,{request:{...body,id},resolve,timer,sent:false});
      this.cmsPoll?.();
    });
  }
  async handle(request) {
    const url=new URL(request.url), path=url.pathname, origin=url.origin;
    if(path.startsWith('/auth/'))return this.authenticate(request,path);
    if(path.startsWith('/admin/') && request.headers.get('X-Video-Admin')!=='1' && !await this.session(request))fail('请先登录管理员账号。',401);
    if(path==='/admin/videos' && request.method==='GET') {
      return json({cases:this.sql.exec("SELECT * FROM videos WHERE state='ready' ORDER BY created DESC").toArray().map(row=>this.case(row,origin))});
    }
    const admin=path.match(/^\/admin\/videos\/([a-f0-9-]{36})$/);
    if(admin) {
      const row=this.get(admin[1]);if(!row || row.state!=='ready')fail('视频不存在。',404);
      if(request.method==='DELETE'){await this.remove(row);this.audit('video.delete',row.id);return json({ok:true});}
      if(request.method==='PUT') {
        let body;try{body=await request.json();}catch{fail('提交内容格式有误。');}
        const meta=JSON.parse(row.metadata);
        if(body.version!==(meta.version||1))fail('作品已被修改，请刷新后重试。',409);
        Object.assign(meta,{title:field(body.title,160,true),author:field(body.author||'',80),description:field(body.description||'',2000),
          version:(meta.version||1)+1,updated_at:new Date().toISOString()});
        this.sql.exec('UPDATE videos SET metadata=? WHERE id=?',JSON.stringify(meta),row.id);
        this.audit('video.edit',row.id);
        return json({case:this.case(this.get(row.id),origin)});
      }
      return json({error:'请求方式不支持。'},405);
    }
    if(path==='/videos' && request.method==='GET') {
      const rows=this.sql.exec("SELECT * FROM videos WHERE state='ready' ORDER BY created DESC").toArray();
      return json({cases:rows.map(row=>this.case(row,origin))});
    }
    const media=path.match(/^\/media\/([a-f0-9-]{36})\/(video\.mp4|cover\.jpg)$/);
    if(media && ['GET','HEAD'].includes(request.method)) {
      const row=this.get(media[1]); if(!row || row.state!=='ready' || (media[2]==='cover.jpg'&&!row.cover))return json({error:'视频不存在。'},404);
      return json({key:media[1]+'/'+media[2],bytes:media[2]==='video.mp4'?row.bytes:null,title:JSON.parse(row.metadata).title});
    }
    if(path==='/uploads' && request.method==='POST') {
      let body; try {body=await request.json();}catch{fail('提交内容格式有误。');}
      const meta=metadata(body), now=Date.now(), ip=request.headers.get('X-Upload-Client');
      this.sql.exec('DELETE FROM limits WHERE expires<?',now);
      const rate=this.sql.exec('SELECT count FROM limits WHERE bucket=?',ip).toArray()[0];
      if(rate?.count>=5)fail('上传次数较多，请一小时后再试。',429);
      const used=this.sql.exec('SELECT COALESCE(SUM(bytes+?),0) AS bytes, COUNT(*) AS count FROM videos',COVER).one();
      if(used.bytes+meta.bytes+COVER>CAPACITY || used.count>=1000)fail('作品库空间已达到上限，请联系管理员。',507);
      const id=crypto.randomUUID(), token=crypto.randomUUID()+crypto.randomUUID(), digest=await sha(token);
      const upload=await this.env.VIDEOS.createMultipartUpload(id+'/video.mp4',{httpMetadata:{contentType:'video/mp4'}});
      this.sql.exec("INSERT INTO videos(id,token,metadata,created,expires,state,upload,bytes) VALUES(?,?,?,?,?,'pending',?,?)",
        id,digest,JSON.stringify(meta),new Date(now).toISOString(),now+TTL,upload.uploadId,meta.bytes);
      this.sql.exec('INSERT INTO limits VALUES(?,1,?) ON CONFLICT(bucket) DO UPDATE SET count=count+1',ip,now+3600000);
      await this.ctx.storage.setAlarm(Math.min((await this.ctx.storage.getAlarm())||Infinity,now+TTL));
      return json({id,token,partBytes:PART},201);
    }
    const match=path.match(/^\/uploads\/([a-f0-9-]{36})(?:\/(parts\/\d+|cover|complete))?$/);
    if(!match || !uuid.test(match[1]))return json({error:'入口不存在。'},404);
    const row=this.get(match[1]), bearer=request.headers.get('Authorization')||'';
    if(!row || !bearer.startsWith('Bearer ') || await sha(bearer.slice(7))!==row.token)fail('上传凭证无效，请重新选择视频。',403);
    const op=match[2];
    if(!op && request.method==='DELETE') {
      await this.remove(row);this.audit('video.withdraw',row.id,'contributor');return json({ok:true});
    }
    if(op==='complete' && request.method==='POST' && row.state==='ready')return json({case:this.case(row,origin)});
    if(row.state!=='pending' || row.expires<Date.now())fail('本次上传已失效，请重新上传。',409);
    const upload=this.env.VIDEOS.resumeMultipartUpload(row.id+'/video.mp4',row.upload);
    if(op?.startsWith('parts/') && request.method==='PUT') {
      const n=Number(op.split('/')[1]), count=Math.ceil(row.bytes/PART), data=new Uint8Array(await request.arrayBuffer());
      if(n<1 || n>count || data.length!==Math.min(PART,row.bytes-(n-1)*PART))fail('视频分片大小不正确。');
      if(n===1 && new TextDecoder().decode(data.subarray(4,8))!=='ftyp')fail('文件不是有效的 MP4 视频。',415);
      const part=await upload.uploadPart(n,data), parts=JSON.parse(row.parts);parts[n]=part;
      this.sql.exec('UPDATE videos SET parts=? WHERE id=?',JSON.stringify(parts),row.id);
      return json({partNumber:n});
    }
    if(op==='cover' && request.method==='PUT') {
      const data=new Uint8Array(await request.arrayBuffer());
      if(data.length<4 || data.length>COVER || data[0]!==255 || data[1]!==216 || data[2]!==255)fail('封面格式有误。',415);
      await this.env.VIDEOS.put(row.id+'/cover.jpg',data,{httpMetadata:{contentType:'image/jpeg'}});
      this.sql.exec('UPDATE videos SET cover=1 WHERE id=?',row.id);return json({ok:true});
    }
    if(op==='complete' && request.method==='POST') {
      const parts=JSON.parse(row.parts), count=Math.ceil(row.bytes/PART);
      if(Object.keys(parts).length!==count || Array.from({length:count},(_,i)=>i+1).some(n=>!parts[n]))fail('视频尚未上传完整，请重试。',409);
      // A previous completion may have reached R2 before the connection was lost.
      let object=await this.env.VIDEOS.head(row.id+'/video.mp4');
      if(!object)object=await upload.complete(Object.values(parts).sort((a,b)=>a.partNumber-b.partNumber));
      if(object.size!==row.bytes)fail('视频大小校验失败，请重新上传。',409);
      this.sql.exec("UPDATE videos SET state='ready' WHERE id=?",row.id);
      this.audit('video.upload',row.id,'contributor');
      return json({case:this.case(this.get(row.id),origin)},201);
    }
    return json({error:'请求方式不支持。'},405);
  }
  async remove(row) {
    if(row.state==='pending')await this.env.VIDEOS.resumeMultipartUpload(row.id+'/video.mp4',row.upload).abort().catch(()=>{});
    await this.env.VIDEOS.delete([row.id+'/video.mp4',row.id+'/cover.jpg']);
    this.sql.exec('DELETE FROM videos WHERE id=?',row.id);
  }
  async alarm() {
    await this.ctx.blockConcurrencyWhile(async()=>{
      const expired=this.sql.exec("SELECT * FROM videos WHERE state='pending' AND expires<? LIMIT 5",Date.now()).toArray();
      for(const row of expired)await this.remove(row);
      const next=this.sql.exec("SELECT MIN(expires) AS due FROM videos WHERE state='pending'").one().due;
      await this.flushAudit().catch(()=>{});
      const pending=this.sql.exec('SELECT COUNT(*) AS n FROM audit_outbox').one().n;
      const due=Math.min(next||Infinity,pending?Date.now()+60000:Infinity);
      if(Number.isFinite(due))await this.ctx.storage.setAlarm(Math.max(due,Date.now()+60000));
    });
  }
}

export default {
  async fetch(request,env) {
    const url=new URL(request.url), origin=request.headers.get('Origin'), read=['GET','HEAD'].includes(request.method);
    const headers={'Access-Control-Allow-Origin':allowed(origin,env)?origin:'*','Access-Control-Expose-Headers':'Content-Range, Content-Length, ETag',
      'Access-Control-Allow-Methods':'GET, HEAD, POST, PUT, DELETE, OPTIONS','Access-Control-Allow-Headers':'Content-Type, Authorization, Range',
      'X-Content-Type-Options':'nosniff','Vary':'Origin'};
    const wrap=response=>{const result=new Response(response.body,response);for(const[k,v]of Object.entries(headers))result.headers.set(k,v);return result;};
    if((!read || url.pathname.startsWith('/auth/') || url.pathname.startsWith('/admin/')) && !allowed(origin,env))return json({error:'请从 Vision Lab 页面操作。'},403);
    if(request.method==='OPTIONS')return wrap(new Response(null,{status:204}));
    if(url.pathname==='/config' && read)return wrap(json({maxFileBytes:MAX_FILE,partBytes:PART,capacityBytes:CAPACITY}));
    const library=env.LIBRARY.get(env.LIBRARY.idFromName('library'));
    try {
      const trustedHeaders=new Headers(request.headers);trustedHeaders.delete('X-Video-Admin');
      if(url.pathname.startsWith('/admin/')) {
        const bearer=request.headers.get('Authorization')||'';
        if(env.ADMIN_KEY && bearer.startsWith('Bearer ') && await sha(bearer.slice(7))===await sha(env.ADMIN_KEY))trustedHeaders.set('X-Video-Admin','1');
      }
      if(url.pathname==='/events'||url.pathname==='/admin/analytics'||url.pathname==='/admin/analytics/audit') {
        if(!env.ANALYTICS)fail('数据统计尚未配置。',503);
        const analytics=env.ANALYTICS.get(env.ANALYTICS.idFromName('site'));
        if(url.pathname==='/events') {
          if(request.method!=='POST')fail('请求方式不支持。',405);
          if(request.headers.get('DNT')==='1'||/bot|crawler|spider/i.test(request.headers.get('User-Agent')||''))return wrap(json({accepted:0},202));
          const bytes=await bounded(request,16384);
          try{JSON.parse(new TextDecoder().decode(bytes));}catch{fail('事件格式无效。');}
          const client=await sha((env.ADMIN_KEY||'')+new Date().toISOString().slice(0,10)+':'+(request.headers.get('CF-Connecting-IP')||'local'));
          return wrap(await analytics.fetch(new Request('https://analytics.internal/events',{method:'POST',headers:{'X-Analytics-Client':client},body:bytes})));
        }
        const master=trustedHeaders.get('X-Video-Admin')==='1';
        if(url.pathname.endsWith('/audit')) {
          if(!master)fail('无权写入操作记录。',403);
          if(request.method!=='POST')fail('请求方式不支持。',405);
          const bytes=await bounded(request,16384);
          try{JSON.parse(new TextDecoder().decode(bytes));}catch{fail('事件格式无效。');}
          return wrap(await analytics.fetch(new Request('https://analytics.internal/audit',{method:'POST',body:bytes})));
        }
        if(request.method!=='GET')fail('请求方式不支持。',405);
        if(!master) {
          const session=await library.fetch(new Request(url.origin+'/auth/session',{headers:trustedHeaders}));
          if(!session.ok)return wrap(session);
        }
        return wrap(await analytics.fetch(new Request('https://analytics.internal/summary'+url.search)));
      }
      if(!read) {
        const limit=url.pathname==='/admin/cms'?28*1024*1024:url.pathname==='/admin/cms-relay/reply'?8*1024*1024:/\/parts\/\d+$/.test(url.pathname)?PART:url.pathname.endsWith('/cover')?COVER:16384;
        const body=request.method==='DELETE'?null:await bounded(request,limit);
        const h=trustedHeaders;
        h.set('X-Upload-Client',await sha(request.headers.get('CF-Connecting-IP')||'local'));
        request=new Request(request.url,{method:request.method,headers:h,body});
      } else request=new Request(request,{headers:trustedHeaders});
      // Internal metadata needs a body even when the public request is HEAD.
      const response=await library.fetch(request.method==='HEAD'?new Request(request,{method:'GET'}):request);
      if(!url.pathname.startsWith('/media/') || !read || !response.ok)return wrap(response);
      const meta=await response.json(), head=await env.VIDEOS.head(meta.key);
      if(!head)return wrap(json({error:'视频不存在。'},404));
      let offset=0,length=head.size,status=200;
      const range=request.headers.get('Range');
      if(range && (!request.headers.get('If-Range') || request.headers.get('If-Range')===head.httpEtag)) {
        const m=range.match(/^bytes=(\d*)-(\d*)$/);
        if(!m || (!m[1]&&!m[2]))return wrap(new Response(null,{status:416,headers:{'Content-Range':'bytes */'+head.size}}));
        offset=m[1]?Number(m[1]):Math.max(0,head.size-Number(m[2]));
        const end=m[1]?(m[2]?Math.min(Number(m[2]),head.size-1):head.size-1):head.size-1;
        if(offset>=head.size || offset>end)return wrap(new Response(null,{status:416,headers:{'Content-Range':'bytes */'+head.size}}));
        length=end-offset+1;status=206;
      }
      const h=new Headers({'Content-Type':meta.key.endsWith('.mp4')?'video/mp4':'image/jpeg','Content-Length':String(length),
        'Accept-Ranges':'bytes','ETag':head.httpEtag,'Cache-Control':'public, max-age=300'});
      if(status===206)h.set('Content-Range',`bytes ${offset}-${offset+length-1}/${head.size}`);
      if(url.searchParams.has('download'))h.set('Content-Disposition',"attachment; filename*=UTF-8''"+encodeURIComponent(meta.title+'.mp4'));
      const object=request.method==='HEAD'?null:await env.VIDEOS.get(meta.key,{range:{offset,length}});
      return wrap(new Response(object?.body||null,{status,headers:h}));
    } catch(error) {return wrap(json({error:error instanceof UserError?error.message:'暂时无法连接视频服务，请稍后重试。'},error.status||503));}
  }
};
