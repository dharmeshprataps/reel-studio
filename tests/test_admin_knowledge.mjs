import test from 'node:test';
import assert from 'node:assert/strict';
import {
  createKnowledgeLoader, knowledgeArtifactURL, knowledgeText,
  knowledgeViewHTML, normalizeKnowledgeData, parseRoute,
} from '../clip_pipeline/admin/admin.js';

const deferred=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no});return {promise,resolve,reject}};
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const fixture=()=>({
  overview:{account:{username:'example'},counts:{sources:1,reports:1,recommendations:1},latest_metric_at:'2026-11-27T18:04:00+00:00'},
  sources:{sources:[{id:'study',title:'A useful study',url:'https://example.com/study',publisher:'Original publisher',published_at:null,checked_at:'2026-11-28T00:00:00+05:30'}]},
  reports:{reports:[{id:4,title:'First saved strategy',kind:'strategy',created_at:'2026-11-28T00:01:00+05:30',source_count:1,snapshot_count:2,reel_count:1}]},
  recommendations:{recommendations:[{id:'RR-01',title:'Review the opening',status:'needs_verification',confidence:'Sampled visual evidence; audience effect unknown',action:'Keep the answer coherent.',measurement:{metric:'shares / views',window:'36 hours ±6 hours'},evidence:'The host is visible in the opening sample.',report_id:4,reels:[{reel_id:35,version_id:37,job_id:5}],sources:[{id:'study',title:'A useful study',url:'https://example.com/study'}],snapshot_ids:[5,7]}]},
});

test('knowledge is a first-class route while malformed review and unknown routes keep their existing fallback',()=>{
  assert.deepEqual(parseRoute('#knowledge'),{view:'knowledge'});
  assert.deepEqual(parseRoute('#review/35'),{view:'review',reelId:35});
  assert.deepEqual(parseRoute('#knowledge/../../secret'),{view:'overview'});
});

test('normalization accepts API list wrappers without turning absent overview counts into invented results',()=>{
  const input=fixture();input.overview.counts.sources=0;
  const normalized=normalizeKnowledgeData(input);
  assert.equal(normalized.overview.counts.sources,0);
  assert.equal(normalized.sources[0].id,'study');
  assert.equal(normalized.recommendations[0].reels[0].version_id,37);
  assert.equal(normalizeKnowledgeData({sources:input.sources.sources}).sources.length,1);
  assert.equal(normalizeKnowledgeData({}).account,null);
  assert.deepEqual(normalizeKnowledgeData({}).reports,[]);
  assert.equal(knowledgeText({numerator:0,denominator:100,window:'same post age'}),'numerator: 0 · denominator: 100 · window: same post age');
});

test('report links accept only positive integer catalogue IDs',()=>{
  assert.equal(knowledgeArtifactURL(4),'/api/knowledge/reports/4/artifact');
  assert.equal(knowledgeArtifactURL('4'),'/api/knowledge/reports/4/artifact');
  for(const id of [0,-1,1.5,NaN,Infinity,'../../secret','javascript:alert(1)',Number.MAX_SAFE_INTEGER+1])assert.equal(knowledgeArtifactURL(id),null);
});

test('saved recommendation renderer keeps exact version relationships and evidence separate from approval',()=>{
  const html=knowledgeViewHTML(fixture());
  assert.match(html,/data-action="review" data-id="35"/);
  assert.match(html,/Reel 35 · evidence v37/);
  assert.match(html,/Reel links open the current review/);
  assert.match(html,/needs verification/);
  assert.match(html,/shares \/ views/);
  assert.match(html,/36 hours ±6 hours/);
  assert.match(html,/href="\/api\/knowledge\/reports\/4\/artifact"/);
  assert.match(html,/27 Nov 2026/);
  assert.match(html,/proposed strategy is separate from Reel approval/);
  assert.doesNotMatch(html,/data-action="instagram-/);
  const sources=knowledgeViewHTML(fixture(),{tab:'sources'});
  assert.match(sources,/Undated/);
  assert.doesNotMatch(sources,/Published<\/span><strong>28 Nov/);
});

test('article and recommendation content is escaped and unsafe links never become active URLs',()=>{
  const input=fixture();
  input.recommendations.recommendations[0].title='<img src=x onerror="alert(1)">';
  input.recommendations.recommendations[0].evidence={note:'<script>alert(1)</script>'};
  input.recommendations.recommendations[0].sources[0].url='javascript:alert(1)';
  input.sources.sources[0].title='<svg onload=alert(1)>';
  input.sources.sources[0].url='https://user:secret@example.com/';
  const html=knowledgeViewHTML(input);
  assert.doesNotMatch(html,/<img src=x|<script>|href="javascript:/);
  assert.match(html,/&lt;img src=x/);
  assert.match(html,/href="#"/);
  const sources=knowledgeViewHTML(input,{tab:'sources'});
  assert.doesNotMatch(sources,/<svg onload|href="https:\/\/user:secret/);
  assert.match(sources,/&lt;svg onload/);
});

test('partial section failures preserve useful records and display unavailable counts rather than zero',()=>{
  const input=fixture();delete input.overview;delete input.sources;
  input.errors={sources:'Temporary source failure'};
  const html=knowledgeViewHTML(input);
  assert.match(html,/Review the opening/);
  assert.match(html,/Some saved records could not load/);
  assert.match(html,/<strong>—<\/strong><span>Research sources/);
  const failed=knowledgeViewHTML(input,{tab:'sources'});
  assert.match(failed,/This section could not load/);
  assert.match(failed,/Temporary source failure/);
  assert.doesNotMatch(failed,/No research sources registered yet/);
  assert.match(failed,/data-action="knowledge-refresh"/);
});

test('constructing the loader makes no requests; loading announces the shell before fetching and preserves partial success',async()=>{
  const events=[],received=[],errors=[];
  const loader=createKnowledgeLoader({
    fetchPart:async(part,{signal})=>{events.push(['fetch',part,signal.aborted]);if(part==='reports')throw new Error('Report endpoint unavailable');return part==='overview'?{counts:{recommendations:0}}:{[part]:[]}},
    onLoading:()=>events.push(['loading']),onData:data=>received.push(data),onError:error=>errors.push(error),
  });
  assert.deepEqual(events,[]);
  const pending=loader.load();
  assert.deepEqual(events,[['loading']]);
  await pending;
  assert.equal(events.filter(row=>row[0]==='fetch').length,4);
  assert.equal(received.length,1);
  assert.equal(received[0].errors.reports,'Report endpoint unavailable');
  assert.deepEqual(received[0].recommendations,{recommendations:[]});
  assert.deepEqual(errors,[]);
});

test('superseded and cancelled knowledge requests cannot replace the active account data',async()=>{
  const requests=[],received=[],errors=[];
  const loader=createKnowledgeLoader({
    fetchPart:(part,{signal})=>{const work=deferred();requests.push({part,signal,work});return work.promise},
    onData:data=>received.push(data),onError:error=>errors.push(error),
  });
  const first=loader.load();await tick();
  const second=loader.load();await tick();
  assert.ok(requests.slice(0,4).every(row=>row.signal.aborted));
  assert.ok(requests.slice(4,8).every(row=>!row.signal.aborted));
  for(const row of requests.slice(4,8))row.work.resolve(row.part==='overview'?{account:{username:'new-account'}}:{[row.part]:[]});
  await second;
  for(const row of requests.slice(0,4))row.work.resolve(row.part==='overview'?{account:{username:'old-account'}}:{[row.part]:[]});
  await first;
  assert.equal(received.length,1);
  assert.equal(received[0].overview.account.username,'new-account');
  const third=loader.load();await tick();loader.cancel();
  for(const row of requests.slice(8))row.work.reject(new DOMException('Cancelled','AbortError'));
  await third;
  assert.equal(received.length,1);
  assert.deepEqual(errors,[]);
});

test('an all-failed request can retry without losing its loading or error lifecycle',async()=>{
  let failing=true;const received=[],errors=[];
  const loader=createKnowledgeLoader({
    fetchPart:async part=>{if(failing)throw new Error('Service unavailable');return part==='overview'?{counts:{}}:{[part]:[]}},
    onData:data=>received.push(data),onError:error=>errors.push(error.message),
  });
  await loader.load();
  assert.deepEqual(errors,['Service unavailable']);
  assert.deepEqual(received,[]);
  failing=false;await loader.load();
  assert.equal(received.length,1);
});
