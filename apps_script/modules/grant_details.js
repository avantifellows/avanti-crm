// The grant page's Details box, by stage (grant page redesign, PR 7, Dec 2026).
//
// WHY. Details listed every field at every stage: a signed grant still asked for a submission
// deadline and a likelihood, a lead showed eight money terms nobody knows yet. Akshay asked for
// the fields mapped to the grant's stage (design board 4). The table lives on the server
// (field_stages.py); getGrantPage sends it as p.details = {stage, stage_label, fields, missing},
// one entry per field with its mode at this stage:
//   show   drawn here, edits in place
//   view   drawn here, not edited in place: the account's people once a grant is over, and the grant
//          code once won, which has its own Change code dialog (grant_move.js)
//   move   drawn in another box (`where` names it: Meetings, Documents; the money terms stay here
//          until the Budget box rebuild, field_stages.BOXES_READY)
//   hide   not drawn, listed under "Show all fields"
//
// HIDING IS DISPLAY ONLY. A hidden field keeps its value: nothing here writes a record. Each cell
// edits through the page's single-field inline editors (setInlineField writes that one field).
// This is the only place these fields are edited: the grant page has no Edit form since 22 Dec 2026,
// so every field must edit here at every stage (tests/test_field_stages.py holds that). This module
// never calls saveRecord, which on an edit is full-record: a partial values dict would blank every
// field it left out. The account has its own row on top, with Move to another account.
//
// Status is not here: it shows once, in the header (PR 4). Board POC is the account's, read-only.

// The admin-managed option lists (webBootstrap.lists), with a fallback so the page works without
// them. [{value,label}] each.
function _gOpts(g){
  var gl=(window.ME&&ME.lists)||{};
  var L=function(name,fb){var v=gl[name];return (v&&v.length)?v:(fb||[]).map(function(x){return {value:x,label:x};});};
  var o={GS:L('grant_status',['Qualified lead','Outreach made','In conversation','Concept note','Sent','Final stages of approval','Approved','Signed','Grant Complete / Ended','Rejected','Deprioritized','On hold']),
    GT:L('grant_type',['CSR','Corporate','Individual','Foundation','Award']),CD:L('comms_cadence',['None','Monthly','Quarterly','Half-yearly']),
    ENT:L('entity',['AF India','AF USA']),CURO:L('currency',['INR','USD']),LIA:L('line_item_adherence',['Yes','No']),
    UTL:L('utilisation',['Full utilisation','Carry forward allowed']),MOS:L('mou_status',['Attached','Draft','WIP','No MoU']),
    SUR:L('surplus_use',['Yes','No']),FLX:L('grant_flexibility',['Flexible','Restricted']),LKL:L('likelihood',['High','Medium','Low']),FCN:L('fc_nfc',['FC','NFC'])};
  if((g||{}).entity==='AF USA'&&g.currency!=='INR')o.CURO=o.CURO.filter(function(x){return x.value==='USD';});   // AF USA is USD-only (grant_guards.currency_conflict)
  return o;
}

// One field's editor (show) or its value (view). f is a p.details field; p the page payload.
function _gField(f,p,o,view){
  var g=p.grant||{},id=g.grant_id||'',k=f.key;
  var sel=function(field,opts,nb){return _inlineSelKV('grant',id,field,g[field]||'',opts,nb);};
  var txt=function(field,ph){return _inlineText('grant',id,field,g[field]||'',ph||'—');};
  var dt=function(field){return _inlineDate('grant',id,field,g[field]);};
  if(view||f.readonly){
    var v=k==='term'?[g.start_date,g.end_date].map(function(x){return String(x||'').slice(0,10)||'—';}).join(' → ')
      :k==='fr_poc'?(_who(p.fr_poc)||p.fr_poc):k==='board_poc'?(_who(p.board_poc)||p.board_poc)
      :k==='ops_poc'?(_who(g.ops_poc)||g.ops_poc):f.cols.map(function(c){return g[c]||'';}).filter(Boolean).join(' · ');
    var tip=f.readonly?'Set on the account':(f.why||'');
    return '<span class="text-zinc-700"'+(tip?' title="'+aesc(tip)+'"':'')+'>'+esc(v||'—')+'</span>'+(k==='grant_code'?_gCodeLink(g):'');
  }
  switch(k){
    case 'likelihood':return sel('likelihood',o.LKL);
    case 'rejection_reason':return txt('rejection_reason',g.status==='Deprioritized'?'— why we deprioritised':'— why lost');
    case 'app_deadline':case 'decision_date':return dt(k);
    case 'term':return '<span class="whitespace-nowrap">'+_inlineDateCell('grant',id,'start_date',g.start_date)+' <span class="text-zinc-400">→</span> '+_inlineDateCell('grant',id,'end_date',g.end_date)+'</span>';
    // FR POC belongs to the ACCOUNT: changing it here reassigns the account and all its grants.
    case 'fr_poc':return p.account_id?'<span title="FR POC is set on the account: changing it here changes it for all of this donor\u2019s grants">'+_inlineSelKV('account',p.account_id,'fr_poc',p.fr_poc||'',(window.ME&&ME.all_people)||[])+'</span>':esc(_who(p.fr_poc)||'—');
    case 'ops_poc':return _inlineSelKV('grant',id,'ops_poc',g.ops_poc||'',p.ops_team||[]);
    case 'comms_cadence':return sel('comms_cadence',o.CD);
    case 'grant_code':return txt('grant_code','— set code');
    case 'grant_type':return sel('grant_type',o.GT);
    case 'fc_nfc':return sel('fc_nfc',o.FCN);
    case 'currency':return sel('currency',o.CURO,true);
    case 'entity':return sel('entity',o.ENT,true);
    case 'cost_centre':return _ccDisplay(id,g.cost_centre);
    case 'grant_flexibility':return '<span onchange="_gFlexPicked(event.target)">'+sel('grant_flexibility',o.FLX)+'</span>';
    case 'line_item_adherence':return sel('line_item_adherence',o.LIA);
    case 'utilisation':return sel('utilisation',o.UTL);
    case 'surplus_use':return sel('surplus_use',o.SUR);
    case 'mou_status':return sel('mou_status',o.MOS);
    // Budget editing lives in the Budget app, the single source of line items and projections.
    case 'budget_app':return '<a href="https://budget.avantifellows.org/cost-centres" target="_blank" rel="noopener" class="text-teal-700 hover:underline">Edit in Budget app ↗</a>';
  }
  return esc(f.cols.map(function(c){return g[c]||'';}).join(' '));
}

// One field as a row. Renewal is its own card (modules/grant_renewals.js). What the money can be
// used for rides under Flexibility once that is set, flexible or restricted, even while blank.
// Its placeholder stays the plain dash: _inlineTextEdit clears only that one when editing starts.
function _gFieldRow(f,p,o){
  var g=p.grant||{};
  if(f.key==='renewal')return _grantRenewalCard(p);
  var label=f.key==='rejection_reason'&&g.status==='Deprioritized'?'Reason we passed':f.label;
  var row=dotChip(label,_gField(f,p,o,f.mode==='view'));
  if(f.key==='grant_flexibility'&&f.mode!=='view'&&_gFlexSaid(g))row+=_gFlexRow(g);
  return row;
}
function _gFlexSaid(g){return !!(String(g.grant_flexibility||'').trim()||g.flexibility_description);}
function _gFlexRow(g){return dotChip('What it can be used for',_inlineText('grant',g.grant_id||'','flexibility_description',g.flexibility_description||''));}
// Picking an answer on a grant that had none brings that row at once, without a reload. '' when the
// row is already there, or nothing was picked. The select saves itself (_inlineSave).
function _gFlexRowOnPick(g,val){return val&&!_gFlexSaid(g)?_gFlexRow(g):'';}
function _gFlexPicked(el){
  var g=(window._GP||{}).grant||{},h=_gFlexRowOnPick(g,el.value);
  if(h){el.closest('div').insertAdjacentHTML('afterend',h);g.grant_flexibility=el.value;}
}

function _gGroups(fields,p,o){
  var order=[],by={};
  fields.forEach(function(f){if(!by[f.group]){by[f.group]=[];order.push(f.group);}by[f.group].push(f);});
  return order.map(function(gr){
    var rows=by[gr].map(function(f){return _gFieldRow(f,p,o);}).join('');
    return by[gr].length===1&&by[gr][0].key==='renewal'?rows:
      '<div><div class="text-[11px] uppercase tracking-wider font-semibold text-zinc-400 mb-0.5">'+esc(gr)+'</div>'+rows+'</div>';}).join('');
}

// The Details box body. Fields drawn here by default, then the hidden ones under "Show all fields"
// (a plain <details>: nothing remembered, nothing written).
function _gDetailsHtml(p,o){
  var d=p.details||{fields:[]};
  var here=d.fields.filter(function(f){return f.where==='details';}),
      hidden=d.fields.filter(function(f){return !f.where;});
  var h='<div class="text-xs text-zinc-500 mb-3">The fields for a grant at <b class="font-medium text-zinc-700">'+esc(d.stage_label||'this stage')+'</b>.</div>'+_gAccountRow(p)+
    '<div class="grid grid-cols-1 md:grid-cols-2 gap-x-10 gap-y-5">'+_gGroups(here,p,o)+'</div>';
  if(hidden.length)h+='<details class="mt-4" data-show-all><summary class="cursor-pointer text-sm text-teal-700">Show all fields · '+hidden.length+' not used at this stage</summary>'+
    '<div class="mt-3 text-xs text-zinc-500">Not used at this stage. A value here is kept, and still edits.</div>'+
    '<div class="mt-2 grid grid-cols-1 md:grid-cols-2 gap-x-10 gap-y-5 text-zinc-500">'+_gGroups(hidden,p,o)+'</div></details>';
  return h;
}

// A field that moved to another box (Meeting cadence → Meetings, MoU status → Documents), drawn
// at the top of that box when this stage moves it there.
function _gMovedRow(p,o,box){
  var fs=((p.details||{}).fields||[]).filter(function(f){return f.where===box;});
  return fs.map(function(f){return '<div class="mb-3 max-w-sm">'+dotChip(f.label,_gField(f,p,o,false))+'</div>';}).join('');
}

if(typeof module!=='undefined'&&module.exports)module.exports={_gOpts:_gOpts,_gDetailsHtml:_gDetailsHtml,_gMovedRow:_gMovedRow};
