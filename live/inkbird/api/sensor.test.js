// Contract tests for the sensor proxy. Run with: node --test api/sensor.test.js
const test = require('node:test');
const assert = require('node:assert');
const { freshness, newestTimestamp, FEEDS, NO_STORE } = require('./sensor.js').__test;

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

async function office(primary, backup) {
  const originalFetch = global.fetch;
  const requests = [];
  const headers = {};
  const res = {
    setHeader(key, value) { headers[key] = value; },
    end(value) { this.body = JSON.parse(value); },
  };
  global.fetch = async url => {
    requests.push(url);
    const value = url.includes('thinkpad') ? backup : primary;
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
  assert.equal(requests.length, 1);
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
