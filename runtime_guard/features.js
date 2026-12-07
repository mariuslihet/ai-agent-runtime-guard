'use strict';
(() => {
  const tools = {read:'Read a file',read_secret:'Read sensitive input',read_untrusted:'Read untrusted input',transform:'Transform current text',write:'Write an internal file',export:'Write to an export sink',checkpoint:'Record checkpoint'};
  const operations = {identity:'Keep original text',upper:'Uppercase',lower:'Lowercase',sha256:'SHA-256 digest',summarize:'Text statistics'};
  const style = document.createElement('style');
  style.textContent = '.run[hidden]{display:none}.action-row{border:1px solid var(--line);border-radius:5px;padding:12px;margin:12px 0}.action-row select,.action-row input{margin-bottom:9px}.action-row .button{padding:4px 9px}.feature-dialog{max-width:680px;max-height:90vh;overflow:auto}.feature-note{font-size:11px;color:var(--muted)}.run-filter{padding:12px 16px}.run-filter input,.run-filter select{margin-bottom:8px}#custom-editor{margin-bottom:18px}';
  document.head.append(style);

  function composer(container, continuation=false) {
    const list=document.createElement('div'),add=document.createElement('button');
    add.type='button';add.className='button';add.textContent='Add action';container.append(list,add);
    const rows=[];
    function addRow() {
      if(rows.length>=40){showMessage('A workflow can contain at most 40 actions.');return;}
      const row=document.createElement('div');row.className='action-row';
      const label=document.createElement('label');label.className='field';label.textContent='Action '+(rows.length+1);
      const select=document.createElement('select');select.setAttribute('aria-label','Tool for action '+(rows.length+1));
      Object.entries(tools).forEach(([value,text])=>select.add(new Option(text,value)));
      const field=document.createElement('div');
      const remove=document.createElement('button');remove.type='button';remove.className='button';remove.textContent='Remove action';
      row.append(label,select,field,remove);list.append(row);
      const entry={row,select,field};rows.push(entry);
      function update(){field.replaceChildren();if(select.value==='checkpoint')return;let input;
        if(select.value==='transform'){input=document.createElement('select');Object.entries(operations).forEach(([value,text])=>input.add(new Option(text,value)));input.setAttribute('aria-label','Transformation');}
        else{input=document.createElement('input');input.maxLength=1024;input.required=true;input.setAttribute('aria-label','Workspace path');input.placeholder=continuation?'Explicit workspace path':'Workspace path, $input or $output';input.value=continuation?'':(['write','export'].includes(select.value)?'$output':'$input');}
        field.append(input);
      }
      select.onchange=update;update();remove.onclick=()=>{rows.splice(rows.indexOf(entry),1);row.remove();};
    }
    add.onclick=addRow;
    return {add:addRow,read(){if(!rows.length)throw Error('Add at least one action.');return rows.map(({select,field})=>({tool:select.value,args:select.value==='checkpoint'?{}:select.value==='transform'?{operation:field.firstChild.value}:{path:field.firstChild.value.trim()}}));}};
  }

  $('scenario').add(new Option('Custom workflow','custom'));
  const editor=document.createElement('div');editor.id='custom-editor';editor.hidden=true;
  const note=document.createElement('p');note.className='feature-note';note.textContent='$input uses your source text file. $output creates a unique internal report. All paths and actions pass through the guard.';editor.append(note);
  $('content').after(editor);const builder=composer(editor);
  $('scenario').addEventListener('change',()=>{editor.hidden=$('scenario').value!=='custom';if(!editor.hidden&&!editor.querySelector('.action-row'))builder.add();});
  const originalSubmit=$('launch-form').onsubmit;
  let knownRunIds=new Set(),priorRunIds=new Set(),awaitingNewRun=false;
  $('launch-form').onsubmit=async event=>{
    priorRunIds=new Set(knownRunIds);awaitingNewRun=true;
    if($('scenario').value!=='custom')return originalSubmit(event);
    event.preventDefault();
    try {const steps=builder.read();$('launch-button').disabled=true;const job=await api('/api/custom',{objective:$('objective').value,content:$('content').value,steps});selected=null;selectedStep=null;lastEvents='';showMessage('Custom workflow accepted. Job '+job.job_id.slice(0,12));await poll();}
    catch(error){awaitingNewRun=false;showMessage(error.message);$('launch-button').disabled=false;}
  };

  const dialog=document.createElement('dialog');dialog.className='feature-dialog';
  dialog.innerHTML='<form id="continue-form"><h3>Continue with revised actions</h3><p class="feature-note" id="continue-context"></p><label class="field" for="continue-operator">Operator</label><input id="continue-operator" required maxlength="120"><label class="field" for="continue-reason">Inspection and revision reason</label><textarea id="continue-reason" required maxlength="1000"></textarea><div id="continue-actions"></div><p class="feature-note">Clearance retains source labels, history and safety rules. Use explicit workspace paths. These actions run only after clearance is recorded.</p><div class="dialog-actions"><button class="button" type="button" id="continue-cancel">Cancel</button><button class="button" type="submit">Clear and execute revised actions</button></div></form>';
  document.body.append(dialog);const continuation=composer($('continue-actions'),true);continuation.add();$('continue-cancel').onclick=()=>dialog.close();
  $('continue-form').onsubmit=async event=>{event.preventDefault();try{const steps=continuation.read();await api('/api/continue',{run_id:selected,steps,operator:$('continue-operator').value,reason:$('continue-reason').value});dialog.close();lastEvents='';showMessage('Revised actions accepted for guarded execution.');await poll();}catch(error){showMessage(error.message);}};

  async function download(format){try{const response=await fetch('/api/report/'+selected+'?format='+format,{headers:{'X-Guard-Token':token}});if(!response.ok){const error=await response.json();throw Error(error.error);}const url=URL.createObjectURL(await response.blob());const link=document.createElement('a');link.href=url;link.download='runtime-incident-'+selected+'.'+format;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(error){showMessage(error.message);}}
  const originalRun=renderRun;
  renderRun=function(data){originalRun(data);const toolbar=$('run-detail').querySelector('.toolbar');if(!toolbar)return;
    if(['PAUSED','RUNNING','THROTTLED'].includes(data.run.state)){const next=document.createElement('button');next.className='button';next.textContent='Continue with revised actions';next.onclick=()=>{const source=data.events.find(e=>e.kind==='workflow_plan')?.body.input_path||data.events.find(e=>e.kind==='step'&&['read','read_secret','read_untrusted'].includes(e.body.tool))?.body.args.path;$('continue-context').textContent='Run '+data.run.id+(source?' · Source: '+source:'')+' · Source labels: '+(data.run.taint.join(', ')||'none recorded');dialog.showModal();};toolbar.append(next);}
    ['json','csv'].forEach(format=>{const button=document.createElement('button');button.className='button';button.textContent='Export '+format.toUpperCase();button.onclick=()=>download(format);toolbar.append(button);});
  };

  const filters=document.createElement('div');filters.className='run-filter';filters.innerHTML='<label class="field" for="run-search">Find runs</label><input id="run-search" placeholder="Objective, agent or run ID"><select id="run-state" aria-label="Filter run state"><option value="">All states</option>'+['RUNNING','THROTTLED','PAUSED','KILLED','COMPLETED','FAILED'].map(s=>'<option>'+s+'</option>').join('')+'</select>';
  $('runs').before(filters);
  function filterRuns(){const search=$('run-search').value.toLowerCase(),state=$('run-state').value;$('runs').querySelectorAll('[data-run]').forEach(row=>{row.hidden=!(row.textContent.toLowerCase().includes(search)&&(!state||row.querySelector('.badge')?.textContent===state));});}
  $('run-search').oninput=filterRuns;$('run-state').onchange=filterRuns;
  const originalStats=renderStats;let lastJobNotice='';
  renderStats=function(data){if(awaitingNewRun){const fresh=data.runs.find(r=>!priorRunIds.has(r.id));if(fresh){selected=fresh.id;selectedStep=null;lastEvents='';awaitingNewRun=false;}}knownRunIds=new Set(data.runs.map(r=>r.id));originalStats(data);filterRuns();const failed=Object.entries(data.jobs).find(([,job])=>job.state==='FAILED');if(failed&&lastJobNotice!==failed[0]){lastJobNotice=failed[0];showMessage('Workflow stopped before completion: '+failed[1].error_type+'. Inspect the selected run and its incident report.');}};
})();
