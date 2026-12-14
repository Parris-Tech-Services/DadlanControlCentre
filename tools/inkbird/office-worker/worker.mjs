const iso = t => t == null ? null : new Date(t * 1000).toISOString();
const bytes = str => Uint8Array.from(atob(str), c => c.charCodeAt(0));
const clock = () => Math.floor(Date.now() / 1000);
const inRange = (n, a, b) => Number.isFinite(n) && n >= a && n <= b;
const fields = (obj, list) => obj && typeof obj === 'object' &&
  !Array.isArray(obj) && Object.keys(obj).every(k => list.includes(k));

function reply(data, status = 200, cache = false) {
  return Response.json(data, {status, headers:{
    'Cache-Control': cache ? 'public, max-age=60' : 'no-store',
    'X-Content-Type-Options': 'nosniff',
    'Access-Control-Allow-Origin': 'https://dadlan-inkbird.vercel.app'
  }});
}

async function boundedBody(request) {
  if (!request.body || Number(request.headers.get('Content-Length')) > 16384) return null;
  const buffer = new Uint8Array(16384);
  let pos = 0;
  for await (const chunk of request.body) {
    if (pos + chunk.length > buffer.length) return null;
    buffer.set(chunk, pos);
    pos += chunk.length;
  }
  return buffer.subarray(0, pos);
}

async function ingest(request, env) {
  const header = key => request.headers.get('X-Inkbird-' + key) || '';
  const id = header('Collector'), ts = header('Time'), nonce = header('Nonce'), sig = header('Signature');
  const key = id === 'imac' ? env.IMAC_PUBLIC : id === 'thinkpad' ? env.THINKPAD_PUBLIC : null;
  const reject = () => reply({error:'unauthorized'},401);
  if (!key || !/^\d{10}$/.test(ts) || Math.abs(clock()-Number(ts)) > 300 ||
      !/^[0-9a-f]{32}$/.test(nonce) || !/^[A-Za-z0-9+/]{86}==$/.test(sig)) return reject();
  if (!/^application\/json(?:;\s*charset=utf-8)?$/i.test(request.headers.get('Content-Type'))) {
    return reply({error:'expected JSON'},415);
  }
  const raw = await boundedBody(request);
  if (!raw) return reply({error:'body limit'},413);
  const prefix = new TextEncoder().encode([id,ts,nonce,''].join('\n'));
  const message = new Uint8Array(prefix.length + raw.length);
  message.set(prefix);
  message.set(raw,prefix.length);
  const pub = await crypto.subtle.importKey('spki',bytes(key),'Ed25519',false,['verify']);
  if (!(await crypto.subtle.verify('Ed25519',pub,bytes(sig),message))) return reject();
  const now = clock();
  if (Math.abs(now - Number(ts)) > 300) return reject();
  const invalid = () => reply({error:'invalid observations'},400);
  let body;
  try { body = JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(raw)); }
  catch { return invalid(); }
  if (!fields(body,['sensor','readings']) || body.sensor !== 'office' ||
      !Array.isArray(body.readings) || !inRange(body.readings.length,1,40)) return invalid();
  const {DB} = env;
  const writes = [
    DB.prepare('DELETE FROM nonces WHERE uploaded < ?').bind(now-660),
    DB.prepare('INSERT INTO nonces VALUES(?,?,?)').bind(id,nonce,now),
  ];
  for (const r of body.readings) {
    if (!fields(r,['ts','temp','humidity','battery','source']) || r.source !== 'live' ||
        !Number.isSafeInteger(r.ts) || !inRange(r.ts,Date.UTC(2026,11,1)/1000,now+120) ||
        !inRange(r.temp,-40,80) || !inRange(r.humidity,0,100) ||
        !(r.battery == null || inRange(r.battery,0,100))) return invalid();
    writes.push(DB.prepare('INSERT INTO observations VALUES(?,?,?,?,?,?,?) ON CONFLICT(collector,ts) DO NOTHING RETURNING ts')
      .bind(id,r.ts,r.temp,r.humidity,r.battery ?? null,now,r.source));
  }
  try {
    const results = await DB.batch(writes);
    const inserted = results.slice(2).reduce((n,r) => n+r.results.length,0);
    return reply({ok:true,accepted:body.readings.length,inserted});
  } catch (error) {
    const msg = String(error.message) + String(error.cause?.message);
    if (/measurement_conflict|UNIQUE constraint failed: nonces/.test(msg)) {
      return reply({error:'replay or conflicting observation'},409);
    }
    throw error;
  }
}

function point(r) {
  return {collector:r.collector,source:r.source,observed_at_utc:iso(r.ts),
    uploaded_at_utc:iso(r.uploaded),temperature_c:r.temp,humidity_percent:r.humidity,
    battery_percent:r.battery};
}
async function report(env, healthOnly) {
  const now = clock(), db = env.DB;
  const ids = ['imac','thinkpad'];
  const queries = ids.map(id => db.prepare(
    'SELECT o.*, r.uploaded AS last_upload FROM observations o LEFT JOIN receipts r ON o.collector=r.collector WHERE o.collector=? ORDER BY o.ts DESC LIMIT 1').bind(id));
  if (!healthOnly) {
    queries.push(db.prepare('SELECT * FROM observations WHERE ts>=? ORDER BY ts DESC LIMIT 2880').bind(now-86400),
      db.prepare('SELECT * FROM hours WHERE stamp>=? ORDER BY stamp,collector').bind(now-now%3600-30*86400));
  }
  const results = await db.batch(queries);
  const rows = ids.map((id,i) => results[i].results[0]);
  const latest = rows.filter(Boolean).sort((a,b)=>b.ts-a.ts)[0];
  const collectors = Object.fromEntries(ids.map((id,i) => [id,{
    enabled: Boolean(i ? env.THINKPAD_PUBLIC : env.IMAC_PUBLIC),
    observed_at_utc:iso(rows[i]?.ts),uploaded_at_utc:iso(rows[i]?.last_upload),
    battery_percent:rows[i]?.battery ?? null,stale:!rows[i] || now-rows[i].ts>900
  }]));
  const state = {schema:2,stale:!latest || now-latest.ts>900,collectors,
    latest:latest ? point(latest) : null,checked_at_utc:iso(now),published_at_utc:iso(latest?.last_upload)};
  if (healthOnly) return state;
  const group = (min,max,total,n) => ({min,max,mean:total/n});
  const hours = [];
  for (const r of results[3].results) {
    const hour_utc = iso(r.stamp);
    if (hours.at(-1)?.hour_utc === hour_utc) continue;
    hours.push({hour_utc,samples:r.samples,collector:r.collector,source:'live',
      temp_c:group(r.t0,r.t1,r.total_t,r.samples),humidity_pct:group(r.h0,r.h1,r.total_h,r.samples)});
  }
  return {...state,hours,recent:results[2].results.reverse().map(point),
    updated_from_feed_at_utc:state.published_at_utc};
}

export default {
  async fetch(request, env, ctx) {
    try {
      const url = new URL(request.url);
      if (url.protocol !== 'https:') return reply({error:'HTTPS required'},400);
      if (request.method === 'POST' && url.pathname === '/v1/observations') return await ingest(request,env);
      if (request.method !== 'GET' ||
          !['/feed.json','/history.json','/latest.json','/health.json'].includes(url.pathname)) {
        return reply({error:'not found'},404);
      }
      const health = url.pathname === '/health.json';
      const cache = globalThis.caches?.default;
      const cacheKey = new Request(url.origin + (health ? '/health.json' : '/feed.json'));
      const hit = await cache?.match(cacheKey);
      if (hit) return hit;
      const res = reply(await report(env,health),200,true);
      if (cache) ctx.waitUntil(cache.put(cacheKey,res.clone()));
      return res;
    } catch {
      console.error(JSON.stringify({event:'office_storage_or_validation_failure'}));
      return reply({error:'temporarily unavailable'},503);
    }
  },
  async scheduled(_controller,env) {
    const {stale,collectors} = await report(env,true);
    if (stale) throw new Error('Office data stale');
    for (const [id,status] of Object.entries(collectors)) {
      if (status.enabled && status.stale) console.warn(JSON.stringify({event:'collector_stale',id}));
    }
  }
};
