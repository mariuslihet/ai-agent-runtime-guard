'use strict';

(() => {

  const el=id=>document.getElementById(id);

  function dialog(title,body){const target=document.createElement('dialog');target.className='operation-dialog';target.setAttribute('aria-label',title);target.innerHTML='<h3>'+title+'</h3>'+body+'<p class="operation-message" role="status"></p><div class="dialog-actions"><button class="button" type="button" data-dismiss>Close</button></div>';target.querySelector('[data-dismiss]').onclick=()=>target.close();document.body.append(target);return target;}

  function msg(target,value){target.querySelector('.operation-message').textContent=value;}

  function button(label,action){const b=document.createElement('button');b.type='button';b.className='button';b.textContent=label;b.onclick=action;return b;}

  async function submit(event,target,action){event.preventDefault();const b=event.submitter;b.disabled=true;try{await action();}catch(e){msg(target,e.message);}finally{b.disabled=false;}}

  function options(target,rows,label){target.replaceChildren(...rows.map(row=>new Option(label(row),row.id)));}

  async function openRun(id){selected=id;selectedStep=null;lastEvents='';await poll();}

  function download(value,name){const url=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'})),a=document.createElement('a');a.href=url;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}



  let versions=[];

  const history=dialog('Template history and restore','<p class="feature-note">Inspect saved instructions. Restoring copies an older definition into a new latest version; it never executes a workflow or removes history.</p><label class="field" for="history-template">Template</label><select id="history-template"></select><label class="field" for="history-version">Recorded version</label><select id="history-version"></select><pre id="history-preview" style="white-space:pre-wrap"></pre><form id="restore-template-form"><label class="field" for="restore-operator">Restore operator</label><input id="restore-operator" required maxlength="120"><button type="submit" class="button">Restore as new version</button></form><button type="button" class="button" id="history-export">Export this version</button>');

  function versionPreview(){const row=versions.find(v=>String(v.version)===el('history-version').value);el('history-preview').textContent=row?JSON.stringify({name:row.name,objective:row.objective,steps:row.steps,operator:row.operator,saved:new Date(row.saved_ns/1e6).toLocaleString()},null,2):'';}

  async function loadVersions(){versions=[];el('history-version').replaceChildren();versionPreview();const data=await api('/api/template-history',{template_id:el('history-template').value});versions=data.versions;el('history-version').replaceChildren(...versions.map(v=>new Option('Version '+v.version+' · '+v.operator,String(v.version))));versionPreview();}

  async function openHistory(){history.showModal();msg(history,'');try{const data=await api('/api/templates');options(el('history-template'),data.templates,t=>t.name);if(data.templates.length)await loadVersions();else{versions=[];el('history-version').replaceChildren();versionPreview();msg(history,'Save a workflow template first.');}}catch(e){msg(history,e.message);}}

  el('history-template').onchange=()=>loadVersions().catch(e=>msg(history,e.message));el('history-version').onchange=versionPreview;

  el('restore-template-form').onsubmit=event=>submit(event,history,async()=>{if(!versions.length)throw Error('Choose a recorded template.');const restored=await api('/api/template-restore',{template_id:el('history-template').value,version:Number(el('history-version').value),expected_version:versions[0].version,operator:el('restore-operator').value});await loadVersions();msg(history,'Restored as version '+restored.version+'. No execution started.');});

  el('history-export').onclick=async()=>{try{const document=await api('/api/template-export',{template_id:el('history-template').value,version:Number(el('history-version').value)});download(document,'runtime-workflow.json');msg(history,'Exported instructions only.');}catch(e){msg(history,e.message);}};



  const exchange=dialog('Import workflow instructions','<p class="feature-note">Paste a portable workflow JSON document or choose an exported file. Imports create a new template identity after validation. Source text, AI answers, concrete paths and executable code are rejected.</p><label class="field" for="workflow-file">Workflow JSON file</label><input id="workflow-file" type="file" accept=".json,application/json"><form id="import-workflow-form"><label class="field" for="workflow-document">Workflow JSON</label><textarea id="workflow-document" required maxlength="100000" style="min-height:180px"></textarea><label class="field" for="import-operator">Import operator</label><input id="import-operator" required maxlength="120"><button class="button" type="submit">Validate and import instructions</button></form>');

  el('workflow-file').onchange=async()=>{try{const file=el('workflow-file').files[0];if(!file)return;if(file.size>100000)throw Error('Choose a file smaller than 100,000 bytes.');el('workflow-document').value=await file.text();msg(exchange,'File loaded locally. Review it before importing.');}catch(e){msg(exchange,e.message);}};

  el('import-workflow-form').onsubmit=event=>submit(event,exchange,async()=>{const saved=await api('/api/template-import',{document:JSON.parse(el('workflow-document').value),operator:el('import-operator').value});msg(exchange,'Imported '+saved.name+' as a new template, version '+saved.version+'. No execution started.');});



  let annotationRun=null,annotations=null;

  const notes=dialog('Run notes and tags','<p id="annotation-context" class="feature-note"></p><div class="operation-result" id="run-notes"></div><form id="run-note-form"><label class="field" for="note-operator">Note author</label><input id="note-operator" maxlength="120" required><label class="field" for="run-note-text">Investigation note</label><textarea id="run-note-text" maxlength="2000" required></textarea><button class="button" type="submit">Append run note</button></form><hr><form id="run-tags-form"><label class="field" for="tags-operator">Tag editor</label><input id="tags-operator" maxlength="120" required><label class="field" for="run-tag-values">Tags, separated by commas</label><input id="run-tag-values" maxlength="409" placeholder="Up to ten tags"><button class="button" type="submit">Save run tags</button></form><p class="feature-note">Notes are append-only and redact known secrets. Tags keep revision history. Neither changes execution state. Tags and notes are searchable in Evidence search.</p>');

  function renderAnnotations(){el('annotation-context').textContent='Run '+annotationRun;el('run-notes').innerHTML=annotations.notes.length?annotations.notes.map(n=>'<section class="action-row"><strong>'+escape(n.operator)+'</strong><p>'+escape(n.note)+'</p><p class="feature-note">'+new Date(n.time_ns/1e6).toLocaleString()+'</p></section>').join(''):'<p class="feature-note">No investigation notes recorded.</p>';el('run-tag-values').value=annotations.tags.join(', ');}

  async function openNotes(id){annotationRun=id;annotations=null;el('run-notes').replaceChildren();el('run-tag-values').value='';notes.showModal();msg(notes,'');try{annotations=await api('/api/annotations',{run_id:id});renderAnnotations();}catch(e){msg(notes,e.message);}}

  el('run-note-form').onsubmit=event=>submit(event,notes,async()=>{annotations=await api('/api/run-note',{run_id:annotationRun,operator:el('note-operator').value,note:el('run-note-text').value});el('run-note-text').value='';renderAnnotations();msg(notes,'Note appended. Execution state unchanged.');lastEvents='';});

  el('run-tags-form').onsubmit=event=>submit(event,notes,async()=>{if(!annotations)throw Error('Reload annotations first.');annotations=await api('/api/run-tags',{run_id:annotationRun,operator:el('tags-operator').value,tags:el('run-tag-values').value.split(',').map(t=>t.trim()).filter(Boolean),expected_revision:annotations.revision});renderAnnotations();msg(notes,'Tags saved at revision '+annotations.revision+'. Execution state unchanged.');lastEvents='';});



  let triageRows=[],triageCurrent=null;

  const triage=dialog('Incident assignment and priority','<p class="feature-note">Organize investigation work without changing containment or review status. Assignment is local recordkeeping; no notifications are sent.</p><div class="operation-grid"><div><label class="field" for="triage-owner-filter">Find owner</label><input id="triage-owner-filter" maxlength="120"></div><div><label class="field" for="triage-priority-filter">Priority filter</label><select id="triage-priority-filter"><option value="">All priorities</option><option>urgent</option><option>high</option><option>normal</option><option>low</option></select></div></div><button class="button" type="button" id="triage-refresh">Refresh assignments</button><div class="operation-result" id="triage-list"></div>');

  const assignment=dialog('Assign incident','<p id="triage-context" class="feature-note"></p><form id="triage-form"><label class="field" for="triage-operator">Assignment editor</label><input id="triage-operator" required maxlength="120"><label class="field" for="triage-owner">Assigned owner</label><input id="triage-owner" maxlength="120" placeholder="Empty means unassigned"><label class="field" for="triage-priority">Priority</label><select id="triage-priority"><option>low</option><option>normal</option><option>high</option><option>urgent</option></select><button class="button" type="submit">Save assignment</button></form>');

  function renderTriage(){const owner=el('triage-owner-filter').value.toLowerCase(),priority=el('triage-priority-filter').value;const rank={urgent:0,high:1,normal:2,low:3};const rows=triageRows.filter(r=>r.triage.owner.toLowerCase().includes(owner)&&(!priority||priority===r.triage.priority)).sort((a,b)=>rank[a.triage.priority]-rank[b.triage.priority]||b.time_ns-a.time_ns);el('triage-list').innerHTML=rows.length?rows.map(r=>'<section class="action-row">'+badge(r.action)+' <strong>'+escape(r.triage.priority)+'</strong><p>'+escape(r.triage.owner||'Unassigned')+' · '+escape(r.state)+' · '+escape(r.run_id)+'</p><p class="feature-note">'+escape(r.reasons.join(', '))+'</p><button class="button" type="button" data-assign="'+escape(r.trigger_id)+'">Edit assignment</button></section>').join(''):'<p class="feature-note">No matching incidents.</p>';}

  async function refreshTriage(){const data=await api('/api/triage-list',{});triageRows=data.incidents;renderTriage();}

  async function openTriage(){triage.showModal();msg(triage,'');try{await refreshTriage();}catch(e){msg(triage,e.message);}}

  el('triage-owner-filter').oninput=renderTriage;el('triage-priority-filter').onchange=renderTriage;el('triage-refresh').onclick=()=>refreshTriage().catch(e=>msg(triage,e.message));

  el('triage-list').onclick=event=>{const target=event.target.closest('[data-assign]');if(!target)return;triageCurrent=triageRows.find(r=>r.trigger_id===target.dataset.assign);el('triage-context').textContent='Run '+triageCurrent.run_id+' · '+triageCurrent.action;el('triage-owner').value=triageCurrent.triage.owner;el('triage-priority').value=triageCurrent.triage.priority;msg(assignment,'');assignment.showModal();};

  el('triage-form').onsubmit=event=>submit(event,assignment,async()=>{await api('/api/incident-triage',{trigger_id:triageCurrent.trigger_id,operator:el('triage-operator').value,owner:el('triage-owner').value,priority:el('triage-priority').value,expected_revision:triageCurrent.triage.revision});assignment.close();await refreshTriage();msg(triage,'Assignment recorded. Containment and review status unchanged.');});



  let searchRuns=[];

  const search=dialog('Evidence search','<p class="feature-note">Search verified redacted audit evidence, including model assessments, rules, notes and tags. Source text is omitted from the ledger. This search does not call the model.</p><form id="evidence-search-form"><label class="field" for="evidence-query">Search words or phrase</label><input id="evidence-query" maxlength="200" required><div class="operation-grid"><div><label class="field" for="evidence-kind">Event kind</label><select id="evidence-kind"><option value="">All event kinds</option></select></div><div><label class="field" for="evidence-run">Run scope</label><select id="evidence-run"><option value="">All runs</option></select></div></div><button class="button" type="submit">Search recorded evidence</button></form><div class="operation-result" id="evidence-results"></div>');

  function openSearch(){el('evidence-run').replaceChildren(new Option('All runs',''),...searchRuns.map(r=>new Option(r.state+' · '+r.objective.slice(0,55)+' · '+r.id.slice(0,8),r.id)));msg(search,'');search.showModal();}

  el('evidence-search-form').onsubmit=event=>submit(event,search,async()=>{const kind=el('evidence-kind').value,data=await api('/api/evidence-search',{query:el('evidence-query').value,kind,run_id:el('evidence-run').value,limit:100});el('evidence-kind').replaceChildren(new Option('All event kinds',''),...data.kinds.map(k=>new Option(k,k)));el('evidence-kind').value=kind;msg(search,'Showing '+data.matches.length+' of '+data.total+' matching events. Narrow the scope if needed.');el('evidence-results').innerHTML=data.matches.map(row=>'<section class="action-row"><strong>'+escape(row.kind)+'</strong><p class="feature-note">'+new Date(row.time_ns/1e6).toLocaleString()+' · '+escape(row.event_id)+'</p><pre>'+escape(row.excerpt)+'</pre>'+(row.run_id?'<button class="button" type="button" data-evidence-run="'+escape(row.run_id)+'">Open run evidence</button>':'')+'</section>').join('')||'<p class="feature-note">No matching evidence.</p>';});

  el('evidence-results').onclick=async event=>{const target=event.target.closest('[data-evidence-run]');if(target){search.close();await openRun(target.dataset.evidenceRun);}};

  const bar=document.querySelector('.hero').nextElementSibling;bar.append(button('Template history',openHistory),button('Import workflow',()=>{msg(exchange,'');exchange.showModal();}),button('Incident assignments',openTriage),button('Evidence search',openSearch));

  const previousRun=renderRun;renderRun=function(data){previousRun(data);const toolbar=el('run-detail').querySelector('.toolbar');if(toolbar){const id=data.run.id;toolbar.append(button('Run notes and tags',()=>openNotes(id)));}};

  const previousStats=renderStats;renderStats=function(data){searchRuns=data.runs;previousStats(data);};

})();

