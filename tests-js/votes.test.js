import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { onRequestPost, onRequest as voteOther, _resetIdsCache } from '../functions/api/vote.js';
import { onRequestGet } from '../functions/api/votes.js';
import { FakeD1, fakeAssets } from './fakes.js';

const SITE = 'https://jeuksou.pages.dev';
const IDS = ['foodpanda:PANDA50', 'keeta:NEW|NEW2', 'uber:首程半價'];
const hkDay = (off = 0) => new Date(Date.now() + 8 * 3600e3 + off * 86400e3).toISOString().slice(0, 10);

let env;
beforeEach(() => {
  _resetIdsCache();
  env = { DB: new FakeD1(), ASSETS: fakeAssets(IDS), VOTE_SALT: 'test-secret' };
});

function post(body, { ip = '1.2.3.4', headers = {}, raw } = {}) {
  const request = new Request(SITE + '/api/vote', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'CF-Connecting-IP': ip, Origin: SITE, ...headers },
    body: raw !== undefined ? raw : JSON.stringify(body),
  });
  return onRequestPost({ request, env });
}
const get = () => onRequestGet({ request: new Request(SITE + '/api/votes'), env });

function assertJson(res) {
  assert.match(res.headers.get('Content-Type'), /^application\/json/);
  assert.equal(res.headers.get('X-Content-Type-Options'), 'nosniff');
  assert.equal(res.headers.get('Access-Control-Allow-Origin'), null);
}

test('a yes vote is stored and answered with ok', async () => {
  const res = await post({ id: IDS[0], v: 'yes' });
  assert.equal(res.status, 200);
  assertJson(res);
  assert.deepEqual(await res.json(), { ok: true });
  assert.equal(env.DB.rows.length, 1);
  const row = env.DB.rows[0];
  assert.deepEqual([row.id, row.day, row.v], [IDS[0], hkDay(), 1]);
  assert.match(row.voter, /^[0-9a-f]{16}$/);
  assert.ok(!JSON.stringify(row).includes('1.2.3.4'), 'no IP stored');
});

test('unknown id is rejected', async () => {
  const res = await post({ id: 'foodpanda:NOT-A-REAL-CODE', v: 'yes' });
  assert.equal(res.status, 400);
  assertJson(res);
  assert.deepEqual(await res.json(), { ok: false });
  assert.equal(env.DB.rows.length, 0);
});

test('id that is not a string is rejected', async () => {
  assert.equal((await post({ id: 42, v: 'yes' })).status, 400);
  assert.equal((await post({ v: 'yes' })).status, 400);
  assert.equal(env.DB.rows.length, 0);
});

test('bad v is rejected', async () => {
  for (const v of ['maybe', 1, null, undefined, 'YES']) {
    assert.equal((await post({ id: IDS[0], v })).status, 400);
  }
  assert.equal(env.DB.rows.length, 0);
});

test('cross-origin is rejected, no Origin header is allowed', async () => {
  const bad = await post({ id: IDS[0], v: 'yes' }, { headers: { Origin: 'https://evil.example' } });
  assert.equal(bad.status, 403);
  assertJson(bad);
  assert.equal((await post({ id: IDS[0], v: 'yes' }, { headers: { Origin: 'null' } })).status, 403);
  assert.equal(env.DB.rows.length, 0);

  const request = new Request(SITE + '/api/vote', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'CF-Connecting-IP': '1.2.3.4' },
    body: JSON.stringify({ id: IDS[0], v: 'yes' }),
  });
  assert.equal((await onRequestPost({ request, env })).status, 200);
});

test('body must be small JSON', async () => {
  assert.equal((await post(null, { raw: 'not json' })).status, 400);
  assert.equal((await post(null, { raw: '"a string"' })).status, 400);
  assert.equal((await post({ id: IDS[0], v: 'yes' }, { headers: { 'Content-Type': 'text/plain' } })).status, 415);
  const big = JSON.stringify({ id: IDS[0], v: 'yes', pad: 'x'.repeat(2000) });
  assert.equal((await post(null, { raw: big })).status, 413);
  assert.equal(env.DB.rows.length, 0);
});

test('second vote the same day replaces the first', async () => {
  await post({ id: IDS[0], v: 'yes' });
  await post({ id: IDS[0], v: 'no' });
  assert.equal(env.DB.rows.length, 1);
  assert.equal(env.DB.rows[0].v, -1);
  assert.deepEqual((await (await get()).json()).v[IDS[0]], [0, 1, null]);
});

test('clear removes the vote', async () => {
  await post({ id: IDS[0], v: 'yes' });
  await post({ id: IDS[1], v: 'yes' });
  const res = await post({ id: IDS[0], v: 'clear' });
  assert.deepEqual(await res.json(), { ok: true });
  assert.deepEqual(env.DB.rows.map((r) => r.id), [IDS[1]]);
  assert.equal((await post({ id: IDS[0], v: 'clear' })).status, 200); // clearing nothing is fine
});

test('the same device on two days is one vote: the latest', async () => {
  await post({ id: IDS[0], v: 'yes' });
  env.DB.rows[0].day = hkDay(-1);                    // as if that tap was yesterday
  await post({ id: IDS[0], v: 'yes' });
  assert.deepEqual((await (await get()).json()).v[IDS[0]], [1, 0, hkDay()]);
  assert.equal(env.DB.rows.length, 1);
  env.DB.rows[0].day = hkDay(-1);
  await post({ id: IDS[0], v: 'no' });
  assert.deepEqual((await (await get()).json()).v[IDS[0]], [0, 1, null]);
});

test('clear on a later day removes the earlier vote', async () => {
  await post({ id: IDS[0], v: 'yes' });
  env.DB.rows[0].day = hkDay(-2);
  await post({ id: IDS[0], v: 'clear' });
  assert.equal(env.DB.rows.length, 0);
});

test('addresses in one IPv6 /64 are one device', async () => {
  await post({ id: IDS[0], v: 'no' }, { ip: '2001:db8:1:2:aaaa::1' });
  await post({ id: IDS[0], v: 'no' }, { ip: '2001:db8:1:2::beef' });
  await post({ id: IDS[0], v: 'no' }, { ip: '2001:db8:1:3::beef' });
  assert.deepEqual((await (await get()).json()).v[IDS[0]], [0, 2, null]);
});

test('old rows from one voter on several days count once', async () => {
  env.DB.rows.push(
    { id: 'a:1', day: hkDay(-3), voter: 'v1', v: -1 },
    { id: 'a:1', day: hkDay(-2), voter: 'v1', v: -1 },
    { id: 'a:1', day: hkDay(-1), voter: 'v1', v: 1 },
  );
  assert.deepEqual((await (await get()).json()).v['a:1'], [1, 0, hkDay(-1)]);
});

test('no secret salt means no votes are taken, and the voter value depends on it', async () => {
  delete env.VOTE_SALT;
  const res = await post({ id: IDS[0], v: 'yes' });
  assert.equal(res.status, 503);
  assert.equal(env.DB.rows.length, 0);
  env.VOTE_SALT = 'one';
  await post({ id: IDS[0], v: 'yes' });
  env.VOTE_SALT = 'two';
  await post({ id: IDS[0], v: 'yes' });
  assert.equal(new Set(env.DB.rows.map((r) => r.voter)).size, 2);
});

test('different devices count separately', async () => {
  await post({ id: IDS[0], v: 'yes' }, { ip: '1.1.1.1' });
  await post({ id: IDS[0], v: 'yes' }, { ip: '2.2.2.2' });
  await post({ id: IDS[0], v: 'no' }, { ip: '3.3.3.3' });
  assert.deepEqual((await (await get()).json()).v[IDS[0]], [2, 1, hkDay()]);
});

test('rate limit: 30 votes per device per day', async () => {
  const many = Array.from({ length: 31 }, (_, i) => 'shop:CODE' + i);
  env.ASSETS = fakeAssets(many);
  for (let i = 0; i < 30; i++) {
    assert.equal((await post({ id: many[i], v: 'yes' })).status, 200);
  }
  const res = await post({ id: many[30], v: 'yes' });
  assert.equal(res.status, 429);
  assertJson(res);
  assert.equal(env.DB.rows.length, 30);
  // changing or clearing an existing vote still works, and so does another device
  assert.equal((await post({ id: many[0], v: 'no' })).status, 200);
  assert.equal((await post({ id: many[30], v: 'yes' }, { ip: '9.9.9.9' })).status, 200);
  assert.equal((await post({ id: many[1], v: 'clear' })).status, 200);
  assert.equal((await post({ id: many[30], v: 'yes' })).status, 200);
});

test('ids.json is fetched once and cached', async () => {
  await post({ id: IDS[0], v: 'yes' });
  await post({ id: IDS[1], v: 'no' });
  await post({ id: 'nope', v: 'yes' });
  assert.equal(env.ASSETS.calls, 1);
});

test('GET shape, cache header, and the 30 day window', async () => {
  env.DB.rows.push(
    { id: 'a:1', day: hkDay(-3), voter: 'v1', v: 1 },
    { id: 'a:1', day: hkDay(-1), voter: 'v2', v: 1 },
    { id: 'a:1', day: hkDay(), voter: 'v3', v: -1 },
    { id: 'b:2', day: hkDay(-29), voter: 'v1', v: -1 },
    { id: 'c:3', day: hkDay(-30), voter: 'v1', v: 1 }, // too old
  );
  const res = await get();
  assert.equal(res.status, 200);
  assertJson(res);
  assert.equal(res.headers.get('Cache-Control'), 'public, max-age=300');
  assert.deepEqual(await res.json(), {
    v: { 'a:1': [2, 1, hkDay(-1)], 'b:2': [0, 1, null] },
  });
});

test('GET with no votes gives an empty map', async () => {
  assert.deepEqual(await (await get()).json(), { v: {} });
});

test('missing DB gives 503', async () => {
  env = { ASSETS: fakeAssets(IDS), VOTE_SALT: 'test-secret' };
  for (const res of [await post({ id: IDS[0], v: 'yes' }), await get()]) {
    assert.equal(res.status, 503);
    assertJson(res);
    assert.deepEqual(await res.json(), { ok: false });
  }
});

test('other methods get 405', async () => {
  const res = voteOther();
  assert.equal(res.status, 405);
  assertJson(res);
});
