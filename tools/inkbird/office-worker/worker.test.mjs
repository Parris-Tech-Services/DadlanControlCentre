import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import worker from './worker.mjs';

// Ephemeral throwaway keys and in-memory data only.
const now = Math.floor(Date.now()/1000);
const pair = await crypto.subtle.generateKey('Ed25519',true,['sign','verify']);
const key = Buffer.from(await crypto.subtle.exportKey('spki',pair.publicKey)).toString('base64');
const base = 'https://test.invalid';
const live = {ts:now,temp:20,humidity:55,battery:90,source:'live'};
function setup() {
  const db = new DatabaseSync(':memory:');
  db.exec(readFileSync(new URL('schema.sql',import.meta.url),'utf8'));
  const DB = {
    prepare(sql) {return {bind(...args) {return ()=>({results:db.prepare(sql).all(...args)})}}},
    async batch(queries) {
      db.exec('BEGIN');
      try {
        const data=queries.map(q=>q());
        db.exec('COMMIT');
        return data;
      } catch(err) {db.exec('ROLLBACK');throw err;}
    }
  };
  return {DB,IMAC_PUBLIC:key};
}
async function request(readings=[live],overrides={}) {
  const {id='imac',ts=now,sensor='office',nonce=crypto.randomUUID().replaceAll('-','')}=overrides;
  const body=overrides.body ?? JSON.stringify({sensor,readings});
  const message=new TextEncoder().encode([id,ts,nonce,body].join('\n'));
  const signature=Buffer.from(await crypto.subtle.sign('Ed25519',pair.privateKey,message)).toString('base64');
  return new Request(base+'/v1/observations',{method:'POST',headers:{
    'Content-Type':'application/json','X-Inkbird-Collector':id,'X-Inkbird-Time':String(ts),
    'X-Inkbird-Nonce':nonce,'X-Inkbird-Signature':signature
  },body});
}
async function get(env,path='/feed.json') {
  return (await worker.fetch(new Request(base+path),env)).json();
}
test('signature, time, sensor, schema and body limits fail closed',async()=>{
  const env=setup();
  const signed=await request();
  signed.headers.set('X-Inkbird-Nonce','0'.repeat(32));
  for(const req of [signed,await request(undefined,{ts:now-400}),await request(undefined,{id:'thinkpad'}),
    await request(undefined,{id:'other'}),new Request(base+'/v1/observations',{method:'POST'})]){
    assert.equal((await worker.fetch(req,env)).status,401);
  }
  for(const req of [await request([]),await request(Array(41).fill(live)),
    await request(undefined,{sensor:'elsewhere'}),await request(undefined,{body:'{'}),
    ...await Promise.all([{temp:99},{ts:now+160},{ts:1},{battery:-1},{humidity:101},
      {source:'inferred'},{unexpected:true},{temp:'20'}].map(p=>request([{...live,...p}])))]){
    assert.equal((await worker.fetch(req,env)).status,400);
  }
  assert.equal((await worker.fetch(await request(undefined,{body:' '.repeat(17000)}),env)).status,413);
  assert.equal((await get(env)).latest,null);
});
test('authenticated insert, replay rejection, idempotent fresh retry, immutable conflicting batch',async()=>{
  const env=setup();
  const req=await request(), replay=req.clone();
  assert.deepEqual(await (await worker.fetch(req,env)).json(),{ok:true,accepted:1,inserted:1});
  assert.equal((await worker.fetch(replay,env)).status,409);
  assert.equal((await (await worker.fetch(await request(),env)).json()).inserted,0);
  assert.equal((await worker.fetch(await request([{...live,ts:now-120},{...live,temp:40}]),env)).status,409);
  const data=await get(env);
  assert.equal(data.recent.length,1);
  assert.equal(data.hours[0].samples,1);
  assert.equal(data.latest.temperature_c,20);
  assert.equal(data.latest.collector,'imac');
  assert.equal(data.latest.observed_at_utc,new Date(now*1000).toISOString());
  assert.equal(data.collectors.imac.uploaded_at_utc,data.published_at_utc);
  assert.equal(JSON.stringify(data).includes(key),false);
  await worker.scheduled(null,env);
});
test('40 observation batches, older recovery does not replace latest, outage and two independent collectors',async()=>{
  const env=setup();
  await assert.rejects(worker.scheduled(null,env),/stale/);
  const batch=Array.from({length:40},(_,i)=>({...live,ts:now-86401-i*120}));
  assert.equal((await (await worker.fetch(await request(batch),env)).json()).inserted,40);
  await assert.rejects(worker.scheduled(null,env),/stale/);
  assert.equal((await get(env)).recent.length,0);
  env.THINKPAD_PUBLIC=key;
  await worker.fetch(await request([live],{id:'thinkpad'}),env);
  assert.equal((await get(env)).latest.collector,'thinkpad');
  await worker.fetch(await request(),env);
  await worker.fetch(await request([{...live,ts:now-172800}]),env);
  const data=await get(env,'/history.json');
  assert.equal(data.latest.collector,'imac');
  assert.equal(data.recent.length,2);
  assert.equal(data.hours.reduce((n,h)=>n+h.samples,0),42);
  assert.equal(data.collectors.thinkpad.stale,false);
  assert.equal(data.collectors.imac.stale,false);
  assert.equal((await get(env,'/health.json')).stale,false);
});
