// Money on its way (account_gifts.py `kind` = 'pending': a cheque not deposited yet, a bank
// transfer still clearing). Every page that shows giving lists it but leaves it out of totals
// until it lands — the server decides which rows these are; these helpers only draw them.

// Tag cell of a giving row: the tag, plus an "on its way" badge when the money hasn't landed.
function _giftTag(r){
  return statusPill(r.tag_type)+(r.kind==='pending'?' <span class="inline-flex text-xs px-2 py-0.5 rounded-full font-medium pillwarn" title="Not in the bank yet — not counted in giving until it lands">on its way</span>':'')+
    (window._frGiftChip?_frGiftChip(r):'');   // "via <fundraiser>": modules/fundraiser_links.js
}
// " · $1,530 on its way" after a lifetime total, from getDonations' pending_totals.
function _pendingSuffix(p){
  var t=((p&&p.pending_totals)||[]).map(function(x){return x.display;}).join(' + ');
  return t?' · '+t+' on its way':'';
}
// The Giving list's panel (Committed tab): pending gifts across accounts, not in any total.
// Its headers sort it (table_sort.js); _shRedraw redraws the Giving page in place.
var _GP_SORT={acct:function(x){return x.account_name||x.account_id||'';},date:function(x){return x.date||'';},
  how:function(x){return x.how||'';},amt:function(x){return +x.amount||'';}};
function _givingPendingPanel(list,cur){
  if(!(list||[]).length)return '';
  var tot=list.reduce(function(s,x){return s+(x.amount||0);},0);
  list=_tsSort('gpending',list,function(x,col){return _GP_SORT[col]?_GP_SORT[col](x):'';});
  var th=function(col,label,cls){return _tsTh('gpending',col,label,{redraw:'_shRedraw',cls:cls});};
  var h='<div class="card ring-soft overflow-hidden mt-4">'+
    '<div class="px-5 py-3 flex items-center justify-between border-b border-zinc-100 bg-amber-50/40"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500">Money on its way <span class="text-zinc-400 font-normal normal-case">· '+list.length+' gift'+(list.length===1?'':'s')+' not in the bank yet — counted once they land</span></div><div class="num font-semibold text-zinc-500">'+esc(money(tot,cur))+'</div></div>'+
    '<div class="overflow-x-auto scroll-thin"><table class="modern no-sort"><thead><tr>'+th('acct','Account')+th('date','Date')+th('how','How')+th('amt','Amount','text-right')+'</tr></thead><tbody>';
  list.forEach(function(x){
    h+='<tr class="click" onclick="go(\'donor\',\''+esc(x.account_id)+'\')">'+
      '<td class="font-medium"><a class="text-teal-700 hover:underline cursor-pointer">'+esc(x.account_name||x.account_id)+'</a></td>'+
      '<td class="text-zinc-500 num">'+esc(x.date)+'</td>'+
      '<td class="text-zinc-500">'+esc(x.how||'')+'</td>'+
      '<td class="text-right num">'+esc(money(x.amount,x.currency||cur))+'</td></tr>';
  });
  return h+'</tbody></table></div></div>';
}
// Receipt cell of a giving row: opens the gift's receipt PDF (US receipt or AF India 80G)
// through the signed-in /gift-receipt route (gift_receipts.py), so staff without access to the
// Finance drive can still open it and the PDF never needs a public Drive link. stopPropagation:
// the row itself jumps to the bank transaction.
function _giftReceiptCell(r){
  if(!r||!r.has_receipt)return '<span class="text-zinc-300">—</span>';
  return '<a href="/gift-receipt/'+encodeURIComponent(r.donation_id)+'" target="_blank" rel="noopener" onclick="event.stopPropagation()" class="text-teal-700 hover:underline text-xs font-medium" title="Open the receipt PDF'+(r.receipt_no?' ('+esc(r.receipt_no)+')':'')+'">'+(r.entity==='AF India'?'80G':'Receipt')+' ↗</a>';
}
// Platform cell of a giving row. An AF India "Audited-Financials" row is not a payment: it is one
// donor's total for a fiscal year from AF India's audited accounts (india_donor_backfill.py,
// FY26 and earlier, dated 31 March), so say that instead of the internal platform name.
function _giftPlatform(r){
  if((r.platform||'')==='Audited-Financials')return '<span title="One row per fiscal year: the total AF India\'s audited accounts show as received from this donor. Not a single payment.">Year total (audited accounts)</span>';
  return esc(r.platform||'');
}
