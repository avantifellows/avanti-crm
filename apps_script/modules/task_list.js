// Tasks handled from the page (grant page redesign, PR 5, Dec 2026). The fundraising team asked to
// mark tasks done, edit them and close them from the grant page, without going to the Tasks page.
// The account page uses the same list for the account's own tasks, the ones tied to no grant
// (cleanup PR, Dec 2026): getTodos rows, so besides 'tasks' and 'reporting' it ticks the
// reconcile's account tasks, follow-ups and the AI concern, each through its own RPC (TL_DONE).
//
// taskList(o) returns the list's HTML. o:
//   key        a page-unique id for this list (handlers and the Undo bar find it by key)
//   items      open rows: flag_tasks.page_rows' `open` (store 'tasks') and the reporting rows
//              (store 'reporting'), each {store, task_id, text, owner, owner_name, deadline, status,
//              flag_code, flag_item, close_note, check, notes}
//   done       closed rows, newest first, for "Show done"
//   firing     fn(code, item) -> the open flag result, or null: is the task's flag still firing?
//   dontFlag   fn(code, item): open the page's "Don't flag" dialog (flag_ui.js) for that flag
//   addTask    fn(): the "+ Task" link; addLabel names it (default "+ Task on this grant")
//   go         fn(row): where a row that is not a task goes (a meeting, a submission deadline)
//   onChange   fn(): redraw after a change the list cannot show by itself (an Edit, a Reopen)
//
// What each control does (all write through the CRM's existing task paths; closeTask is new
// because nothing stored a close note before):
//   tick       done: setTaskStatus(id, 'Done'). The row drops out with a 5-second Undo, which
//              puts the old status back. A reporting row asks for its proof link first
//              (_proofDone, the reconcile rule from PR #55). If the task's flag still fires,
//              the tick asks first: mark it done anyway, or Don't flag with a note. Ticking
//              done never clears a flag (docs/FLAGS.md, condition 4).
//   Owner ▾    bulkTaskAction('reassign')        Due ▾  bulkTaskAction('due')
//   Edit       the task form (openForm)          Close…  closeTask(id, reason, note): Cancelled,
//              Not needed or Done elsewhere, and a note, which is required.
// Rows are a ui_table.js table, so under 700px each task is a card.

var TL_UNDO_MS=5000;
var TL_REASONS=[['cancelled','Cancelled','Not doing it'],['not_needed','Not needed','It turned out not to be needed'],
  ['done_elsewhere','Done elsewhere','Already done, somewhere else']];

function _tl(key){window._TL=window._TL||{};return window._TL[key];}

function _tlSub(r){
  var bits=[];
  if(r.store==='reporting')bits.push('report · mark done with its proof link');
  else if(r.flag_code)bits.push('from the flag '+r.flag_code);
  else if(r.store==='meeting')bits.push('meeting');
  else if(r.store==='grant_deadline')bits.push('submission deadline');
  else bits.push(r.source==='manual'||!r.source?'task':r.source);
  var h='<div class="text-xs text-zinc-500 font-normal">'+esc(bits.join(' · '))+'</div>';
  if(r.check)h+='<div class="text-xs text-amber-800 font-normal" data-tl-check>'+esc(r.close_note)+'</div>';
  return h;}

function _tlOwnerCell(key,i,r){
  if(r.store!=='tasks'||!_canEdit())return esc(r.owner_name||_who(r.owner)||'—');
  var ppl=((window.ME&&ME.all_people)||[]).slice(),has=false;
  ppl.forEach(function(p){if(p.value===r.owner)has=true;});
  if(r.owner&&!has)ppl.unshift({value:r.owner,label:r.owner_name||_who(r.owner)||r.owner});
  return '<select aria-label="Owner" class="text-sm border border-zinc-200 rounded px-1 py-0.5 bg-white max-w-[11rem]" onchange="_tlOwner('+
    aesc(JSON.stringify(key))+','+i+',this)">'+(r.owner?'':'<option value="">Unassigned</option>')+
    ppl.map(function(p){return '<option value="'+aesc(p.value)+'"'+(p.value===r.owner?' selected':'')+'>'+esc(p.label)+'</option>';}).join('')+'</select>';}

function _tlDueCell(key,i,r){
  var d=String(r.deadline||'').slice(0,10);
  if(!_canEdit()||(r.store!=='tasks'&&r.store!=='reporting'))return d?esc(d):'<span class="text-zinc-400">no date</span>';
  var late=d&&d<new Date().toISOString().slice(0,10);
  return '<input type="date" aria-label="Due" value="'+aesc(d)+'" class="text-sm border border-zinc-200 rounded px-1 py-0.5 '+
    (late?'text-rose-700':'')+'" onchange="_tlDue('+aesc(JSON.stringify(key))+','+i+',this)">';}

// How a tick closes each kind of row: [rpc, args, undo args or null]. A store not listed (an ask,
// a tagging question, a meeting) is not ticked here: its row opens with o.go.
var TL_DONE={
  tasks:function(r,prev){return ['setTaskStatus',[r.task_id,'Done'],[r.task_id,prev]];},
  account_tasks:function(r,prev){return ['setAccountTaskStatus',[r.task_id,'done'],[r.task_id,prev]];},
  followup:function(r){return ['resolveQuestion',[r.task_id,''],null];},
  concern:function(r){return ['resolveConcern',[r.task_id],null];}};
function _tlTickable(r){return r.store==='reporting'||!!TL_DONE[r.store];}

function _tlActs(key,i,r){
  var k=aesc(JSON.stringify(key)),b='class="text-xs px-2 py-0.5 border border-zinc-300 rounded-md bg-white text-zinc-700 hover:bg-zinc-50"';
  if(!_tlTickable(r))return _tl(key).go?'<a class="text-xs text-teal-700 hover:underline cursor-pointer whitespace-nowrap" onclick="_tlGo('+k+','+i+')">Go ↓</a>':'';
  if(!_canEdit())return '';
  if(r.store==='reporting')return '<button type="button" '+b+' onclick="_tlEdit('+k+','+i+')">Open report</button>';
  if(r.store!=='tasks')return _tl(key).go?'<a class="text-xs text-teal-700 hover:underline cursor-pointer whitespace-nowrap" onclick="_tlGo('+k+','+i+')">Open</a>':'';
  return '<span class="inline-flex gap-1 whitespace-nowrap"><button type="button" '+b+' onclick="_tlEdit('+k+','+i+')">Edit</button>'+
    '<button type="button" '+b+' onclick="_tlClose('+k+','+i+')">Close…</button></span>';}

function _tlDoneHtml(key,done){
  if(!done||!done.length)return '';
  var k=aesc(JSON.stringify(key));
  return '<details class="mt-3 text-sm" data-tl-done><summary class="cursor-pointer text-zinc-500">Show done ('+done.length+')</summary>'+
    '<div class="mt-2">'+done.map(function(r,i){
      return '<div class="flex items-start justify-between gap-3 py-1.5 border-t border-zinc-100 first:border-0">'+
        '<div class="min-w-0"><div class="text-zinc-700">'+esc(r.text)+'</div>'+
        '<div class="text-xs text-zinc-500">'+esc(r.status)+(r.closed_at?' · '+esc(String(r.closed_at).slice(0,10)):'')+
          (r.closed_by?' · '+esc(r.closed_by_name||_who(r.closed_by)||r.closed_by):'')+'</div>'+
        (r.close_note?'<div class="text-xs text-zinc-600">'+esc(r.close_note)+'</div>':'')+'</div>'+
        (_canEdit()?'<button type="button" class="shrink-0 text-xs text-teal-700 hover:underline" onclick="_tlReopen('+k+','+i+')">Reopen</button>':'')+
        '</div>';}).join('')+'</div></details>';}

function taskList(o){
  o=o||{};var key=o.key||'tl';
  window._TL=window._TL||{};window._TL[key]=o;
  var items=o.items||[],k=aesc(JSON.stringify(key));
  var head='<div class="flex flex-wrap items-center justify-between gap-2 mb-2 text-sm">'+
    '<span class="text-zinc-500" data-tl-count>'+items.length+' open</span>'+
    '<span>'+(o.addTask&&_canEdit()?'<a class="text-teal-700 hover:underline cursor-pointer" onclick="_tlAdd('+k+')">'+esc(o.addLabel||'+ Task on this grant')+'</a>':'')+'</span></div>';
  var rows=table([
      {label:'',kind:'mark',cell:function(r,i){return _tlTickable(r)?'<input type="checkbox" aria-label="Mark done" class="w-4 h-4 accent-teal-700"'+
        (_canEdit()?'':' disabled')+' onchange="_tlTick('+k+','+i+',this)">':'<span class="inline-block w-2 h-2 rounded-full bg-zinc-300 mt-1.5" aria-hidden="true"></span>';}},
      {label:'Task',kind:'lead',cell:function(r){return '<div class="text-zinc-900">'+esc(r.text||'(no title)')+'</div>'+_tlSub(r);}},
      {label:'Owner',cell:function(r,i){return _tlOwnerCell(key,i,r);}},
      {label:'Due',cell:function(r,i){return _tlDueCell(key,i,r);}},
      {label:'',kind:'acts',cell:function(r,i){return _tlActs(key,i,r);}}],
    items,{id:key+'_tbl',empty:'Nothing open.',rowAttr:function(r,i){return ' data-tl-row="'+i+'"';}});
  return '<div data-tl="'+aesc(key)+'">'+head+rows+'<div data-tl-undo class="mt-2 space-y-1"></div>'+_tlDoneHtml(key,o.done)+'</div>';}

function _tlRoot(key){return document.querySelector('[data-tl="'+String(key).replace(/"/g,'\\"')+'"]');}
function _tlRowEl(key,i){var root=_tlRoot(key);return root?root.querySelector('[data-tl-row="'+i+'"]'):null;}
function _tlCount(key){
  var root=_tlRoot(key);if(!root)return;
  var n=0;root.querySelectorAll('[data-tl-row]').forEach(function(tr){if(!tr.hidden)n++;});
  var c=root.querySelector('[data-tl-count]');if(c)c.textContent=n+' open';}
function _tlHide(key,i,on){var tr=_tlRowEl(key,i);if(tr){tr.hidden=!!on;var cb=tr.querySelector('input[type=checkbox]');if(cb)cb.checked=false;}_tlCount(key);}

// The tick. A reporting row needs its proof; a task whose flag still fires asks first.
function _tlTick(key,i,el){
  var o=_tl(key),r=o&&o.items[i];if(!r)return;
  if(el)el.checked=false;
  if(r.store==='reporting'){_proofDone(r.task_id,'',function(){_tlHide(key,i,true);});return;}
  var f=r.flag_code&&o.firing?o.firing(r.flag_code,r.flag_item||''):null;
  if(f){_tlStillFires(key,i,f);return;}
  _tlDone(key,i);}

function _tlStillFires(key,i,f){
  var o=_tl(key),r=o.items[i];
  var ov=_modal('The flag is still on',
    '<div class="space-y-3 text-sm"><p>“'+esc(f.label||r.flag_code)+'” still fires on this grant, so ticking the task does not clear it: '+
    'the flag stays until what it points at is fixed.</p>'+
    '<div class="flex flex-wrap justify-end gap-2"><button data-no class="px-3 py-2 rounded-lg border border-zinc-200">Cancel</button>'+
    (o.dontFlag&&f.suppressible!==false?'<button data-off class="px-3 py-2 rounded-lg border border-zinc-300">Don\u2019t flag…</button>':'')+
    '<button data-ok class="px-4 py-2 rounded-lg bg-teal-700 text-white font-medium">Mark done anyway</button></div></div>');
  ov.querySelector('[data-no]').onclick=function(){ov.remove();};
  ov.querySelector('[data-ok]').onclick=function(){ov.remove();_tlDone(key,i);};
  var off=ov.querySelector('[data-off]');if(off)off.onclick=function(){ov.remove();o.dontFlag(r.flag_code,r.flag_item||'');};
  return ov;}

// Done, with a 5-second Undo that puts the old status back (where the store can take it back).
function _tlDone(key,i){
  var o=_tl(key),r=o.items[i],prev=r.status||(r.store==='tasks'?'Open':'open'),c=TL_DONE[r.store](r,prev);
  run(c[0],c[1],function(res){
    if(res&&res.error){_toast(res.error,true);return;}
    r.status='Done';_tlHide(key,i,true);
    if(c[2])_tlUndoBar(key,i,prev,c[0],c[2]);else _toast('Done',false,true);});}

function _tlUndoBar(key,i,prev,rpc,undoArgs){
  var o=_tl(key),r=o.items[i],root=_tlRoot(key);if(!root)return;
  var box=root.querySelector('[data-tl-undo]'),bar=document.createElement('div');
  bar.className='flex items-center justify-between gap-3 px-3 py-2 rounded-lg bg-zinc-900 text-white text-sm';
  bar.setAttribute('data-tl-undo-row',String(i));
  bar.innerHTML='<span>Done: '+esc(r.text||'')+'</span><button type="button" class="underline font-medium">Undo</button>';
  var gone=false,t=setTimeout(function(){gone=true;bar.remove();},TL_UNDO_MS);
  bar.querySelector('button').onclick=function(){
    if(gone)return;clearTimeout(t);gone=true;bar.remove();
    run(rpc||'setTaskStatus',undoArgs||[r.task_id,prev],function(res){
      if(res&&res.error){_toast(res.error,true);return;}
      r.status=prev;_tlHide(key,i,false);});};
  box.appendChild(bar);
  return bar;}

function _tlOwner(key,i,sel){
  var r=_tl(key).items[i],v=sel.value,old=r.owner;
  if(!v){sel.value=old||'';return;}
  run('bulkTaskAction',['reassign',[{store:r.store,id:r.task_id}],v],function(res){
    if(!res||res.n!==1){sel.value=old||'';_toast('Could not change the owner: refresh the page.',true);return;}
    r.owner=v;_toast('Owner changed',false,true);});}

function _tlDue(key,i,inp){
  var r=_tl(key).items[i],v=inp.value,old=r.deadline||'';
  run('bulkTaskAction',['due',[{store:r.store,id:r.task_id}],v],function(res){
    if(!res||res.n!==1){inp.value=old;_toast('Could not change the date: refresh the page.',true);return;}
    r.deadline=v;_toast(v?'Due '+v:'Date cleared',false,true);});}

function _tlEdit(key,i){
  var o=_tl(key),r=o.items[i];
  if(r.store==='reporting'){if(typeof _pgJump==='function')_pgJump('reporting');else if(r.grant_id)go('grant',r.grant_id);return;}
  openForm('Tasks',r.task_id,function(){if(o.onChange)o.onChange();});}

function _tlGo(key,i){var o=_tl(key);if(o&&o.go)o.go(o.items[i]);}

function _tlAdd(key){
  var o=_tl(key);if(o&&o.addTask)o.addTask();}

// Close…: a reason and a note, both required. The server refuses a blank note too.
function _tlClose(key,i){
  var o=_tl(key),r=o.items[i];
  var ov=_modal('Close this task',
    '<div class="space-y-4 text-sm"><div class="font-medium">'+esc(r.text||'')+'</div>'+
    '<fieldset class="space-y-1"><legend class="text-xs text-zinc-500 mb-1">Why it is closing</legend>'+
      TL_REASONS.map(function(x,j){return '<label class="flex items-start gap-2"><input type="radio" name="tlReason" value="'+x[0]+'"'+(j===0?' checked':'')+
        ' class="mt-1"> <span><b>'+esc(x[1])+'</b>: '+esc(x[2])+'</span></label>';}).join('')+'</fieldset>'+
    '<label class="block"><span class="text-xs text-zinc-500">Note <span class="text-rose-600">(required, stays on the task)</span></span>'+
      '<textarea data-note rows="2" maxlength="2000" class="mt-1 w-full px-3 py-2 rounded-lg border border-zinc-300 focus:border-teal-500 outline-none"></textarea></label>'+
    '<div data-err class="text-rose-700" role="alert" hidden></div>'+
    '<div class="flex justify-end gap-2"><button data-no class="px-3 py-2 rounded-lg border border-zinc-200">Cancel</button>'+
    '<button data-ok class="px-4 py-2 rounded-lg bg-teal-700 text-white font-medium">Close task</button></div></div>');
  var q=function(s){return ov.querySelector(s);},err=q('[data-err]'),note=q('[data-note]');
  var showErr=function(m){err.textContent=m;err.hidden=!m;};
  q('[data-no]').onclick=function(){ov.remove();};
  note.oninput=function(){if(note.value.trim())showErr('');};
  q('[data-ok]').onclick=function(){
    var t=note.value.trim(),why=(ov.querySelector('input[name=tlReason]:checked')||{}).value||'';
    if(!t){showErr('A note is required: say why, so the next person can see it.');note.focus();return;}
    var btn=q('[data-ok]');btn.disabled=true;showErr('');
    runF('closeTask',[r.task_id,why,t],function(res){
      if(!res||res.ok===false){btn.disabled=false;showErr((res&&res.error)||'Could not close the task');return;}
      ov.remove();r.status=res.status;r.close_note=res.close_note;_tlHide(key,i,true);
      _toast('Task closed',false,true);if(o.onChange)o.onChange();},
      function(e){btn.disabled=false;showErr((e&&e.message)||String(e||'Could not close the task'));});};
  setTimeout(function(){note.focus();},0);
  return ov;}

function _tlReopen(key,i){
  var o=_tl(key),r=(o.done||[])[i];if(!r)return;
  run('setTaskStatus',[r.task_id,'Open'],function(res){
    if(res&&res.error){_toast(res.error,true);return;}
    _toast('Reopened',false,true);if(o.onChange)o.onChange();});}

// "+ Task" on a flag. The server opens the flag's own task, or the one already open, or reopens
// the closed one (one open task per grant, flag and item). A reporting flag's task is its
// reporting row, and the AI concern's is the account's concern task: those are not made twice.
// When the grant already has a task for this flag, the link reads "Task ↓" and jumps to it.
function _flagTaskOf(code,item){
  var t=((window._GP&&_GP.tasks)||{}).items||[];
  for(var i=0;i<t.length;i++)if(t[i].flag_code===code&&(t[i].flag_item||'')===(item||''))return t[i];
  return null;}
function _flagTaskLink(r){
  if(!r||!r.code||!_canEdit())return '';
  if(_flagTaskOf(r.code,r.item||''))return '<a class="text-teal-700 hover:underline cursor-pointer whitespace-nowrap" onclick="_pgJump(\'tasks\')">Task ↓</a>';
  return '<a class="text-teal-700 hover:underline cursor-pointer whitespace-nowrap" onclick="_flagTask('+
    aesc(JSON.stringify(r.code))+','+aesc(JSON.stringify(r.item||''))+','+aesc(JSON.stringify(r.label||''))+')">+ Task</a>';}
function _flagTask(code,item,label,gid){
  gid=gid||((window._GP&&_GP.grant)||{}).grant_id;
  if(!_canEdit()){_toast('Read-only access — ask an FR admin for edit rights',true);return;}
  runF('addFlagTask',[gid,code,item||'',label||''],function(res){
    if(!res||res.ok===false){_toast((res&&res.error)||'Could not add the task',true);return;}
    if(res.kind==='reporting'){_toast('This flag\u2019s task is its reporting row',false,true);if(typeof _pgJump==='function')_pgJump('reporting');return;}
    if(res.kind==='concern'){_toast('The concern has its own task on the account',false,true);if(res.account_id)go('donor',res.account_id);return;}
    _toast(res.created?'Task added':res.reopened?'Task reopened':'The task is already open',false,true);
    if(typeof _routeKeep==='function')_routeKeep();},
    function(e){_toast((e&&e.message)||String(e||'Could not add the task'),true);});}

if(typeof module!=='undefined'&&module.exports)module.exports={taskList:taskList,TL_UNDO_MS:TL_UNDO_MS,TL_REASONS:TL_REASONS,
  _tlTick:_tlTick,_flagTask:_flagTask,_flagTaskLink:_flagTaskLink,_tlDone:_tlDone,_tlClose:_tlClose,_tlOwner:_tlOwner,_tlDue:_tlDue,_tlReopen:_tlReopen};
