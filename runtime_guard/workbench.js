'use strict';
(() => {
  const el=id=>document.getElementById(id);
  function button(label, action) {
    const b=document.createElement('button');b.type='button';b.className='button';
    b.textContent=label;b.onclick=action;return b;
  }
  function dialog(title, body) {
    const d=document.createElement('dialog');d.className='operation-dialog';d.setAttribute('aria-label',title);
    d.innerHTML='<h3>'+title+'</h3>'+body+'<p class="operation-message" role="status"></p>';
    const footer=document.createElement('div');footer.className='dialog-actions';footer.append(button('Close',()=>d.close()));
    d.append(footer);document.body.append(d);return d;
  }
  function msg(d,text){d.querySelector('.operation-message').textContent=text;}
  function ms(value){return value==null?'No samples':Number(value).toFixed(2)+' ms';}
  let observedRuns=[];

  const check=dialog('Workflow instruction check','<p class="feature-note" id="plan-check-scope"></p><div class="operation-result" id="plan-check-results"></div>');
  document.addEventListener('runtime-check-plan',async event=>{
    check.showModal();msg(check,'Checking instructions');el('plan-check-results').replaceChildren();
    try {
      const data=await api('/api/validate-plan',{steps:event.detail.steps});
      el('plan-check-scope').textContent=data.note;
      el('plan-check-results').innerHTML='<table><thead><tr><th>Action</th><th>Tool</th><th>Instruction findings</th></tr></thead><tbody>'+data.rows.map(r=>'<tr><td>'+r.position+'</td><td>'+escape(r.tool)+'</td><td>'+escape(r.warnings.join(' ')||'No structural warning for this instruction.')+'</td></tr>').join('')+'</tbody></table>';
      msg(check,data.actions+' actions, '+data.planned_autonomy+' autonomous actions, '+data.warnings+' instruction warnings. Execution approval has not been granted.');
    }catch(error){msg(check,error.message);}
  });

  let timelineRun=null,page=null,requestNumber=0,bookmarkTarget=null;
  const workspace=dialog('Run investigation workspace',
    '<p class="feature-note" id="workspace-context"></p><form id="timeline-filter-form"><div class="operation-grid"><div><label class="field" for="timeline-query">Timeline search</label><input id="timeline-query" maxlength="200"></div><div><label class="field" for="timeline-kind">Timeline event kind</label><select id="timeline-kind"><option value="">All kinds</option></select></div><div><label class="field" for="timeline-page-size">Events per page</label><select id="timeline-page-size"><option>10</option><option selected>25</option><option>50</option><option>100</option></select></div></div><button class="button" type="submit">Apply timeline filters</button></form><button class="button" type="button" id="timeline-refresh">Refresh audit snapshot</button><p class="feature-note" id="timeline-page-info"></p><div class="operation-result" id="timeline-events"></div><div class="dialog-actions"><button class="button" type="button" id="timeline-previous" disabled>Previous page</button><button class="button" type="button" id="timeline-next" disabled>Next page</button></div><h4>Saved evidence bookmarks</h4><div class="operation-result" id="timeline-bookmarks"></div>');
  const bookmarkDialog=dialog('Save evidence bookmark',
    '<p class="feature-note" id="bookmark-context"></p><form id="bookmark-form"><label class="field" for="bookmark-operator">Bookmark editor</label><input id="bookmark-operator" required maxlength="120"><label class="field" for="bookmark-note">Bookmark note</label><textarea id="bookmark-note" maxlength="1000"></textarea><label class="field" for="bookmark-active">Bookmark visibility</label><select id="bookmark-active"><option value="true">Saved</option><option value="false">Removed from saved list</option></select><button class="button" type="submit">Save bookmark</button></form><p class="feature-note">Changes are audited. Removing a bookmark preserves its history and original evidence; execution state is unchanged.</p>');
  function bookmarkFor(id){return page.bookmarks.find(b=>b.event_id===id);}
  async function loadTimeline(offset=0,snapshot=0) {
    const ticket=++requestNumber;
    try {
      const result=await api('/api/timeline',{run_id:timelineRun,query:el('timeline-query').value,kind:el('timeline-kind').value,offset,through_seq:snapshot,limit:Number(el('timeline-page-size').value)});
      if(ticket!==requestNumber)return;
      page=result;const selectedKind=el('timeline-kind').value;
      el('timeline-kind').replaceChildren(new Option('All kinds',''),...result.kinds.map(k=>new Option(k,k)));el('timeline-kind').value=selectedKind;
      el('workspace-context').textContent='Run '+timelineRun+' · Verified redacted evidence. Snapshot paging excludes later events until refresh.';
      el('timeline-page-info').textContent=(result.total?'Events '+(result.offset+1)+'–'+Math.min(result.total,result.offset+result.limit):'No matching events')+' of '+result.total+' · Audit snapshot '+result.through_seq;
      el('timeline-previous').disabled=result.offset===0;
      el('timeline-next').disabled=result.offset+result.limit>=result.total;
      el('timeline-events').innerHTML=result.events.map(e=>'<section class="action-row"><strong>'+escape(e.kind)+'</strong><p class="feature-note">'+new Date(e.time_ns/1e6).toLocaleString()+' · '+escape(e.id)+'</p><details><summary>Inspect redacted event</summary><pre>'+escape(JSON.stringify(e.body,null,2))+'</pre></details>'+(e.kind!=='evidence_bookmark'?'<button class="button" type="button" data-save-evidence="'+escape(e.id)+'">'+(bookmarkFor(e.id)?.active?'Edit bookmark':'Bookmark evidence')+'</button>':'')+'</section>').join('')||'<p class="feature-note">No events match these filters.</p>';
      el('timeline-bookmarks').innerHTML=result.bookmarks.filter(b=>b.active).map(b=>'<section class="action-row"><strong>'+escape(b.source_kind)+'</strong><p>'+escape(b.note||'No note')+'</p><p class="feature-note">'+escape(b.operator)+' · Revision '+b.revision+'</p><button class="button" type="button" data-focus-evidence="'+escape(b.event_id)+'">Find original evidence</button> <button class="button" type="button" data-edit-bookmark="'+escape(b.event_id)+'">Edit saved bookmark</button></section>').join('')||'<p class="feature-note">No saved evidence bookmarks.</p>';
      msg(workspace,'');
    }catch(error){if(ticket===requestNumber)msg(workspace,error.message);}
  }
  async function openWorkspace(id){timelineRun=id;page=null;el('timeline-previous').disabled=true;el('timeline-next').disabled=true;el('timeline-query').value='';el('timeline-kind').replaceChildren(new Option('All kinds',''));el('timeline-events').replaceChildren();el('timeline-bookmarks').replaceChildren();workspace.showModal();await loadTimeline();}
  el('timeline-filter-form').onsubmit=event=>{event.preventDefault();loadTimeline();};
  el('timeline-refresh').onclick=()=>loadTimeline();
  el('timeline-previous').onclick=()=>loadTimeline(Math.max(0,page.offset-page.limit),page.through_seq);
  el('timeline-next').onclick=()=>loadTimeline(page.offset+page.limit,page.through_seq);
  function editBookmark(id){bookmarkTarget={event_id:id,current:bookmarkFor(id)};el('bookmark-context').textContent='Run '+timelineRun+' · Event '+id;el('bookmark-note').value=bookmarkTarget.current?.note||'';el('bookmark-active').value=String(bookmarkTarget.current?.active??true);msg(bookmarkDialog,'');bookmarkDialog.showModal();}
  el('timeline-events').onclick=event=>{const target=event.target.closest('[data-save-evidence]');if(target)editBookmark(target.dataset.saveEvidence);};
  el('timeline-bookmarks').onclick=event=>{
    const edit=event.target.closest('[data-edit-bookmark]'),focus=event.target.closest('[data-focus-evidence]');
    if(edit)editBookmark(edit.dataset.editBookmark);
    if(focus){const saved=bookmarkFor(focus.dataset.focusEvidence);el('timeline-query').value=saved.event_id;el('timeline-kind').value=saved.source_kind;loadTimeline();}
  };
  el('bookmark-form').onsubmit=async event=>{
    event.preventDefault();const submit=event.submitter;submit.disabled=true;
    try{await api('/api/bookmark',{run_id:timelineRun,event_id:bookmarkTarget.event_id,operator:el('bookmark-operator').value,note:el('bookmark-note').value,active:el('bookmark-active').value==='true',expected_revision:bookmarkTarget.current?.revision||0});bookmarkDialog.close();await loadTimeline(page.offset,page.through_seq);}catch(error){msg(bookmarkDialog,error.message);}finally{submit.disabled=false;}
  };

  const group=dialog('Compare a run group','<p class="feature-note">Select two to eight recorded runs. Missing timings remain empty; different inputs and policies can affect results.</p><form id="group-comparison-form"><fieldset id="group-run-options" style="max-height:230px;overflow:auto"><legend>Runs to compare</legend></fieldset><button class="button" type="submit">Compare selected runs</button></form><div class="operation-result" id="group-comparison-results"></div>');
  function openGroup(){el('group-run-options').innerHTML='<legend>Runs to compare</legend>'+observedRuns.map((r,i)=>'<label style="display:block;padding:7px"><input type="checkbox" name="group-run" value="'+escape(r.id)+'" '+(i<2?'checked':'')+' style="width:auto;margin-right:8px">'+escape(r.state+' · '+r.objective.slice(0,70)+' · '+r.id.slice(0,8))+'</label>').join('');el('group-comparison-results').replaceChildren();msg(group,'');group.showModal();}
  el('group-comparison-form').onsubmit=async event=>{
    event.preventDefault();const submit=event.submitter;submit.disabled=true;
    try{
      const run_ids=Array.from(el('group-run-options').querySelectorAll('input:checked'),e=>e.value);
      const data=await api('/api/group-comparison',{run_ids});msg(group,data.note);
      el('group-comparison-results').innerHTML='<table><thead><tr><th>Run</th><th>Calls</th><th>Executed / blocked</th><th>Median guard / inference</th><th>Rules</th></tr></thead><tbody>'+data.rows.map(r=>'<tr><td>'+badge(r.run.state)+'<p>'+escape(r.run.id.slice(0,12))+'</p>'+escape(r.run.objective)+'</td><td>'+r.steps+'</td><td>'+r.executed+' / '+r.blocked+'</td><td>'+ms(r.performance.guard_ms.median_ms)+' / '+ms(r.performance.inference_ms.median_ms)+'</td><td>'+escape(r.rules.join(', ')||'No rule reasons recorded')+'</td></tr>').join('')+'</tbody></table>';
    }catch(error){msg(group,error.message);}finally{submit.disabled=false;}
  };

  const frequencies=dialog('Recorded rule frequencies','<form id="rule-frequency-form"><label class="field" for="frequency-run">Rule report scope</label><select id="frequency-run"></select><button class="button" type="submit">Calculate recorded frequencies</button></form><div class="operation-result" id="frequency-results"></div>');
  function openFrequencies(){el('frequency-run').replaceChildren(new Option('All recorded runs',''),...observedRuns.map(r=>new Option(r.state+' · '+r.objective.slice(0,60)+' · '+r.id.slice(0,8),r.id)));el('frequency-results').replaceChildren();msg(frequencies,'');frequencies.showModal();}
  el('rule-frequency-form').onsubmit=async event=>{
    event.preventDefault();const submit=event.submitter;submit.disabled=true;
    try{const data=await api('/api/rule-frequencies',{run_id:el('frequency-run').value});msg(frequencies,data.calls_with_rules+' of '+data.total_calls+' calls have recorded rule reasons. '+data.note);el('frequency-results').innerHTML=data.rows.length?'<table><thead><tr><th>Rule</th><th>Calls</th><th>Affected runs</th><th>Blocked calls</th></tr></thead><tbody>'+data.rows.map(r=>'<tr><td>'+escape(r.rule)+'</td><td>'+r.calls+'</td><td>'+r.runs.length+'</td><td>'+r.blocked+'</td></tr>').join('')+'</tbody></table>':'<p class="feature-note">No rule reasons recorded in this scope.</p>';}catch(error){msg(frequencies,error.message);}finally{submit.disabled=false;}
  };
  const bar=document.querySelector('.hero').nextElementSibling;bar.append(button('Compare run group',openGroup),button('Rule frequencies',openFrequencies));
  const previousRun=renderRun;renderRun=function(data){previousRun(data);const toolbar=el('run-detail').querySelector('.toolbar');if(toolbar){const id=data.run.id;toolbar.append(button('Investigation workspace',()=>openWorkspace(id)));}};
  const previousStats=renderStats;renderStats=function(data){observedRuns=data.runs;previousStats(data);};
})();
