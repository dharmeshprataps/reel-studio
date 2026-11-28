import test from 'node:test';
import assert from 'node:assert/strict';
import { escapeHTML, safeURL, sourceTime, filterReels } from '../clip_pipeline/admin/admin.js';

const sources = Object.freeze([
  Object.freeze({ id: 1, title: 'China and Iran', uploader: 'Times Axis' }),
  Object.freeze({ id: 2, title: 'Midterm consequences', uploader: 'The Cārvāka Podcast' }),
  Object.freeze({ id: 3, title: 'Pakistan provinces', uploader: 'The Pamphlet Global' }),
]);
const review = (notes = [], audio = false) => Object.freeze({ notes: Object.freeze(notes), full_audio_audition: audio });
const reels = Object.freeze([
  Object.freeze({ id: 10, video_id: 1, question: 'Could China help Iran?', speaker_name: 'Abhijit Iyer-Mitra', status: 'draft', version_count: 2, review_summary: review(['Check the final phrase']) }),
  Object.freeze({ id: 11, video_id: 1, question: 'Does diplomacy work?', speaker_name: 'Sushant Sareen', status: 'reviewed', version_count: 1, review_summary: review() }),
  Object.freeze({ id: 12, video_id: 2, question: 'What changes after the midterms?', speaker_name: 'Abhijit Iyer-Mitra', status: 'draft', version_count: 1, review_summary: review() }),
  Object.freeze({ id: 13, video_id: 2, question: 'An unrendered candidate', speaker_name: 'Guest', status: 'draft', version_count: 0, review_summary: review(['Unrendered note']) }),
  Object.freeze({ id: 14, video_id: 3, question: 'How many provinces?', speaker_name: 'Sushant Sareen', status: 'approved', version_count: 1, review_summary: review([], true) }),
]);
const ids = result => result.map(reel => reel.id);

test('search combines source, status, caption notes, and case-insensitive query', () => {
  assert.deepEqual(ids(filterReels(reels, { source: '1', status: 'draft', notes: true, q: '  CHINA  ' }, sources)), [10]);
  assert.deepEqual(ids(filterReels(reels, { source: '1', status: 'reviewed', notes: true }, sources)), []);
  assert.deepEqual(ids(filterReels(reels, { source: '2', status: 'draft', q: 'Abhijit' }, sources)), [12]);
  assert.deepEqual(ids(filterReels(reels, { q: 'Pamphlet' }, sources)), [14]);
  assert.deepEqual(ids(filterReels(reels, { q: '11' }, sources)), [11]);
});

test('accent-insensitive uploader search finds the Carvaka source without changing display text', () => {
  assert.deepEqual(ids(filterReels(reels, { q: 'carvaka' }, sources)), [12]);
  assert.deepEqual(ids(filterReels(reels, { q: 'CĀRVĀKA' }, sources)), [12]);
  assert.equal(sources[1].uploader, 'The Cārvāka Podcast');
});

test('unrendered candidates stay excluded even when their question and notes match', () => {
  assert.deepEqual(ids(filterReels(reels, {}, sources)), [10, 11, 12, 14]);
  assert.deepEqual(filterReels(reels, { source: '2', status: 'draft', notes: true, q: 'unrendered' }, sources), []);
});

test('having no caption note does not infer a full audio review or change review status', () => {
  const clear = filterReels([reels[1], reels[2]], {}, sources);
  assert.equal(clear.length, 2);
  assert.ok(clear.every(reel => reel.review_summary.notes.length === 0));
  assert.ok(clear.every(reel => reel.review_summary.full_audio_audition === false));
  assert.deepEqual(clear.map(reel => reel.status), ['reviewed', 'draft']);
  assert.deepEqual(ids(filterReels(reels, { notes: true }, sources)), [10]);
});

test('dynamic HTML text escapes active markup and attribute delimiters', () => {
  assert.equal(escapeHTML('<img src=x onerror="alert(1)"> & \'quoted\''), '&lt;img src=x onerror=&quot;alert(1)&quot;&gt; &amp; &#39;quoted&#39;');
  assert.equal(escapeHTML(null), '');
  assert.equal(escapeHTML('A normal question?'), 'A normal question?');
  assert.ok(!escapeHTML('<script>alert(1)</script>').includes('<script>'));
});

test('external link sanitizer accepts web URLs and rejects active schemes or embedded credentials', () => {
  assert.equal(safeURL('https://example.com/review?clip=1#preview'), 'https://example.com/review?clip=1#preview');
  assert.equal(safeURL('http://127.0.0.1:8878/'), 'http://127.0.0.1:8878/');
  for (const value of ['javascript:alert(1)', 'data:text/html,<script>alert(1)</script>', 'file:///etc/passwd',
    'ftp://example.com/reel.mp4', 'https://user:secret@example.com/review', '/relative/path', 'not a URL']) {
    assert.equal(safeURL(value), '#', value);
  }
});

test('source time formatting handles hour boundaries and malformed or negative input', () => {
  assert.equal(sourceTime(59.99), '0:59');
  assert.equal(sourceTime(60), '1:00');
  assert.equal(sourceTime(3661.9), '1:01:01');
  assert.equal(sourceTime('90.8'), '1:30');
  assert.equal(sourceTime(-5), '0:00');
  assert.equal(sourceTime(undefined), '0:00');
  assert.equal(sourceTime('not a time'), '0:00');
});
