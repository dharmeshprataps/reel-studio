import test from 'node:test';
import assert from 'node:assert/strict';
import {setImmediate as tick} from 'node:timers/promises';
import {parseRoute} from '../clip_pipeline/admin/admin.js';
import {priorityPlanURL,priorityReviewURL,normalizePriorityPlan,priorityViewHTML,priorityReviewContextHTML,createPriorityLoader} from '../clip_pipeline/admin/review-priorities.js';

const entry=(id,rank,extra={})=>({reel_id:id,rank,version_id:id+2,current_version_id:id+2,current_status:'draft',question:'Question '+id+'?',rationale:'Explains a constraint.',qualification_to_keep:'Keep the uncertainty.',next_action:'Review the current answer.',...extra});
const fixture=()=>({id:1,title:'Initial explanations',created_at:'2026-11-29T00:10:00+05:30',change_reason:'Baseline from the saved first results.',strategy:{key:'explanations',version:1,parameters:[{key:'explanation',title:'Concrete explanation',definition:'An early hypothesis, not a forecast.',role:'hypothesis',status:'provisional',weight:null}],review_policy:{measurement_window_hours:{target:36,tolerance:6},primary_outcome:'views at comparable ages',raw_counts_required:true,secondary_outcomes:['likes','saves']},decision_policy:{frozen_order:true,new_revision_requires:['previous_plan_id','change_type','change_reason'],same_evidence_rule:'Label a reconsideration; do not call it new learning.',parameter_change_rule:'New parameter definitions require a new strategy version.'}},evidence:{snapshot_ids:[13,14,16],report_id:13,report_version_id:17,recommendation_id:'RR-11',recommendation_event_id:27,confidence:'Provisional: one near-age pair.',captured_at_note:'Captured on 28 November.'},ranked_reels:[entry(59,1),entry(90,2)],repair_queue:[entry(39,null,{hold:'caption_hold',required_action:'Confirm get versus give.'})],history:[{id:1,strategy_version:1,title:'Initial explanations',change_reason:'Baseline.',created_at:'2026-11-29T00:10:00+05:30'}],changes:{parameters:[],ranks:[]}});
const deferred=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no});return {promise,resolve,reject}};

test('saved-plan routes preserve the plan through exact Reel deep links',()=>{
  assert.deepEqual(parseRoute('#priorities'),{view:'priorities'});
  assert.deepEqual(parseRoute('#priorities/12'),{view:'priorities',planId:12});
  assert.deepEqual(parseRoute('#review/59?plan=12'),{view:'review',reelId:59,planId:12});
  assert.deepEqual(parseRoute('#review/59'),{view:'review',reelId:59});
  for(const hash of ['#priorities/0','#priorities/-1','#priorities/1.5','#priorities/1/extra','#priorities/Infinity'])assert.deepEqual(parseRoute(hash),{view:'overview'});
  for(const bad of ['0','-1','NaN','<script>','1.5','99999999999999999999'])assert.deepEqual(parseRoute('#review/59?plan='+bad),{view:'review',reelId:59});
  assert.equal(priorityReviewURL(59,12),'#review/59?plan=12');
  assert.equal(priorityReviewURL(59,'javascript:alert(1)'),null);
  assert.equal(priorityPlanURL(-1),'#priorities');
});

test('frozen ranks remain visible when a Reel is published, assigned or revised',()=>{
  const plan=fixture();plan.ranked_reels=[entry(90,2,{current_version_id:300,stale:true}),entry(59,1,{current_status:'published',existing_job:{id:9}})];
  const normalized=normalizePriorityPlan(plan);
  assert.deepEqual(normalized.ranked_reels.map(x=>x.reel_id),[59,90]);
  const html=priorityViewHTML({plan});
  assert.ok(html.indexOf('data-priority-reel="59"')<html.indexOf('data-priority-reel="90"'));
  assert.match(html,/published/);
  assert.match(html,/Saved v92 · Current v300/);
  assert.match(html,/render has changed/);
  assert.match(html,/saved position has not changed/);
  assert.doesNotMatch(html,/Review next/);
});

test('review-next skips already processed rows without changing their displayed positions',()=>{
  const plan=fixture();plan.ranked_reels[0].current_status='approved';plan.ranked_reels[0].ready_for_review=false;
  const html=priorityViewHTML({plan});
  assert.match(html,/href="#review\/90\?plan=1">Review next · #2/);
  assert.ok(html.indexOf('data-priority-reel="59"')<html.indexOf('data-priority-reel="90"'));
  assert.match(html,/Repair before approval/);
  assert.match(html,/Confirm get versus give/);
});

test('parameters distinguish hypotheses and checks, and show actual per-Reel assessment reasons',()=>{
  const plan=fixture();plan.ranked_reels[0].parameter_assessments={concrete_explanation:{value:'editorial_priority',reason:'A concrete export-value contrast.'}};
  const html=priorityViewHTML({plan});
  assert.match(html,/hypothesis/);
  assert.match(html,/An early hypothesis, not a forecast/);
  assert.match(html,/editorial priority/);
  assert.match(html,/A concrete export-value contrast/);
  assert.match(html,/36 hours ±6 hours/);
  assert.match(html,/New parameter definitions require a new strategy version/);
  assert.match(html,/one near-age pair/);
  assert.match(html,/Captured on 28 November/);
  assert.match(html,/Report version 17/);
  assert.match(html,/Recommendation decision 27/);
  assert.doesNotMatch(html,/priority-parameters" open/);
  assert.doesNotMatch(html,/previous_plan_id/);
});

test('baseline history has no invented rank changes while a revision shows the reason and movements',()=>{
  const base=priorityViewHTML({plan:fixture()});
  assert.match(base,/No earlier promotion or demotion history has been recorded/);
  assert.doesNotMatch(base,/Position changes in this version/);
  const plan=fixture();plan.id=2;plan.previous_plan_id=1;plan.change_reason='New matched-age observations.';plan.strategy.version=2;plan.changes.ranks=[{reel_id:90,from_rank:2,to_rank:1,change:'moved_up'}];
  const html=priorityViewHTML({plan});
  assert.match(html,/New matched-age observations/);
  assert.match(html,/Reel #90: #2 → #1/);
  assert.match(html,/href="#priorities\/1"/);
  assert.doesNotMatch(html,/No earlier promotion/);
});

test('untrusted plan, evidence, rationale and parameter content are escaped',()=>{
  const plan=fixture();const hostile='<img src=x onerror="alert(1)">';plan.title=hostile;plan.change_reason=hostile;plan.evidence.confidence=hostile;plan.ranked_reels[0].rationale=hostile;plan.strategy.parameters[0].definition=hostile;
  const html=priorityViewHTML({plan});
  assert.doesNotMatch(html,/<img src=x/);
  assert.match(html,/&lt;img src=x onerror=&quot;alert\(1\)&quot;&gt;/);
  assert.doesNotMatch(html,/href="javascript:/);
});

test('individual review context preserves stable previous/next destinations and warns about changed renders',()=>{
  const context={plan_id:1,strategy_version:1,rank:2,entry:entry(90,2,{current_version_id:400,stale:true}),previous:{reel_id:59,rank:1},next:{reel_id:93,rank:3}};
  const html=priorityReviewContextHTML(context,{planId:1});
  assert.match(html,/Priority #2/);
  assert.match(html,/href="#review\/59\?plan=1"/);
  assert.match(html,/href="#review\/93\?plan=1"/);
  assert.match(html,/href="#priorities\/1"/);
  assert.match(html,/Keep the uncertainty/);
  assert.match(html,/render has changed/);
  assert.doesNotMatch(html,/<form/);
  assert.equal(priorityReviewContextHTML(context,{planId:null}),'');
});

test('loading and errors are explicit without requiring video requests or a populated library',()=>{
  assert.match(priorityViewHTML(null,{loading:true}),/Loading the saved review order/);
  assert.match(priorityViewHTML(null,{error:'Service unavailable'}),/role="alert"/);
  assert.match(priorityViewHTML(null,{error:'Service unavailable'}),/Retry saved order/);
  assert.match(priorityViewHTML({plans:[]}),/No saved review order yet/);
  assert.match(priorityReviewContextHTML(null,{planId:1,loading:true}),/Loading this Reel/);
});

test('priority loader loads explicit plans even if the history list fails',async()=>{
  let data,error;
  const loader=createPriorityLoader({fetchPlans:async()=>{throw new Error('list failed')},fetchPlan:async id=>({...fixture(),id}),onData:value=>{data=value},onError:value=>{error=value}});
  await loader.load(4);
  assert.equal(error,undefined);
  assert.equal(data.plan.id,4);
  assert.match(data.listError,/Other saved orders/);
});

test('new priority selections cancel stale requests and keep only the latest order',async()=>{
  const old=deferred();let oldSignal;const results=[];
  const loader=createPriorityLoader({fetchPlans:async()=>({plans:[{id:2}]}),fetchPlan:(id,{signal})=>{if(id===1){oldSignal=signal;return old.promise}return Promise.resolve({...fixture(),id})},onData:value=>results.push(value.plan.id)});
  const first=loader.load(1);await tick();await loader.load(2);assert.equal(oldSignal.aborted,true);old.resolve({...fixture(),id:1});await first;
  assert.deepEqual(results,[2]);
});

test('latest-order loader uses the saved plan list once and reports a retryable failure',async()=>{
  const calls=[],errors=[],results=[];
  const loader=createPriorityLoader({fetchPlans:async()=>({plans:[{id:7}]}),fetchPlan:async id=>{calls.push(id);if(calls.length===1)throw new Error('offline');return {...fixture(),id}},onData:value=>results.push(value.plan.id),onError:error=>errors.push(error.message)});
  await loader.load();await loader.load();
  assert.deepEqual(calls,[7,7]);assert.deepEqual(errors,['offline']);assert.deepEqual(results,[7]);
});
