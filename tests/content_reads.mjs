import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createServer} from 'node:http';
import vm from 'node:vm';

const source=await readFile(new URL('../static/site.js',import.meta.url),'utf8');
const sandbox={window:{},location:{href:'http://localhost/',pathname:'/',origin:'http://localhost'},URL,fetch,AbortController,TextDecoder,setTimeout,clearTimeout};
vm.runInNewContext(source,sandbox);
const {readJSON,readText}=sandbox.window.VisionSite;

test('content reads retry transient failures, bound stalled bodies, and respect cancellation',async()=>{
  const counts=new Map();
  const server=createServer((req,res)=>{
    const count=(counts.get(req.url)||0)+1;counts.set(req.url,count);
    if(req.url==='/stall'){res.writeHead(200,{'Content-Type':'application/json'});res.write('{');return;}
    if(req.url==='/slow'){
      res.write('{');const chunks=['"ok"',':true','}'];
      const timer=setInterval(()=>{res.write(chunks.shift());if(!chunks.length){clearInterval(timer);res.end();}},60);
      res.on('close',()=>clearInterval(timer));return;
    }
    if(req.url==='/trickle'){
      res.write('{');const timer=setInterval(()=>res.write(' '),20);
      res.on('close',()=>clearInterval(timer));return;
    }
    if(req.url==='/unauthorized'){res.writeHead(401);res.end('{}');return;}
    if(req.url==='/transient'&&count===1){res.writeHead(503);res.end('unavailable');return;}
    if(req.url==='/truncated'&&count===1){res.end('{');return;}
    res.end('{"ok":true}');
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const base='http://127.0.0.1:'+server.address().port;
  try{
    assert.equal((await readJSON(base+'/transient')).ok,true);assert.equal(counts.get('/transient'),2);
    assert.equal((await readJSON(base+'/truncated')).ok,true);assert.equal(counts.get('/truncated'),2);
    await assert.rejects(readJSON(base+'/unauthorized'));assert.equal(counts.get('/unauthorized'),1);
    await assert.rejects(readJSON(base+'/stall',{timeout:60}));assert.equal(counts.get('/stall'),2);
    const controller=new AbortController();setTimeout(()=>controller.abort(),30);
    await assert.rejects(readText(base+'/stall',{signal:controller.signal,timeout:500}));assert.equal(counts.get('/stall'),3);
    await assert.rejects(readJSON(base+'/write',{method:'POST'}));assert.equal(counts.has('/write'),false);
    assert.equal((await readJSON(base+'/slow',{timeout:100})).ok,true);assert.equal(counts.get('/slow'),1);
    await assert.rejects(readText(base+'/trickle',{timeout:60,maxDuration:100,retries:0}));assert.equal(counts.get('/trickle'),1);
  }finally{server.closeAllConnections();await new Promise(resolve=>server.close(resolve));}
});
