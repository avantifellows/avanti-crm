// One status colour per stage (grant page redesign, PR 1, Dec 2026).
//
// A grant's status belongs to one of six stages, and each stage has one colour, wherever the
// status is drawn. Three stages are the server's funnel buckets (grant_funnel.py, read here through
// _gfBucket / ME.funnel.bucket), so a status added in Admin → Lists lands in the right colour with
// no code change. The other three split the funnel's "out" bucket, which the server does not
// divide: Ended (ran its course), Rejected (they said no, or we passed) and Paused (on hold).
//
// Each colour is ONE CSS variable, --st-<stage>, in Preview.html's <style>. Paused is amber, which
// is also the flag colour; that is awaiting Akshay's confirmation, so it is one line to change.

var STAGE={
  cultivation:{label:'Cultivation',hint:'Being worked: not yet a live proposal'},
  pipeline:{label:'Pipeline',hint:'A live ask: proposal out, renewal due or final approval'},
  committed:{label:'Committed',hint:'Approved or signed: money we can count'},
  ended:{label:'Ended',hint:'The grant ran its course'},
  rejected:{label:'Rejected',hint:'They said no, or we chose not to pursue it'},
  paused:{label:'Paused',hint:'On hold'}};
var STAGE_ORDER=['cultivation','pipeline','committed','ended','rejected','paused'];
// The funnel's "out" statuses, by stage. Award labels ("Not selected") and old spellings included.
var _STAGE_OUT={'grant complete / ended':'ended','closed':'ended','ended':'ended',
  'rejected':'rejected','deprioritized':'rejected','not selected':'rejected','declined':'rejected',
  'on hold':'paused','paused':'paused'};
// Statuses that ask why, in the same step, and store it in grants.rejection_reason.
var _STAGE_ASK_WHY={'rejected':'Rejection reason','deprioritized':'Reason we passed'};

// Grant status -> stage key ('' when it is not a grant status the CRM knows).
function stageOf(s){var k=String(s||'').trim().toLowerCase();return _gfBucket(k)||_STAGE_OUT[k]||'';}

// Pills for values that are not grant statuses (a gift's tag type, a contact's priority, a task's
// "open"). They keep the colours they always had.
var _PILL_OTHER={active:'pillok',warm:'pillbrand',followup:'pillbrand',dormant:'pillerr',cold:'pillerr',
  individual:'pillbrand',institution:'pillbrand','workplace-match':'pillbrand'};

function statusPill(s,gtype){
  s=String(s||'');var k=s.toLowerCase(),st=stageOf(k);
  // Award grants show award-flavoured labels for the same canonical statuses.
  if(String(gtype||'').toLowerCase()==='award'){var AW={'sent':'Submitted','final stages of approval':'Shortlisted','approved':'Awarded','signed':'Awarded','rejected':'Not selected'};if(AW[k])s=AW[k];}
  var c=st?'st st-'+st:(_PILL_OTHER[k]||'pillmut');
  return '<span class="inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded-full font-medium '+c+'"'+(st?' title="'+aesc(STAGE[st].label)+'"':'')+'><span class="w-1.5 h-1.5 rounded-full bg-current opacity-70"></span>'+esc(s||'—')+'</span>';
}

// The grant status dropdown: every status under its stage heading, each in its stage's colour, the
// select itself in the current stage's. opts = [{value,label}] (default: the grant_status list).
// Picking Rejected or Deprioritized asks why before anything is saved (_stageAskWhy).
function statusMenu(g,opts){
  g=g||{};var gid=g.grant_id||'',val=g.status||'';
  if(!gid||!_canEdit())return statusPill(val,g.grant_type);
  opts=(opts&&opts.length)?opts:((window.ME&&ME.lists&&ME.lists.grant_status)||[]);
  if(val&&!opts.some(function(o){return o.value===val;}))opts=opts.concat([{value:val,label:val}]);   // a legacy value stays selectable
  var groups={};opts.forEach(function(o){var st=stageOf(o.value)||'other';(groups[st]=groups[st]||[]).push(o);});
  var h=STAGE_ORDER.concat(['other']).filter(function(st){return groups[st];}).map(function(st){
    return '<optgroup label="'+aesc(st==='other'?'Other':STAGE[st].label)+'">'+groups[st].map(function(o){
      return '<option value="'+aesc(o.value)+'"'+(o.value===val?' selected':'')+(st!=='other'?' style="color:var(--st-'+st+')"':'')+'>'+esc(o.label||o.value)+'</option>';}).join('')+'</optgroup>';}).join('');
  var cur=stageOf(val);
  return '<select'+_cellAttr('grant',gid,'status')+' data-old="'+aesc(val)+'" aria-label="Grant status" onclick="event.stopPropagation()" onchange="_stageMenuPick(this,'+aesc(JSON.stringify(gid))+')"'+
    ' class="ed st-menu text-sm font-medium px-2 py-1 rounded-full cursor-pointer '+(cur?'st st-'+cur:'')+'">'+h+'</select>';
}

function _stageMenuPick(sel,gid){
  var v=sel.value,old=sel.getAttribute('data-old')||'',ask=_STAGE_ASK_WHY[v.trim().toLowerCase()];
  var saved=function(){sel.setAttribute('data-old',v);var st=stageOf(v);
    STAGE_ORDER.forEach(function(x){sel.classList.remove('st-'+x);});sel.classList.remove('st');if(st)sel.classList.add('st','st-'+st);
    _lvPatchCache('grant',gid,'status',v);_toast('Status: '+v,false,true);if(window._routeKeep)_routeKeep();};
  if(!ask){
    sel.disabled=true;
    run('setInlineField',['grant',gid,'status',v],function(r){sel.disabled=false;if(!r||!r.ok){_toast('Save failed',true);sel.value=old;return;}saved();});
    return;}
  _stageAskWhy(v,ask,((window._dGrantRaw||{}).grant_id===gid?window._dGrantRaw.rejection_reason:'')||'',function(why){
    sel.disabled=true;
    // The reason first, then the status: a status with no reason is what this step exists to stop.
    run('setInlineField',['grant',gid,'rejection_reason',why],function(r){
      if(!r||!r.ok){sel.disabled=false;_toast('Could not save the reason, so the status was not changed',true);sel.value=old;return;}
      _lvPatchCache('grant',gid,'rejection_reason',why);
      run('setInlineField',['grant',gid,'status',v],function(r2){sel.disabled=false;if(!r2||!r2.ok){_toast('Save failed',true);sel.value=old;return;}saved();});});
  },function(){sel.value=old;});
}

// "Why?" in one box: a required note, Save and Cancel. Closing the box any way but Save puts the
// old status back. done(text) runs only with a non-empty reason.
function _stageAskWhy(status,label,prev,done,cancel){
  var ov=_modal('Mark as '+status,
    '<div class="space-y-3 text-sm"><label class="block text-xs font-semibold uppercase tracking-wider text-zinc-500">'+esc(label)+' <span class="text-rose-500 normal-case">(required)</span></label>'+
    '<textarea data-why rows="3" class="w-full px-3 py-2 rounded-lg border border-zinc-300 focus:border-teal-500 outline-none" placeholder="'+(status.toLowerCase()==='rejected'?'Why they said no, as they put it':'Why we are not pursuing it')+'">'+esc(prev)+'</textarea>'+
    '<div class="flex justify-end gap-2"><button data-no class="px-3 py-2 rounded-lg border border-zinc-200">Cancel</button><button data-ok class="px-3 py-2 rounded-lg bg-teal-700 text-white font-medium">Save</button></div></div>');
  var ok=false,box=ov.querySelector('[data-why]'),close=function(){ov.remove();if(!ok)cancel();};
  ov.onclick=close;ov.querySelector('[data-close]').onclick=close;ov.querySelector('[data-no]').onclick=close;
  ov.querySelector('[data-ok]').onclick=function(){var t=box.value.trim();
    if(!t){_toast(label+' is required',true);box.focus();return;}
    ok=true;ov.remove();done(t);};
  setTimeout(function(){box.focus();},0);
}

if(typeof module!=='undefined'&&module.exports)module.exports={STAGE:STAGE,STAGE_ORDER:STAGE_ORDER,stageOf:stageOf,statusPill:statusPill,statusMenu:statusMenu};
