// Flags on the grant page (grant page redesign, PR 4, Dec 2026): the "Needs attention" list at the
// top, and the "Don't flag / Not needed" dialog every box's banner opens.
//
// Both read what getGrantPage returned (grant_view.py), held in window._GP while the page is open:
//   _GP.attention   the open flags, most severe first
//   _GP.flags[box]  every flag result in a box, with `open`, `suppressible` and `switched_off`
// Nothing here works out whether something is a flag or how many there are: the server does, so
// this list, the red boxes, the rail and the Giving counts agree (replaces _grantIssuesHtml and its
// count buttons in issues.js; Giving sums the server's tagged issues with issues.js since Dec 2026).
//
// The dialog writes through PR 3's RPCs (flag_suppressions.py): dontFlag, setNotNeeded,
// setFlagDefault (admins: every grant of this kind) and liftSuppression (Undo). It cannot be
// saved without a note, and the server refuses a blank note too; a refusal shows its message in
// the dialog. Switching a flag off is display only: no field on the grant changes.
//
// "+ Task" on a Needs attention row comes with PR 5 (tasks from the page), so it is left out here.

// titles: {box key: title} for the Box column and Go ↓.
function _attentionHtml(p,titles){
  var rows=(p&&p.attention)||[],off=[];
  Object.keys((p&&p.flags)||{}).forEach(function(k){(p.flags[k]||[]).forEach(function(r){if(r.switched_off)off.push(r);});});
  var red={};rows.forEach(function(r){red[r.page_box]=1;});
  var nRed=Object.keys(red).length;
  var dot=function(r){return '<span class="inline-block w-2 h-2 rounded-full mt-1.5 '+(r.severity==='red'?'bg-rose-500':'bg-amber-500')+'" title="'+aesc(r.severity)+'"></span>';};
  var go=function(r){return '<a class="text-teal-700 hover:underline cursor-pointer whitespace-nowrap" onclick="_pgJump('+aesc(JSON.stringify(r.page_box))+')">Go ↓</a>';};
  var h=rows.length?table([
      {label:'',kind:'mark',cell:dot},
      {label:'Flag',kind:'lead',cell:function(r){return '<b class="font-semibold text-zinc-900">'+esc((r.family==='concern'?'Donor: ':'')+(r.label||r.code))+'</b>'+
        (r.detail?'<div class="text-xs text-zinc-500 font-normal">'+esc(String(r.detail).split(' — an AI read')[0])+'</div>':'');}},
      {label:'Box',cell:function(r){return esc((titles||{})[r.page_box]||r.page_box);}},
      {label:'',kind:'acts',cell:function(r){return '<span class="inline-flex gap-3">'+_flagTaskLink(r)+go(r)+'</span>';}}],rows,{id:'gAttn',phoneAll:true})
    :'<div class="text-sm text-zinc-500">Nothing needs attention on this grant.</div>';
  if(off.length)h+='<details class="mt-3 text-sm" open><summary class="cursor-pointer text-zinc-500">Not flagged on purpose · '+off.length+'</summary>'+
    '<div class="mt-2">'+off.map(function(r){return '<div class="flex items-start justify-between gap-3 py-1 border-t border-zinc-100 first:border-0 text-zinc-600">'+
      '<span>○ '+esc(r.label||r.code)+(r.switched_off.note?' · “'+esc(r.switched_off.note)+'”':'')+'</span>'+
      '<a class="shrink-0 text-teal-700 hover:underline cursor-pointer" onclick="_pgJump('+aesc(JSON.stringify(r.page_box))+')">'+esc((titles||{})[r.page_box]||r.page_box)+' ↓</a></div>';}).join('')+'</div></details>';
  return {html:h,sub:rows.length?(nRed+' box'+(nRed===1?'':'es')+' red'):''};
}

// The flags in a box a person may switch off: the open ones, plus the one being edited.
function _flagChoices(boxKey,pre){
  var rs=((window._GP&&_GP.flags)||{})[boxKey]||[];
  return rs.filter(function(r){return r.suppressible&&(r.open||(pre&&r.code===pre.code&&(r.item||'')===(pre.item||'')));});
}

// The dialog. pre (from a grey line's "edit") = {code, item, kind, note, until}.
function _flagDialog(boxKey,pre){
  if(!_canEdit()){_toast('Read-only access — ask an FR admin for edit rights',true);return;}
  var g=(window._GP&&_GP.grant)||{},choices=_flagChoices(boxKey,pre);
  if(!choices.length){_toast('Nothing in this box can be switched off',true);return;}
  var pick=pre?choices.filter(function(r){return r.code===pre.code&&(r.item||'')===(pre.item||'');})[0]||choices[0]:choices[0];
  var kindOf=[g.entity||'',g.grant_type||''].filter(Boolean).join(' · ');
  var admin=!!(window.ME&&ME.can_admin)&&!!kindOf;
  var radio=function(name,val,label,on){return '<label class="flex items-start gap-2"><input type="radio" name="'+name+'" value="'+aesc(val)+'"'+(on?' checked':'')+' class="mt-1"> <span>'+label+'</span></label>';};
  var flagPick=choices.length>1
    ?'<fieldset class="space-y-1"><legend class="text-xs text-zinc-500 mb-1">Which flag</legend>'+choices.map(function(r,i){
        return radio('fdFlag',String(i),esc(r.label||r.code)+(r.detail?' <span class="text-xs text-zinc-500">'+esc(String(r.detail).slice(0,120))+'</span>':''),r===pick);}).join('')+'</fieldset>'
    :'<div class="font-medium">Stop flagging “'+esc(pick.label||pick.code)+'”</div>';
  var kind=(pre&&pre.kind)||'dont_flag';
  var ov=_modal('Don\u2019t flag / Not needed',
    '<div class="space-y-4 text-sm" data-fd>'+flagPick+
    '<fieldset class="space-y-1"><legend class="text-xs text-zinc-500 mb-1">What it is</legend>'+
      radio('fdKind','dont_flag','<b>Don\u2019t flag</b>: the rule does not apply to this grant',kind==='dont_flag')+
      radio('fdKind','not_needed','<b>Not needed</b>: this grant does not need the thing it asks for',kind==='not_needed')+'</fieldset>'+
    '<label class="block"><span class="text-xs text-zinc-500">Why <span class="text-rose-600">(required, shown to everyone)</span></span>'+
      '<textarea data-note rows="3" maxlength="2000" class="mt-1 w-full px-3 py-2 rounded-lg border border-zinc-300 focus:border-teal-500 outline-none" placeholder="For example: AF USA grant, the agreement is signed in the US">'+esc((pre&&pre.note)||'')+'</textarea></label>'+
    (admin?'<fieldset class="space-y-1"><legend class="text-xs text-zinc-500 mb-1">For</legend>'+
      radio('fdFor','grant','This grant',true)+radio('fdFor','kind','Every '+esc(kindOf)+' grant <span class="text-xs text-zinc-500">(admins)</span>',false)+'</fieldset>':'')+
    '<label class="block" data-until><span class="text-xs text-zinc-500">Until (optional)</span><br><input data-until-in type="date" value="'+aesc((pre&&pre.until)||'')+'" class="mt-1 px-3 py-2 rounded-lg border border-zinc-300"></label>'+
    '<div data-err class="text-rose-700" role="alert" hidden></div>'+
    '<div class="flex justify-end gap-2"><button data-no class="px-3 py-2 rounded-lg border border-zinc-200">Cancel</button><button data-ok class="px-4 py-2 rounded-lg bg-teal-700 text-white font-medium">Save</button></div></div>');
  var q=function(s){return ov.querySelector(s);},err=q('[data-err]'),note=q('[data-note]');
  var showErr=function(m){err.textContent=m;err.hidden=!m;};
  q('[data-no]').onclick=function(){ov.remove();};
  var forSel=function(){var f=ov.querySelector('input[name=fdFor]:checked');return f?f.value:'grant';};
  ov.querySelectorAll('input[name=fdFor]').forEach(function(i){i.onchange=function(){q('[data-until]').hidden=forSel()==='kind';};});
  q('[data-ok]').onclick=function(){
    var t=note.value.trim();
    if(!t){showErr('A note is required: say why this flag is off, so everyone can see it.');note.focus();return;}
    var fi=ov.querySelector('input[name=fdFlag]:checked'),r=fi?choices[+fi.value]:pick;
    var k=(ov.querySelector('input[name=fdKind]:checked')||{}).value||'dont_flag';
    var btn=q('[data-ok]');btn.disabled=true;showErr('');
    var fail=function(e){btn.disabled=false;showErr((e&&e.message)||String(e||'Could not save'));};
    var ok=function(res){if(!res||res.ok===false){fail(res&&res.error);return;}ov.remove();
      _toast(k==='not_needed'?'Marked not needed':'Flag switched off',false,true);if(window._routeKeep)_routeKeep();};
    if(forSel()==='kind')
      runF('setFlagDefault',[[g.entity||'',g.grant_type||''].join('|'),r.code,t,r.item||'',k],ok,fail);
    else runF(k==='not_needed'?'setNotNeeded':'dontFlag',[g.grant_id,r.code,r.item||'',t,q('[data-until-in]').value||''],ok,fail);
  };
  setTimeout(function(){note.focus();},0);
  return ov;
}

// Undo on a grey line: lifting a switch-off needs a note too (it stays in the history).
function _flagUndo(id){
  if(!id)return;
  var ov=_modal('Flag it again',
    '<div class="space-y-3 text-sm"><label class="block"><span class="text-xs text-zinc-500">Why it should be flagged again <span class="text-rose-600">(required)</span></span>'+
    '<textarea data-note rows="2" maxlength="2000" class="mt-1 w-full px-3 py-2 rounded-lg border border-zinc-300 focus:border-teal-500 outline-none"></textarea></label>'+
    '<div data-err class="text-rose-700" role="alert" hidden></div>'+
    '<div class="flex justify-end gap-2"><button data-no class="px-3 py-2 rounded-lg border border-zinc-200">Cancel</button><button data-ok class="px-4 py-2 rounded-lg bg-teal-700 text-white font-medium">Flag it again</button></div></div>');
  var q=function(s){return ov.querySelector(s);},err=q('[data-err]');
  q('[data-no]').onclick=function(){ov.remove();};
  q('[data-ok]').onclick=function(){
    var t=q('[data-note]').value.trim();
    if(!t){err.textContent='A note is required.';err.hidden=false;return;}
    var btn=q('[data-ok]');btn.disabled=true;
    runF('liftSuppression',[id,t],function(){ov.remove();_toast('Flagged again',false,true);if(window._routeKeep)_routeKeep();},
      function(e){btn.disabled=false;err.textContent=(e&&e.message)||String(e||'Could not save');err.hidden=false;});
  };
  setTimeout(function(){q('[data-note]').focus();},0);
}

if(typeof module!=='undefined'&&module.exports)module.exports={_attentionHtml:_attentionHtml,_flagChoices:_flagChoices};
