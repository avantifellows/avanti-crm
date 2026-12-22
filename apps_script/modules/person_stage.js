// A person's stage before they give, kept on their account with no grant (December 2026).
// Backend: person_stage.py. `ask` is on a person's Giving row while we are asking them, and on
// the account page (`p.ask`). A gift ends it by itself; an ask that needs an agreement is a grant.
//   _stageSelect         the Stage line of the account page's Details, for every type of account
//   _startChasingAsk     "Mark for outreach": a person gets a stage, an organisation gets a grant
//   _psMark              asks who is asking (India or USA), the stage and the amount
//   _personAskCard       the Ask box on the account page
//   _psAsks              "Where do they stand now?", when their grant stops being an open ask
//   _psRow, _psCell      the Giving sheet's row for a person being asked, and its two editable cells
var _PS_STAGES=['Qualified lead','Outreach made','In conversation','Asked'];
var _PS_ASKING={'AF India':'India','AF USA':'USA'};
var _PS_IN='w-full px-3 py-2 rounded-lg border border-zinc-200 text-sm bg-white';

function _psSave(aid,stage,ent,amt,ok,fail){runF('setPersonStage',[aid,stage,ent||'',amt===undefined?null:amt],ok,fail||function(){});}
function _psOpts(cur){return _PS_STAGES.concat(cur?['Not now']:[]).map(function(s){return '<option'+(s===cur?' selected':'')+'>'+esc(s)+'</option>';}).join('');}

// ── Account page ──
function _stageSelect(aid,name,type,derived,ask){
  // Worked out from gifts, grants and, for a person, the stage of the ask on their account. An account
  // at Contact has nothing started: an editor starts it here.
  var person=type==='Individual',mark=' <button onclick="_startChasingAsk('+aesc(JSON.stringify(aid))+','+aesc(JSON.stringify(name))+','+aesc(JSON.stringify(type))+')" class="ml-2 text-xs text-teal-700 hover:underline">+ Mark for outreach</button>';
  var chip=_stageChip(derived||'Contact'),auto=' <span class="text-xs text-zinc-400" title="Worked out from gifts and grants">auto</span>';
  if(person){
    if(ask&&ask.open)return chip+' <a onclick="_pgJump(\'giving\')" class="ml-1 text-xs text-teal-700 hover:underline cursor-pointer" title="Change it in the Ask box">'+esc(ask.open.stage)+'</a>';
    return chip+(!_canEdit()||(ask&&ask.grant)||derived==='Corpus donor'?auto:mark);}
  if(/^(Committed|Pipeline|Cultivation|Renewals|Lapsed|Corpus donor)$/.test(derived||''))return chip+auto;
  return _stageChip('Contact')+(_canEdit()?mark:'');}

// A person's ask in the page's one-line summary, or the way to start one. '' for an organisation, and
// for a person whose ask is a grant.
function _psSummary(a,ask){
  if(a.type!=='Individual'||(ask&&ask.grant))return '';
  if(ask&&ask.open)return '<a onclick="_pgJump(\'giving\')" class="text-teal-700 hover:underline cursor-pointer">'+esc(ask.open.stage)+(ask.open.amount?' · '+esc(money(ask.open.amount,ask.open.currency)):'')+'</a>';
  return _canEdit()?'<a onclick="_startChasingAsk('+aesc(JSON.stringify(a.account_id||''))+','+aesc(JSON.stringify(a.account_name||''))+',\'Individual\')" class="text-teal-700 hover:underline cursor-pointer">+ Mark for outreach</a>':'';}

function _personAskCard(aid,ask){
  if(!ask||ask.grant)return '';
  var o=ask.open,can=_canEdit(),id=esc(aid),sel='class="px-2 py-1.5 rounded-lg border border-zinc-300 bg-white text-sm"';
  var wrap=function(b){return '<div class="card ring-soft p-5 mb-4" id="dAsk"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500 mb-2">Ask</div>'+b+'</div>';};
  if(!o){
    if(ask.stage!=='Not now')return '';
    return wrap('<div class="text-sm">Not now <span class="text-zinc-500">· set on '+esc(ask.on)+'. They are off Giving until someone marks them again.</span></div>');}
  var since='<div class="text-xs text-zinc-500 mt-2">'+esc(o.stage)+' since '+esc(o.stage_since)+'. It ends by itself when their gift arrives. If they will sign an agreement, add a grant: the ask moves into it, with this stage and amount.</div>';
  if(o.check)since='<div class="mt-3 p-3 rounded-lg bg-amber-50 border border-amber-200"><div class="text-sm text-amber-900 mb-2"><b>Where do they stand now?</b> Their grant is no longer an open ask, so they are back here with no amount.</div>'+(can?_psAnswers(aid,o.entity):'')+'</div>';
  if(!can)return wrap('<div class="text-sm">'+esc(o.stage)+' · '+esc(o.entity)+(o.amount?' · '+esc(money(o.amount,o.currency)):'')+'</div>'+since);
  var lab=function(t,c){return '<label class="text-xs text-zinc-500">'+t+'<span class="block mt-1">'+c+'</span></label>';};
  return wrap('<div class="flex flex-wrap items-end gap-3">'+
    lab('Stage','<select '+sel+' onchange="_psPage(\''+id+'\',this.value,\''+esc(o.entity)+'\')">'+_psOpts(o.stage)+'</select>')+
    lab('Asked by','<select '+sel+' onchange="_psPage(\''+id+'\',\''+esc(o.stage)+'\',this.value)">'+Object.keys(_PS_ASKING).map(function(e){return '<option'+(e===o.entity?' selected':'')+'>'+e+'</option>';}).join('')+'</select>')+
    lab('Amount, '+(o.currency==='USD'?'$':'₹')+' (optional)','<input '+sel+' style="width:9rem" inputmode="decimal" value="'+esc(o.amount||'')+'" placeholder="Not known yet" onkeydown="if(event.key===\'Enter\')this.blur()" onchange="_psPage(\''+id+'\',\''+esc(o.stage)+'\',\''+esc(o.entity)+'\',this.value)">')+
    '</div>'+since);}
function _psPage(aid,stage,ent,amt){
  _psSave(aid,stage,ent,amt,function(){_toast('Saved');window._shHistFor=null;_routeKeep();},function(){_routeKeep();});}

// ── Where do they stand now? ──
// A person's last open grant was rejected, paused, archived or moved, so their ask is back on their
// account with no amount (person_stage.settle). The answers, for the dialog, the account page and Giving.
function _psAnswers(aid,ent){return '<div class="flex flex-wrap gap-2">'+_PS_STAGES.concat(['Not now']).map(function(s){
  return '<button onclick="_psAnswer(this,\''+esc(aid)+'\',\''+esc(s)+'\',\''+esc(ent)+'\')" class="px-3 py-1.5 rounded-lg border border-zinc-300 bg-white text-sm hover:bg-teal-50 hover:border-teal-600">'+esc(s)+'</button>';}).join('')+'</div>';}
function _psAnswer(b,aid,stage,ent){
  var box=b.closest('[data-psq]');b.parentNode.querySelectorAll('button').forEach(function(x){x.disabled=true;});
  _psSave(aid,stage,ent,undefined,function(r){
    _toast('Saved: '+stage,false,true);window._shHistFor=null;_psApply(aid,r.open);
    if(box){box.remove();_psNext();}
    if(String(location.hash).indexOf('#donor/'+aid)===0)_routeKeep();else if(document.querySelector('.gsheet'))_shRedraw();},
    function(){b.parentNode.querySelectorAll('button').forEach(function(x){x.disabled=false;});});}
// Any save can answer with `asks` (the RPC shim passes them here). One question at a time.
var _psQ=[];
function _psAsks(list){_psQ=_psQ.concat(list||[]);if(!document.querySelector('[data-psq]'))_psNext();}
function _psNext(){
  var q=_psQ.shift();if(!q)return;
  var ov=document.createElement('div');ov.setAttribute('data-psq','1');ov.className='fixed inset-0 z-[80] bg-black/40 grid place-items-center p-4';
  ov.innerHTML='<div role="dialog" aria-modal="true" aria-label="Where do they stand now?" class="w-full max-w-md bg-white rounded-xl shadow-xl p-6">'+
    '<h3 class="text-lg font-semibold mb-1">Where does '+esc(q.account_name)+' stand now?</h3>'+
    '<p class="text-sm text-zinc-500 mb-4">Their grant is no longer an open ask, so the ask is back on their account, with no amount.</p>'+
    _psAnswers(q.account_id,q.entity)+
    '<div class="mt-4 text-right"><button data-later class="text-sm text-zinc-500 hover:underline">Later: keep them In conversation</button></div></div>';
  document.body.appendChild(ov);ov.querySelector('button').focus();
  var later=function(){ov.remove();_psNext();};
  ov.onclick=function(e){if(e.target===ov||e.target.closest('[data-later]'))later();};
  ov.onkeydown=function(e){if(e.key==='Escape')later();};}

// ── Mark for outreach ──
// An organisation: a blank 'Qualified lead' grant, then its account page. grant_code is required on
// create, so the one-click chase takes the server's suggestion rather than asking.
function _startChasingAsk(aid,name,type){
  if(type==='Individual')return _psMark(aid,name);
  run('suggestGrantCode',[name,'Cultivation','AF India'],function(sc){
    runF('saveRecord',[{table:'Grants',values:{account:name,grant_name:'Cultivation',
      grant_code:(sc&&sc.code)||'',status:'Qualified lead',entity:'AF India',currency:'INR'}}],function(r){
        if(!r||!r.id){_toast((r&&r.error)||'Could not mark for outreach',true);return;}
        var ov=document.getElementById('npOverlay');if(ov)ov.remove();_toast('Marked for outreach');go('donor',aid);});});
}
function _psMark(aid,name){
  var old=document.getElementById('npOverlay');if(old)old.remove();
  var ov=document.createElement('div');ov.id='psMark';ov.className='fixed inset-0 z-[80] bg-black/40 grid place-items-center p-4';
  var ents=Object.keys(_PS_ASKING).map(function(e){return '<label class="flex-1 flex items-center justify-center gap-2 px-3 py-2 rounded-lg border border-zinc-200 text-sm cursor-pointer hover:bg-zinc-50"><input type="radio" name="psEnt" value="'+e+'">'+_PS_ASKING[e]+'</label>';}).join('');
  ov.innerHTML='<div role="dialog" aria-modal="true" aria-label="Mark for outreach" class="w-full max-w-md bg-white rounded-xl shadow-xl p-6">'+
    '<div class="flex items-center justify-between mb-1"><h3 class="text-lg font-semibold">Mark for outreach</h3><button data-x aria-label="Close" class="text-zinc-400 hover:text-zinc-600 text-2xl leading-none">×</button></div>'+
    '<p class="text-sm text-zinc-500 mb-4">'+esc(name)+' goes on Giving at this stage. No grant is added.</p>'+
    '<div class="text-xs text-zinc-500 mb-1">India or USA?</div><div class="flex gap-2 mb-3">'+ents+'</div>'+
    '<label class="block text-xs text-zinc-500 mb-3">Stage<select id="psStage" class="'+_PS_IN+' mt-1">'+_psOpts('')+'</select></label>'+
    '<label class="block text-xs text-zinc-500 mb-4">Amount (optional)<input id="psAmt" inputmode="decimal" class="'+_PS_IN+' mt-1" placeholder="Leave blank if not known yet"></label>'+
    '<div class="flex justify-end gap-2"><button data-x class="px-3 py-2 rounded-lg border border-zinc-200 text-sm hover:bg-zinc-50">Cancel</button>'+
    '<button data-ok disabled class="px-3 py-2 rounded-lg bg-teal-700 text-white text-sm font-medium hover:bg-teal-800 disabled:opacity-40">Mark for outreach</button></div></div>';
  document.body.appendChild(ov);
  var ok=ov.querySelector('[data-ok]'),picked=function(){return (ov.querySelector('[name=psEnt]:checked')||{}).value||'';};
  ov.querySelector('[name=psEnt]').focus();
  ov.onchange=function(){ok.disabled=!picked();};
  ov.onkeydown=function(e){if(e.key==='Escape')ov.remove();};
  ov.onclick=function(e){
    if(e.target===ov||e.target.closest('[data-x]')){ov.remove();return;}
    if(!e.target.closest('[data-ok]'))return;
    ok.disabled=true;
    _psSave(aid,ov.querySelector('#psStage').value,picked(),ov.querySelector('#psAmt').value.trim(),function(){
      ov.remove();_toast('Marked for outreach');window._shHistFor=null;
      if(String(location.hash).indexOf('#donor/'+aid)===0)_routeKeep();else go('donor',aid);},function(){ok.disabled=false;});};}

// ── Giving sheet ──
// The people being asked at one stage (lane), from the entity's individuals.
function _psIn(people,lane){return (people||[]).filter(function(i){return i.ask&&i.ask.lane===lane;});}
// Such a person as a row. It stands where an ask's grant would (_shAccounts puts it in A.gs), so the
// stage, weight and days in stage read off `g` as they do for a grant.
function _psRow(i,lane){var a=i.ask;
  return {k:'ask',lane:lane,ind:true,i:{},id:'',aid:i.account_id,acct:i.account_name||'',type:'Individual',poc:i.fr_poc||'',v:[0,a.amount||0,0],
          g:{ask:a,status:a.stage,w:a.w||0,amount:a.amount||0,account:i.account_name||'',account_id:i.account_id,type:'Individual',grant_type:'Individual',fr_poc:i.fr_poc||''}};}
function _psCell(aid,ask,field,html,title){
  return '<span class="she'+(html?'':' shph')+'" tabindex="0" data-acc="'+esc(aid)+'" data-f="'+field+'"'+(title?' title="'+esc(title)+'"':'')+
    ' onclick="_psOpen(this,event)" onkeydown="if(event.key===\'Enter\')_psOpen(this,event)">'+(html||'—')+'</span>';}
function _psStageCell(aid,ask,edit){var chip=_shChip({ask:ask,status:ask.stage})+(ask.check?'<div class="text-[11px] text-amber-700">Where do they stand now?</div>':'');
  return edit?_psCell(aid,ask,'stage',chip,'Their stage is on their account: no grant. Click to change.'):chip;}
function _psFind(aid){var P=(window._dashData&&_dashData.pipeline)||{},out=null;
  Object.keys(P).forEach(function(e){(P[e].individuals||[]).forEach(function(i){if(i.account_id===aid&&i.ask)out=i.ask;});});return out;}
// The saved ask into the loaded page: on the row of the entity that is asking, off the other.
function _psApply(aid,ask){var P=(window._dashData&&_dashData.pipeline)||{};
  Object.keys(P).forEach(function(e){(P[e].individuals||[]).forEach(function(i){if(i.account_id===aid)i.ask=ask&&ask.entity===e?ask:null;});});}
function _psSet(aid,stage,ent,amt,name,undo){
  _psSave(aid,stage,ent,amt,function(r){
    var was=_psFind(aid);_psApply(aid,r.open);window._shHistFor=null;_shRedraw();   // the next move follows the stage
    var moved=!was||was.stage!==stage;
    if(!moved){_toast('Amount saved',false,true);return;}
    var msg=(name||'Stage')+' → '+stage+(r.open?' · '+_SH_LANE_LABEL[r.open.lane]:' · off Giving');
    if(undo||!was)_toast(msg,false,true);else _shUndoToast(msg,function(){_psSet(aid,was.stage,was.entity,String(was.amount||''),name,true);});},
    function(){_shRedraw();});}
function _psOpen(el,ev){
  if(ev){ev.stopPropagation();ev.preventDefault&&ev.preventDefault();}
  var aid=el.getAttribute('data-acc'),a=_psFind(aid);if(!a)return;
  var amt=el.getAttribute('data-f')==='amount',done=false,ctl=document.createElement(amt?'input':'select');
  if(!amt&&a.check){var row=el.closest('tr'),q=row&&row.querySelector('.gname a');_psAsks([{account_id:aid,account_name:q?q.textContent:'this person',entity:a.entity}]);return;}
  var cur=amt?String(a.amount||''):a.stage,tr=el.closest('tr'),nm=tr&&tr.querySelector('.gname a');nm=nm?nm.textContent:'';
  ctl.className='shc'+(amt?' text-right':'');
  if(amt){ctl.type='text';ctl.inputMode='decimal';ctl.value=cur;ctl.style.width='7rem';}else ctl.innerHTML=_psOpts(cur);
  var back=function(){if(!done){done=true;if(ctl.parentNode)ctl.replaceWith(el);}};
  var save=function(){if(done)return;var v=ctl.value.trim();if(v===cur)return back();done=true;ctl.disabled=true;
    _psSet(aid,amt?a.stage:v,a.entity,amt?v:undefined,nm);};
  ctl.onclick=function(e){e.stopPropagation();};
  ctl.onkeydown=function(e){if(e.key==='Escape'){e.stopPropagation();back();}if(amt&&e.key==='Enter')save();};
  if(amt)ctl.onblur=save;else{ctl.onchange=save;ctl.onblur=function(){setTimeout(back,150);};}
  el.replaceWith(ctl);ctl.focus();if(amt)ctl.select();else try{if(ctl.showPicker)ctl.showPicker();}catch(e){}}
