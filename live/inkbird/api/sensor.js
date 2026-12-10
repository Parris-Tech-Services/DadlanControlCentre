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
  const observed = feed === FEEDS.bedroom
    ? Date.parse(payload && payload.latest && payload.latest.observed_at_utc)
    : newestTimestamp(payload);
  if (!Number.isFinite(observed)) return { ageSeconds: null, stale: true, reason: 'no usable timestamp' };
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

module.exports = async function handler(req, res) {
  const name = String((req.query && req.query.feed) || '').trim();
  const feed = FEEDS[name];
  if (!feed) {
    return send(res, 404, { error: 'unknown feed', feed: name, allowed: Object.keys(FEEDS) }, {});
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 8000);
  try {
    const url = new URL(feed.url);
    // Raw GitHub can serve a stale branch URL despite no-cache request headers.
    // Scope this change to the bedroom and bypass the upstream CDN cache key.
    if (name === 'bedroom') url.searchParams.set('_fresh', String(Date.now()));
    const upstream = await fetch(url.toString(), {
      cache: 'no-store',
      signal: controller.signal,
      headers: { 'User-Agent': 'dadlan-inkbird-proxy', 'Cache-Control': 'no-cache' },
    });
    if (!upstream.ok) throw new Error('upstream ' + upstream.status);
    let text = await upstream.text();
    let payload;
    try {
      payload = JSON.parse(text);
    } catch (error) {
      throw new Error('upstream returned non-JSON');
    }
    const now = Date.now();
    if (name === 'bedroom' && freshness(payload, feed, now).stale) {
      // Independent GitHub contents endpoint, used only when the raw response is stale.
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
          if (candidate.room === "Kids' bedroom" && Number.isFinite(candidateAt) && (!Number.isFinite(originalAt) || candidateAt > originalAt)) {
            text = candidateText; payload = candidate;
          }
        }
      } catch (_) { /* retain the honestly stale original observation */ }
    }
    const { ageSeconds, stale, reason } = freshness(payload, feed, now);
    return send(res, 200, text, {
      'X-Sensor-Feed': name,
      'X-Sensor-Age-Seconds': ageSeconds === null ? 'unknown' : String(ageSeconds),
      'X-Sensor-Stale': stale ? '1' : '0',
      'X-Sensor-Stale-Reason': reason,
      'X-Sensor-Fetched-At': new Date(now).toISOString(),
    });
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

module.exports.__test = { freshness, newestTimestamp, FEEDS, NO_STORE };
