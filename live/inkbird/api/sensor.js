'use strict';
// Proxy every sensor route instead of rewriting straight to a CDN.
//
// A Vercel rewrite to raw.githubusercontent.com is cached at the edge, so a label or
// reading change can keep serving the previous copy for minutes. That silently turns
// stale JSON into "live" data on the page. This handler fetches with cache disabled,
// forbids caching at every layer, and reports how old the payload actually is so the
// client can tell a live reading from a stale one.

const FEEDS = {
  bedroom: {
    url: 'https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre/data/inkbird-bedroom/feed.json',
    maxAgeSeconds: 3600,
  },
  office: {
    url: 'https://gist.githubusercontent.com/joshualparris/e760b682317bb81cde09091f065a358f/raw/inkbird.json',
    maxAgeSeconds: 900,
  },
  history: {
    url: 'https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre/data/inkbird/history.json',
    maxAgeSeconds: 3 * 3600,
  },
};

const THINKPAD_URL = 'https://gist.githubusercontent.com/joshualparris/8c7b9eb418c054aed836c8fb2a76650f/raw/inkbird-collector-thinkpad.json';

const NO_STORE = {
  'Cache-Control': 'no-store, max-age=0, must-revalidate',
  'CDN-Cache-Control': 'no-store',
  'Vercel-CDN-Cache-Control': 'no-store',
};

function newestTimestamp(payload) {
  const candidates = [
    payload && payload.latest && payload.latest.observed_at_utc,
    payload && payload.updated_from_feed_at_utc,
    payload && payload.published_at_utc,
  ];
  let newest = null;
  for (const value of candidates) {
    const parsed = Date.parse(value);
    if (Number.isFinite(parsed) && (newest === null || parsed > newest)) newest = parsed;
  }
  return newest;
}

function freshness(payload, feed, now) {
  const observed = feed === FEEDS.bedroom || feed === FEEDS.office
    ? Date.parse(payload && payload.latest && payload.latest.observed_at_utc)
    : newestTimestamp(payload);
  if (!Number.isFinite(observed) || observed > now) return { ageSeconds: null, stale: true, reason: 'no usable timestamp' };
  const ageSeconds = Math.max(0, Math.round((now - observed) / 1000));
  const stale = ageSeconds > feed.maxAgeSeconds;
  return { ageSeconds, stale, reason: stale ? 'older than this feed tolerates' : 'within tolerance' };
}

function send(res, status, body, headers) {
  res.statusCode = status;
  for (const [key, value] of Object.entries({ ...NO_STORE, ...headers })) res.setHeader(key, value);
  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.end(typeof body === 'string' ? body : JSON.stringify(body));
}

function validOfficeReading(row, timeKey, now) {
  const observed = Date.parse(row?.[timeKey]);
  return Number.isFinite(observed) && observed <= now &&
    Number.isFinite(row?.temperature_c) && Number.isFinite(row?.humidity_percent) &&
    row.humidity_percent >= 0 && row.humidity_percent <= 100;
}

async function getOfficeSource(url) {
  const requestUrl = new URL(url);
  requestUrl.searchParams.set('_fresh', String(Date.now()));
  const response = await fetch(requestUrl.toString(), {
    cache: 'no-store',
    signal: AbortSignal.timeout(3500),
    headers: { 'User-Agent': 'dadlan-inkbird-proxy', 'Cache-Control': 'no-cache' },
  });
  if (!response.ok) throw new Error('office upstream ' + response.status);
  return response.json();
}

function newestBackup(payload, now) {
  if (payload?.kind !== 'inkbird-collector' || payload.collector?.id !== 'thinkpad' ||
      !Array.isArray(payload.readings)) return null;
  let latest = null;
  for (const row of payload.readings) {
    if (validOfficeReading(row, 'at', now) && (!latest || Date.parse(row.at) > Date.parse(latest.at))) {
      latest = row;
    }
  }
  if (!latest) return null;
  const result = {
    observed_at_utc: latest.at,
    temperature_c: latest.temperature_c,
    humidity_percent: latest.humidity_percent,
    source: 'thinkpad',
  };
  if (Number.isFinite(latest.battery_percent) && latest.battery_percent >= 0 && latest.battery_percent <= 100) {
    result.battery_percent = latest.battery_percent;
  }
  return result;
}

const DIRECT = 'https://dadlan-office-ingest.parris-neathaustralia.workers.dev/feed.json';

async function combinedOffice() {
  const [github, direct] = await Promise.all([FEEDS.office.url, DIRECT].map(
    url => getOfficeSource(url).catch(() => null)));
  const now = Date.now();
  if (!direct?.collectors || !validOfficeReading(direct.latest, 'observed_at_utc', now) ||
      !Array.isArray(direct.hours) || !Array.isArray(direct.recent)) return github;
  const normalize = row => ({ ...row, transport: 'cloudflare',
    source: row.collector === 'thinkpad' ? 'thinkpad' : 'live' });
  const useDirect = !validOfficeReading(github?.latest, 'observed_at_utc', now) ||
    Date.parse(direct.latest.observed_at_utc) > Date.parse(github.latest.observed_at_utc);
  const hours = new Map(), recent = new Map();
  // Two deliveries of one observation are a single sample, never sum hourly counts.
  for (const feed of [github, direct]) {
    for (const row of Array.isArray(feed?.hours) ? feed.hours : []) {
      const t = Date.parse(row?.hour_utc);
      if (validHourlyAggregate(row, now) && row.samples > (hours.get(t)?.samples || 0))
        hours.set(t, feed === direct ? normalize(row) : row);
    }
    for (const row of Array.isArray(feed?.recent) ? feed.recent : []) {
      const t = Date.parse(row?.observed_at_utc);
      if (validOfficeReading(row, 'observed_at_utc', now) && t >= now - 86400000 &&
          (!recent.has(t) || recent.get(t).source === 'recovered'))
        recent.set(t, feed === direct ? normalize(row) : row);
    }
  }
  const ordered = map => Array.from(map.keys()).sort((a,b) => a-b).map(t => map.get(t));
  return { ...github, schema: 2, model: 'IBS-TH2 Plus', hours: ordered(hours), recent: ordered(recent),
    latest: useDirect ? normalize(direct.latest) : github.latest,
    published_at_utc: useDirect ? direct.published_at_utc : github.published_at_utc,
    summary: useDirect ? undefined : github.summary,
    transport: useDirect ? 'cloudflare' : 'github',
    github_upload: github?.published_at_utc || null, collectors: direct.collectors };
}

async function officeResponse() {
  const primary = await combinedOffice();
  if (validOfficeReading(primary?.latest, 'observed_at_utc', Date.now()) &&
      !freshness(primary, FEEDS.office, Date.now()).stale) return { payload: primary, source: primary.transport || 'imac' };

  const candidate = await getOfficeSource(THINKPAD_URL).catch(() => null);
  const now = Date.now();
  const backup = newestBackup(candidate, now);
  if (backup && !freshness({ latest: backup }, FEEDS.office, now).stale) {
    const payload = {
      ...primary,
      primary_available: validOfficeReading(primary?.latest, 'observed_at_utc', now),
      latest: backup,
      hours: primary?.hours ?? [],
      recent: primary?.recent ?? [],
    };
    return { payload, source: 'thinkpad' };
  }
  if (validOfficeReading(primary?.latest, 'observed_at_utc', now)) return { payload: primary, source: primary.transport || 'imac' };
  throw new Error('No usable office observation from either collector');
}

function sendFeed(res, name, payload, now, source) {
  const { ageSeconds, stale, reason } = freshness(payload, FEEDS[name], now);
  return send(res, 200, payload, {
    'X-Sensor-Feed': name,
    'X-Sensor-Age-Seconds': ageSeconds === null ? 'unknown' : String(ageSeconds),
    'X-Sensor-Stale': stale ? '1' : '0',
    'X-Sensor-Stale-Reason': reason,
    'X-Sensor-Fetched-At': new Date(now).toISOString(),
    ...(source ? { 'X-Sensor-Source': source } : {}),
  });
}

function validHourlyAggregate(row, now) {
  const timestamp = Date.parse(row?.hour_utc);
  const validGroup = (group, minimum, maximum) => Number.isFinite(group?.min) &&
    Number.isFinite(group?.mean) && Number.isFinite(group?.max) &&
    minimum <= group.min && group.min <= group.mean && group.mean <= group.max && group.max <= maximum;
  return Number.isFinite(timestamp) && timestamp <= now && timestamp % 3600000 === 0 &&
    Number.isInteger(row?.samples) && row.samples > 0 && row.samples <= 3600 &&
    validGroup(row.temp_c, -50, 100) && validGroup(row.humidity_pct, 0, 100);
}

function mergeHistory(archive, office, now) {
  if (!Array.isArray(archive?.hours)) throw new Error('history archive has no hourly data');
  const byHour = new Map();
  const unkeyed = [];
  for (const row of archive.hours) {
    const timestamp = Date.parse(row?.hour_utc);
    if (Number.isFinite(timestamp) && timestamp % 3600000 === 0) byHour.set(timestamp, row);
    else unkeyed.push(row);
  }

  let mergedCount = 0;
  let officeRows = 0;
  if (office?.schema === 2 && office?.model === 'IBS-TH2 Plus' &&
      Array.isArray(office.hours) && office.hours.length <= 744) {
    for (const row of office.hours) {
      if (!validHourlyAggregate(row, now) || Date.parse(row.hour_utc) < now - 30 * 86400000) continue;
      officeRows += 1;
      const timestamp = Date.parse(row.hour_utc);
      const officeRow = { ...row, source: row.collector || 'imac' };
      // The archive is the durable source for any hour it already contains.
      // The live Gist may fill missing hours, but must never revise old data.
      if (byHour.has(timestamp)) continue;
      mergedCount += 1;
      byHour.set(timestamp, officeRow);
    }
  }

  const officePublishedAt = Date.parse(office?.published_at_utc);
  const archiveUpdatedAt = Date.parse(archive.updated_from_feed_at_utc);
  const updatedAt = officeRows > 0 && Number.isFinite(officePublishedAt) && officePublishedAt <= now
    ? Math.max(Number.isFinite(archiveUpdatedAt) ? archiveUpdatedAt : 0, officePublishedAt)
    : archiveUpdatedAt;
  return {
    payload: {
      ...archive,
      ...(Number.isFinite(updatedAt) && updatedAt > 0
        ? { updated_from_feed_at_utc: new Date(updatedAt).toISOString() }
        : {}),
      hours: [...byHour.values(), ...unkeyed].sort((left, right) => {
        const a = Date.parse(left?.hour_utc), b = Date.parse(right?.hour_utc);
        return (Number.isFinite(a) ? a : Infinity) - (Number.isFinite(b) ? b : Infinity);
      }),
    },
    mergedCount,
    officeRows,
  };
}

module.exports = async function handler(req, res) {
  const name = String((req.query && req.query.feed) || '').trim();
  const feed = FEEDS[name];
  if (!feed) {
    return send(res, 404, { error: 'unknown feed', feed: name, allowed: Object.keys(FEEDS) }, {});
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 8000);
  try {
    if (name === 'office') {
      const { payload, source } = await officeResponse();
      return sendFeed(res, name, payload, Date.now(), source);
    }
    const url = new URL(feed.url);
    // Raw GitHub can serve a stale branch URL despite no-cache request headers.
    // Scope this change to the bedroom and bypass the upstream CDN cache key.
    if (name === 'bedroom' || name === 'history') url.searchParams.set('_fresh', String(Date.now()));
    if (name === 'history') {
      const [archiveResponse, office] = await Promise.all([
        fetch(url.toString(), {
          cache: 'no-store', signal: controller.signal,
          headers: { 'User-Agent': 'dadlan-inkbird-proxy', 'Cache-Control': 'no-cache' },
        }).catch(() => null),
        combinedOffice(),
      ]);
      if (!archiveResponse?.ok && office?.hours?.length)
        return sendFeed(res, name, mergeHistory({hours: []}, office, Date.now()).payload, Date.now(), office.transport || 'imac');
      if (!archiveResponse?.ok) throw new Error('archive unavailable');
      let archive;
      try {
        archive = await archiveResponse.json();
      } catch (_) {
        throw new Error('upstream returned non-JSON');
      }
      const now = Date.now();
      const { payload, officeRows } = mergeHistory(archive, office, now);
      const source = officeRows > 0
        ? 'archive+imac' : 'archive';
      return sendFeed(res, name, payload, now, source);
    }
    const upstream = await fetch(url.toString(), {
      cache: 'no-store',
      signal: controller.signal,
      headers: { 'User-Agent': 'dadlan-inkbird-proxy', 'Cache-Control': 'no-cache' },
    });
    if (!upstream.ok) throw new Error('upstream ' + upstream.status);
    const text = await upstream.text();
    let payload;
    try {
      payload = JSON.parse(text);
    } catch (error) {
      throw new Error('upstream returned non-JSON');
    }
    const now = Date.now();
    const missingHours = rows => Array.isArray(rows) && rows.some((row, i) =>
      i > 0 && Date.parse(row.hour_utc) - Date.parse(rows[i-1].hour_utc) > 3600000);
    if (name === 'bedroom' && (freshness(payload, feed, now).stale || missingHours(payload.hours))) {
      // Independent GitHub contents endpoint, used also check for backfills with unchanged latest time.
      // Keep the genuine source time; never manufacture a new measurement.
      try {
        const fallback = await fetch('https://api.github.com/repos/Parris-Tech-Services/DadlanControlCentre/contents/inkbird-bedroom/feed.json?ref=data&_fresh=' + now, {
          cache: 'no-store', signal: controller.signal,
          headers: { 'User-Agent': 'dadlan-inkbird-proxy', 'Accept': 'application/vnd.github.raw+json', 'Cache-Control': 'no-cache' },
        });
        if (fallback.ok) {
          const candidateText = await fallback.text();
          const candidate = JSON.parse(candidateText);
          const candidateAt = Date.parse(candidate?.latest?.observed_at_utc);
          const originalAt = Date.parse(payload?.latest?.observed_at_utc);
          if (candidate.room === "Kids' bedroom" && Number.isFinite(candidateAt) && (!Number.isFinite(originalAt) || candidateAt > originalAt ||
              (candidateAt === originalAt && Array.isArray(candidate.hours) &&
               candidate.hours.length > (payload.hours?.length || 0) && !missingHours(candidate.hours)))) {
            payload = candidate;
          }
        }
      } catch (_) { /* retain the honestly stale original observation */ }
    }
    return sendFeed(res, name, payload, now);
  } catch (error) {
    // Never fall back to a cached copy: an explicit failure beats stale data pretending
    // to be live.
    return send(res, 503, {
      error: 'sensor feed unavailable',
      feed: name,
      detail: String(error && error.message ? error.message : error).slice(0, 120),
      checked_at_utc: new Date().toISOString(),
    }, { 'X-Sensor-Feed': name, 'X-Sensor-Stale': '1' });
  } finally {
    clearTimeout(timer);
  }
};

module.exports.__test = { freshness, newestTimestamp, mergeHistory, FEEDS, NO_STORE };
