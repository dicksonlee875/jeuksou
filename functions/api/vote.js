// POST /api/vote with JSON {"id": "<deal id>", "v": "yes" | "no" | "clear"} -> {"ok": true}
// One vote per deal per device per day. Nothing typed by a person is ever stored:
// the id must be one of the site's own deal ids, and v is stored as 1 or -1.

const SALT = 'jeuksou-votes-v1';
const MAX_BODY = 1024;          // bytes
const MAX_VOTES_PER_DAY = 30;   // per device
const IDS_TTL = 5 * 60 * 1000;  // how long the list of deal ids is remembered

const HEADERS = {
  'Content-Type': 'application/json; charset=utf-8',
  'X-Content-Type-Options': 'nosniff',
  'Cache-Control': 'no-store',
};

function json(body, status = 200, extra = {}) {
  return new Response(JSON.stringify(body), { status, headers: { ...HEADERS, ...extra } });
}
const fail = (status) => json({ ok: false }, status);

// Date in Hong Kong time (UTC+8), as YYYY-MM-DD.
function hkDay(now = Date.now()) {
  return new Date(now + 8 * 3600e3).toISOString().slice(0, 10);
}

async function voterHash(ip, day) {
  const bytes = new TextEncoder().encode(ip + '|' + day + '|' + SALT);
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
  return [...digest].map((b) => b.toString(16).padStart(2, '0')).join('').slice(0, 16);
}

let idsCache = { at: 0, ids: null };

async function knownIds(env, request) {
  if (idsCache.ids && Date.now() - idsCache.at < IDS_TTL) return idsCache.ids;
  try {
    const res = await env.ASSETS.fetch(new URL('/ids.json', request.url));
    if (!res.ok) throw new Error('ids.json ' + res.status);
    const list = await res.json();
    if (!Array.isArray(list)) throw new Error('ids.json is not a list');
    idsCache = { at: Date.now(), ids: new Set(list) };
  } catch (e) {
    if (!idsCache.ids) return null;   // nothing to fall back on
  }
  return idsCache.ids;                // fresh, or the last good copy
}

export function _resetIdsCache() { idsCache = { at: 0, ids: null }; } // for tests

export async function onRequestPost({ request, env }) {
  if (!env.DB) return fail(503);

  // Same-origin only.
  const origin = request.headers.get('Origin');
  if (origin) {
    let host = null;
    try { host = new URL(origin).host; } catch (e) { /* "null" or junk */ }
    if (host !== new URL(request.url).host) return fail(403);
  }

  // Small JSON bodies only.
  const type = (request.headers.get('Content-Type') || '').split(';')[0].trim().toLowerCase();
  if (type !== 'application/json') return fail(415);
  if (Number(request.headers.get('Content-Length')) > MAX_BODY) return fail(413);
  const raw = await request.arrayBuffer();
  if (raw.byteLength > MAX_BODY) return fail(413);
  let body;
  try { body = JSON.parse(new TextDecoder().decode(raw)); } catch (e) { return fail(400); }
  if (!body || typeof body !== 'object') return fail(400);

  const { id, v } = body;
  if (typeof id !== 'string' || !['yes', 'no', 'clear'].includes(v)) return fail(400);
  const ids = await knownIds(env, request);
  if (!ids) return fail(503);
  if (!ids.has(id)) return fail(400);

  const day = hkDay();
  const voter = await voterHash(request.headers.get('CF-Connecting-IP') || '', day);

  if (v === 'clear') {
    await env.DB.prepare('DELETE FROM votes WHERE id = ? AND day = ? AND voter = ?')
      .bind(id, day, voter).run();
    return json({ ok: true });
  }

  // Changing today's vote on the same deal is always allowed; new ones are capped.
  const existing = await env.DB.prepare('SELECT v FROM votes WHERE id = ? AND day = ? AND voter = ?')
    .bind(id, day, voter).first();
  if (!existing) {
    const row = await env.DB.prepare('SELECT COUNT(*) AS n FROM votes WHERE voter = ? AND day = ?')
      .bind(voter, day).first();
    if ((row ? row.n : 0) >= MAX_VOTES_PER_DAY) return fail(429);
  }

  await env.DB.prepare(
    'INSERT INTO votes (id, day, voter, v) VALUES (?, ?, ?, ?) ' +
    'ON CONFLICT (id, day, voter) DO UPDATE SET v = excluded.v'
  ).bind(id, day, voter, v === 'yes' ? 1 : -1).run();
  return json({ ok: true });
}

export function onRequest() {
  return json({ ok: false }, 405, { Allow: 'POST' });
}
