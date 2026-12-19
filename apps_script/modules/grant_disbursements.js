// The grant's disbursement schedule (December 2026). Backend: grant_disbursements.py.
//
// Akshay, 18 Dec 2026: "add disbursement schedule to each grant - payout and date ... add it to the
// money section in each grant below budget". A card in the grant page's money section, under Budget
// by year: one row per expected payout (due date, amount, note, status), an add row at the bottom,
// and the total scheduled against the grant's committed total. The page mounts it with one line,
// _gSec('disb','Disbursement schedule',_gDisbSlot(id,cur)), and the card loads its own rows after
// the page draws (getGrantDisbursements), so getGrantFull carries nothing new.
//
// Each field saves on change or Enter (Esc puts the old value back) through editGrantDisbursement,
// one field at a time. Status comes from the server: received / part / due / upcoming, where
// received means a gift linked to this grant (Bank Recon) covers the row, or someone set the
// received date by hand.

var _GD_PILL={received:['Received','bg-emerald-50 text-emerald-800 border-emerald-200'],
  part:['Part received','bg-amber-50 text-amber-800 border-amber-200'],
  due:['Due','bg-rose-50 text-rose-700 border-rose-200'],
  upcoming:['Upcoming','bg-zinc-50 text-zinc-600 border-zinc-200']};

function _gDisbSlot(gid,cur){
  setTimeout(function(){_gdLoad(gid);},0);
  return '<div id="gDisb" data-grant="'+esc(gid)+'" data-cur="'+esc(cur||'')+'" class="card ring-soft p-5 mb-4">'+
    '<div class="text-xs uppercase tracking-wider font-semibold text-zinc-500 mb-3">Disbursement schedule</div>'+
    '<div class="text-sm text-zinc-400">…</div></div>';}

function _gdLoad(gid){run('getGrantDisbursements',[gid],function(s){_gdDraw(gid,s||{});});}

// The grant's committed total over its term: the sum of its yearly budgeted amounts.
function _gdCommitted(){var g=window._dGrantRaw||{},t=0;
  Object.keys(g).forEach(function(k){if(/^fy\d\d_amount$/.test(k))t+=gnum(g[k]);});return t;}

function _gdDraw(gid,s){
  var box=document.getElementById('gDisb');if(!box||box.getAttribute('data-grant')!==gid)return;
  var cur=s.currency||box.getAttribute('data-cur')||'INR',can=_canEdit(),rows=s.rows||[];
  var inp='ed px-1.5 py-0.5 rounded-md border border-transparent hover:border-zinc-200 focus:border-teal-300 bg-transparent text-sm';
  function cell(r,f,type,ph,cls){
    var v=r[f]||'';
    if(!can)return v?esc(f==='amount'?money(+v,r.currency||cur):v):'<span class="text-zinc-400">'+esc(ph)+'</span>';
    if(f==='amount'&&v)v=_gdFmt(v,r.currency||cur);
    return '<input type="'+type+'" value="'+aesc(v)+'" placeholder="'+aesc(ph)+'" data-old="'+aesc(v)+'" class="'+inp+' '+(cls||'')+'"'+
      ' onkeydown="_gdKey(event,this)" onchange="_gdSave(\''+esc(gid)+'\',\''+esc(r.disb_id)+'\',\''+f+'\',this)">';}
  function pill(st){if(!st)return '<span class="text-xs text-zinc-400" title="Due before FY27: not reconciled">—</span>';
    var p=_GD_PILL[st]||_GD_PILL.upcoming;return '<span class="inline-block px-2 py-0.5 rounded-full border text-xs whitespace-nowrap '+p[1]+'">'+p[0]+'</span>';}
  var h='<div class="flex items-center justify-between gap-3 mb-3"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500">Disbursement schedule'+
    ' <span class="text-zinc-400 normal-case font-normal">· '+esc(cur)+'</span></div>';
  var com=_gdCommitted(),sch=+s.scheduled_total||0;
  if(rows.length||com){
    var gap=com&&Math.abs(com-sch)>Math.max(1,com*0.005);
    h+='<div class="text-xs '+(gap&&rows.length?'text-amber-700':'text-zinc-500')+'" title="Scheduled payouts against the grant\u2019s budgeted amounts over its term">Scheduled '+esc(money(sch,cur))+(com?' of '+esc(money(com,cur))+' committed':'')+'</div>';
  }
  h+='</div>';
  h+='<div class="overflow-x-auto scroll-thin"><table class="w-full text-sm"><thead><tr class="text-left text-xs text-zinc-400">'+
    '<th class="py-1 pr-2 font-normal">Due</th><th class="py-1 pr-2 font-normal text-right">Amount</th><th class="py-1 pr-2 font-normal">Condition / note</th>'+
    '<th class="py-1 pr-2 font-normal">Status</th><th class="py-1 pr-2 font-normal">Received on</th>'+(can?'<th></th>':'')+'</tr></thead><tbody>';
  if(!rows.length)h+='<tr><td colspan="6" class="py-2 text-zinc-400">No payouts scheduled yet.'+(can?' Add each one from the agreement below.':'')+'</td></tr>';
  rows.forEach(function(r){
    var who=r.updated_by?(_who(String(r.updated_by).split('@')[0])||r.updated_by)+(r.updated_at?' · '+String(r.updated_at).slice(0,10):''):'';
    h+='<tr class="border-t border-zinc-100 align-top" title="'+aesc((r.source?'Source: '+r.source+'\n':'')+(who?'Last change: '+who:''))+'">'+
      '<td class="py-1 pr-2 whitespace-nowrap num">'+cell(r,'due_date','date','no date')+'</td>'+
      '<td class="py-1 pr-2 text-right num">'+cell(r,'amount','text','amount','text-right w-28')+'</td>'+
      '<td class="py-1 pr-2 w-full">'+cell(r,'note','text','—','w-full')+'</td>'+
      '<td class="py-1 pr-2">'+pill(r.status)+'</td>'+
      '<td class="py-1 pr-2 whitespace-nowrap num">'+cell(r,'received_on','date','—')+'</td>'+
      (can?'<td class="py-1 text-right"><button onclick="_gdRemove(\''+esc(gid)+'\',\''+esc(r.disb_id)+'\')" class="text-zinc-400 hover:text-rose-600 px-1" title="Remove this payout">×</button></td>':'')+'</tr>';
  });
  if(can)h+='<tr class="border-t border-zinc-200 align-top" id="gdAdd">'+
    '<td class="py-1.5 pr-2"><input type="date" data-f="due_date" class="'+inp+' border-zinc-200 num" onkeydown="if(event.key===\'Enter\')_gdAdd(\''+esc(gid)+'\')"></td>'+
    '<td class="py-1.5 pr-2 text-right"><input type="text" data-f="amount" placeholder="amount" class="'+inp+' border-zinc-200 text-right w-28 num" onkeydown="if(event.key===\'Enter\')_gdAdd(\''+esc(gid)+'\')"></td>'+
    '<td class="py-1.5 pr-2"><input type="text" data-f="note" placeholder="condition, e.g. on signing" class="'+inp+' border-zinc-200 w-full" onkeydown="if(event.key===\'Enter\')_gdAdd(\''+esc(gid)+'\')"></td>'+
    '<td class="py-1.5 pr-2" colspan="3"><button onclick="_gdAdd(\''+esc(gid)+'\')" class="px-3 py-1 rounded-lg border border-teal-600 text-teal-700 text-sm hover:bg-teal-50 whitespace-nowrap">Add payout</button></td></tr>';
  h+='</tbody></table></div>';
  if(s.linked_gifts)h+='<div class="mt-2 text-xs text-zinc-500">'+esc(String(s.linked_gifts))+' gift'+(s.linked_gifts===1?'':'s')+' linked to this grant, '+esc(money(+s.received_linked||0,cur))+(s.approx?' (approx., converted)':'')+'. Status counts them against the payouts in date order.</div>';
  else if(rows.length)h+='<div class="mt-2 text-xs text-zinc-400">No gifts are linked to this grant yet, so a payout shows Received only once its gift is linked on Bank Recon or a received date is set.</div>';
  box.innerHTML=h;
  box.setAttribute('data-loaded','1');}

// 500000 → "5,00,000" (INR) / "500,000" (USD): grouped for reading; the server strips the commas.
function _gdFmt(v,cur){var n=+v;if(!isFinite(n))return String(v);
  return n.toLocaleString(String(cur).toUpperCase()==='INR'?'en-IN':'en-US',{maximumFractionDigits:2});}

function _gdKey(e,el){if(e.key==='Enter')el.blur();else if(e.key==='Escape'){el.value=el.getAttribute('data-old')||'';el.blur();}}

function _gdSave(gid,did,f,el){
  var v=el.value,old=el.getAttribute('data-old')||'';if(v===old)return;
  if(f==='amount'&&!String(v).trim()){_toast('A payout needs an amount; use × to remove it',true);el.value=old;return;}
  var f2={};f2[f]=v;
  runF('editGrantDisbursement',[did,f2],function(r){if(!r||!r.ok){_toast('Save failed',true);el.value=old;return;}
    _toast('Saved',false,true);_gdLoad(gid);},function(){el.value=old;});}

function _gdAdd(gid){
  var row=document.getElementById('gdAdd');if(!row)return;
  var v={};row.querySelectorAll('[data-f]').forEach(function(i){v[i.getAttribute('data-f')]=i.value;});
  if(!String(v.amount||'').trim()){_toast('Type the payout amount',true);return;}
  run('addGrantDisbursement',[gid,v.due_date||'',v.amount,v.note||''],function(r){
    if(!r||!r.ok){_toast('Could not add the payout',true);return;}
    _toast('Payout added',false,true);_gdLoad(gid);
    setTimeout(function(){var d=document.querySelector('#gdAdd [data-f="due_date"]');if(d)d.focus();},150);});}

function _gdRemove(gid,did){
  _confirm('Remove this payout from the schedule?',function(){
    run('removeGrantDisbursement',[did],function(r){if(!r||!r.ok){_toast('Could not remove it',true);return;}
      _toast('Removed');_gdLoad(gid);});});}
