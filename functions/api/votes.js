// GET /api/votes -> {"v": {"<deal id>": [yes, no, "YYYY-MM-DD" of the latest yes or null]}}
// Counts people, not taps: each device's latest vote on a deal in the last 30 days.

const HEADERS = {
  'Content-Type': 'application/json; charset=utf-8',
  'X-Content-Type-Options': 'nosniff',
};

function json(body, status = 200, extra = {}) {
  return new Response(JSON.stringify(body), { status, headers: { ...HEADERS, ...extra } });
}

// Date in Hong Kong time (UTC+8), as YYYY-MM-DD.
function hkDay(offsetDays = 0, now = Date.now()) {
  return new Date(now + 8 * 3600e3 + offsetDays * 86400e3).toISOString().slice(0, 10);
}

export async function onRequestGet({ env }) {
  if (!env.DB) return json({ ok: false }, 503);
  const { results } = await env.DB.prepare(
    // In SQLite, v here comes from the same row as MAX(day): the device's latest vote.
    'SELECT id, SUM(v = 1) AS yes, SUM(v = -1) AS no, ' +
    'MAX(CASE WHEN v = 1 THEN day END) AS last_yes ' +
    'FROM (SELECT id, voter, v, MAX(day) AS day FROM votes WHERE day >= ? GROUP BY id, voter) ' +
    'GROUP BY id'
  ).bind(hkDay(-29)).all();
  const v = {};
  for (const r of results || []) v[r.id] = [r.yes || 0, r.no || 0, r.last_yes || null];
  return json({ v }, 200, { 'Cache-Control': 'public, max-age=300' });
}

export function onRequest() {
  return json({ ok: false }, 405, { Allow: 'GET' });
}
