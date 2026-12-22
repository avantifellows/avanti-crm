// The grant page's "Committed and received" box (grant page redesign, PR 6, Dec 2026).
// Backend: grant_money.py (the figures and rows), receipt_link.py (a gift's receipt),
// grant_disbursements.py (the payout schedule), donation_grants.setDonationGrant (gift ↔ grant).
//
// Akshay, Dec 2026: one view of committed, received (the 80G receipts included), pending and
// scheduled, and the payout schedule against the receipts in one table. It replaces two boxes:
// Budget by year (now "Amounts by year" under the figures) and the standalone
// Disbursement schedule (its rows and their editing are in the table here, through the same RPCs).
//
//   four figures   Committed · Received to date · Pending · Scheduled, from getGrantPage.money
//                  (grant_money.view). The browser adds nothing up: every total is the server's.
//   one table      payouts and linked gifts in date order (undated payouts last). A payout row
//                  edits in place (date, amount, condition, received on) and has "Link a gift ▾"
//                  (a gift on this account not yet tied to a grant). A gift row has "Link a
//                  receipt ▾": pick a scanned receipt from the archive, or upload one.
//   + Add payout   the button under the table: opens a row with the amount no payout covers yet
//                  filled in, saved with Enter or Save (Akshay, 22 Dec 2026: "how do we add more payouts").
//   by year        every year's budgeted amount and carry forward as open boxes: Tab from one to the
//                  next, each saves as you leave it. "+ Add FY" adds any other year, FY21 to FY32
//                  (Akshay, 22 Dec 2026: the old editor was "clunky, too many clicks").
// After any change only this box redraws (getGrantMoney); the page keeps its place. Nothing is
// redrawn under someone's cursor: the year boxes are only ever filled in, and the payout table waits
// until no box in it is in use. A yearly amount also updates the header's total and the Budget box.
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
    '.gm-in{box-sizing:border-box;border:1px solid #d4d4d8;border-radius:.5rem;background:#fff;padding:.35rem .5rem}.gm-in:hover{border-color:#0d9488}.gm-in:focus{outline:2px solid #0d9488;outline-offset:0;border-color:#0d9488}'+
    '#gmYears th.text-right,#gmTbl th.text-right{text-align:right}#gmYears .gm-in{font-size:1rem;width:9.5rem;max-width:100%;text-align:right}'+
    '@media (max-width:699px){#gmYears table.uit td.num{flex:1 1 7.25rem;text-align:left}#gmYears .gm-in{width:7.25rem}}';   // both amounts on one line of the phone card
  document.head.appendChild(st);}

// The box body. m = getGrantPage.money (or getGrantMoney); g = the grant row (for the years editor).
function _gMoneyHtml(m,g){
  _gmCss();m=m||{};g=g||{};var gid=m.grant_id||g.grant_id||'';
  var x=_gmParts(m,g),can=_canEdit();
  return '<div id="gMoney" data-grant="'+aesc(gid)+'"><div id="gmFigs">'+x.figs+'</div>'+
    '<div id="gmYears" class="mb-6">'+_gmYearsHtml(m,g)+'</div><div id="gmRows">'+x.rows+'</div></div>';}

// Amounts by year. The years with money (this year when there are none), each with its budgeted
// amount, its carry forward (kept from FY26 on) and what is available that year, which is the server's.
function _gmYearCols(m,g){
  var cur=(m.summary||{}).currency||g.currency||'INR',gid=m.grant_id||g.grant_id||'',ent=m.entity||g.entity;
  function amt(y,k,lbl){
    var f='fy'+y+'_'+k,n=gnum(g[f]),v=n?_gmGroup(n,cur):'';
    if(!_canEdit())return n?esc(fmtMoney(n,cur)):'<span class="text-zinc-400">none</span>';
    return '<input type="text" inputmode="decimal" id="gmY_'+f+'" aria-label="'+esc(_yLabel(ent,y))+' '+lbl+'" value="'+aesc(v)+'" data-old="'+aesc(v)+'" placeholder="none" class="gm-in num" onkeydown="_gmKey(event,this)" onchange="_gmYearSave(\''+aesc(gid)+'\',\''+f+'\',\''+aesc(cur)+'\',this)">';}
  return [{label:'Year',kind:'lead',cell:function(y){return esc(_yLabel(ent,y));}},
    {label:'Budgeted ('+cur+')',kind:'num',cell:function(y){return amt(y,'amount','budgeted');}},
    {label:'Carry forward ('+cur+')',kind:'num',cell:function(y){return y>=26?amt(y,'carry','carry forward'):'<span class="text-zinc-400" title="The CRM keeps a carry forward from FY26 on">not kept</span>';}},
    {label:'Available that year',kind:'num',cell:function(y){return '<span id="gmF'+y+'">'+_gmFunds(m,g,y)+'</span>';}}];}
function _gmFunds(m,g,y){
  var hit=(m.by_year||[]).filter(function(x){return x.year===y;})[0];
  return hit?esc(fmtMoney(hit.funds,(m.summary||{}).currency||g.currency||'INR')):'<span class="text-zinc-400">—</span>';}

function _gmYearsHtml(m,g){
  var shown=_GM_YEARS.filter(function(y){return gnum(g['fy'+y+'_amount'])||gnum(g['fy'+y+'_carry']);});
  if(!shown.length)shown=[(m.summary||{}).current_year||27];
  var ent=m.entity||g.entity,pre=_yLabel(ent,'');
  var add=_canEdit()?'<select id="gmAddYear" aria-label="Add a year" onchange="_gmAddYear(this)" class="px-3 py-2 rounded-lg border border-teal-600 bg-white text-teal-700 text-sm font-medium cursor-pointer"><option value="">+ Add '+esc(pre)+'</option>'+
    _GM_YEARS.map(function(y){return '<option value="'+y+'"'+(shown.indexOf(y)>=0?' disabled':'')+'>'+esc(_yLabel(ent,y))+'</option>';}).join('')+'</select>':'';
  return '<div class="flex flex-wrap items-center justify-between gap-2 mb-2"><h4 class="text-sm font-semibold text-zinc-800">Amounts by year</h4>'+add+'</div>'+
    table(_gmYearCols(m,g),shown,{phoneAll:true,rowAttr:function(y){return ' data-y="'+y+'"';}});}

// "+ Add FY": put that year's row in its place and the cursor in its first box. The other rows are
// not redrawn, so an amount still saving in one of them is safe.
function _gmAddYear(sel){
  var y=+sel.value,box=document.getElementById('gmYears');sel.value='';if(!y||!box||box.querySelector('tr[data-y="'+y+'"]'))return;
  var tr=document.createElement('tr');tr.setAttribute('data-y',y);
  tr.innerHTML=_gmYearCols((window._GP||{}).money||{},window._dGrantRaw||{}).map(function(c){return uiTd(c,c.cell(y));}).join('');
  var next=Array.prototype.filter.call(box.querySelectorAll('tbody tr[data-y]'),function(t){return +t.getAttribute('data-y')>y;})[0];
  box.querySelector('tbody').insertBefore(tr,next||null);
  Array.prototype.forEach.call(sel.options,function(o){if(+o.value===y)o.disabled=true;});
  var i=document.getElementById('gmY_fy'+y+'_amount');if(i)i.focus();}

// One year box, saved as you leave it, through the same RPC and checks as every other inline edit.
function _gmYearSave(gid,f,cur,el){
  var v=String(el.value).trim(),old=el.getAttribute('data-old')||'';
  if(gnum(v)===gnum(old)&&/^[\d,.\s]*$/.test(v)){el.value=old;return;}   // the same amount typed another way
  el.setAttribute('data-old',v);
  var undo=function(){if(el.getAttribute('data-old')===v)el.setAttribute('data-old',old);if(el.value===v)el.value=old;};
  runF('setInlineField',['grant',gid,f,v],function(r){if(!r||!r.ok){_toast('Save failed',true);undo();return;}
    _toast('Saved',false,true);_lvPatchCache('grant',gid,f,r.value==null?v:r.value);},undo);}

// The parts that redraw after a change: {figs, rows, of}.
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
  var inp='gm-in text-sm';   // a box that looks like one: nobody guessed the old borderless ones could be typed in
  function edit(r,f,type,ph,cls){
    var v=r[f]||'';
    if(!can)return v?esc(f==='amount'?fmtMoney(+v,r.currency):(type==='date'?fmtDate(v):v)):'<span class="text-zinc-400">'+esc(ph)+'</span>';
    if(f==='amount'&&v)v=_gmGroup(v,r.currency);
    return '<input type="'+type+'" aria-label="'+({due_date:'due date',amount:'payout amount',note:'condition',received_on:'date received'})[f]+'" value="'+aesc(v)+'" placeholder="'+aesc(ph)+'" data-old="'+aesc(v)+'" class="'+inp+' '+(cls||'')+'"'+
      ' onkeydown="_gmKey(event,this)" '+(type==='date'?'onblur':'onchange')+'="_gmSave(\''+aesc(gid)+'\',\''+aesc(r.disb_id)+'\',\''+f+'\',this)">';}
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
  // The add row waits, hidden, for "+ Add payout" (_gmAddOpen).
  var enter=' onkeydown="if(event.key===\'Enter\')_gmAdd(\''+aesc(gid)+'\');else if(event.key===\'Escape\')_gmAddClose()"';
  var add=can?'<tr class="align-top hidden" id="gmAdd">'+
    uiTd(C.date,'<input type="date" data-f="due_date" aria-label="due date" class="'+inp+' num w-36"'+enter+'>')+
    uiTd(C.pay,'<input type="text" inputmode="decimal" data-f="amount" aria-label="amount" placeholder="amount" class="'+inp+' text-right w-28 num"'+enter+'>')+
    uiTd(C.what,'<input type="text" data-f="note" aria-label="condition" placeholder="condition, e.g. on signing" class="'+inp+' w-full"'+enter+'>',' colspan="2"')+
    uiTd({kind:'acts',cls:'whitespace-nowrap'},'<button onclick="_gmAdd(\''+aesc(gid)+'\')" class="px-3 py-1.5 rounded-lg bg-teal-700 text-white text-sm hover:bg-teal-800">Save</button> <button onclick="_gmAddClose()" class="px-2 py-1.5 rounded-lg text-zinc-600 text-sm hover:bg-zinc-100">Cancel</button>',' colspan="2"')+'</tr>':'';
  var h=table(cols,rows,{id:'gmTbl',phoneAll:true,foot:(rows.length?total:'')+add,
    empty:'No payouts scheduled and no gifts linked yet.'+(can?' Add each payout from the agreement.':''),
    rowAttr:function(r){var who=r.updated_by?(_who(String(r.updated_by).split('@')[0])||r.updated_by)+(r.updated_at?' · '+String(r.updated_at).slice(0,10):''):'';
      return ' class="align-top'+(r.kind==='gift'?' bg-zinc-50/50':'')+'"'+(who?' title="'+aesc('Last change: '+who)+'"':'');}});
  // Above the table: what no payout covers yet, and "Link a gift" (not only on a payout row: most
  // grants have no payouts entered, and their gifts still need linking).
  var nl=(m.linkable||[]).length;
  var gap=!s.payouts?'':s.no_payout?'<span class="font-medium text-zinc-800">'+M(s.no_payout)+' of '+M(s.committed)+' has no payout yet</span>':
    s.over_scheduled?'<span class="font-medium text-zinc-800">The payouts add up to '+M(s.over_scheduled)+' more than the '+M(s.committed)+' committed</span>':'The payouts add up to the full amount committed';
  h='<div class="flex flex-wrap items-center justify-between gap-2 mb-2"><div><h4 class="text-sm font-semibold text-zinc-800">Payouts and gifts</h4>'+(gap?'<div id="gmGap" class="text-sm text-zinc-600">'+gap+'</div>':'')+'</div>'+
    (can&&nl?'<div><span class="text-xs text-zinc-500">'+nl+' gift'+(nl===1?'':'s')+' on this account tied to no grant</span> <button class="px-3 py-2 rounded-lg border border-zinc-300 text-zinc-700 text-sm font-medium hover:bg-zinc-50" onclick="_gmGiftMenu(this,\''+aesc(gid)+'\',\'\')">Link a gift ▾</button></div>':'')+'</div>'+h+
    (can?'<div class="mt-3"><button id="gmAddBtn" onclick="_gmAddOpen()" data-amount="'+aesc(s.no_payout?_gmGroup(s.no_payout,cur):'')+'" class="px-3 py-2 rounded-lg border border-teal-600 text-teal-700 text-sm font-medium hover:bg-teal-50">+ Add payout</button></div>':'');
  h+='<div class="mt-3 text-xs"><a class="text-teal-700 hover:underline cursor-pointer" onclick="go(\'unlinked-gifts\')">Gifts not linked to a grant →</a></div>';
  return {figs:figs,rows:h,of:'of '+M(s.committed)};}

// 500000 → "5,00,000" (INR) / "500,000" (USD) while editing; the server strips the commas.
function _gmGroup(v,cur){var n=+v;if(!isFinite(n))return String(v);
  return n.toLocaleString(String(cur).toUpperCase()==='INR'?'en-IN':'en-US',{maximumFractionDigits:2});}

// Bring the box up to date from the server after a change. The year boxes stay as they are (only what
// is available beside them changes), and so does the rest of the page.
var _GM_SEQ=0;
function _gmLoad(gid){var n=++_GM_SEQ;run('getGrantMoney',[gid],function(m){
  var el=document.getElementById('gMoney');if(n!==_GM_SEQ||!el||el.getAttribute('data-grant')!==gid)return;   // a later change's answer wins
  m=m||{};if(window._GP)window._GP.money=m;   // "Link a gift" reads the fresh list
  var g=window._dGrantRaw||{},x=_gmParts(m,g),put=function(id,h){var e=document.getElementById(id);if(e)e.innerHTML=h;};
  put('gmFigs',x.figs);put('gmOf',x.of);
  _GM_YEARS.forEach(function(y){put('gmF'+y,_gmFunds(m,g,y));});
  _gmRowsRedraw(n,x.rows);});}

// The payout table, once nobody is in one of its boxes: Tab from a payout's date to its amount saves
// the date, and a redraw at that moment would take the amount box away mid-word. A payout being
// added keeps what was typed.
function _gmRowsRedraw(n,h){
  var r=document.getElementById('gmRows'),a=document.activeElement;if(!r||n!==_GM_SEQ)return;
  if(a&&a.tagName==='INPUT'&&r.contains(a)){setTimeout(function(){_gmRowsRedraw(n,h);},400);return;}
  var d=_gmDraft();r.innerHTML=h;if(d)_gmAddOpen(d);}

// A grant's money field was saved in place (Preview.html _lvPatchCache): bring everything on the
// grant page that shows it up to date. Before 22 Dec 2026 only the edited cell changed, so the
// figures above it kept the old amount until a reload. Does nothing on any other page.
function _gmAmountSaved(id,field,val){
  var g=window._dGrantRaw,box=document.getElementById('gMoney');
  if(!/^(utilised_|fy\d+_(amount|carry)$)/.test(field)||!g||g.grant_id!==id||!box||box.getAttribute('data-grant')!==id)return;
  g[field]=val;
  if(/^fy/.test(field)){
    // The same amount can be on the page twice: its box under Amounts by year, and the Budget box.
    var i=document.getElementById('gmY_'+field),t0=gnum(val)?_gmGroup(gnum(val),g.currency||'INR'):'';
    if(i){i.setAttribute('data-old',t0);if(document.activeElement!==i)i.value=t0;}
    document.querySelectorAll('[data-cell]').forEach(function(c){
      if(c.getAttribute('data-cell')!=='grant|'+id+'|'+field)return;
      var n=gnum(val);c.setAttribute('data-raw',n||'');c.innerHTML=n?esc(fmtMoney(n,c.getAttribute('data-money'))):'<span class="text-zinc-400">set</span>';});
    var t=document.getElementById('gHeadTotal');if(t)t.innerHTML=_gHeadTotal(g);
    _gmLoad(id);}
  run('getGrantUtilised',[id],function(u){if(window._GP&&window._dGrantRaw===g){window._GP.utilised=u;_gmBudgetRedraw(g);}});}

// The Budget box works its funds and percentages out from the amounts: draw it again, once nobody
// is typing in it.
function _gmBudgetRedraw(g){
  var b=document.querySelector('#gsec-budget .gbox-body'),a=document.activeElement;if(!b||window._dGrantRaw!==g)return;
  if(a&&a.tagName==='INPUT'&&b.contains(a)){setTimeout(function(){_gmBudgetRedraw(g);},600);return;}
  b.innerHTML=_gBudgetBody(window._GP||{},g);}

function _gmKey(e,el){if(e.key==='Enter')el.blur();else if(e.key==='Escape'){el.value=el.getAttribute('data-old')||'';el.blur();}}

// A payout's box. A date saves on leaving the box and not on 'change', which Chrome fires for every
// digit of a typed year (0002, 0020, …).
function _gmSave(gid,did,f,el){
  var v=el.value,old=el.getAttribute('data-old')||'';if(v===old)return;
  if(f==='amount'&&!String(v).trim()){_toast('A payout needs an amount; use × to remove it',true);el.value=old;return;}
  if(!_gmDateOk(el)){el.value=old;return;}
  el.setAttribute('data-old',v);
  var undo=function(){el.setAttribute('data-old',old);el.value=old;},f2={};f2[f]=v;
  runF('editGrantDisbursement',[did,f2],function(r){if(!r||!r.ok){_toast('Save failed',true);undo();return;}
    _toast('Saved',false,true);_gmLoad(gid);},undo);}
function _gmDateOk(el){
  if(el.type!=='date'||!el.value||(el.value>='2000'&&el.value<'2100'))return true;
  _toast('Check the year of that date',true);return false;}

// "+ Add payout": the row at the foot of the table, with the amount no payout covers filled in, or
// what was typed before a redraw (_gmDraft).
function _gmAddOpen(d){
  var row=document.getElementById('gmAdd'),b=document.getElementById('gmAddBtn');if(!row||!b)return;
  row.classList.remove('hidden');b.classList.add('hidden');
  row.querySelectorAll('[data-f]').forEach(function(i){var f=i.getAttribute('data-f');i.value=d?d[f]||'':(f==='amount'?b.getAttribute('data-amount')||'':'');});
  if(!d)row.querySelector('[data-f="due_date"]').focus();}
function _gmAddClose(){
  var row=document.getElementById('gmAdd'),b=document.getElementById('gmAddBtn');if(!row||!b)return;
  row.classList.add('hidden');b.classList.remove('hidden');b.focus();}
function _gmDraft(){
  var row=document.getElementById('gmAdd');if(!row||row.classList.contains('hidden'))return null;
  var v={};row.querySelectorAll('[data-f]').forEach(function(i){v[i.getAttribute('data-f')]=i.value;});return v;}

function _gmAdd(gid){
  var v=_gmDraft();if(!v)return;
  if(!String(v.amount||'').trim()){_toast('Type the payout amount',true);return;}
  if(!_gmDateOk(document.querySelector('#gmAdd [data-f="due_date"]')))return;
  run('addGrantDisbursement',[gid,v.due_date||'',v.amount,v.note||''],function(r){
    if(!r||!r.ok){_toast('Could not add the payout',true);return;}
    _toast('Payout added',false,true);_gmAddClose();_gmLoad(gid);});}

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

// "Link a gift ▾", on a payout row or above the table (disb ''): a gift on this account not yet tied to a grant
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
