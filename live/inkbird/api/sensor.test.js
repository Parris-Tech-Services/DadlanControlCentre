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
