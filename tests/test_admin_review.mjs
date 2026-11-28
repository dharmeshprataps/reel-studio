import test from 'node:test';
import assert from 'node:assert/strict';
import { setImmediate as tick } from 'node:timers/promises';
import { parseRoute, requestJSON, saveReviewStatus, createReviewLoader } from '../clip_pipeline/admin/admin.js';

const deferred = () => {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
};
const response = (data, status = 200) => new Response(JSON.stringify(data), {
  status, headers: { 'Content-Type': 'application/json' },
});
const consume = promise => Promise.resolve(promise).catch(() => {});

test('review routes survive direct links while normal workspace views retain their identity', () => {
  assert.deepEqual(parseRoute('#review/113'), { view: 'review', reelId: 113 });
  assert.deepEqual(parseRoute('#review/1'), { view: 'review', reelId: 1 });
  for (const view of ['overview', 'reels', 'sources', 'links']) {
    assert.deepEqual(parseRoute('#' + view), { view });
  }
});

test('malformed review IDs do not become active source/media requests', () => {
  for (const hash of ['', '#unknown', '#review', '#review/', '#review/0', '#review/-1',
    '#review/NaN', '#review/1.5', '#review/113extra', '#review/113/extra', '#review/Infinity']) {
    assert.deepEqual(parseRoute(hash), { view: 'overview' }, hash);
  }
});

test('JSON requests forward structured mutations and return the response object', async () => {
  let call;
  const result = await requestJSON('/api/reels/113', {
    method: 'PATCH', body: { status: 'reviewed' },
    fetcher: async (path, options) => { call = { path, options }; return response({ id: 113, status: 'reviewed' }); },
  });
  assert.deepEqual(result, { id: 113, status: 'reviewed' });
  assert.equal(call.path, '/api/reels/113');
  assert.equal(call.options.method, 'PATCH');
  assert.deepEqual(JSON.parse(call.options.body), { status: 'reviewed' });
  assert.equal(new Headers(call.options.headers).get('Content-Type'), 'application/json');
  assert.ok(call.options.signal instanceof AbortSignal);
});

test('review saves use a POST route with the exact displayed render version', async () => {
  let call;
  const result = await saveReviewStatus(131, 'approved', 192, {
    fetcher: async (path, options) => {
      call = { path, options };
      return response({ id: 131, status: 'approved', version_id: 192 });
    },
  });
  assert.equal(call.path, '/api/reels/131/review');
  assert.equal(call.options.method, 'POST');
  assert.deepEqual(JSON.parse(call.options.body), { status: 'approved', version_id: 192 });
  assert.equal(result.version_id, 192);
});

test('review saves fail before fetching when the current render identity is unavailable', () => {
  let calls = 0;
  const options = { fetcher: () => { calls++; } };
  for (const [reelId, versionId] of [[131, undefined], [null, 192], [131, 0], ['131', 192]]) {
    assert.throws(() => saveReviewStatus(reelId, 'approved', versionId, options), /current Reel/);
  }
  assert.equal(calls, 0);
});

test('non-JSON responses report safe method and HTTP status without leaking content or retrying', async () => {
  for (const status of [200, 405, 502]) {
    let calls = 0;
    await assert.rejects(saveReviewStatus(131, 'approved', 192, {
      fetcher: async () => {
        calls++;
        return new Response(status === 200 ? '' : '<html>private-provider-token secret@example.com</html>', {
          status, headers: { 'Content-Type': 'text/html; private-provider-token' },
        });
      },
    }), error => {
      assert.match(error.message, /POST/);
      assert.match(error.message, new RegExp('HTTP ' + status));
      assert.match(error.message, /expected JSON/);
      assert.match(error.message, /Check the current status before retrying/);
      assert.doesNotMatch(error.message, /private-provider-token|secret@example|<html>/);
      return true;
    });
    assert.equal(calls, 1);
  }
});

test('HTTP failures preserve actionable server error text', async () => {
  await assert.rejects(
    requestJSON('/api/reels/999', { fetcher: async () => response({ error: 'Reel not found' }, 404) }),
    /Reel not found/,
  );
  await assert.rejects(
    requestJSON('/api/reels/113', { fetcher: async () => new Response('<html>bad gateway</html>', { status: 502 }) }),
    /readable|JSON|response|gateway/i,
  );
});

test('a stalled request becomes a useful timeout rather than an endless loading view', async () => {
  let signal;
  await assert.rejects(requestJSON('/api/reels/113', {
    timeoutMs: 12,
    fetcher: async (_path, options) => {
      signal = options.signal;
      return new Promise((_resolve, reject) => {
        signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true });
      });
    },
  }), /timed out|timeout|too long/i);
  assert.equal(signal.aborted, true);
});

test('external cancellation remains AbortError and is not mislabeled as a timeout', async () => {
  const controller = new AbortController();
  const pending = requestJSON('/api/reels/113', {
    signal: controller.signal, timeoutMs: 1000,
    fetcher: async (_path, options) => new Promise((_resolve, reject) => {
      options.signal.addEventListener('abort', () => reject(new DOMException('Navigation cancelled', 'AbortError')), { once: true });
    }),
  });
  controller.abort();
  await assert.rejects(pending, error => error.name === 'AbortError');
});

test('a signal cancelled before the request begins is still respected', async () => {
  const controller = new AbortController();
  controller.abort();
  await assert.rejects(requestJSON('/api/reels/113', {
    signal: controller.signal, timeoutMs: 15,
    fetcher: async (_path, options) => {
      if (options.signal.aborted) throw new DOMException('Already cancelled', 'AbortError');
      return new Promise((_resolve, reject) => options.signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true }));
    },
  }), error => error.name === 'AbortError');
});

test('review loading shell is announced immediately before data fetching begins', async () => {
  const events = [], job = deferred();
  const loader = createReviewLoader({
    fetchRecord: (id, { signal }) => { events.push(['fetch', id, signal.aborted]); return job.promise; },
    onLoading: id => events.push(['loading', id]),
    onRecord: record => events.push(['record', record.id]),
    onError: (error, id) => events.push(['error', id, error.message]),
  });
  const pending = consume(loader.load(113));
  assert.deepEqual(events, [['loading', 113], ['fetch', 113, false]]);
  job.resolve({ id: 113, question: 'A complete answer?' });
  await pending; await tick();
  assert.deepEqual(events.at(-1), ['record', 113]);
});

test('selecting another Reel aborts the previous fetch and prevents stale rendering', async () => {
  const requests = [], rendered = [], errors = [];
  const loader = createReviewLoader({
    fetchRecord: (id, { signal }) => { const job = deferred(); requests.push({ id, signal, job }); return job.promise; },
    onLoading: () => {}, onRecord: record => rendered.push(record.id),
    onError: (error, id) => errors.push([id, error.message]),
  });
  const first = consume(loader.load(113));
  const second = consume(loader.load(120));
  assert.equal(requests[0].signal.aborted, true);
  assert.equal(requests[1].signal.aborted, false);
  requests[1].job.resolve({ id: 120 });
  await second; await tick();
  requests[0].job.resolve({ id: 113 });
  await first; await tick();
  assert.deepEqual(rendered, [120]);
  assert.deepEqual(errors, []);
});

test('cancelled or superseded request failures cannot overwrite the active view', async () => {
  const requests = [], rendered = [], errors = [];
  const loader = createReviewLoader({
    fetchRecord: (id, { signal }) => { const job = deferred(); requests.push({ id, signal, job }); return job.promise; },
    onLoading: () => {}, onRecord: record => rendered.push(record.id),
    onError: (error, id) => errors.push([id, error.message]),
  });
  const first = consume(loader.load(113));
  const second = consume(loader.load(120));
  requests[0].job.reject(new Error('Old request failed late'));
  await first; await tick();
  requests[1].job.resolve({ id: 120 });
  await second; await tick();
  const third = consume(loader.load(130));
  loader.cancel();
  assert.equal(requests[2].signal.aborted, true);
  requests[2].job.reject(new DOMException('Cancelled', 'AbortError'));
  await third; await tick();
  assert.deepEqual(rendered, [120]);
  assert.deepEqual(errors, []);
  const reopened = consume(loader.load(130));
  assert.equal(requests[3].signal.aborted, false);
  requests[3].job.resolve({ id: 130 });
  await reopened; await tick();
  assert.deepEqual(rendered, [120, 130]);
  assert.deepEqual(errors, []);
});

test('an active failure renders an error and retrying the same Reel can succeed', async () => {
  const events = []; let attempts = 0;
  const loader = createReviewLoader({
    fetchRecord: async id => { attempts++; if (attempts === 1) throw new Error('Temporary connection failure'); return { id, question: 'Recovered answer' }; },
    onLoading: id => events.push(['loading', id]),
    onRecord: record => events.push(['record', record.id]),
    onError: (error, id) => events.push(['error', id, error.message]),
  });
  await consume(loader.load(113)); await tick();
  assert.deepEqual(events.at(-1), ['error', 113, 'Temporary connection failure']);
  await consume(loader.load(113)); await tick();
  assert.deepEqual(events.at(-1), ['record', 113]);
  assert.equal(attempts, 2);
});

test('record IDs are normalized for comparison and mismatched records are rejected', async () => {
  const records = [], errors = [];
  const loader = createReviewLoader({
    fetchRecord: async id => ({ id: id === 113 ? '113' : 999 }),
    onLoading: () => {}, onRecord: record => records.push(record),
    onError: (error, id) => errors.push({ id, message: error.message }),
  });
  await consume(loader.load(113)); await tick();
  assert.equal(records.length, 1);
  assert.equal(Number(records[0].id), 113);
  await consume(loader.load(120)); await tick();
  assert.equal(records.length, 1);
  assert.equal(errors.length, 1);
  assert.equal(errors[0].id, 120);
  assert.match(errors[0].message, /match|different|wrong|unexpected|invalid/i);
});
