const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const when = value => {
  const date = new Date(value);
  return value && Number.isFinite(date.getTime())
    ? new Intl.DateTimeFormat('en-IN', {timeZone:'Asia/Kolkata', dateStyle:'medium', timeStyle:'short'}).format(date)
    : 'Not collected';
};
const labels = {
  followers_count:'Followers at capture',
  net_follower_change:'Follower-total change',
  profile_links_taps:'Profile contact taps',
  follows_and_unfollows:'Combined follow/unfollow activity'
};
const reasons = {
  requires_100_followers:'Requires at least 100 followers',
  no_prior_capture:'Needs two real follower captures',
  empty_response:'No data returned',
  field_omitted:'Field not returned',
  skipped_after_stop:'Request stopped after an earlier error'
};
const valueText = item => item?.availability === 'available' && Number.isFinite(item.value)
  ? new Intl.NumberFormat('en-IN').format(item.value) : 'Unavailable';

export function accountProfileHTML(profile) {
  const latest = profile?.latest;
  const metrics = latest?.metrics || {};
  const rows = Object.entries(labels).map(([key, label]) => {
    const item = metrics[key];
    const range = item?.window_start && item?.window_end
      ? `${when(item.window_start)} – ${when(item.window_end)} IST` : '';
    const note = item?.availability === 'available'
      ? item.definition || '' : reasons[item?.reason] || (item?.reason ? 'Not available in the latest attempt' : 'Not collected yet');
    return `<tr><td>${escape(label)}</td><td><strong>${escape(valueText(item))}</strong></td><td>${escape(note)}${range ? `<small>${escape(range)}</small>` : ''}</td></tr>`;
  }).join('');
  return `<section class="panel" aria-label="Profile audience measurements"><div class="panel-heading"><div><h2>Profile audience measurements</h2><p>Saved on this Mac · ${latest ? `Captured ${escape(when(latest.fetched_at))} IST${profile.stale ? ' · Refresh due' : ''}` : 'No account capture yet'}</p></div></div><div class="table-scroll"><table class="source-table"><thead><tr><th>Measure</th><th>Saved value</th><th>Meaning and availability</th></tr></thead><tbody>${rows}</tbody></table></div><div class="instagram-panel-body"><p class="hint">Profile visits, Reel-attributed follows and returning viewers are unavailable in this collector. No follow conversion rate is calculated. Follower-total change compares capture times; it is not an official daily metric or proof that the profile caused growth. Missing is not zero.</p><p class="hint">The existing Refresh results button and six-hour metrics collection also update these observations. Contact-tap and follow/unfollow windows can overlap; do not add repeated captures together.</p></div></section>`;
}
