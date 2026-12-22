// The grant page's "Committed and received" box (grant page redesign, PR 6, Dec 2026).
// Backend: grant_money.py (the figures and rows), receipt_link.py (a gift's receipt),
// grant_disbursements.py (the payout schedule), donation_grants.setDonationGrant (gift ↔ grant).
//
// Akshay, Dec 2026: one view of committed, received (the 80G receipts included), pending and
// scheduled, and the payout schedule against the receipts in one table. It replaces two boxes:
// Budget by year (now the "Edit amounts by year" button under the figures) and the standalone
// Disbursement schedule (its rows and their editing are in the table here, through the same RPCs).
//
//   four figures   Committed · Received to date · Pending · Scheduled, from getGrantPage.money
//                  (grant_money.view). The browser adds nothing up: every total is the server's.
//   one table      payouts and linked gifts in date order (undated payouts last). A payout row
//                  edits in place (date, amount, condition, received on) and has "Link a gift ▾"
//                  (a gift on this account not yet tied to a grant). A gift row has "Link a
//                  receipt ▾": pick a scanned receipt from the archive, or upload one.
//   + Add payout   the add row under the table.
//   by year        each year's money, with the "Edit amounts by year" button (Akshay, 22 Dec 2026: the
//                  old link at the foot was too small to find). It opens the editor right under it.
// After any change only this box redraws (getGrantMoney); the page keeps its place. A yearly amount
// also redraws the header's total and the Budget box (_gmAmountSaved), and never the editor itself:
// the next year's cell may already be open.
// Display code writes no money: every change goes through the RPC that owns it.

var _GM_PILL={received:['Received','bg-emerald-50 text-emerald-800 border-emerald-200'],
  part:['Part received','bg-amber-50 text-amber-800 border-amber-200'],
  due:['Due','bg-rose-50 text-rose-700 border-rose-200'],
  upcoming:['Upcoming','bg-zinc-50 text-zinc-600 border-zinc-200'],
  nodate:['No date','bg-zinc-50 text-zinc-600 border-zinc-200'],
  pending:['Clearing','bg-amber-50 text-amber-800 border-amber-200']};
var _GM_YEARS=[21,22,23,24,25,26,27,28,29,30,31,32];

function _gmPill(st,title){if(!st)return '<span class="text-xs text-zinc-400" title="Due before FY27: not reconciled">—</span>';
  var p=_GM_PILL[st]||_GM_PILL.upcoming;
  return '<span class="inline-block px-2 py-0.5 rounded-full border text-xs whitespace-nowrap '+p[1]+'"'+(title?' title="'+aesc(title)+'"':'')+'>'+p[0]+'</span>';}

// Six columns of inputs fit the grant page's column only with tighter cells than table.modern's;
// on a phone (under 700px) the table is cards (ui_table.js) and this does not apply.
function _gmCss(){
  if(typeof document==='undefined'||!document.head||document.getElementById('gmCss'))return;
  var st=document.createElement('style');st.id='gmCss';
  st.textContent='@media (min-width:700px){#gmTbl td,#gmTbl th{padding-left:.45rem;padding-right:.45rem}}'+
    // The years editor: every amount looks like the box it is, under a heading on its own side.
    '#gmYears th.text-right{text-align:right}#gmYears ._itv,#gmYears input{box-sizing:border-box;font-size:1rem;width:9rem;max-width:100%;padding:.4rem .6rem;text-align:right;border-radius:.5rem;background:#fff}'+
    '@media (max-width:699px){#gmYears table.uit td.num{flex:1 1 7.25rem;text-align:left}#gmYears ._itv,#gmYears input{width:7.25rem}}'+   // both amounts on one line of the phone card
    '#gmYears ._itv{border-color:#d4d4d8}#gmYears ._itv:hover{border-color:#0d9488}';
  document.head.appendChild(st);}

// The box body. m = getGrantPage.money (or getGrantMoney); g = the grant row (for the years editor).
function _gMoneyHtml(m,g){
  _gmCss();m=m||{};g=g||{};var gid=m.grant_id||g.grant_id||'';
  var x=_gmParts(m,g),can=_canEdit();
  return '<div id="gMoney" data-grant="'+aesc(gid)+'"><div id="gmFigs">'+x.figs+'</div>'+
    '<div class="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 mb-4 px-4 py-3 rounded-lg bg-zinc-50 border border-zinc-200"><div id="gmByYear" class="text-sm text-zinc-700 num">'+x.byYear+'</div>'+
    '<button id="gmYearsBtn" aria-expanded="false" aria-controls="gmYears" onclick="_gmYearsToggle()" class="px-3 py-2 rounded-lg border border-teal-600 bg-white text-teal-700 text-sm font-medium hover:bg-teal-50 whitespace-nowrap">'+_gmYearsLabel(false,can)+'</button></div>'+
    '<div id="gmYears" class="hidden mb-5">'+_gmYearsHtml(m,g)+'</div><div id="gmRows">'+x.rows+'</div></div>';}

function _gmYearsLabel(open,can){return open?'Done':can?'Edit amounts by year':'Show amounts by year';}
function _gmYearsToggle(){
  var d=document.getElementById('gmYears'),b=document.getElementById('gmYearsBtn');if(!d||!b)return;
  var open=d.classList.contains('hidden');d.classList.toggle('hidden',!open);
  b.setAttribute('aria-expanded',String(open));b.textContent=_gmYearsLabel(open,_canEdit());}

// The editor: each year's budgeted amount and carry forward, saved one cell at a time.
function _gmYearsHtml(m,g){
  var cur=(m.summary||{}).currency||g.currency||'INR',gid=m.grant_id||g.grant_id||'';
  var shown=_GM_YEARS.filter(function(y){return y>=26||gnum(g['fy'+y+'_amount']);});
  return '<div class="text-sm text-zinc-600 mb-2">Budgeted and carry forward for each year, in '+esc(cur)+'.'+(_canEdit()?' Click an amount to change it: the figures above update as soon as it saves.':'')+'</div><div class="max-w-xl">'+
    table([{label:'Year',kind:'lead',cell:function(y){return esc(_yLabel(m.entity||g.entity,y));}},
      {label:'Budgeted',kind:'num',cell:function(y){return _inlineText('grant',gid,'fy'+y+'_amount',gnum(g['fy'+y+'_amount'])||'','set','',cur);}},
      {label:'Carry forward',kind:'num',cell:function(y){return y>=26?_inlineText('grant',gid,'fy'+y+'_carry',gnum(g['fy'+y+'_carry'])||'','set','',cur):'<span class="text-zinc-300">—</span>';}}],shown)+'</div>';}

// The parts that redraw after a change: {figs, byYear, rows}.
function _gmParts(m,g){
  var s=m.summary||{},cur=s.currency||g.currency||'INR',gid=m.grant_id||g.grant_id||'',can=_canEdit();
  var rows=m.rows||[];
  // One unit for the whole box (fmt.js), so ₹4.27Cr does not sit over ₹40.0L.
  var u={unit:pageUnit([s.committed,s.received,s.pending,s.scheduled])};
  var M=function(v,c,ap){return esc(fmtMoney(v,c||cur,{unit:(c||cur)===cur?u.unit:'',approx:ap}));};
  var yl=function(y){return _yLabel(m.entity||g.entity,y);};
  var yrs=m.by_year||[];
  // Four figures.
  var comSub=yrs.length?(yrs.length>1?yl(yrs[0].year)+'–'+yl(yrs[yrs.length-1].year):yl(yrs[0].year)+' only'):'no amounts entered';
  var byc=s.received_by_currency||{},cs=Object.keys(byc);
  var recSub=!s.gifts?'No gifts linked yet':(cs.length===1&&cs[0]!==cur?esc(fmtMoney(byc[cs[0]],cs[0]))+' in ':'')+s.gifts+' gift'+(s.gifts===1?'':'s')+(s.approx?' · converted':'');
  if(s.on_way)recSub+=' · '+M(s.on_way)+' clearing';
  var penSub=s.overdue?'<span class="text-rose-700">'+M(s.overdue)+' overdue</span>':(s.pending&&s.unscheduled>=s.pending?'no date set':(s.unscheduled?M(s.unscheduled)+' with no date':''));
  var schSub=s.payouts?s.payouts+' payout'+(s.payouts===1?'':'s'):'no payouts entered';
  function fig(lbl,val,cls,sub,tip){return '<div class="flex-1 min-w-[8rem]"'+(tip?' title="'+aesc(tip)+'"':'')+'><div class="text-xs text-zinc-500">'+lbl+'</div><div class="num text-2xl font-semibold '+cls+'">'+val+'</div><div class="text-xs text-zinc-500">'+(sub||'&nbsp;')+'</div></div>';}
    // A wrapping row, not a grid: box.js folds every grid in a box to one column under 900px,
  // and four short figures read better two to a row on a phone.
  var figs='<div class="flex flex-wrap gap-x-4 gap-y-3 mb-4">'+
    fig('Committed',M(s.committed),'text-zinc-900',esc(comSub),'Every year\u2019s budgeted amount. A carry forward counts only when no earlier year holds an amount: otherwise it is that year\u2019s money already.')+
    fig('Received to date',s.gifts?M(s.received,cur,s.approx):'<span class="text-zinc-400">—</span>','text-emerald-800',recSub,'Gifts linked to this grant and in the bank, 80G-receipted ones included'+(s.approx?'. Gifts in another currency are converted at a fixed rate, so the total is approximate.':'.'))+
    fig('Pending',M(s.pending),'text-zinc-900',penSub,'Committed minus received')+
    fig('Scheduled',s.payouts?M(s.scheduled):'<span class="text-zinc-400">—</span>','text-zinc-900',esc(schSub),'The payouts in the schedule below')+'</div>';
  // One table: payouts and gifts.
  var inp='ed px-1.5 py-0.5 rounded-md border border-transparent hover:border-zinc-200 focus:border-teal-300 bg-transparent text-sm';
  function edit(r,f,type,ph,cls){
    var v=r[f]||'';
    if(!can)return v?esc(f==='amount'?fmtMoney(+v,r.currency):(type==='date'?fmtDate(v):v)):'<span class="text-zinc-400">'+esc(ph)+'</span>';
    if(f==='amount'&&v)v=_gmGroup(v,r.currency);
    return '<input type="'+type+'" value="'+aesc(v)+'" placeholder="'+aesc(ph)+'" data-old="'+aesc(v)+'" class="'+inp+' '+(cls||'')+'"'+
      ' onkeydown="_gmKey(event,this)" onchange="_gmSave(\''+aesc(gid)+'\',\''+aesc(r.disb_id)+'\',\''+f+'\',this)">';}
  var C={date:{label:'Date',kind:'lead',cls:'whitespace-nowrap'},pay:{label:'Payout',kind:'num'},rec:{label:'Received',kind:'num'},
    what:{label:'Receipt / condition',cls:'w-full min-w-[10rem]'},st:{label:'Status',kind:'mark'},x:{kind:'acts',cls:'whitespace-nowrap'}};
  C.date.cell=function(r){return r.kind==='payout'?edit({disb_id:r.disb_id,due_date:r.date,currency:r.currency},'due_date','date','no date','num w-32'):esc(fmtDate(r.date));};
  C.pay.cell=function(r){return r.kind==='payout'?edit({disb_id:r.disb_id,amount:r.amount?String(r.amount):'',currency:r.currency},'amount','text','amount','text-right w-28 num'):'<span class="text-zinc-300">—</span>';};
  C.rec.cell=function(r){
    if(r.kind==='gift')return '<span'+(r.approx?' title="'+aesc('≈ '+fmtMoney(r.value,cur))+'"':'')+'>'+esc(fmtMoney(r.amount,r.currency))+'</span>';
    if(r.covered>0)return M(r.covered,cur,r.currency!==cur);
    // Not covered by a linked gift: link one, or say when it came in. The date box stays hidden
    // until asked for, so an unpaid row is not a wall of empty inputs.
    var on=edit({disb_id:r.disb_id,received_on:r.received_on},'received_on','date','—','num w-32'+(r.received_on?'':' hidden'));
    if(r.received_on)return '<span class="text-xs text-zinc-400">received on </span>'+on;
    if(!can)return '<span class="text-zinc-300">—</span>';
    return (r.status!=='received'&&(m.linkable||[]).length?'<a class="block text-teal-700 text-sm hover:underline cursor-pointer whitespace-nowrap" onclick="_gmGiftMenu(this,\''+aesc(gid)+'\',\''+aesc(r.disb_id)+'\')">Link a gift ▾</a>':'')+
      '<a class="block text-xs text-zinc-500 hover:text-teal-700 cursor-pointer whitespace-nowrap" onclick="var i=this.nextElementSibling;i.classList.remove(\'hidden\');this.remove();i.focus()">set date received</a>'+on;};
  C.what.cell=function(r){
    if(r.kind==='payout')return edit({disb_id:r.disb_id,note:r.note},'note','text','condition, e.g. on signing','w-full');
    var rc=r.has_receipt?'<a href="/gift-receipt/'+encodeURIComponent(r.donation_id)+'" target="_blank" rel="noopener" class="text-teal-700 hover:underline">Receipt'+(r.receipt_no?' '+esc(r.receipt_no):'')+' ↗</a>'
      :(r.has_link?'<span class="text-zinc-500">Receipt on file</span>':(can?'<a class="text-teal-700 hover:underline cursor-pointer" onclick="_gmReceiptMenu(this,\''+aesc(gid)+'\',\''+aesc(r.donation_id)+'\')">Link a receipt ▾</a>':'<span class="text-zinc-400">No receipt</span>'));
    return (r.via?esc(r.via)+' · ':'')+rc;};
  C.st.cell=function(r){
    if(r.kind==='gift')return _gmPill(r.state==='pending'?'pending':'received');
    return _gmPill(r.status==='upcoming'&&!r.date?'nodate':r.status,r.source?'Source: '+r.source:'');};
  C.x.cell=function(r){
    if(r.kind==='gift')return '<button onclick="_gmUnlinkGift(\''+aesc(gid)+'\',\''+aesc(r.donation_id)+'\')" class="text-zinc-400 hover:text-rose-600 px-1" title="Take this gift off the grant (the gift itself stays)">×</button>';
    return '<button onclick="_gmRemove(\''+aesc(gid)+'\',\''+aesc(r.disb_id)+'\')" class="text-zinc-400 hover:text-rose-600 px-1" title="Remove this payout">×</button>';};
  var cols=[C.date,C.pay,C.rec,C.what,C.st].concat(can?[C.x]:[]);
  var total='<tr class="font-semibold">'+uiTd(C.date,'Total')+uiTd(C.pay,s.payouts?M(s.scheduled)+' <span id="gmOf" class="text-xs text-zinc-500 font-normal">of '+M(s.committed)+'</span>':'<span class="text-zinc-400 font-normal">—</span>')+
    uiTd(C.rec,s.gifts?M(s.received,cur,s.approx):'<span class="text-zinc-400 font-normal">—</span>')+uiTd(C.what,'')+uiTd(C.st,'')+(can?uiTd(C.x,''):'')+'</tr>';
  var enter=' onkeydown="if(event.key===\'Enter\')_gmAdd(\''+aesc(gid)+'\')"';
  var add=can?'<tr class="align-top" id="gmAdd">'+
    uiTd(C.date,'<input type="date" data-f="due_date" class="'+inp+' border-zinc-200 num w-32"'+enter+'>')+
    uiTd(C.pay,'<input type="text" data-f="amount" placeholder="amount" class="'+inp+' border-zinc-200 text-right w-28 num"'+enter+'>')+
    uiTd(C.rec,'')+
    uiTd(C.what,'<input type="text" data-f="note" placeholder="condition, e.g. on signing" class="'+inp+' border-zinc-200 w-full"'+enter+'>')+
    uiTd({kind:'acts'},'<button onclick="_gmAdd(\''+aesc(gid)+'\')" class="px-2 py-1 rounded-lg border border-teal-600 text-teal-700 text-sm hover:bg-teal-50 whitespace-nowrap">+ Add payout</button>',' colspan="2"')+'</tr>':'';
  var h=table(cols,rows,{id:'gmTbl',phoneAll:true,foot:(rows.length?total:'')+add,
    empty:'No payouts scheduled and no gifts linked yet.'+(can?' Add each payout from the agreement below.':''),
    rowAttr:function(r){var who=r.updated_by?(_who(String(r.updated_by).split('@')[0])||r.updated_by)+(r.updated_at?' · '+String(r.updated_at).slice(0,10):''):'';
      return ' class="align-top'+(r.kind==='gift'?' bg-zinc-50/50':'')+'"'+(who?' title="'+aesc('Last change: '+who)+'"':'');}});
  // Not only on a payout row: most grants have no payouts entered, and their gifts still need linking.
  var nl=(m.linkable||[]).length;
  if(can&&nl)h+='<div class="mt-3"><button class="px-3 py-1.5 rounded-lg border border-teal-600 text-teal-700 text-sm hover:bg-teal-50" onclick="_gmGiftMenu(this,\''+aesc(gid)+'\',\'\')">Link a gift ▾</button> <span class="text-xs text-zinc-500">'+nl+' gift'+(nl===1?'':'s')+' on this account tied to no grant</span></div>';
  h+='<div class="mt-3 text-xs"><a class="text-teal-700 hover:underline cursor-pointer" onclick="go(\'unlinked-gifts\')">Gifts not linked to a grant →</a></div>';
  var byYear=yrs.length?yrs.map(function(y){return '<span class="whitespace-nowrap"><span class="text-zinc-500">'+esc(yl(y.year))+'</span> <b class="font-semibold">'+M(y.funds)+'</b>'+(y.carry?' <span class="text-xs text-zinc-500">(incl. '+M(y.carry)+' carry)</span>':'')+'</span>';}).join('<span class="text-zinc-300"> · </span>'):'<span class="text-zinc-500">No yearly amounts entered yet</span>';
  return {figs:figs,byYear:byYear,rows:h,of:'of '+M(s.committed)};}

// 500000 → "5,00,000" (INR) / "500,000" (USD) while editing; the server strips the commas.
function _gmGroup(v,cur){var n=+v;if(!isFinite(n))return String(v);
  return n.toLocaleString(String(cur).toUpperCase()==='INR'?'en-IN':'en-US',{maximumFractionDigits:2});}

// Redraw the box from the server after a change; the years editor and the rest of the page stay as
// they are. keepRows (a yearly amount changed): leave the table alone while someone is typing in it.
var _GM_SEQ=0;
function _gmLoad(gid,keepRows){var n=++_GM_SEQ;run('getGrantMoney',[gid],function(m){
  var el=document.getElementById('gMoney');if(n!==_GM_SEQ||!el||el.getAttribute('data-grant')!==gid)return;   // a later change's answer wins
  if(window._GP)window._GP.money=m;   // "Link a gift" reads the fresh list
  var x=_gmParts(m||{},window._dGrantRaw||{}),put=function(id,h){var e=document.getElementById(id);if(e)e.innerHTML=h;};
  put('gmFigs',x.figs);put('gmByYear',x.byYear);
  if(keepRows&&_gmTyping())put('gmOf',x.of);else put('gmRows',x.rows);});}

// Someone is in the payout table, or has started a payout in its add row.
function _gmTyping(){
  var r=document.getElementById('gmRows'),a=document.activeElement;if(!r)return false;
  if(a&&a.tagName==='INPUT'&&r.contains(a))return true;
  return Array.prototype.some.call(r.querySelectorAll('#gmAdd [data-f]'),function(i){return !!i.value;});}

// A grant's money field was saved in place (Preview.html _lvPatchCache): bring everything on the
// grant page that shows it up to date. Before 22 Dec 2026 only the edited cell changed, so the
// figures above it kept the old amount until a reload. Does nothing on any other page.
function _gmAmountSaved(id,field,val){
  var g=window._dGrantRaw,box=document.getElementById('gMoney');
  if(!/^(utilised_|fy\d+_(amount|carry)$)/.test(field)||!g||g.grant_id!==id||!box||box.getAttribute('data-grant')!==id)return;
  g[field]=val;
  if(/^fy/.test(field)){
    // The same amount can be on the page twice: the years editor and the Budget box.
    document.querySelectorAll('[data-cell]').forEach(function(c){
      if(c.getAttribute('data-cell')!=='grant|'+id+'|'+field)return;
      var n=gnum(val);c.setAttribute('data-raw',n||'');c.innerHTML=n?esc(fmtMoney(n,c.getAttribute('data-money'))):'<span class="text-zinc-400">set</span>';});
    var t=document.getElementById('gHeadTotal');if(t)t.innerHTML=_gHeadTotal(g);
    _gmLoad(id,true);}
  run('getGrantUtilised',[id],function(u){if(window._GP&&window._dGrantRaw===g){window._GP.utilised=u;_gmBudgetRedraw(g);}});}

// The Budget box works its funds and percentages out from the amounts: draw it again, once nobody
// is typing in it.
function _gmBudgetRedraw(g){
  var b=document.querySelector('#gsec-budget .gbox-body'),a=document.activeElement;if(!b||window._dGrantRaw!==g)return;
  if(a&&a.tagName==='INPUT'&&b.contains(a)){setTimeout(function(){_gmBudgetRedraw(g);},600);return;}
  b.innerHTML=_gBudgetBody(window._GP||{},g);}

function _gmKey(e,el){if(e.key==='Enter')el.blur();else if(e.key==='Escape'){el.value=el.getAttribute('data-old')||'';el.blur();}}

function _gmSave(gid,did,f,el){
  var v=el.value,old=el.getAttribute('data-old')||'';if(v===old)return;
  if(f==='amount'&&!String(v).trim()){_toast('A payout needs an amount; use × to remove it',true);el.value=old;return;}
  var f2={};f2[f]=v;
  runF('editGrantDisbursement',[did,f2],function(r){if(!r||!r.ok){_toast('Save failed',true);el.value=old;return;}
    _toast('Saved',false,true);_gmLoad(gid);},function(){el.value=old;});}

function _gmAdd(gid){
  var row=document.getElementById('gmAdd');if(!row)return;
  var v={};row.querySelectorAll('[data-f]').forEach(function(i){v[i.getAttribute('data-f')]=i.value;});
  if(!String(v.amount||'').trim()){_toast('Type the payout amount',true);return;}
  run('addGrantDisbursement',[gid,v.due_date||'',v.amount,v.note||''],function(r){
    if(!r||!r.ok){_toast('Could not add the payout',true);return;}
    _toast('Payout added',false,true);_gmLoad(gid);
    setTimeout(function(){var d=document.querySelector('#gmAdd [data-f="due_date"]');if(d)d.focus();},150);});}

function _gmRemove(gid,did){
  _confirm('Remove this payout from the schedule?',function(){
    run('removeGrantDisbursement',[did],function(r){if(!r||!r.ok){_toast('Could not remove it',true);return;}
      _toast('Removed');_gmLoad(gid);});});}

// A small menu under the link that opened it; a click outside closes it.
function _gmPop(anchor,html){
  _gmPopClose();
  var d=document.createElement('div');d.id='gmPop';
  d.className='absolute z-[70] bg-white border border-zinc-300 rounded-xl shadow-lg text-sm overflow-hidden';
  d.style.width='min(26rem, calc(100vw - 24px))';
  var r=anchor.getBoundingClientRect(),left=Math.max(12,Math.min(r.left+window.scrollX,window.scrollX+document.documentElement.clientWidth-12-Math.min(416,document.documentElement.clientWidth-24)));
  d.style.left=left+'px';d.style.top=(r.bottom+window.scrollY+4)+'px';d.innerHTML=html;
  document.body.appendChild(d);
  setTimeout(function(){document.addEventListener('click',_gmPopOutside,true);},0);
  return d;}
function _gmPopOutside(e){var d=document.getElementById('gmPop');if(d&&!d.contains(e.target))_gmPopClose();}
function _gmPopClose(){var d=document.getElementById('gmPop');if(d)d.remove();document.removeEventListener('click',_gmPopOutside,true);}

function _gmOpt(on,title,sub){return '<a class="block px-4 py-2.5 border-b border-zinc-100 hover:bg-zinc-50 cursor-pointer text-zinc-900" onclick="'+on+'">'+title+
  (sub?'<div class="text-xs text-zinc-500">'+sub+'</div>':'')+'</a>';}

// "Link a receipt ▾" on a gift row: pick a scanned receipt (receipt_link.receiptCandidates) or upload one.
function _gmReceiptMenu(a,gid,did){
  _gmPop(a,_gmOpt('_gmPick(\''+aesc(gid)+'\',\''+aesc(did)+'\')','Pick a scanned receipt','receipts in the archive no gift links to yet')+
    _gmOpt('_gmUpload(\''+aesc(gid)+'\',\''+aesc(did)+'\')','Upload a receipt','PDF or photo, filed in the receipts archive'));}

function _gmPick(gid,did){
  var d=document.getElementById('gmPop');if(!d)return;
  d.innerHTML='<div class="px-4 py-3 text-zinc-500">Looking in the receipts archive…</div>';
  run('receiptCandidates',[did],function(o){
    var d=document.getElementById('gmPop');if(!d)return;o=o||{};
    var c=o.candidates||[],strong=c.filter(function(x){return x.strong;}),rest=c.filter(function(x){return !x.strong;});
    function opt(x){var why=(x.matches||[]).join(', ');
      return '<label class="flex gap-2 items-start px-4 py-1.5 hover:bg-zinc-50 cursor-pointer"><input type="radio" name="gmRc" value="'+aesc(x.file_id)+'" class="mt-1">'+
        '<span class="min-w-0"><span class="block truncate">'+esc(x.name)+'</span><span class="block text-xs text-zinc-500">'+esc(x.folder)+(why?' · matches '+esc(why):'')+
        ' · <a href="'+aesc(x.link)+'" target="_blank" rel="noopener" class="text-teal-700" onclick="event.stopPropagation()">open ↗</a></span></span></label>';}
    var h='<div class="px-4 pt-3 pb-1 font-semibold">Pick a scanned receipt</div><div class="px-4 pb-2 text-xs text-zinc-500">'+esc(o.source||'')+' · '+esc((o.folders||[]).join(', '))+'</div>';
    if(!c.length)h+='<div class="px-4 pb-3 text-zinc-500">No unlinked receipts in these folders. Upload one instead.</div>';
    else{
      h+='<div class="max-h-72 overflow-y-auto">'+(strong.length?strong.map(opt).join(''):'<div class="px-4 py-1 text-xs text-zinc-500">None names this amount or account.</div>')+
        (rest.length?'<details class="px-0"><summary class="px-4 py-1.5 text-xs text-teal-700 cursor-pointer">Show the other '+rest.length+'</summary>'+rest.map(opt).join('')+'</details>':'')+'</div>'+
        '<div class="px-4 py-3 border-t border-zinc-100 flex justify-end gap-2"><button class="px-3 py-1.5 rounded-lg border border-zinc-200 text-sm" onclick="_gmPopClose()">Cancel</button>'+
        '<button class="px-3 py-1.5 rounded-lg bg-teal-700 text-white text-sm" onclick="_gmAttach(\''+aesc(gid)+'\',\''+aesc(did)+'\')">Link this receipt</button></div>';}
    d.innerHTML=h;});}

function _gmAttach(gid,did){
  var pick=document.querySelector('#gmPop input[name="gmRc"]:checked');if(!pick){_toast('Pick a receipt first',true);return;}
  run('attachReceipt',[did,pick.value],function(r){if(!r||!r.ok){_toast('Could not link the receipt',true);return;}
    _gmPopClose();_toast('Receipt linked',false,true);_gmLoad(gid);});}

function _gmUpload(gid,did){
  _gmPopClose();
  var f=document.createElement('input');f.type='file';f.accept='application/pdf,image/jpeg,image/png';
  f.onchange=function(){var file=f.files&&f.files[0];if(!file)return;
    if(file.size>15*1024*1024){_toast('The file is over 15 MB',true);return;}
    var rd=new FileReader();rd.onload=function(){_toast('Uploading…');
      run('uploadReceipt',[did,rd.result,file.name],function(r){if(!r||!r.ok){_toast('Upload failed',true);return;}
        _toast('Receipt filed and linked',false,true);_gmLoad(gid);});};
    rd.readAsDataURL(file);};
  f.click();}

// "Link a gift ▾", on a payout row or under the table (disb ''): a gift on this account not yet tied to a grant
// (grant_money.linkable), the one matching the payout's amount first. setDonationGrant links it.
function _gmGiftMenu(a,gid,disb){
  var m=window._GP&&window._GP.money||{};
  var pay=null;(m.rows||[]).forEach(function(r){if(r.disb_id===disb)pay=r;});
  var gifts=(m.linkable||[]).slice();
  if(pay&&pay.amount)gifts.sort(function(x,y){var dx=Math.abs(x.amount-pay.amount)<=pay.amount*0.005?0:1,dy=Math.abs(y.amount-pay.amount)<=pay.amount*0.005?0:1;return dx-dy||(x.date<y.date?1:-1);});
  _gmPop(a,'<div class="px-4 pt-3 pb-1 font-semibold">Link a gift to this grant</div><div class="px-4 pb-2 text-xs text-zinc-500">Gifts on this account not yet tied to a grant. Linking one counts it as received here, and no longer as the account\u2019s own giving.</div>'+
    '<div class="max-h-72 overflow-y-auto">'+gifts.map(function(x){
      var hit=pay&&pay.amount&&Math.abs(x.amount-pay.amount)<=pay.amount*0.005;
      return _gmOpt('_gmLinkGift(\''+aesc(gid)+'\',\''+aesc(x.donation_id)+'\')',esc(fmtDate(x.date))+' · '+esc(fmtMoney(x.amount,x.currency))+(hit?' <span class="text-xs text-emerald-700">matches the payout</span>':''),esc(x.via||''));}).join('')+'</div>');}

function _gmLinkGift(gid,did){
  run('setDonationGrant',[did,gid],function(r){if(!r||!r.ok){_toast('Could not link the gift',true);return;}
    _gmPopClose();_toast('Gift linked to this grant',false,true);_gmLoad(gid);});}

function _gmUnlinkGift(gid,did){
  _confirm('Take this gift off the grant? The gift stays on the account, and counts as the account\u2019s own giving again.',function(){
    run('setDonationGrant',[did,''],function(r){if(!r||!r.ok){_toast('Could not take the gift off',true);return;}
      _toast('Gift taken off this grant',false,true);_gmLoad(gid);});});}

if(typeof module!=='undefined'&&module.exports)module.exports={_gMoneyHtml:_gMoneyHtml};
