// Giving sheet: click-to-edit for the ACCOUNT's cells (Dec 2026). Grant cells (stage, FC, type,
// likelihood, decision date, the years) edit through _shEd/_shOpen in giving_sheet.js; these edit
// what belongs to the account, each through the write path that owns it:
//   priority, fr_poc, board_poc           setInlineField('account', …)   (server._INLINE_EDIT)
//   priority_reason, introduced_by,
//   funder_interests                      setAccountCultivation          (cultivation.py)
//   decision_maker                        setDecisionMaker               (cultivation.py → account_people)
//   task (Next step, Next action owner)   the task form: edit the soonest open task, or add one
// What is worked out (Last interaction, Days since, In stage since, the giving columns) is not
// editable: it follows the mail, the meetings, the stage history and the gifts.

// One editable account value. html = what it shows (a faint — on hover when empty).
function _shAE(A,field,html,title){
  if(!A||!A.aid||!_canEdit())return html||'';
  return '<span class="she'+(html?'':' shph')+'" tabindex="0" data-acc="'+esc(A.aid)+'" data-f="'+field+'"'+
    (title?' title="'+esc(title)+'"':'')+' onclick="_shAccOpen(this,event)" onkeydown="if(event.key===\'Enter\')_shAccOpen(this,event)">'+(html||'—')+'</span>';}

function _shAccX(aid){var X=window._shHistX;return (X&&X.accounts&&X.accounts[aid])||null;}

// After a save: keep the loaded history in step, and redraw the sheet in place.
function _shAccDone(aid,patch,msg){
  var x=_shAccX(aid);if(x)Object.keys(patch).forEach(function(k){x[k]=patch[k];});
  _shRedraw();_toast(msg||'Saved',false,true);}

function _shAccOpen(el,ev){
  if(ev){ev.stopPropagation();ev.preventDefault&&ev.preventDefault();}
  var aid=el.getAttribute('data-acc'),f=el.getAttribute('data-f'),x=_shAccX(aid)||{};
  if(f==='task'){
    // The task form owns a task's title, due date and assignee: open the soonest open task, or
    // a new one on this account. The sheet reloads the history when the form saves.
    var again=function(){window._shHistFor=null;_shRedraw();};
    var t=x.next_step;
    if(t&&t.task_id)return openForm('Tasks',t.task_id,again);
    window._formPrefill={account:x.account_name||''};return openForm('Tasks',null,again);}
  if(f==='decision_maker')return _shDmOpen(el,aid,x);
  var cur=x[f]||'',ctl,done=false,back=function(){if(!done){done=true;if(ctl.parentNode)ctl.replaceWith(el);}};
  var text=f==='introduced_by'||f==='funder_interests';
  if(text){ctl=document.createElement('input');ctl.type='text';ctl.value=cur;ctl.style.width='14rem';
    ctl.placeholder=f==='introduced_by'?'Who brought us to them':'Geography, theme, grade, ticket size';}
  else{
    var opts=f==='priority'?[['H','H · high'],['M','M · medium'],['L','L · low']]
      :f==='priority_reason'?(window._CULT_REASONS||[]).map(function(r){return [r,r];})
      :f==='board_poc'?_boardOpts(cur).map(function(o){return [o.value,o.label];})
      :Object.keys((window.ME&&ME.team_names)||{}).map(function(k){return [k,ME.team_names[k]];})
         .sort(function(a,b){return a[1].localeCompare(b[1]);});
    if(cur&&!opts.some(function(o){return o[0]===cur;}))opts.push([cur,_who(cur)||cur]);
    ctl=document.createElement('select');
    ctl.innerHTML='<option value="">—</option>'+opts.map(function(o){return '<option value="'+esc(o[0])+'"'+(o[0]===cur?' selected':'')+'>'+esc(o[1])+'</option>';}).join('');}
  ctl.className='shc';
  var save=function(){if(done)return;var v=ctl.value.trim();if(v===cur){back();return;}done=true;ctl.disabled=true;
    var patch={};patch[f]=v;
    var fail=function(){_toast('Save failed',true);_shRedraw();};
    if(f==='priority'||f==='fr_poc'||f==='board_poc')
      runF('setInlineField',['account',aid,f,v],function(r){if(!r||!r.ok)return fail();_shAccDone(aid,patch,{fr_poc:'FR owner saved',board_poc:'Board POC saved'}[f]||'Priority saved');},fail);
    else run('setAccountCultivation',[aid,f,v],function(r){if(!r||!r.ok)return fail();_shAccDone(aid,patch);});};
  ctl.onclick=function(e){e.stopPropagation();};
  ctl.onkeydown=function(e){if(e.key==='Escape'){e.stopPropagation();back();}if(text&&e.key==='Enter')save();};
  if(text)ctl.onblur=save;else{ctl.onchange=save;ctl.onblur=function(){setTimeout(back,150);};}
  el.replaceWith(ctl);ctl.focus();
  try{if(!text&&ctl.showPicker)ctl.showPicker();}catch(e){}}

// Decision maker: pick one of the account's contacts. Tags them Decision maker in Who to talk to
// and takes the tag off whoever held it.
function _shDmOpen(el,aid,x){
  run('getAccountContactsBrief',[aid],function(r){
    var cs=(r&&r.contacts)||[];
    if(!cs.length){_toast('No contacts on this account yet: add one on the account page',true);return;}
    var cur=(r.decision_makers||[])[0]||'',ctl=document.createElement('select'),done=false;
    ctl.className='shc';
    ctl.innerHTML='<option value="">— nobody</option>'+cs.map(function(c){
      return '<option value="'+esc(c.contact_id)+'"'+(c.contact_id===cur?' selected':'')+'>'+esc(c.name+(c.title?' · '+c.title:''))+'</option>';}).join('');
    var back=function(){if(!done){done=true;if(ctl.parentNode)ctl.replaceWith(el);}};
    ctl.onclick=function(e){e.stopPropagation();};
    ctl.onkeydown=function(e){if(e.key==='Escape'){e.stopPropagation();back();}};
    ctl.onblur=function(){setTimeout(back,150);};
    ctl.onchange=function(){if(done)return;var v=ctl.value;if(v===cur){back();return;}done=true;ctl.disabled=true;
      run('setDecisionMaker',[aid,v],function(res){
        if(!res||!res.ok){_toast('Save failed',true);_shRedraw();return;}
        var c=cs.filter(function(c){return c.contact_id===v;})[0];
        // Clearing it falls back to the Grant Lead on the next load, as the column does.
        _shAccDone(aid,{decision_maker:c?c.name:'',decision_maker_role:c?'Decision maker':'',decision_maker_id:v},'Decision maker saved');});};
    if(el.parentNode){el.replaceWith(ctl);ctl.focus();try{if(ctl.showPicker)ctl.showPicker();}catch(e){}}});}
