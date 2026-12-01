// Tiny in-memory stand-ins for Cloudflare D1 and the Pages ASSETS binding.
// The fake D1 recognises only the statements the vote functions use.

export class FakeD1 {
  constructor() { this.rows = []; } // {id, day, voter, v}

  prepare(sql) {
    const db = this;
    const s = sql.replace(/\s+/g, ' ').trim();
    const stmt = {
      args: [],
      bind(...args) { stmt.args = args; return stmt; },
      async run() { db.exec(s, stmt.args); return { success: true }; },
      async all() { return { results: db.exec(s, stmt.args), success: true }; },
      async first() { return db.exec(s, stmt.args)[0] ?? null; },
    };
    return stmt;
  }

  exec(s, a) {
    const same = (r, id, day, voter) => r.id === id && r.day === day && r.voter === voter;
    if (s === 'DELETE FROM votes WHERE id = ? AND voter = ?') {
      this.rows = this.rows.filter((r) => !(r.id === a[0] && r.voter === a[1]));
      return [];
    }
    if (s === 'DELETE FROM votes WHERE id = ? AND voter = ? AND day < ?') {
      this.rows = this.rows.filter((r) => !(r.id === a[0] && r.voter === a[1] && r.day < a[2]));
      return [];
    }
    if (s.startsWith('SELECT v FROM votes WHERE id = ? AND day = ? AND voter = ?')) {
      return this.rows.filter((r) => same(r, a[0], a[1], a[2])).map((r) => ({ v: r.v }));
    }
    if (s.startsWith('SELECT COUNT(*) AS n FROM votes WHERE voter = ? AND day = ?')) {
      return [{ n: this.rows.filter((r) => r.voter === a[0] && r.day === a[1]).length }];
    }
    if (s.startsWith('INSERT INTO votes')) {
      const [id, day, voter, v] = a;
      const old = this.rows.find((r) => same(r, id, day, voter));
      if (old) old.v = v; else this.rows.push({ id, day, voter, v });
      return [];
    }
    if (s.startsWith('SELECT id, SUM(v = 1)')) {
      if (!s.includes('FROM (SELECT id, voter, v, MAX(day) AS day FROM votes WHERE day >= ? GROUP BY id, voter) GROUP BY id')) {
        throw new Error('FakeD1 does not know this SQL: ' + s);
      }
      const latest = new Map();                     // each voter's newest row per deal
      for (const r of this.rows) {
        if (r.day < a[0]) continue;
        const k = r.id + '\n' + r.voter, old = latest.get(k);
        if (!old || r.day > old.day) latest.set(k, r);
      }
      const out = new Map();
      for (const r of latest.values()) {
        const o = out.get(r.id) || { id: r.id, yes: 0, no: 0, last_yes: null };
        if (r.v === 1) { o.yes++; if (!o.last_yes || r.day > o.last_yes) o.last_yes = r.day; }
        if (r.v === -1) o.no++;
        out.set(r.id, o);
      }
      return [...out.values()];
    }
    throw new Error('FakeD1 does not know this SQL: ' + s);
  }
}

export function fakeAssets(ids) {
  const assets = {
    calls: 0,
    async fetch(url) {
      assets.calls++;
      if (new URL(url).pathname !== '/ids.json') return new Response('not found', { status: 404 });
      return new Response(JSON.stringify(ids), { headers: { 'Content-Type': 'application/json' } });
    },
  };
  return assets;
}
