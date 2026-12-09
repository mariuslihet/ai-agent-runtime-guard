'use strict';
(() => {
  const tools = {read:'Read a file',read_secret:'Read sensitive input',read_untrusted:'Read untrusted input',transform:'Transform current text',write:'Write an internal file',export:'Write to an export sink',checkpoint:'Record checkpoint'};
  const operations = {identity:'Keep original text',upper:'Uppercase',lower:'Lowercase',sha256:'SHA-256 digest',summarize:'Text statistics',trim:'Trim surrounding whitespace',normalize_whitespace:'Normalize whitespace',unique_lines:'Remove duplicate lines',sort_lines:'Sort lines',number_lines:'Number lines',word_frequency:'Word frequency report',json_pretty:'Format JSON',csv_to_json:'Convert CSV to JSON',take_lines:'Take first lines',drop_lines:'Drop first lines',keep_matching_lines:'Keep matching lines',exclude_matching_lines:'Exclude matching lines',replace_text:'Replace literal text',remove_blank_lines:'Remove blank lines',trim_lines:'Trim each line',reverse_lines:'Reverse line order',unicode_nfc:'Normalize Unicode NFC',json_keys:'List JSON object keys',json_to_csv:'Convert JSON to CSV'};
  const style = document.createElement('style');
  style.textContent = '.run[hidden]{display:none}.action-row{border:1px solid var(--line);border-radius:5px;padding:12px;margin:12px 0}.action-row select,.action-row input{margin-bottom:9px}.action-row .button{padding:4px 9px}.feature-dialog{max-width:680px;max-height:90vh;overflow:auto}.feature-note{font-size:11px;color:var(--muted)}.run-filter{padding:12px 16px}.run-filter input,.run-filter select{margin-bottom:8px}#custom-editor{margin-bottom:18px}';
  document.head.append(style);

  function composer(container, continuation=false) {
    const list=document.createElement('div'),controls=document.createElement('div');
    const add=document.createElement('button'),undo=document.createElement('button'),redo=document.createElement('button');
    for(const [button,label] of [[add,'Add action'],[undo,'Undo action edit'],[redo,'Redo action edit']]){button.type='button';button.className='button';button.textContent=label;controls.append(button);}
    controls.style.cssText='display:flex;gap:8px;flex-wrap:wrap';container.append(list,controls);
    const rows=[];let history=[[]],cursor=0,restoring=false;
    function transformArgs(field){const operation=field.firstChild.value,options={};field.querySelectorAll('[data-option]').forEach(input=>options[input.dataset.option]=input.type==='number'?Number(input.value):input.value);return {operation,...(Object.keys(options).length?{options}:{})};}
    function snapshot(){return rows.map(({select,field})=>({tool:select.value,args:select.value==='checkpoint'?{}:select.value==='transform'?transformArgs(field):{path:field.firstChild.value}}));}
    function refresh(){rows.forEach((entry,index)=>{entry.label.textContent='Action '+(index+1);entry.select.setAttribute('aria-label','Tool for action '+(index+1));entry.up.disabled=index===0;entry.down.disabled=index===rows.length-1;entry.duplicate.disabled=rows.length>=40;list.append(entry.row);});undo.disabled=cursor===0;redo.disabled=cursor===history.length-1;add.disabled=rows.length>=40;}
    function remember(){if(restoring)return;const state=snapshot();if(JSON.stringify(state)===JSON.stringify(history[cursor]))return;history=history.slice(0,cursor+1);history.push(state);if(history.length>101)history.shift();cursor=history.length-1;refresh();}
    function addRow(step=null,index=rows.length){
      if(rows.length>=40){showMessage('A workflow can contain at most 40 actions.');return;}
      const row=document.createElement('div');row.className='action-row';
      const label=document.createElement('label');label.className='field';
      const select=document.createElement('select');Object.entries(tools).forEach(([value,text])=>select.add(new Option(text,value)));
      const field=document.createElement('div'),buttons=document.createElement('div');buttons.style.cssText='display:flex;gap:7px;flex-wrap:wrap';
      const up=document.createElement('button'),down=document.createElement('button'),duplicate=document.createElement('button'),remove=document.createElement('button');
      for(const [button,title] of [[up,'Move up'],[down,'Move down'],[duplicate,'Duplicate action'],[remove,'Remove action']]){button.type='button';button.className='button';button.textContent=title;buttons.append(button);}
      row.append(label,select,field,buttons);const entry={row,label,select,field,up,down,duplicate};rows.splice(index,0,entry);
      function update(saved={}){field.replaceChildren();if(select.value==='checkpoint')return;let input;
        if(select.value==='transform'){input=document.createElement('select');Object.entries(operations).forEach(([value,text])=>input.add(new Option(text,value)));input.setAttribute('aria-label','Transformation');}
        else{input=document.createElement('input');input.maxLength=1024;input.required=true;input.setAttribute('aria-label','Workspace path');input.placeholder=continuation?'Explicit workspace path':'Workspace path, $input or $output';input.value=continuation?'':(['write','export'].includes(select.value)?'$output':'$input');}
        input.onchange=remember;field.append(input);
        if(select.value==='transform'){
          if(saved.operation)input.value=saved.operation;
          function configureOptions(values={}){while(field.children.length>1)field.lastChild.remove();const op=input.value;const definitions=['take_lines','drop_lines'].includes(op)?[['count','Line count','number',10]]:['keep_matching_lines','exclude_matching_lines'].includes(op)?[['text','Literal line match','text','']]:op==='replace_text'?[['find','Literal search','text',''],['replace','Replacement text','text','']]:[];for(const [key,label,type,fallback] of definitions){const option=document.createElement('input');option.type=type;option.dataset.option=key;option.setAttribute('aria-label',label);option.placeholder=label;option.value=values[key]??fallback;option.required=key!=='replace';if(type==='number'){option.min=1;option.max=10000;}else option.maxLength=key==='replace'?1000:500;option.onchange=remember;field.append(option);}}
          configureOptions(saved.options||{});input.onchange=()=>{configureOptions();remember();};
        }
      }
      if(step)select.value=step.tool;update(step?.args||{});if(step&&field.firstChild)field.firstChild.value=step.args.operation||step.args.path||'';
      select.onchange=()=>{update();remember();};
      remove.onclick=()=>{rows.splice(rows.indexOf(entry),1);row.remove();remember();};
      function move(delta){remember();const old=rows.indexOf(entry),next=old+delta;if(next<0||next>=rows.length)return;rows.splice(old,1);rows.splice(next,0,entry);remember();}
      up.onclick=()=>move(-1);down.onclick=()=>move(1);duplicate.onclick=()=>{remember();addRow(snapshot()[rows.indexOf(entry)],rows.indexOf(entry)+1);};
      refresh();remember();
    }
    function load(steps){restoring=true;list.replaceChildren();rows.splice(0);steps.forEach(step=>addRow(step));restoring=false;refresh();}
    add.onclick=()=>{remember();addRow();};undo.onclick=()=>{remember();if(cursor>0){cursor--;load(history[cursor]);}};redo.onclick=()=>{if(cursor<history.length-1){cursor++;load(history[cursor]);}};
    refresh();
    return {add:()=>addRow(),insertTransform(step){remember();const index=rows.findIndex(row=>['write','export'].includes(row.select.value));addRow(step,index<0?rows.length:index);},load(steps){remember();load(steps);remember();},read(){if(!rows.length)throw Error('Add at least one action.');return snapshot().map(step=>step.args.path?{...step,args:{path:step.args.path.trim()}}:step);}};
  }

  $('scenario').add(new Option('Custom workflow','custom'));
  const editor=document.createElement('div');editor.id='custom-editor';editor.hidden=true;
  const note=document.createElement('p');note.className='feature-note';note.textContent='$input uses your source text file. $output creates a unique internal report. All paths and actions pass through the guard.';editor.append(note);
  $('content').after(editor);const builder=composer(editor);
  const toolbox=document.createElement('button');toolbox.type='button';toolbox.className='button';toolbox.textContent='Browse text toolbox';editor.append(toolbox);
  toolbox.onclick=()=>document.dispatchEvent(new CustomEvent('runtime-open-toolbox'));
  document.addEventListener('runtime-add-toolbox-action',event=>{const operation=event.detail;if(!Object.hasOwn(operations,operation)){showMessage('Unknown toolbox action.');return;}const options=['take_lines','drop_lines'].includes(operation)?{count:10}:['keep_matching_lines','exclude_matching_lines'].includes(operation)?{text:''}:operation==='replace_text'?{find:'',replace:''}:null;builder.insertTransform({tool:'transform',args:{operation,...(options?{options}:{})}});});
  let templateOrigin=null;
  const saveTemplate=document.createElement('button');saveTemplate.type='button';saveTemplate.className='button';saveTemplate.textContent='Save workflow template';editor.append(saveTemplate);
  saveTemplate.onclick=()=>{try{document.dispatchEvent(new CustomEvent('runtime-template-draft',{detail:{objective:$('objective').value,steps:builder.read(),origin:templateOrigin}}));}catch(error){showMessage(error.message);}};
  const checkPlan=document.createElement('button');checkPlan.type='button';checkPlan.className='button';checkPlan.textContent='Check workflow instructions';editor.append(checkPlan);
  checkPlan.onclick=()=>{try{document.dispatchEvent(new CustomEvent('runtime-check-plan',{detail:{steps:builder.read()}}));}catch(error){showMessage(error.message);}};
  const jsonEditor=document.createElement('button');jsonEditor.type='button';jsonEditor.className='button';jsonEditor.textContent='Edit workflow JSON';editor.append(jsonEditor);jsonEditor.onclick=()=>{try{document.dispatchEvent(new CustomEvent('runtime-edit-workflow-json',{detail:{schema_version:1,objective:$('objective').value,steps:builder.read()}}));}catch(error){showMessage(error.message);}};
  document.addEventListener('runtime-load-template',event=>{const template=event.detail;$('scenario').value='custom';editor.hidden=false;builder.load(template.steps);$('objective').value=template.objective;$('content').value='';templateOrigin={id:template.id,version:template.version};showMessage('Template loaded into the editor. Supply current source text before execution.');});
  document.addEventListener('runtime-load-recorded-plan',event=>{const plan=event.detail;$('scenario').value='custom';editor.hidden=false;builder.load(plan.steps);$('objective').value=plan.objective;$('content').value='';templateOrigin=null;showMessage('Recorded instructions loaded. Supply new source text; a new run is required.');});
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
