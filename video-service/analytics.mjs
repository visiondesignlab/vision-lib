import {DurableObject} from 'cloudflare:workers';
import contract from '../analytics-contract.json' with {type:'json'};

const DAY=86400000, uuid=/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/;
const reply=(data,status=200)=>Response.json(data,{status,headers:{'Cache-Control':'no-store'}});
const day=at=>new Date(at+8*3600000).toISOString().slice(0,10);
const targetID=value=>typeof value==='string'&&/^[\w.:-]{0,120}$/.test(value)?value:'';
function route(value) {
  if(typeof value!=='string'||value.length>240||!value.startsWith('/')||value.startsWith('//'))return null;
  const url=new URL(value,'https://site.invalid');
  const path=url.pathname.replace(/\/$/,'')||'/';
  if(/^\/c\/[\w.-]{1,120}$/.test(path))return path;
  if(!contract.routes.includes(path))return null;
  let key,valid;
  if(path==='/'){key='tab';valid=v=>contract.tabs.includes(v);}
  if(path==='/assets/brand'){key='section';valid=v=>contract.sections.includes(v);}
  if(path==='/journal'){key='vol';valid=v=>/^\d{1,4}$/.test(v);}
  if(path==='/motion-log'){key='id';valid=v=>/^\d{4}-\d{2}-\d{2}-[\w-]{1,120}$/.test(v);}
  let value2=key&&url.searchParams.get(key);
  if(path==='/'&&!valid(value2))value2='video';
  return path+(value2&&valid(value2)?'?'+key+'='+encodeURIComponent(value2):'');
}
function event(input,now) {
  if(!input||!uuid.test(input.id)||!uuid.test(input.visitor)||!uuid.test(input.session)||!contract.events.includes(input.name))return null;
  const path=route(input.route);if(!path)return null;
  const at=Number(input.at);if(!Number.isSafeInteger(at)||at<now-DAY||at>now+300000)return null;
  let target=contract.targets.includes(input.target)?input.target:'';
  if(input.name==='outbound_click'&&typeof input.target==='string'&&/^(?:[a-z0-9-]+\.)+[a-z]{2,20}$/.test(input.target)&&input.target.length<=120)target=input.target;
  const referrer=typeof input.referrer==='string'&&/^(?:[a-z0-9-]+\.)+[a-z]{2,20}$/.test(input.referrer)&&input.referrer.length<=120?input.referrer:'';
  return {id:input.id,at:Math.min(at,now),day:day(Math.min(at,now)),name:input.name,route:path,visitor:input.visitor,session:input.session,
    target,device:['mobile','tablet','desktop'].includes(input.device)?input.device:'desktop',referrer};
}

export class SiteAnalytics extends DurableObject {
  constructor(ctx,env) {
    super(ctx,env);this.sql=ctx.storage.sql;
    this.sql.exec('CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,at INTEGER,day TEXT,name TEXT,route TEXT,visitor TEXT,session TEXT,target TEXT,device TEXT,referrer TEXT)');
    this.sql.exec('CREATE INDEX IF NOT EXISTS events_day ON events(day,name)');
    this.sql.exec('CREATE TABLE IF NOT EXISTS audit(id TEXT PRIMARY KEY,at INTEGER,day TEXT,action TEXT,target TEXT,actor TEXT,source TEXT)');
    this.sql.exec('CREATE INDEX IF NOT EXISTS audit_day ON audit(day,at)');
    this.sql.exec('CREATE TABLE IF NOT EXISTS rate_limits(id TEXT PRIMARY KEY,count INTEGER,expires INTEGER)');
    this.sql.exec('CREATE TABLE IF NOT EXISTS settings(id TEXT PRIMARY KEY,value TEXT)');
    this.sql.exec("INSERT OR IGNORE INTO settings VALUES('started',?)",new Date().toISOString());
  }
  cleanup(now=Date.now()) {
    this.sql.exec('DELETE FROM events WHERE at<?',now-contract.retentionDays*DAY);
    this.sql.exec('DELETE FROM audit WHERE at<?',now-contract.retentionDays*DAY);
    this.sql.exec('DELETE FROM rate_limits WHERE expires<?',now);
  }
  async alarm(){this.cleanup();await this.ctx.storage.setAlarm(Date.now()+DAY);}
  async fetch(request) {
    const url=new URL(request.url),now=Date.now();
    if(url.pathname==='/summary')return reply(this.summary(url.searchParams));
    if(request.method!=='POST')return reply({error:'入口不存在'},404);
    const body=await request.json();
    if(!body||!Array.isArray(body.events)||body.events.length>20)return reply({error:'事件格式无效'},400);
    if(url.pathname==='/events') {
      const client=request.headers.get('X-Analytics-Client');if(!client)return reply({error:'请求无效'},403);
      const globalBucket=day(now)+':all',globalLimit=this.sql.exec('SELECT count FROM rate_limits WHERE id=?',globalBucket).toArray()[0]?.count||0;
      if(globalLimit+body.events.length>50000)return reply({error:'当日统计额度已用完'},429);
      const bucket=day(now)+':'+client,limit=this.sql.exec('SELECT count FROM rate_limits WHERE id=?',bucket).toArray()[0]?.count||0;
      if(limit+body.events.length>2000)return reply({error:'请求过多'},429);
      this.sql.exec('INSERT INTO rate_limits VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET count=count+excluded.count',bucket,body.events.length,now+DAY);
      this.sql.exec('INSERT INTO rate_limits VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET count=count+excluded.count',globalBucket,body.events.length,now+DAY);
      let accepted=0;
      this.ctx.storage.transactionSync(()=>{
        for(const input of body.events){const e=event(input,now);if(!e)continue;
          this.sql.exec('INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?,?,?,?,?)',e.id,e.at,e.day,e.name,e.route,e.visitor,e.session,e.target,e.device,e.referrer);accepted++;}
      });
      if(!await this.ctx.storage.getAlarm())await this.ctx.storage.setAlarm(now+DAY);
      return reply({accepted},202);
    }
    if(url.pathname==='/audit') {
      for(const e of body.events){
        if(!e||!uuid.test(e.id)||!contract.actions.includes(e.action)||!Number.isSafeInteger(e.at)||e.at<now-contract.retentionDays*DAY||e.at>now+300000)continue;
        this.sql.exec('INSERT OR IGNORE INTO audit VALUES(?,?,?,?,?,?,?)',e.id,e.at,day(e.at),e.action,targetID(e.target),['admin','contributor','system'].includes(e.actor)?e.actor:'system',e.source==='local'?'local':'cloud');
      }
      if(!await this.ctx.storage.getAlarm())await this.ctx.storage.setAlarm(now+DAY);
      return reply({ok:true});
    }
    return reply({error:'入口不存在'},404);
  }
  summary(params) {
    const days=[1,7,30,90].includes(Number(params.get('days')))?Number(params.get('days')):7;
    const now=Date.now(),from=day(now-(days-1)*DAY),to=day(now);
    const query=(sql,...args)=>this.sql.exec(sql,...args).toArray();
    const bounds=[from,to],where='day BETWEEN ? AND ?';
    const totals=query(`SELECT COUNT(*) AS events,COALESCE(SUM(name='page_view'),0) AS views,COUNT(DISTINCT CASE WHEN name='page_view' THEN visitor END) AS visitors,COUNT(DISTINCT CASE WHEN name='page_view' THEN session END) AS sessions FROM events WHERE ${where}`,...bounds)[0];
    const daily=query(`SELECT day,COUNT(*) AS views,COUNT(DISTINCT visitor) AS visitors FROM events WHERE ${where} AND name='page_view' GROUP BY day ORDER BY day`,...bounds);
    const pages=query(`SELECT route,COUNT(*) AS views,COUNT(DISTINCT visitor) AS visitors FROM events WHERE ${where} AND name='page_view' GROUP BY route ORDER BY views DESC,route LIMIT 30`,...bounds);
    const actions=query(`SELECT name,target,COUNT(*) AS count FROM events WHERE ${where} AND name!='page_view' GROUP BY name,target ORDER BY count DESC,name LIMIT 50`,...bounds);
    const devices=query(`SELECT device,COUNT(*) AS count FROM events WHERE ${where} AND name='page_view' GROUP BY device ORDER BY count DESC`,...bounds);
    const referrers=query(`SELECT referrer,COUNT(*) AS count FROM events WHERE ${where} AND name='page_view' GROUP BY referrer ORDER BY count DESC LIMIT 15`,...bounds);
    const auditTotal=query(`SELECT COUNT(*) AS count FROM audit WHERE ${where}`,...bounds)[0].count;
    const page=Math.min(10000,Math.max(0,Number.parseInt(params.get('page'),10)||0));
    const audit=query(`SELECT id,at,action,target,actor,source FROM audit WHERE ${where} ORDER BY at DESC,id DESC LIMIT 30 OFFSET ?`,...bounds,page*30);
    const historyDays=Array.from({length:days},(_,i)=>day(now-(days-1-i)*DAY));
    return {days,from,to,timezone:'Asia/Shanghai',retentionDays:contract.retentionDays,startedAt:query("SELECT value FROM settings WHERE id='started'")[0].value,
      generatedAt:new Date(now).toISOString(),source:'public',totals:{...totals,interactions:totals.events-totals.views,audits:auditTotal},daily:historyDays.map(d=>daily.find(r=>r.day===d)||{day:d,views:0,visitors:0}),pages,actions,devices,referrers,audit,auditPage:page,auditHasMore:(page+1)*30<auditTotal};
  }
}
