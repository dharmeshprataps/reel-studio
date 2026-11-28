import test from 'node:test';
import assert from 'node:assert/strict';
import {accountProfileHTML} from '../clip_pipeline/admin/account-profile.js';

test('missing observations remain unavailable and explain conversion limitation', () => {
  const html = accountProfileHTML(null);
  assert.match(html, /No account capture yet/);
  assert.match(html, /Unavailable/);
  assert.match(html, /No follow conversion rate/);
  assert.doesNotMatch(html, />0</);
});

test('zero, signed change and missing-data reasons are distinct and escaped', () => {
  const html = accountProfileHTML({latest:{fetched_at:'2026-11-28T06:00:00Z',metrics:{
    followers_count:{availability:'available',value:0,definition:'A count'},
    net_follower_change:{availability:'available',value:-3,definition:'<script>bad</script>'},
    follows_and_unfollows:{availability:'unavailable',reason:'requires_100_followers'}
  }}});
  assert.match(html, />0<\/strong>/);
  assert.match(html, />-3<\/strong>/);
  assert.match(html, /Requires at least 100 followers/);
  assert.match(html, /&lt;script&gt;/);
  assert.doesNotMatch(html, /<script>/);
});
