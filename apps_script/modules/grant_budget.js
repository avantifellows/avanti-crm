// The grant page's Budget section (18 Dec 2026): the grant's own budget against what it has spent
// and is projected to spend. Akshay: "the board budget is of no use here - we need the grant budget
// as budget and the actuals + projections".
//   Budget      the CRM's fyNN_amount + carry forward (both still edit in place), and per line
//               item the donor line budget the Budget app holds.
//   Actuals     Tally, booked to the grant, up to the last closed month.
//   Year-end    actuals + the Budget app's projection for the months not yet closed. The Line items
//               table shows its two parts, their sum, and the sum against the Committed Budget.
// Actuals and projection come from the daily Budget connector pull (budget_utilisation.py,
// getGrantFull.budget). So do the line budgets, which FR checks against the MoU or grant document
// (_gbCheckHtml below; the record of what the donor committed to is the document, not the app). A grant the pull does not carry (AF USA, no grant code, not in the Budget
// app) keeps the old hand-entered Utilised / as-of fields instead.

function _gbPct(a,b){return b>0?Math.round(a*100/b):null;}
// Over / under is read off the ROUNDED %, the number on the screen: a line a few rupees over its
// budget shows 100%, and must not be red (18 Dec 2026, seen on a live grant).
function _gbOver(spent,budget){var p=_gbPct(spent,budget);return p!=null&&p>100;}
function _gbPctCell(p,warn){return p==null?'<span class="text-zinc-300">—</span>':'<span class="num'+(warn?' text-red-700 font-semibold':'')+'">'+p+'%</span>';}
// The same rounded % as a distance from the budget, in words: "12% over", "8% under". Red exactly when _gbOver.
function _gbVarCell(spent,budget){var p=_gbPct(spent,budget);if(p==null)return _gbPctCell(null);
  return '<span class="num'+(_gbOver(spent,budget)?' text-red-700 font-semibold':'')+'">'+(p===100?'On budget':Math.abs(p-100)+'% '+(p>100?'over':'under'))+'</span>';}
// The Line items table on a wide screen: long headings wrap between words, figures never break.
var GB_CSS='@media (min-width:701px){'+
  'table.gb-lines th,table.gb-lines td{padding-left:.35rem;padding-right:.35rem;}'+
  'table.gb-lines th{font-size:.66rem;letter-spacing:0;line-height:1.3;vertical-align:bottom;}'+
  'table.gb-lines th.text-right{text-align:right;width:1%;min-width:5rem;}'+
  'table.gb-lines td.num{white-space:nowrap;}}'+
  '@media (max-width:700px){table.gb-lines td.num:last-child{margin-left:0;text-align:left;}}';
if(typeof document!=='undefined'&&document.head&&document.getElementById&&!document.getElementById('gbCss')){
  var _gbS=document.createElement('style');_gbS.id='gbCss';_gbS.textContent=GB_CSS;document.head.appendChild(_gbS);}
function _gbMonthLabel(ym){var m=/^(\d{4})-(\d{2})$/.exec(ym||'');if(!m)return ym||'';
  return ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][+m[2]-1]+' '+m[1];}

// o: {g, id, cur, year {nn, label}, pull {label, matches}, utilised (getGrantFull.utilised)}; b =
// getGrantFull.budget. year = the year shown, whose columns an edit here saves to. pull = the year the
// Budget app's figures are for; when it is another year (budget_utilisation.pull_year) they are shown
// under their own year, and nothing is worked out between them and this year's budget.
function _grantBudgetHtml(b,o){
  b=b||{};var g=o.g,id=o.id,y=o.year.nn;
  var bud=gnum(g['fy'+y+'_amount']),cf=gnum(g['fy'+y+'_carry']),funds=bud+cf;
  var head='<div class="flex flex-wrap items-baseline justify-between gap-2 mb-3"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500">Budget and utilisation · '+esc(o.year.label)+(o.cur?' <span class="text-zinc-400 normal-case font-normal">· '+esc(o.cur)+'</span>':'')+'</div>';
  var lbl='class="py-1 pr-4 text-zinc-500"',num='class="py-1 text-right num"';
  var rows='<tr><td '+lbl+'>Budget</td><td '+num+'>'+_inlineText('grant',id,'fy'+y+'_amount',bud||'','set','',o.cur)+'</td></tr>'+
    '<tr><td '+lbl+' title="Unspent money this grant brought into the year. It belongs on the grant still spending the money, never on a newer grant that replaced it.">Carry forward</td><td '+num+'>'+_inlineText('grant',id,'fy'+y+'_carry',cf||'','set','',o.cur)+'</td></tr>'+
    '<tr class="border-t border-zinc-200"><td class="py-1 pr-4 font-semibold">Funds available</td><td class="py-1 text-right num font-semibold">'+esc(money(funds,o.cur))+'</td></tr>';
  if(!b.found){
    // Not in the pull: the hand-entered figure, as before (grant_mou_utilised.py owns its % rule).
    return '<div class="card ring-soft p-5 mb-4">'+head+'</div><table class="w-full text-sm" style="max-width:26rem"><tbody>'+rows+
      '<tr class="border-t border-zinc-200"><td '+lbl+' title="How much of the grant has been spent, as of the date beside it. Entered by hand: this grant is not in the daily Budget app pull.">Utilised</td><td '+num+'>'+_inlineText('grant',id,'utilised_amount',gnum(g.utilised_amount)||'','set','',o.cur)+'</td></tr>'+
      '<tr><td '+lbl+'>as of</td><td class="py-1 text-right">'+_inlineDate('grant',id,'utilised_as_of',g.utilised_as_of)+'</td></tr>'+
      '<tr><td></td><td class="py-1 text-right text-xs text-zinc-500" id="gUtilPct">'+_gUtilPct(o.utilised,g.entity)+'</td></tr>'+
      '</tbody></table><div class="text-xs text-zinc-400 mt-2">'+(g.grant_code?'Not in the daily Budget app pull, so actuals are entered by hand.':'No grant code, so the Budget app\u2019s actuals cannot be matched to this grant.')+'</div></div>';
  }
  var thru=_gbMonthLabel(b.actuals_through),lapsed=Math.round((b.months_closed||0)*100/12);
  var eoy=b.actuals+b.projection,same=o.pull.matches,pl=same?'':' ('+esc(o.pull.label)+')';
  var uPct=same?_gbPct(b.actuals,funds):null,ePct=same?_gbPct(eoy,funds):null;
  head+='<div class="text-xs text-zinc-400">Actuals through '+esc(thru)+' · Budget app, pulled '+esc(String(b.pulled_at||'').slice(0,10))+'</div></div>';
  rows+='<tr class="border-t border-zinc-200"><td '+lbl+' title="Booked in Tally to this grant, '+esc(thru)+' and before.">Actuals to date'+pl+'</td><td '+num+'>'+esc(money(b.actuals,'INR'))+'</td>'+(same?'<td class="py-1 pl-4 text-right">'+_gbPctCell(uPct)+'</td><td class="py-1 pl-2 text-xs text-zinc-400">utilised · '+lapsed+'% of the year gone</td>':'')+'</tr>'+
    '<tr><td '+lbl+' title="Actuals plus the Budget app\u2019s projection for the months not yet closed.">Year-end (projected)'+pl+'</td><td '+num+'>'+esc(money(eoy,'INR'))+'</td>'+(same?'<td class="py-1 pl-4 text-right">'+_gbPctCell(ePct,ePct>100)+'</td><td class="py-1 pl-2 text-xs text-zinc-400">of funds</td>':'')+'</tr>';
  var h='<div class="card ring-soft p-5 mb-4">'+head+'<table class="text-sm"><tbody>'+rows+'</tbody></table>';
  if(!same)h+='<div class="mt-3 text-sm rounded-lg px-3 py-2 bg-zinc-50 text-zinc-600">The Budget app\u2019s figures here are still for '+esc(o.pull.label)+', so they are not measured against the '+esc(o.year.label)+' budget above.</div>';
  // What the year-end figure means for this grant's money, by its utilisation rule.
  var gap=funds-eoy;
  if(ePct!=null&&ePct<100){
    var lost=/full/i.test(g.utilisation||'');
    h+='<div class="mt-3 text-sm rounded-lg px-3 py-2 '+(lost?'bg-amber-50 border border-amber-200 text-amber-900':'bg-zinc-50 text-zinc-600')+'">'+
      esc(money(gap,'INR'))+' projected unspent at year end'+(lost?' — this grant\u2019s rule is Full utilisation, so unspent money is lost.':(/carry/i.test(g.utilisation||'')?', to carry forward.':'.'))+'</div>';
  }else if(same&&_gbOver(eoy,funds))h+='<div class="mt-3 text-sm rounded-lg px-3 py-2 bg-red-50 border border-red-200 text-red-800">Projected to overspend by '+esc(money(-gap,'INR'))+'.</div>';
  if(same&&Math.abs((b.funds||0)-funds)>1)h+='<div class="mt-2 text-xs text-zinc-500">The Budget app holds '+esc(money(b.funds,'INR'))+' for this grant; the % above are against the CRM\u2019s '+esc(money(funds,o.cur))+'.</div>';
  // Donor line items: the line budget is the Budget app's (the donor's), not editable here.
  var lines=(b.lines||[]).filter(function(l){return l.funds||l.actuals||l.projection;});
  if(lines.length){
    // One unit for the whole table (pageUnit), so a ₹1.2Cr line does not sit over a ₹45.0L one. ui_table.js stacks it on a phone.
    // The Total is the grant's own figures from the pull, never the rows added up: the Budget app can list the
    // spend tied to no line on two rows, each with the whole amount (3 grants, Dec 2026).
    var tot={line:'Total',funds:b.funds||0,actuals:b.actuals||0,projection:b.projection||0};
    var u={unit:pageUnit(lines.concat(tot).map(function(l){return Math.max(l.funds,l.actuals+l.projection);}))},M=function(v){return esc(fmtMoney(v,'INR',u));};
    var sum=function(l){return l.actuals+l.projection;},gapOf=function(l){return sum(l)-l.funds;};   // over budget is positive
    h+='<div class="mt-5 text-xs uppercase tracking-wider font-semibold text-zinc-500 mb-1">Line items'+pl+'</div>'+table([
      {label:'Line item',kind:'lead',cell:function(l){return esc(l.line||'(grant level)');}},
      {label:'Committed Budget',kind:'num',cell:function(l){return M(l.funds);}},
      {label:'Actuals'+(thru?' (till '+thru+')':''),sub:b.months_closed?b.months_closed+' of 12 months, FY'+String(b.fy||'').slice(-2):'',kind:'num',cell:function(l){return M(l.actuals);}},
      {label:'Projections',kind:'num',cell:function(l){return M(l.projection);}},
      {label:'Actuals + Projections',kind:'num',cell:function(l){return M(sum(l));}},
      {label:'Actuals + Projections - Committed Budget',kind:'num',sort:gapOf,cell:function(l){
        var d=gapOf(l),t=d?(d>0?'+':'')+M(d):'₹0';return _gbOver(sum(l),l.funds)?'<span class="text-red-700 font-semibold">'+t+'</span>':t;}},
      {label:'% Overspend / Underspend',kind:'num',sort:function(l){var p=_gbPct(sum(l),l.funds);return p==null?'':p-100;},cell:function(l){return _gbVarCell(sum(l),l.funds);}}],lines,{cls:'gb-lines',total:tot});
    var add=function(k){return lines.reduce(function(s,l){return s+(l[k]||0);},0);},off=function(x,y){return Math.abs(x-y)>lines.length;};   // each row is rounded to a rupee
    var af=add('funds'),as=add('actuals')+add('projection');
    if(off(af,tot.funds)||off(as,sum(tot)))h+='<div class="mt-2 text-xs text-zinc-500">The rows add up to '+esc(money(af,'INR'))+' committed and '+esc(money(as,'INR'))+' actuals + projections, not the Total. The Total is the grant\u2019s own figure; the Budget app can list spend that is tied to no line more than once.</div>';
  }
  h+=_gbCheckHtml(b.check,id,g);
  var heads=b.heads||[];
  if(heads.length)h+='<details class="mt-4"><summary class="cursor-pointer text-xs text-teal-700">Expense heads ('+heads.length+')</summary><div class="overflow-x-auto scroll-thin mt-2"><table class="modern" style="margin:0"><thead><tr><th>Expense head</th><th class="text-right">Actuals</th><th class="text-right">Projection</th><th class="text-right">Year-end</th></tr></thead><tbody>'+
    heads.map(function(x){return '<tr><td>'+esc(x.category)+'</td><td class="text-right num">'+esc(money(x.actual,'INR'))+'</td><td class="text-right num">'+esc(money(x.projection,'INR'))+'</td><td class="text-right num">'+esc(money(x.actual+x.projection,'INR'))+'</td></tr>';}).join('')+
    '</tbody></table></div></details>';
  return h+'</div>';
}

// FR's check of the line budgets above against the grant's own MoU or grant document
// (budget_utilisation.setGrantBudgetCheck). Where there is no document the pulled figures stand,
// and FR says so. A verdict goes stale ("changed") when the Budget app's lines move.
function _gbCheckHtml(c,id,g){
  if(!c)return '';
  var st=c.state,doc=g.mou_link||g.budget_link;
  var who=c.by?esc(String(c.by).split('@')[0])+', '+esc(String(c.at||'').slice(0,10)):'';
  var tone=(st==='matches')?'bg-emerald-50 border-emerald-200 text-emerald-900':(st==='differs'||st==='changed')?'bg-amber-50 border-amber-200 text-amber-900':'bg-zinc-50 border-zinc-200 text-zinc-700';
  var msg=st==='unchecked'?'<b>Not yet checked by FR.</b> These line budgets are pulled from the Budget app; check them against the grant\u2019s MoU or grant document.'
    :st==='changed'?'<b>Changed since the FR check.</b> '+esc(c.label)+' ('+who+', at '+esc(money(c.checked_total,'INR'))+'); the Budget app now holds '+esc(money(c.total,'INR'))+'. Check again.'
    :'<b>'+(st==='matches'?'\u2713 ':'')+esc(c.label)+'</b> \u00b7 '+who+(c.note?' \u00b7 '+esc(c.note):'')+(st==='no_document'?' \u00b7 the pulled figures stand.':'');
  var link=doc?' <a href="'+esc(doc)+'" target="_blank" rel="noopener" class="text-teal-700 underline whitespace-nowrap">Open the '+(g.mou_link?'MoU':'budget document')+'</a>':' <span class="text-zinc-500">No MoU or budget document is linked to this grant.</span>';
  var btn=function(v,t){return '<button type="button" class="btn-ghost text-xs px-2 py-1 rounded border border-zinc-300 bg-white" onclick="_gbCheck(this,\''+v+'\')">'+t+'</button>';};
  var acts=_canEdit()?'<div class="mt-2 flex flex-wrap gap-2 items-center">'+btn('matches','Matches the document')+btn('differs','Differs\u2026')+btn('no_document','No document')+
    (st!=='unchecked'?btn('','Clear'):'')+'</div><div data-gbnote class="hidden mt-2 flex gap-2"><input type="text" class="flex-1 text-sm border border-zinc-300 rounded px-2 py-1" placeholder="What differs? e.g. MoU has Travel at \u20b94.0L, the app \u20b95.3L">'+
    '<button type="button" class="text-xs px-2 py-1 rounded bg-teal-700 text-white" onclick="_gbCheck(this,\'differs\')">Save</button></div>':'';
  return '<div data-gbcheck="'+esc(id)+'" class="mt-3 text-sm rounded-lg border px-3 py-2 '+tone+'">'+msg+link+acts+'</div>';
}
function _gbCheck(el,v){
  var box=el.closest('[data-gbcheck]'),gid=box.getAttribute('data-gbcheck'),note='';
  if(v==='differs'){var f=box.querySelector('[data-gbnote]');
    if(f.classList.contains('hidden')){f.classList.remove('hidden');f.querySelector('input').focus();return;}
    note=f.querySelector('input').value.trim();if(!note){_toast('Say what differs from the document',true);return;}}
  run('setGrantBudgetCheck',[gid,v,note],function(){_toast(v?'FR check saved':'FR check cleared',false,true);renderGrant(gid);});
}
