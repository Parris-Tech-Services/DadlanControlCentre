// Contract tests for the sensor proxy. Run with: node --test api/sensor.test.js
const test = require('node:test');
const assert = require('node:assert');
const { freshness, newestTimestamp, mergeHistory, FEEDS, NO_STORE } = require('./sensor.js').__test;

const feed = FEEDS.bedroom;
const now = Date.parse('2026-12-09T10:00:00Z');

test('a recent reading is not stale', () => {
  const result = freshness({ latest: { observed_at_utc: '2026-12-09T09:59:00Z' } }, feed, now);
  assert.equal(result.stale, false);
  assert.equal(result.ageSeconds, 60);
});

test('a reading beyond the tolerance is stale', () => {
  const result = freshness({ latest: { observed_at_utc: '2026-12-09T08:00:00Z' } }, feed, now);
  assert.equal(result.stale, true);
  assert.equal(result.ageSeconds, 7200);
});

test('a payload with no timestamp is treated as stale, never as fresh', () => {
  const result = freshness({}, feed, now);
  assert.equal(result.stale, true);
  assert.equal(result.ageSeconds, null);
});

test('the newest of several timestamps wins', () => {
  const ms = newestTimestamp({
    latest: { observed_at_utc: '2026-12-09T09:00:00Z' },
    published_at_utc: '2026-12-09T09:30:00Z',
    updated_from_feed_at_utc: '2026-12-09T09:45:00Z',
  });
  assert.equal(ms, Date.parse('2026-12-09T09:45:00Z'));
});

test('every cache layer is told not to store the response', () => {
  assert.match(NO_STORE['Cache-Control'], /no-store/);
  assert.equal(NO_STORE['CDN-Cache-Control'], 'no-store');
  assert.equal(NO_STORE['Vercel-CDN-Cache-Control'], 'no-store');
});

test('only the three known feeds exist', () => {
  assert.deepEqual(Object.keys(FEEDS).sort(), ['bedroom', 'history', 'office']);
});

const handler = require('./sensor.js');

async function office(primary, backup, direct = null) {
  const originalFetch = global.fetch;
  const requests = [];
  const headers = {};
  const res = {
    setHeader(key, value) { headers[key] = value; },
    end(value) { this.body = JSON.parse(value); },
  };
  global.fetch = async url => {
    requests.push(url);
    const value = url.includes('workers.dev') ? direct : url.includes('thinkpad') ? backup : primary;
    return value instanceof Error ? Promise.reject(value) : Response.json(value);
  };
  try {
    await handler({ query: { feed: 'office' } }, res);
    return { res, headers, requests };
  } finally {
    global.fetch = originalFetch;
  }
}

const reading = (minutes, key = 'observed_at_utc') => ({
  [key]: new Date(Date.now() - minutes * 60000).toISOString(),
  temperature_c: 24.5, humidity_percent: 62,
});
const thinkpad = readings => ({ kind: 'inkbird-collector', collector: { id: 'thinkpad' }, readings });

test('fresh iMac is preferred and bypasses the raw cache', async () => {
  const { res, headers, requests } = await office({ latest: reading(2) }, thinkpad([reading(1, 'at')]));
  assert.equal(res.statusCode, 200);
  assert.equal(headers['X-Sensor-Source'], 'imac');
  assert.equal(requests.length, 2);
  assert.match(requests[0], /_fresh=/);
});

test('stale iMac uses the actual observation time and a genuine fresh ThinkPad sample', async () => {
  const primary = { latest: reading(30), published_at_utc: new Date().toISOString(), hours: [{ samples: 2 }] };
  const backup = reading(4, 'at');
  const { res, headers } = await office(primary, thinkpad([reading(-2, 'at'), backup]));
  assert.equal(res.body.latest.observed_at_utc, backup.at);
  assert.equal(res.body.latest.source, 'thinkpad');
  assert.deepEqual(res.body.hours, primary.hours);
  assert.equal(headers['X-Sensor-Stale'], '0');
});

test('unreachable iMac can fail over to ThinkPad without historical data', async () => {
  const { res, headers } = await office(new Error('network error'), thinkpad([reading(3, 'at')]));
  assert.equal(res.statusCode, 200);
  assert.deepEqual(res.body.hours, []);
  assert.equal(headers['X-Sensor-Source'], 'thinkpad');
});

test('a backup heartbeat or stale backup is not a fresh reading', async () => {
  for (const readings of [[], [reading(21, 'at')]]) {
    const { headers } = await office({ latest: reading(20) }, thinkpad(readings));
    assert.equal(headers['X-Sensor-Source'], 'imac');
    assert.equal(headers['X-Sensor-Stale'], '1');
  }
});

test('no valid reading from either collector yields an explicit unavailable state', async () => {
  const { res, headers } = await office(new Error('network error'), thinkpad([]));
  assert.equal(res.statusCode, 503);
  assert.equal(headers['X-Sensor-Stale'], '1');
});

const aggregate = (hour, temperature, source) => ({
  hour_utc: hour,
  samples: 12,
  temp_c: { min: temperature - 1, mean: temperature, max: temperature + 1 },
  humidity_pct: { min: 40, mean: 50, max: 60 },
  dew_point_c_mean: 12,
  ...(source ? { source } : {}),
});

test('history merge keeps every archive bucket intact and adds missing current iMac hours', () => {
  const now = Date.parse('2026-12-14T12:30:00Z');
  const oldHour = aggregate('2026-12-14T10:00:00Z', 22, 'imac');
  const replacedHour = aggregate('2026-12-14T11:00:00Z', 23, 'imac');
  const archive = {
    updated_from_feed_at_utc: '2026-12-14T11:05:00Z',
    hours: [oldHour, replacedHour, aggregate('2026-12-14T09:00:00Z', 21, 'thinkpad')],
  };
  const office = {
    schema: 2, model: 'IBS-TH2 Plus', published_at_utc: '2026-12-14T12:25:00Z',
    hours: [
      aggregate('2026-12-14T09:00:00Z', 24),
      aggregate('2026-12-14T11:00:00Z', 25),
      aggregate('2026-12-14T12:00:00Z', 26),
      aggregate('2026-12-14T13:00:00Z', 27),
      { ...aggregate('2026-12-14T12:00:00Z', 26), humidity_pct: { min: 40, mean: 101, max: 102 } },
    ],
  };

  const { payload, mergedCount } = mergeHistory(archive, office, now);
  assert.equal(mergedCount, 1);
  assert.equal(payload.hours.length, 4);
  assert.deepEqual(payload.hours[0], archive.hours[2]);
  assert.deepEqual(payload.hours[1], oldHour);
  assert.equal(payload.hours[2].temp_c.mean, 23);
  assert.equal(payload.hours[2].source, 'imac');
  assert.equal(payload.hours[3].temp_c.mean, 26);
  assert.equal(Date.parse(payload.updated_from_feed_at_utc), Date.parse(office.published_at_utc));
});

test('history merge leaves archive unchanged without a verified office feed', () => {
  const archive = {
    updated_from_feed_at_utc: '2026-12-14T06:00:00Z',
    hours: [aggregate('2026-12-14T05:00:00Z', 20, 'imac')],
  };
  const before = structuredClone(archive);
  const { payload, mergedCount } = mergeHistory(archive, { schema: 1, hours: [] }, Date.now());
  assert.equal(mergedCount, 0);
  assert.deepEqual(payload.hours, before.hours);
  assert.equal(Date.parse(payload.updated_from_feed_at_utc), Date.parse(before.updated_from_feed_at_utc));
  assert.deepEqual(archive, before);
});

test('history proxy merges fresh office buckets and keeps cache disabled', async () => {
  const originalFetch = global.fetch;
  const now = Date.now();
  const headers = {};
  const archive = {
    updated_from_feed_at_utc: new Date(now - 7 * 3600000).toISOString(),
    hours: [aggregate(new Date(Math.floor((now - 8 * 3600000) / 3600000) * 3600000).toISOString(), 20, 'imac')],
  };
  const hour = new Date(Math.floor(now / 3600000) * 3600000).toISOString();
  const office = {
    schema: 2, model: 'IBS-TH2 Plus', published_at_utc: new Date(now - 60000).toISOString(),
    hours: [aggregate(hour, 26)],
  };
  const res = {
    setHeader(key, value) { headers[key] = value; },
    end(value) { this.body = JSON.parse(value); },
  };
  global.fetch = async url => Response.json(String(url).includes('gist.githubusercontent.com') ? office : archive);
  try {
    await require('./sensor.js')({ query: { feed: 'history' } }, res);
    assert.equal(res.statusCode, 200);
    assert.equal(headers['X-Sensor-Source'], 'archive+imac');
    assert.equal(headers['X-Sensor-Stale'], '0');
    assert.equal(headers['Cache-Control'], 'no-store, max-age=0, must-revalidate');
    assert.equal(res.body.hours.at(-1).temp_c.mean, 26);
    assert.equal(res.body.hours.at(-1).source, 'imac');
    assert.equal(Date.parse(res.body.updated_from_feed_at_utc), Date.parse(office.published_at_utc));
  } finally {
    global.fetch = originalFetch;
  }
});

test('history proxy still serves the archive when the office feed is unreachable', async () => {
  const originalFetch = global.fetch;
  const now = Date.now();
  const headers = {};
  const archive = {
    updated_from_feed_at_utc: new Date(now - 7 * 3600000).toISOString(),
    hours: [aggregate(new Date(Math.floor(now / 3600000) * 3600000 - 8 * 3600000).toISOString(), 20, 'imac')],
  };
  const res = {
    setHeader(key, value) { headers[key] = value; },
    end(value) { this.body = JSON.parse(value); },
  };
  global.fetch = async url => {
    if (String(url).includes('gist.githubusercontent.com')) throw new Error('office feed unavailable');
    return Response.json(archive);
  };
  try {
    await require('./sensor.js')({ query: { feed: 'history' } }, res);
    assert.equal(res.statusCode, 200);
    assert.equal(headers['X-Sensor-Source'], 'archive');
    assert.equal(headers['X-Sensor-Stale'], '1');
    assert.deepEqual(res.body.hours, archive.hours);
    assert.equal(res.body.updated_from_feed_at_utc, archive.updated_from_feed_at_utc);
  } finally {
    global.fetch = originalFetch;
  }
});

test('bedroom backfill is used even when latest reading is unchanged', async t => {
  const hours = [0, 1, 2].map(i => ({ hour_utc: new Date(Date.now() - (2-i)*3600000).toISOString() }));
  const full = { room: "Kids' bedroom", latest: { observed_at_utc: new Date().toISOString() }, hours };
  t.mock.method(global, 'fetch', async url => new Response(JSON.stringify(
    String(url).includes('api.github.com') ? full : { ...full, hours: [hours[0], hours[2]] }
  )));
  let body;
  await require('./sensor.js')({ query: { feed: 'bedroom' } }, {
    setHeader() {}, end(text) { body = JSON.parse(text); }
  });
  assert.deepEqual(body.hours, hours);
});

test('direct ingestion survives a GitHub outage and never counts duplicates twice', async () => {
  const latest = {...reading(1), collector:'imac'};
  const direct = {latest, collectors:{imac:{}}, recent:[latest], hours:[]};
  const {res} = await office(new Error('offline'), null, direct);
  assert.equal(res.body.transport, 'cloudflare');
  assert.equal(res.body.latest.observed_at_utc, latest.observed_at_utc);
  const both = await office({latest, recent:[latest], hours:[]}, null, direct);
  assert.equal(both.res.body.recent.length, 1);
  const newer = await office({latest:reading(8)}, null, direct);
  assert.equal(newer.res.body.transport, 'cloudflare');
});
