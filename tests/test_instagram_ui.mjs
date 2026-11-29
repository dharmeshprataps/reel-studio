import test from 'node:test';
import assert from 'node:assert/strict';
import { parseRoute, instagramAuthURL, normalizeInstagramSchedule, instagramViewHTML, createInstagramLoader } from '../clip_pipeline/admin/admin.js';

const status = (extra = {}) => ({
  configured: false, connected: false, expected_username: 'indianrightwing_geopolitics',
  oauth: { app_id: '', redirect_uri: 'https://localhost:8879/instagram/callback', graph_version: 'v27.0' },
  schedule: { enabled: false, time_zone: 'Asia/Kolkata', slots: ['09:00', '12:00', '15:00', '18:00', '21:00'], ranking_mode: 'editorial_then_performance' },
  summary: { eligible_reels: 0, blocked_reels: 130, queued: 0, published: 0, failed: 0 },
  ranked_reels: [], queue: [], worker: { running: false }, ...extra,
});
const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no; }); return { promise, resolve, reject }; };

test('Instagram is a direct workspace route and does not change Reel deep links', () => {
  assert.deepEqual(parseRoute('#instagram'), { view: 'instagram' });
  assert.deepEqual(parseRoute('#review/113'), { view: 'review', reelId: 113 });
  assert.deepEqual(parseRoute('#instagram/anything'), { view: 'overview' });
});

test('authorization navigation accepts only official HTTPS OAuth destinations', () => {
  assert.equal(instagramAuthURL('https://www.facebook.com/v27.0/dialog/oauth?client_id=123&state=opaque'), 'https://www.facebook.com/v27.0/dialog/oauth?client_id=123&state=opaque');
  assert.equal(instagramAuthURL('https://www.instagram.com/oauth/authorize?client_id=123'), 'https://www.instagram.com/oauth/authorize?client_id=123');
  for (const url of ['javascript:alert(1)', 'http://www.facebook.com/v27.0/dialog/oauth',
    'https://www.facebook.com.evil.example/v27.0/dialog/oauth', 'https://instagram.com.evil.example/oauth/authorize',
    'https://user:secret@www.facebook.com/v27.0/dialog/oauth', 'https://www.facebook.com:8443/v27.0/dialog/oauth',
    'https://www.facebook.com/login', 'https://www.instagram.com/accounts/login/', 'https://example.com/oauth/authorize']) {
    assert.equal(instagramAuthURL(url), null, url);
  }
});

test('five daily slots are normalized in local-time order without mutating input', () => {
  const slots = ['21:00', '09:00', '18:00', '15:00', '12:00'];
  const result = normalizeInstagramSchedule({ enabled: true, slots });
  assert.deepEqual(result, { enabled: true, time_zone: 'Asia/Kolkata', slots: ['09:00', '12:00', '15:00', '18:00', '21:00'], ranking_mode: 'editorial_then_performance' });
  assert.equal(slots[0], '21:00');
  assert.deepEqual(normalizeInstagramSchedule({ slots: '09:00, 12:00,15:00,18:00,21:00' }).slots, result.slots);
});

test('invalid daily limits, duplicate times, time zones and ranking switches cannot be submitted', () => {
  for (const slots of [[], ['09:00'], ['09:00', '12:00', '15:00', '18:00', '18:00'], ['09:00', '12:00', '15:00', '18:00', '24:00'], ['9:00', '12:00', '15:00', '18:00', '21:00'], ['09:00', '12:00', '15:00', '18:00', '21:00', '22:00']]) {
    assert.throws(() => normalizeInstagramSchedule({ slots }), /five different times/);
  }
  const slots = ['09:00', '12:00', '15:00', '18:00', '21:00'];
  assert.throws(() => normalizeInstagramSchedule({ slots, time_zone: 'Invalid/Zone' }), /time zone/);
  assert.throws(() => normalizeInstagramSchedule({ slots, enabled: 'yes' }), /switch/);
  assert.throws(() => normalizeInstagramSchedule({ slots, ranking_mode: 'random' }), /ranking mode/);
});

test('unconfigured view shows a Meta setup form and a disabled connection instead of collecting an account password', () => {
  const html = instagramViewHTML(status());
  assert.match(html, /Set up the Instagram connection/);
  assert.match(html, /data-action="instagram-connect" disabled/);
  assert.match(html, /name="app_secret" type="password" value=""/);
  assert.doesNotMatch(html, /name="(?:password|instagram_password|access_token)"/);
  assert.match(html, /linked to a Facebook Page/);
  assert.match(html, /name="enabled"[^>]*disabled/);
  assert.match(html, /not measured popularity/);
});

test('configured and connected views expose different actions while never echoing saved credentials', () => {
  const oauth = { app_id: '123', config_id: '456', redirect_uri: 'https://localhost:8879/instagram/callback', graph_version: 'v27.0', app_secret: 'DO-NOT-RENDER-SECRET', access_token: 'DO-NOT-RENDER-TOKEN' };
  const configured = instagramViewHTML(status({ configured: true, oauth }));
  assert.match(configured, /data-action="instagram-connect" >|data-action="instagram-connect"\s*>/);
  assert.match(configured, /Saved securely · leave blank to keep/);
  const connected = instagramViewHTML(status({ configured: true, connected: true, oauth, account: { username: 'indianrightwing_geopolitics' } }));
  assert.match(connected, /Account connected/);
  assert.match(connected, /data-action="instagram-disconnect"/);
  assert.doesNotMatch(connected, /data-action="instagram-connect"/);
  assert.doesNotMatch(configured + connected, /DO-NOT-RENDER/);
});

test('optional Facebook Page ID is an explicit editable hint and escapes saved text', () => {
  const html = instagramViewHTML(status({ oauth: { app_id: '12345', expected_page_id: '123456789' } }));
  assert.match(html, /Facebook Page ID/);
  assert.match(html, /name="expected_page_id" value="123456789"/);
  assert.match(html, /pattern="\[0-9\]\{5,40\}"/);
  assert.doesNotMatch(html, /name="expected_page_id"[^>]*required/);
  const unsafe = instagramViewHTML(status({ oauth: { expected_page_id: '\"><img src=x>' } }));
  assert.doesNotMatch(unsafe, /<img/);
});

test('ranking blockers and saved results are visible without presenting a draft as eligible', () => {
  const html = instagramViewHTML(status({
    ranked_reels: [{ reel_id: 113, question: 'A strong answer?', score: 82.4, reasons: ['Priority 1', 'Complete answer'], blockers: ['needs_approval', 'rights_unverified'] }],
    queue: [{ id: 1, reel_id: 113, version_id: 184, question: 'A strong answer?', status: 'published', scheduled_at: '2026-11-26T03:30:00+00:00', permalink: 'https://www.instagram.com/reel/TEST/' }],
  }));
  assert.match(html, /82\.4/);
  assert.match(html, /Priority 1 · Complete answer/);
  assert.match(html, /needs approval/);
  assert.match(html, /rights unverified/);
  assert.match(html, /Version 184/);
  assert.match(html, /https:\/\/www\.instagram\.com\/reel\/TEST\//);
  assert.doesNotMatch(html, /Ready for scheduling/);
});

test('untrusted account, source, question and API error text are escaped', () => {
  const attack = '<img src=x onerror="alert(1)">';
  const html = instagramViewHTML(status({ expected_username: attack, connection_error: attack,
    ranked_reels: [{ reel_id: 1, question: attack, reasons: [attack], blockers: [attack] }],
    queue: [{ reel_id: 1, version_id: 1, question: attack, error: attack, permalink: 'javascript:alert(1)' }],
  }), { sources: [{ id: 1, title: attack }], error: attack });
  assert.doesNotMatch(html, /<img/);
  assert.doesNotMatch(html, /href="javascript:/);
  assert.match(html, /&lt;img/);
});

test('status page provides immediate loading and useful retry states without a modal', () => {
  const loading = instagramViewHTML(null, { loading: true });
  assert.match(loading, /indianrightwing_geopolitics/);
  assert.match(loading, /Loading Instagram settings/);
  assert.doesNotMatch(loading, /<dialog/);
  const failed = instagramViewHTML(null, { error: 'Service is unavailable' });
  assert.match(failed, /Service is unavailable/);
  assert.match(failed, /Retry connection details/);
});

test('callback readiness and manual completion keep an authorization code in a local write-only form', () => {
  const html = instagramViewHTML(status({ configured: true, oauth: { callback_url: 'https://localhost:8879/instagram/callback', callback_ready: true, callback_note: 'Local certificate setup', app_id: '123', graph_version: 'v27.0' } }));
  assert.match(html, /href="https:\/\/localhost:8879\/instagram\/callback"/);
  assert.match(html, /local callback listener is running/);
  assert.match(html, /name="redirect_url" required autocomplete="new-password"/);
  assert.match(html, /type="password" name="redirect_url"/);
});

test('a newer Instagram status request supersedes the old response and cancels its signal', async () => {
  const calls = [], rendered = [], events = [];
  const loader = createInstagramLoader({
    fetchStatus: ({ signal }) => { const job = deferred(); calls.push({ signal, job }); return job.promise; },
    onLoading: ({ quiet }) => events.push(['loading', quiet]), onStatus: value => rendered.push(value),
    onError: error => events.push(['error', error.message]),
  });
  const first = loader.load();
  assert.deepEqual(events, [['loading', false]]);
  const second = loader.load({ quiet: true });
  assert.equal(calls[0].signal.aborted, true);
  calls[1].job.resolve({ connected: true }); await second;
  calls[0].job.resolve({ connected: false }); await first;
  assert.deepEqual(rendered, [{ connected: true }]);
  const third = loader.load(); loader.cancel();
  calls[2].job.reject(new Error('Late request error')); await third;
  assert.ok(!events.some(event => event[0] === 'error'));
});

test('a current connection failure is visible and a later retry can recover', async () => {
  let attempts = 0; const errors = [], records = [];
  const loader = createInstagramLoader({ fetchStatus: async () => { if (++attempts === 1) throw new Error('Local service unavailable'); return { configured: true }; }, onStatus: record => records.push(record), onError: error => errors.push(error.message) });
  await loader.load(); await loader.load();
  assert.deepEqual(errors, ['Local service unavailable']);
  assert.deepEqual(records, [{ configured: true }]);
});

test('automatic stock panel separates cover, policy points, frozen jobs and actual evidence limits', () => {
  const html = instagramViewHTML(status({
    automatic_stock: {enabled:true,parameters:{quality_version:'auto-quality-v1',model_version:'queue-performance-v1',limitations:'Four comparable posts; source effects remain zero.'},
      ready_cover:{total:3,target:10,eligible_unused:2,scheduled_valid:1,shortfall:7},jit_minutes:60,remaining_today_slots:2,next_day_slots:5,
      next_slot:{scheduled_at:'2026-11-29T12:30:00+00:00',job_id:8},holds:[{reel_id:59,reason:'Numeric word <uncertain>'}],last_runs:[{local_day:'2026-11-29',slot:'morning',state:'incomplete'}],
      active_plan:{payload:{entries:[{reel_id:123,editorial_points:100,source_effect:0,source_count:3,reason:'Saved baseline order'}]}}},
    ranked_reels:[{reel_id:123,question:'Why?',score:100,reasons:['Saved baseline order'],blockers:[],eligible:true}]
  }));
  assert.match(html,/Ready cover 3\/10/);
  assert.match(html,/2 approved unused \+ 1 valid future jobs/);
  assert.match(html,/shortfall 7/);
  assert.match(html,/already frozen/);
  assert.match(html,/queue priority/);
  assert.match(html,/Four comparable posts; source effects remain zero/);
  assert.match(html,/Numeric word &lt;uncertain&gt;/);
  assert.match(html,/\/api\/instagram\/automatic\/history/);
});

test('automatic stock read failure reports unknown state without claiming disabled or zero stock', () => {
  const html=instagramViewHTML(status({automatic_stock:{available:false,error:'Failed <private> read'}}));
  assert.match(html,/Automatic stock status unavailable/);
  assert.match(html,/Failed &lt;private&gt; read/);
  assert.match(html,/activation and ready cover are unknown/);
  assert.doesNotMatch(html,/Disabled · Ready cover 0\/10/);
});
