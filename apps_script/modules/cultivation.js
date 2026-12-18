// Open asks and the Cultivation card (December 2026). Backend: cultivation.py, giving_history.py.
//
// The Giving sheet (giving_sheet.js, _givingSheet) is one row per account on every tile. The
// cells below are the ones only open asks need: Priority (and why), the next step, how long
// since we last heard from them, and Giving till date (what the account has given this entity,
// across all its grants and gifts; giving_history.past_giving).
//
// The account page gets a Cultivation card (_cultCard): Priority, Priority reason, Introduced
// by and Funder interests. Priority saves through setInlineField like everywhere else; the
// other three through setAccountCultivation.

function _askDays(n,warnAt){
  if(n===null||n===undefined)return '<span class="text-zinc-300">—</span>';
  return '<span class="'+(warnAt&&n>warnAt?'text-amber-700':'text-zinc-600')+'">'+n+'d</span>';}

var _CULT_PRI={H:'bg-rose-50 text-rose-700',M:'bg-amber-50 text-amber-700',L:'bg-zinc-100 text-zinc-500'};
function _cultPri(x){
  if(!x.priority)return '<span class="text-zinc-300">—</span>';
  return '<span class="text-xs px-1.5 py-0.5 rounded '+(_CULT_PRI[x.priority]||'')+'"'+
    (x.priority_reason?' title="'+esc(x.priority_reason)+'"':'')+'>'+esc(x.priority)+'</span>'+
    (x.priority_reason?' <span class="text-xs text-zinc-500">'+esc(x.priority_reason)+'</span>':'');}

function _askStep(s){
  if(!s)return '<span class="text-amber-700 text-xs" title="No open task on this account: add one on the account page">none</span>';
  var late=s.deadline&&s.deadline<new Date().toISOString().slice(0,10);
  return '<span title="'+esc(s.title+(s.assignee?' · '+_who(s.assignee):'')+(s.deadline?' · due '+s.deadline:''))+'">'+esc(s.title)+'</span>'+
    (s.deadline?' <span class="text-xs '+(late?'text-rose-700':'text-zinc-500')+'">'+esc(_shDate(s.deadline))+'</span>':'');}

// What the account has given this entity, across all its grants and gifts.
function _askGiven(x,ent,cur){
  var s=x&&x.given&&x.given[ent];
  if(!s||!s.total)return '<span class="text-zinc-400 text-xs" title="No gift from this account to '+esc(ent)+' yet">none yet</span>';
  var yr=function(d){return String(d||'').slice(0,4);};
  var tip=s.n+' gift'+(s.n===1?'':'s')+(s.first?' since '+yr(s.first):'')+' · last '+(s.last||'—')+(s.fx?'\nSome given in '+s.fx+', converted at the CRM\'s fixed rate':'');
  return '<span class="text-zinc-700" title="'+esc(tip)+'">'+(s.fx?'≈ ':'')+esc(money(s.total,cur))+'</span>';}

// ── Account page: the Cultivation card ──
var _CULT_REASONS=['Size of potential gift','Strong fit','Warm intro','Timing','Low fit','Unresponsive','Small ticket'];
function _cultCard(p){
  var a=(p&&p.account)||{},aid=a.account_id||'',can=_canEdit();
  var lab=function(t){return '<div class="text-[11px] uppercase tracking-wider font-semibold text-zinc-500 mb-1">'+t+'</div>';};
  var txt=function(f,ph,multi){var v=a[f]||'';
    if(!can)return '<div class="text-sm '+(v?'text-zinc-700':'text-zinc-400')+' whitespace-pre-line">'+esc(v||'—')+'</div>';
    return '<'+(multi?'textarea rows="3"':'input')+' class="w-full px-2 py-1 rounded border border-transparent hover:border-zinc-200 focus:border-teal-300 text-sm bg-transparent" placeholder="'+esc(ph)+'"'+
      (multi?'':' value="'+esc(v)+'"')+' onchange="_cultSet(\''+esc(aid)+'\',\''+f+'\',this.value)">'+(multi?esc(v)+'</textarea>':'');};
  var reason=can?'<select class="ed px-2 py-1 rounded-md border border-transparent hover:border-zinc-200 bg-transparent text-sm" onchange="_cultSet(\''+esc(aid)+'\',\'priority_reason\',this.value)">'+
      [''].concat(_CULT_REASONS).map(function(o){return '<option value="'+esc(o)+'"'+(o===(a.priority_reason||'')?' selected':'')+'>'+esc(o||'— why?')+'</option>';}).join('')+'</select>'
    :'<span class="text-sm text-zinc-700">'+esc(a.priority_reason||'—')+'</span>';
  return '<div id="cultCard" class="card ring-soft p-4"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500 mb-2">Cultivation</div>'+
    '<div class="mb-2">'+lab('Priority')+'<div class="flex items-center gap-1 flex-wrap">'+_inlineSel('account',aid,'priority',a.priority||'',['','H','M','L'])+reason+'</div></div>'+
    '<div class="mb-2">'+lab('Introduced by')+txt('introduced_by','Who brought us to them')+'</div>'+
    '<div>'+lab('Funder interests')+txt('funder_interests','What they fund: geography, theme, grade, ticket size',true)+'</div></div>';}

function _cultSet(aid,field,value){
  run('setAccountCultivation',[aid,field,value],function(r){
    if(!r||!r.ok){_toast('Save failed',true);return;}
    var a=window._dP&&window._dP.account;if(a&&a.account_id===aid)a[field]=r[field];
    window._shHistFor=null;_toast('Saved');});}
