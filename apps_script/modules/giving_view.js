// Giving page (#dash) view: the organisation rows, the Attention cell, the ▸ drawer and the
// Individuals section. renderDash (giving_load.js) fetches; this draws.
//
// Reworked Nov 2026 (gs://avantifellows-avanti-crm/local-state/repo-scrub-2026-12/docs/GIVING-REVIEW-2026-11.md). Rows had grown to ~200 px because three
// columns (Health, Why, Flags) restated the same compliance.flags() output and a fourth copy
// sat in the drawer. Now each row answers "how much, and does it need me?" in one line:
//   - one Attention cell = worst-health dot + the most severe flag + "+N" + open needs;
//   - a column set per tab (Pipeline shows Ask / Likelihood / Decision, not empty health);
//   - the drawer is the one place for detail: every flag, the paperwork sentence and the
//     "From the channel" AI read, each labelled.
// Open needs land after the rows (getNeedsCounts is slow), so they go in a fixed-width slot
// that _dshPatchNeeds fills in place: the page no longer jumps or closes an open drawer.

var _SEV_CLS={red:'pillerr',amber:'pillwarn',info:'pillmut'};
var _HEALTH_RANK={red:3,amber:2,ok:1,'':0};
var _SEV_TXT={red:'text-rose-700',amber:'text-amber-700',info:'text-zinc-500'};
// The four filters a fundraiser actually slices by stay visible; the rest sit behind "More".
var _DSH_MAIN_F={fr_poc:1,status:1,grant_type:1,cost_centre:1};

// Worst health across the row's grants. '' = no rating applies (nothing committed on the row).
function _worstHealth(grants){var w='';(grants||[]).forEach(function(g){var h=g.health||'';if(_HEALTH_RANK[h]>_HEALTH_RANK[w])w=h;});return w;}
// A concern is an AI read of the donor's channel, never a CRM fact, so it says so.
function _flagText(f){return (f.family==='concern'?'Donor: ':'')+(f.label||'');}
// Each distinct flag across a row's grants once, with the grants it applies to, most severe
// first. Red + amber only unless showInfo (the drawer shows info flags too).
function _rowFlags(grants,showInfo){
  var by={};(grants||[]).forEach(function(g){(g.flags||[]).forEach(function(f){
    var k=f.family+'|'+f.severity+'|'+f.label;var e=(by[k]=by[k]||{f:f,codes:[]});
    // A concern is ACCOUNT-level (concerns.py) and rides on every committed grant of the
    // account; count it once, not "×N" as if each grant had its own.
    if(f.family!=='concern'||!e.codes.length)e.codes.push(g.grant_code||g.grant_id||'?');});});
  return Object.keys(by).map(function(k){return by[k];})
    .filter(function(e){return showInfo||e.f.rank>=2;})
    .sort(function(a,b){return b.f.rank-a.f.rank;});}
function _healthDot(h){
  var c={red:'bg-rose-500',amber:'bg-amber-500',ok:'bg-emerald-500'}[h]||'bg-zinc-200';
  var t={red:'Red: a report is overdue, the donor’s channel shows a serious concern, or problems in two areas at once',
         amber:'Amber: one area needs attention',ok:'OK: nothing outstanding'}[h]||'Nothing committed, so nothing is owed yet';
  return '<span class="inline-block w-2 h-2 rounded-full shrink-0 '+c+'" title="'+esc(t)+'"></span>';}
function _needsText(n){return n?(n+' need'+(n===1?'':'s')):'';}
// Fixed-width slot, filled when getNeedsCounts lands (see _dshPatchNeeds).
function _needsSlot(aid,n){
  return '<span class="gneeds inline-block text-right text-xs text-zinc-500 whitespace-nowrap" style="min-width:4.5rem" data-aid="'+esc(aid||'')+
    '" title="Open needs on this account (tasks and follow-ups) — open the account to work them">'+esc(_needsText(n))+'</span>';}
function _dshPatchNeeds(c){
  [].forEach.call(document.querySelectorAll('#view .gneeds[data-aid]'),function(el){
    el.textContent=_needsText((c||{})[el.getAttribute('data-aid')]||0);});}
// The worst-rated grant's sentence (compliance.why), for hover.
function _rowWhy(grants){
  var r=(grants||[]).filter(function(g){return g.why;})
    .sort(function(a,b){return (_HEALTH_RANK[b.health]||0)-(_HEALTH_RANK[a.health]||0);});
  return r.length?r[0].why:'';}
// One line: dot · most severe flag · +N · needs. Full list + why on hover, detail in the drawer.
function _attnCell(grants,n,aid){
  var h=_worstHealth(grants),items=_rowFlags(grants,false),top=items[0],more=items.length-1;
  var tip=items.map(function(e){return _flagText(e.f)+(e.codes.length>1?' ×'+e.codes.length:'');}).join('\n');
  var why=_rowWhy(grants);if(why)tip+=(tip?'\n\n':'')+why;
  var main=!h?'<span class="text-zinc-300">—</span>':
    _healthDot(h)+(top?'<span class="truncate text-zinc-800">'+esc(_flagText(top.f))+'</span>'+
      (more>0?'<span class="text-zinc-400 shrink-0">+'+more+'</span>':''):'<span class="text-zinc-400">Nothing outstanding</span>');
  return '<div class="flex items-center gap-3 text-xs"'+(tip?' title="'+esc(tip)+'"':'')+'>'+
    '<div class="flex items-center gap-1.5 min-w-0 flex-1" style="max-width:13rem">'+main+'</div>'+_needsSlot(aid,n)+'</div>';}
// Drawer: every flag on a grant, one per line, coloured by severity.
function _issuesCell(g){
  var items=_rowFlags([g],true);
  if(!items.length)return g.health?'<span class="text-xs text-zinc-400">Nothing outstanding</span>':'<span class="text-zinc-300">—</span>';
  return '<div class="flex flex-col gap-0.5">'+items.map(function(e){
    return '<div class="text-xs leading-snug '+(_SEV_TXT[e.f.severity]||'text-zinc-600')+'" title="'+esc(e.f.detail||'')+'">'+esc(_flagText(e.f))+'</div>';}).join('')+'</div>';}
// compliance.why() joins the paperwork sentence and the channel read; the drawer shows them
// apart so an AI read is never mistaken for a CRM fact.
function _whyBlock(g){
  var w=g.why||'';if(!w)return '';
  var i=w.indexOf('From the channel: '),paper=(i<0?w:w.slice(0,i)).trim(),said=i<0?'':w.slice(i+18).trim();
  return '<div class="text-xs leading-snug mb-1.5"><span class="font-medium text-zinc-800">'+esc(g.grant_name||g.grant_code||'Grant')+'</span>'+
    (paper?'<span class="text-zinc-700"> — '+esc(paper)+'</span>':'')+
    (said?'<div class="mt-0.5 text-zinc-600"><span class="text-[10px] uppercase tracking-wide text-zinc-400 mr-1">From the channel (AI read)</span>'+esc(said)+'</div>':'')+'</div>';}

// Freshness of the Budget-app numbers behind the Budget flags (budget_api.feed_status).
// Two ages on purpose: "No budget" rides the live pull; the mismatch flags compare against
// the Committed amounts, which no endpoint serves yet, so ↻ cannot move those.
function _budgetFeedLine(st){
  if(!st||(window.CUR_DSH_BACK||0))return '';
  var live=st.live_at?_projAge(st.live_at):'';
  var stale=st.live_at&&(Date.parse(st.live_at)||0)<(Date.now()-36*3600000);
  var h='<span id="gbfeed" class="text-xs text-zinc-500 inline-flex items-center gap-1 flex-wrap">Budget app: '+
    (live?'<span class="'+(stale?'text-amber-700':'')+'">'+(stale?'⚠ ':'')+'live pull '+esc(live)+'</span>':'<span class="text-amber-700">no live pull yet</span>')+
    (st.committed_at?' · <span title="Budget mismatch and Under-allocated compare against these. The Budget app has no endpoint for them yet, so they change only when someone re-exports them — ↻ does not refresh them.">committed amounts from a hand export, '+esc(_projAge(st.committed_at))+'</span>':'');
  if(_canEdit()&&st.live_available)h+=' <button onclick="_refreshBudgetFeeds(this)" class="ml-1 px-2 py-0.5 rounded-md border border-teal-600 text-teal-700 font-medium hover:bg-teal-50" title="Pull the Budget app now (also runs every night and after every deploy)">↻ Refresh</button>';
  return h+'</span>';}
function _refreshBudgetFeeds(btn){
  if(btn){btn.disabled=true;btn.textContent='Refreshing…';}
  run('refreshBudgetFeeds',[],function(d){
    var n=Object.keys((d&&d.refreshed)||{}).length;
    if(n===3)_toast('Budget app pulled live — flags recomputed');
    else if(n)_toast('Partial pull — only '+Object.keys(d.refreshed).join(', ')+' answered; the rest are unchanged',true);
    else _toast('Budget app did not answer — the previous numbers are unchanged',true);
    renderDash(true);});}

function _dshMore(){window.CUR_DSH_MORE=!window.CUR_DSH_MORE;renderDash();}
function _dshSelMode(){window.CUR_GSEL=!window.CUR_GSEL;renderDash();}
function _dshLapsed(){window.CUR_DSH_LAPSED=!window.CUR_DSH_LAPSED;renderDash();}
// Renewal asks whose donor last gave more than this many years before the viewed year are
// "lapsed": hidden (and out of the Pipeline total) unless shown with the toggle.
var _DSH_LAPSE_YEARS=3;
function _dshLapseCut(back){var d=new Date();d.setFullYear(d.getFullYear()-_DSH_LAPSE_YEARS-(back||0));return d.toISOString().slice(0,10);}
// A lapsed renewal: an open target ask, no open grant, last gift before the cut. A donor who
// never gave (a first ask) is not lapsed.
function _indLapsed(i,cut){return !((i.grant_open||0)>0)&&!!i.last_date&&i.last_date<cut;}
// Two-digit year number for a `fyNN_amount` column, in the entity's own booking year.
function _dshYearNum(ent,back){var l=_fyLabel(ent,back);return ent==='AF USA'?(parseInt(l,10)%100):parseInt(l.slice(2),10);}
// The ▸ drawer's year columns for a viewed `back`: periods back+2 … back-1 (two before, the
// viewed year, one after). Each is {entity: fyNN number} in that entity's own book, so AF India
// FY27 and AF USA CY26 are one column. Columns before FY21/CY21 (no data) are dropped.
function _dshPeriodCols(ents,back){var out=[];for(var b=back+2;b>=back-1;b--){var c={},ok=true;
  ents.forEach(function(e){c[e]=_dshYearNum(e,b);if(c[e]<21)ok=false;});if(ok)out.push(c);}return out;}
// Utilised % for a Giving row (grant_mou_utilised.view puts utilised_pct / _base / _year on each
// grant). A multi-grant row sums the grants that have a figure: Σ utilised ÷ Σ their bases.
function _utilCell(grants,cur){var u=0,b=0,tip=[];
  (grants||[]).forEach(function(g){if(g.utilised_pct===''||g.utilised_pct==null)return;u+=gnum(g.utilised_amount);b+=gnum(g.utilised_base);
    tip.push((grants.length>1?(g.grant_code||g.grant_name)+': ':'')+money(gnum(g.utilised_amount),cur)+' of '+money(gnum(g.utilised_base),cur)+' ('+_yLabel(window.CUR_ENT,g.utilised_year)+') as of '+g.utilised_as_of);});
  if(!b)return _dash();
  return '<span title="'+esc(tip.join('\n'))+'">'+Math.round(100*u/b)+'%'+(tip.length<grants.length?'<span class="text-zinc-400 text-[11px]"> '+tip.length+'/'+grants.length+'</span>':'')+'</span>';}
function _dshTh(label,tip,cls){return '<th'+(cls?' class="'+cls+'"':'')+(tip?' title="'+esc(tip)+'"':'')+'>'+label+'</th>';}
function _dash(){return '<span class="text-zinc-300">—</span>';}

function _dashView(d){
  d=d||{};var pipe=d.pipeline||{};var counts=d.counts||{};
  window._gsel={};window._gbulkStage='';  // grant bulk-select state, fresh each render
  var ent=pipe[CUR_ENT]?CUR_ENT:Object.keys(pipe)[0]||'AF India'; CUR_ENT=ent;
  var entData=pipe[ent]||{Sent:0,Renewal:0,Final:0,Approved:0,Signed:0,grants:[],individuals:[],currency:'INR'};
  var cur=entData.currency||(ent==='AF USA'?'USD':'INR');
  var _back=window.CUR_DSH_BACK||0, yl=_fyLabel(ent,_back);
  // Funnel lanes come from the server's grant_funnel (_gfBucket): Pipeline = Sent + Renewal due +
  // Final stages of approval (+ any status Lists maps to pipeline); Committed = Approved + Signed
  // grants + individual donations. Individual-type grants roll up to the Individuals section;
  // Rejected drops off. gAny keeps individual-account grants too, because the CSV carries both.
  var gAny=(entData.grants||[]);
  var _noInd=function(g){return g.type!=='Individual';};
  var gAll=gAny.filter(_noInd);
  var _isPipe=function(s){return _gfBucket(s)==='pipeline';};
  // An ended grant counts as committed only when it carried an amount in the viewed year.
  var _ENDED=function(s){s=(s||'').toLowerCase();return s==='grant complete / ended'||s==='closed';};  // 'closed' = pre-rename spelling
  var _isCmt=function(s){return _gfBucket(s)==='committed'||_ENDED(s);};
  // Cultivation = early chases before a proposal is out (incl. blank Qualified-lead asks).
  var _isCult=function(s){return _gfBucket(s)==='cultivation';};
  var aPipe=gAny.filter(function(g){return _isPipe(g.status);});
  var aCmt=gAny.filter(function(g){return _isCmt(g.status)&&(!_ENDED(g.status)||(g.amount||0)>0);});
  var aCult=gAny.filter(function(g){return _isCult(g.status);});
  var gPipe=aPipe.filter(_noInd), gCmt=aCmt.filter(_noInd), gCult=aCult.filter(_noInd);
  // Headline totals before the needs/search filters, so they include realized/ended grants.
  var gPipeTotal=gPipe.reduce(function(s,g){return s+(g.amount||0);},0);
  var gCmtTotal=gCmt.reduce(function(s,g){return s+(g.amount||0);},0);
  // Needs / search / filter narrowing, written ONCE for the tables and the export alike.
  var _gq=function(g){return ((g.account||'')+' '+(g.grant_name||'')+' '+(g.status||'')+' '+(g.grant_code||'')+' '+(g.fr_poc||'')+' '+_who(g.fr_poc)+' '+(g.cost_centre||'')).toLowerCase().indexOf(CUR_DSH_Q)>=0;};
  var _dshNarrow=function(list){
    if(CUR_NEEDS)list=list.filter(function(g){return (counts[g.account_id]||0)>0;});
    if(CUR_DSH_Q)list=list.filter(_gq);
    if(_dshActive().length)list=list.filter(_dshMatch);
    return list;};
  gPipe=_dshNarrow(gPipe);gCmt=_dshNarrow(gCmt);gCult=_dshNarrow(gCult);
  aPipe=_dshNarrow(aPipe);aCmt=_dshNarrow(aCmt);aCult=_dshNarrow(aCult);
  gPipe.sort(function(a,b){return (b.amount||0)-(a.amount||0);});
  gCmt.sort(function(a,b){return (b.amount||0)-(a.amount||0);});
  gCult.sort(function(a,b){return ((b.amount||0)-(a.amount||0))||(a.account||'').localeCompare(b.account||'');});
  var gPipeGrp=_grpByAcct(gPipe), gCmtGrp=_grpByAcct(gCmt), gCultGrp=_grpByAcct(gCult);
  // Renewal due (an existing donor's next grant, still to initiate) is its own phase on the server
  // (getPipeline 'Renewal'); count its orgs on the Pipeline tile so next year's renewals show.
  var nRenDue=_nAccts(_grpByAcct(gPipe.filter(function(g){return String(g.status||'').toLowerCase()==='renewal due';})));
  // The CSV exports exactly these rows (see _exportGivingCsv): the server cannot re-derive
  // Cultivation or the ended half of Committed, so the ids are stashed from here.
  window._dshExportIds={cultivation:_gids(aCult),pipeline:_gids(aPipe),committed:_gids(aCmt)};
  // Individuals: COMMITTED = gave inside the viewed window; PIPELINE = their target ask is due.
  var _indFilt=function(arr){
    // These rows carry only the `any:true` fields; any OTHER active filter empties the list.
    if(_dshActive().some(function(x){return !_DSH_ANYROW[x.f];}))return [];
    _dshActive().forEach(function(x){arr=arr.filter(function(i){return _dshSel(x.f).indexOf(String(i[x.f]||''))>=0;});});
    if(CUR_NEEDS)arr=arr.filter(function(i){return (counts[i.account_id]||0)>0;});
    if(CUR_DSH_Q)arr=arr.filter(function(i){return ((i.account_name||'')+' '+(i.fr_poc||'')+' '+_who(i.fr_poc)+' '+(i.location||'')).toLowerCase().indexOf(CUR_DSH_Q)>=0;});
    if(window.CUR_DSH_LOC)arr=arr.filter(function(i){return (i.loc_key||'')===window.CUR_DSH_LOC;});
    return arr.slice();};
  // An individual's own GRANT is the commitment; their gifts are payment against it and their
  // target ask is superseded by it. Grant money wins per donor; neither is added to the other.
  var _indCmtVal=function(i){return (i.grant_cur||0)>0?i.grant_cur:(i.cur_fy||0);};
  var _indPipeVal=function(i){return (i.grant_open||0)>0?i.grant_open:(i.target_amount||0);};
  var indCmtAll=(entData.individuals||[]).filter(function(i){return _indCmtVal(i)>0;});
  var lapCut=_dshLapseCut(_back);
  var indDue=(entData.individuals||[]).filter(function(i){return (i.grant_open||0)>0||!!i.ask_due;});
  var nLapsed=indDue.filter(function(i){return _indLapsed(i,lapCut);}).length;
  // Lapsed asks leave the list AND the Pipeline tile together, so the two always agree.
  var indPipeAll=window.CUR_DSH_LAPSED?indDue:indDue.filter(function(i){return !_indLapsed(i,lapCut);});
  var indCmt=_indFilt(indCmtAll), indPipe=_indFilt(indPipeAll);
  var indCmtTotal=indCmtAll.reduce(function(s,i){return s+_indCmtVal(i);},0);
  var indPipeTotal=indPipeAll.reduce(function(s,i){return s+_indPipeVal(i);},0);
  // Open individual GRANTS are weighted server-side; only the target-ask half is weighted here.
  var indPipeAskTotal=indPipeAll.reduce(function(s,i){return s+((i.grant_open||0)>0?0:(i.target_amount||0));},0);
  // Institutional gifts with no grant that landed this year count in Committed (no double
  // count: these accounts hold no grant in this entity).
  var instCmtAll=(entData.institutions||[]).filter(function(i){return (i.cur_fy||0)>0;});
  var instCmt=_indFilt(instCmtAll);
  var instCmtTotal=instCmtAll.reduce(function(s,i){return s+(i.cur_fy||0);},0);
  var pipeTotal=gPipeTotal+indPipeTotal;
  var cmtTotal=gCmtTotal+indCmtTotal+instCmtTotal;
  // Weighted pipeline: grants weighted server-side; individual renewals at ~80%.
  var pipeWeighted=(entData.weighted||0)+indPipeAskTotal*0.8;

  // ── Header: entity + year, then the three tiles ──
  // -1 = NEXT year (FY28 for AF India, 2027 for AF USA): gifts already committed for next year.
  // It shows only grants with money booked in that year (giving_export.NEXT on the server).
  var yearOpts='';for(var _b=-1;_b<6;_b++){yearOpts+='<option value="'+_b+'"'+(_b===_back?' selected':'')+'>'+esc(_fyLabel(ent,_b))+(_b===0?' (current)':_b<0?' (next year)':'')+'</option>';}
  var h='<div class="mb-4 flex items-end justify-between gap-4 flex-wrap">'+
    '<div><div class="text-xs uppercase tracking-wider text-zinc-500 font-semibold mb-1">Giving'+(_back>0?' · historical':_back<0?' · next year':'')+'</div><h1 class="text-2xl font-semibold">'+esc(ent)+'</h1></div>'+
    '<div class="flex items-center gap-2">'+
    '<select onchange="_dshSetBack(this.value)" title="Year" class="px-3 py-1.5 rounded-lg border border-zinc-200 text-sm bg-white">'+yearOpts+'</select>'+
    '<div class="flex gap-1 bg-white border border-zinc-200 rounded-lg p-0.5">'+
      Object.keys(pipe).map(function(e){var on=e===ent;return '<button onclick="_dshSetEnt(\''+e+'\')" class="px-3 py-1.5 text-sm font-medium rounded-md '+(on?'bg-teal-700 text-white':'text-zinc-600 hover:bg-zinc-100')+'">'+esc(e)+'</button>';}).join('')+
    '</div></div></div>';
  function subBtn(k,label,big,sub){var on=CUR_DTAB===k;return '<button onclick="_dshSetTab(\''+k+'\')" class="flex-1 px-4 py-2.5 text-left rounded-lg '+(on?'bg-teal-700 text-white':'bg-white border border-zinc-200 hover:bg-zinc-50')+'"><div class="text-xs uppercase tracking-wider font-semibold '+(on?'opacity-80':'text-zinc-500')+'">'+label+'</div><div class="num text-xl font-semibold mt-0.5">'+esc(big)+'</div>'+(sub?'<div class="text-xs mt-0.5 '+(on?'opacity-75':'text-zinc-500')+'">'+esc(sub)+'</div>':'')+'</button>';}
  h+='<div class="grid grid-cols-1 sm:grid-cols-3 gap-3 mb-4">'+
    subBtn('cultivation','Cultivation', gCultGrp.length+(gCultGrp.length===1?' chase':' chases'), 'being worked, before a proposal')+
    subBtn('pipeline','Pipeline', money(pipeWeighted,cur)+' weighted', 'raw '+money(pipeTotal,cur)+' · '+_nAccts(gPipeGrp)+' orgs'+(nRenDue?' ('+nRenDue+' renewal due)':'')+' · '+indPipe.length+' renewal'+(indPipe.length===1?'':'s'))+
    subBtn('committed','Committed', money(cmtTotal,cur), (_nAccts(gCmtGrp)+instCmt.length)+' orgs · '+indCmt.length+' people')+
    '</div>';

  // ── Toolbar: search · four pills · More · Needs · Select · CSV ···· chips ──
  var dshSearch='<input id="dshq" value="'+esc(CUR_DSH_Q)+'" oninput="clearTimeout(window._dshqT);window._dshqT=setTimeout(function(){_dshSetQ(document.getElementById(\'dshq\').value);},250);" placeholder="Search account / grant / POC / code…" class="flex-1 min-w-[180px] max-w-[280px] px-3 py-2 rounded-lg border border-zinc-200 text-sm">';
  // Options come from the rows actually in this entity, so a field nobody fills has no pill.
  var _anyRows=(entData.individuals||[]).concat(entData.institutions||[]);
  var _fOpts=function(x){var o={};
    gAll.concat(_DSH_ANYROW[x.f]?_anyRows:[]).forEach(function(g){if(!g[x.f])return;
      if(_DSH_LIST[x.f])_dshTokens(g[x.f]).forEach(function(t){o[t]=1;});else o[g[x.f]]=1;});
    _dshSel(x.f).forEach(function(v){o[v]=1;});
    return Object.keys(o).sort();};
  // The shared pill widget reads its field defs off window._lvF_dsh and calls _lvFilt_dsh.
  window._lvF_dsh=_DSH_GFIELDS.map(function(x){
    return {id:x.f, label:x.label, _opts:_fOpts(x).map(function(v){return {value:v,label:x.who?_who(v):v};})};});
  var fLive=window._lvF_dsh.filter(function(f){return f._opts.length;});
  var mainPills=fLive.filter(function(f){return _DSH_MAIN_F[f.id];}).map(function(f){return _lvPill('dsh',f);}).join('');
  var moreF=fLive.filter(function(f){return !_DSH_MAIN_F[f.id];});
  var moreOn=moreF.filter(function(f){return _dshSel(f.id).length;}).length;
  var btn=function(on,click,label,tip){return '<button onclick="'+click+'" title="'+esc(tip)+'" class="px-3 py-2 rounded-lg border text-sm '+(on?'border-teal-300 text-teal-800 bg-teal-50 hover:bg-teal-100':'border-zinc-200 text-zinc-700 hover:bg-zinc-50')+'">'+label+'</button>';};
  var moreBtn=moreF.length?btn(window.CUR_DSH_MORE||moreOn,'_dshMore()','More filters'+(moreOn?' · '+moreOn:'')+' '+(window.CUR_DSH_MORE?'▴':'▾'),'Ops POC, FC/NFC, likelihood, reporting frequency and the other grant fields'):'';
  var needsBtn=btn(CUR_NEEDS,'_dshNeeds()','Has open needs','Only accounts with open needs (tasks, follow-ups)');
  var selBtn=_canEdit()?btn(window.CUR_GSEL,'_dshSelMode()',window.CUR_GSEL?'Done selecting':'Select','Tick grants to move them to a stage in one go'):'';
  var dshChips=tbChips([CUR_NEEDS?{label:'Has open needs',onClear:'_dshNeeds()'}:null].concat(
    _dshActive().reduce(function(acc,x){return acc.concat(_dshSel(x.f).map(function(v){
      return {label:(_DSH_FLABEL[x.f]||x.f)+' · '+(x.who?_who(v):v),
              onClear:"_lvMsToggle('dsh','"+x.f+"',"+aesc(JSON.stringify(v))+",false)"};}));},[]))   // aesc: lives in onclick="…"
    .filter(Boolean),'_dshClearAll()');
  var dshExport='<button onclick="_exportGivingCsv(this)" title="Export the grants in THIS view — the tab, search and filters you have on — with funder, status, budgeted, funds available per year, FC/NFC and cost centres" class="px-3 py-2 rounded-lg border border-zinc-200 text-sm hover:bg-zinc-50">⤓ CSV</button>';
  h+=tbRow(dshSearch+mainPills+moreBtn+needsBtn+selBtn+dshExport, dshChips);
  if(window.CUR_DSH_MORE&&moreF.length)h+='<div class="-mt-2 mb-4 px-3 flex items-center gap-2 flex-wrap">'+moreF.map(function(f){return _lvPill('dsh',f);}).join('')+'</div>';

  var isPipe=CUR_DTAB==='pipeline', isCult=CUR_DTAB==='cultivation', isCmt=!isPipe&&!isCult;
  var gs=isCult?gCultGrp:(isPipe?gPipeGrp:gCmtGrp), curInd=isCult?[]:(isPipe?indPipe:indCmt);
  h+='<div id="gbulk"></div>';
  // ── One status line: health counts (non-zero only), overdue reports, budget feed ──
  if(isCmt){
    var hTot=gs.reduce(function(a,grp){var w=_worstHealth(grp.grants);if(w)a[w]++;
      grp.grants.forEach(function(g){(g.flags||[]).forEach(function(f){if(f.family==='reporting'&&/overdue/.test(f.label))a.overdue++;});});
      return a;},{red:0,amber:0,ok:0,overdue:0});
    var part=[];
    if(hTot.red||hTot.amber)part.push('<b>'+(hTot.red+hTot.amber)+'</b> need attention'+(hTot.red?' <span class="inline-flex items-center gap-1 ml-1">'+_healthDot('red')+hTot.red+'</span>':'')+(hTot.amber?' <span class="inline-flex items-center gap-1 ml-1">'+_healthDot('amber')+hTot.amber+'</span>':''));
    if(hTot.overdue)part.push('<b>'+hTot.overdue+'</b> report'+(hTot.overdue===1?'':'s')+' overdue');
    if(hTot.red||hTot.amber||hTot.ok)part.push('<a class="text-teal-700 hover:underline cursor-pointer" onclick="go(\'agreements\')">Fix paperwork on Agreements →</a>');
    var feed=_budgetFeedLine(d.budget_feed);
    if(part.length||feed)h+='<div class="mb-3 px-1 flex items-center gap-x-3 gap-y-1 flex-wrap text-sm text-zinc-600">'+part.join('<span class="text-zinc-300">·</span>')+'<div class="flex-1"></div>'+feed+'</div>';
  }
  // ── Organisations | Individuals: the two lists on this tab, named up front. Individuals sits
  // below every organisation, collapsed, and people couldn't find it (the AF USA lead, 4 Dec 2026).
  if(!isCult&&curInd.length)
    h+='<div class="mb-2 px-1 flex items-center gap-3 text-sm"><span class="font-semibold text-zinc-700">Organisations</span>'+
       '<button onclick="_dshJumpInd()" class="px-3 py-1 rounded-full border border-teal-300 bg-teal-50 text-teal-800 text-sm hover:bg-teal-100" title="Individual donors are listed below the organisations">Individuals · '+curInd.length+' ↓</button></div>';
  // ── Organisations table: one row per account, a column set per tab ──
  var sel=!!window.CUR_GSEL;
  var cols=isCult?['Account','POC','Stage','Funder type','Needs']:
    isPipe?['Account','POC','Grant','Stage',yl+' ask','Likelihood','Decision','Needs']:
           ['Account','POC','Grant','Status',yl+' funds','Utilised','Attention'];
  var nCol=cols.length+1+(sel?1:0);
  var TIP={'Attention':'The worst issue on the row and how many more there are, then the account’s open needs. Issues are paperwork that is missing or late (CRM, Budget app) plus concerns read by AI from the donor’s channel, marked “Donor:”. Hover for the full list; expand ▸ for the detail per grant.',
           'Funder type':'CSR / Individual / Foundation / Award. Set on the grant; a blank grant inherits its account’s type.',
           'Decision':'The earliest decision date across the row’s grants'};
  TIP[yl+' funds']='Funds available = budgeted + carry forward. Hover a number for the split.';
  TIP[yl+' ask']='What the open proposal asks for in '+yl;
  TIP['Utilised']='Spent so far, as a share of the funds available in the year of its as-of date. Set on the grant page. Hover for the amount and date.';
  var RIGHT={'Needs':1,'Utilised':1};RIGHT[yl+' funds']=1;RIGHT[yl+' ask']=1;
  h+='<div class="card ring-soft mb-4 overflow-hidden"><div class="overflow-x-auto scroll-thin"><table class="modern"><thead><tr>'+
    (sel?'<th style="width:26px;"></th>':'')+'<th style="width:18px;"></th>'+
    cols.map(function(c){return _dshTh(esc(c),TIP[c]||'',RIGHT[c]?'text-right':'');}).join('')+'</tr></thead><tbody>';
  gs.forEach(function(grp,idx){var g0=grp.grants[0]||{};var multi=grp.grants.length>1;var n=counts[grp.account_id]||0;var rid='gr_'+idx;
    var gids=grp.grants.map(function(g){return g.grant_id;}).filter(Boolean).join(',');
    // Names stay on one line (full name on hover): a long grant or account name wrapping onto
    // five lines was what kept rows tall after the flag columns went.
    var acct='<td class="font-medium" data-label="Account" style="min-width:10rem;max-width:14rem"><div class="truncate" title="'+esc(grp.account||'')+'">'+(grp.account_id?'<a class="text-teal-700 hover:underline cursor-pointer" onclick="event.stopPropagation();go(\'donor\',\''+esc(grp.account_id)+'\')">'+esc(grp.account||'')+'</a>':esc(grp.account||''))+'</div>'+
      ((!isCult&&(grp.grant_type||grp.fc_nfc))?'<div class="text-[11px] text-zinc-400 font-normal">'+esc([grp.grant_type,grp.fc_nfc].filter(Boolean).join(' · '))+'</div>':'')+'</td>';
    var poc='<td class="text-zinc-500 whitespace-nowrap" data-label="POC">'+(grp.fr_poc?esc(_who(grp.fr_poc)):_dash())+'</td>';
    var grant='<td class="text-zinc-700" data-label="Grant" style="max-width:12rem">'+(multi?'<span class="text-zinc-500 whitespace-nowrap">'+grp.grants.length+' grants</span>':('<div class="truncate" title="'+esc(g0.grant_name||'')+'">'+esc(g0.grant_name||'')+'</div>'+_gcodeTag(g0.grant_code)))+'</td>';
    var stage='<td data-label="'+(isCmt?'Status':'Stage')+'" style="white-space:normal;max-width:8.5rem">'+(multi?_statusSummary(grp.grants):statusPill(g0.status,g0.grant_type))+'</td>';
    var amt=grp.amount?'<span'+(grp.carry?' title="'+esc(money(grp.budgeted,cur)+' budgeted + '+money(grp.carry,cur)+' carry forward')+'"':'')+'>'+esc(money(grp.amount,cur))+'</span>':_dash();
    var cells;
    if(isCult)cells=acct+poc+stage+'<td data-label="Funder type">'+_gtypeCell(grp.grant_type)+'</td>'+'<td class="text-right" data-label="Needs">'+_needsSlot(grp.account_id,n)+'</td>';
    else if(isPipe){
      var lk={};grp.grants.forEach(function(g){if(g.likelihood)lk[g.likelihood]=1;});
      var dd=grp.grants.map(function(g){return g.decision_date||'';}).filter(Boolean).sort()[0]||'';
      cells=acct+poc+grant+stage+'<td class="text-right num" data-label="Ask">'+amt+'</td>'+
        '<td class="text-zinc-600" data-label="Likelihood">'+(Object.keys(lk).length?esc(Object.keys(lk).join(' / ')):_dash())+'</td>'+
        '<td class="text-zinc-600 num whitespace-nowrap" data-label="Decision">'+(dd?esc(dd):_dash())+'</td>'+
        '<td class="text-right" data-label="Needs">'+_needsSlot(grp.account_id,n)+'</td>';}
    else cells=acct+poc+grant+stage+'<td class="text-right num whitespace-nowrap" data-label="Funds">'+amt+'</td>'+'<td class="text-right num whitespace-nowrap" data-label="Utilised">'+_utilCell(grp.grants,cur)+'</td>'+'<td data-label="Attention">'+_attnCell(grp.grants,n,grp.account_id)+'</td>';
    h+='<tr class="click" onclick="_dshExpand(\''+rid+'\',\''+esc(grp.account_id||'')+'\',event)">'+
       (sel?'<td onclick="event.stopPropagation()" style="width:26px;">'+(gids?'<input type="checkbox" title="'+(multi?'Select all '+grp.grants.length+' grants':'Select grant')+'" onchange="_gtoggleMany(\''+esc(gids)+'\',this.checked)">':'')+'</td>':'')+
       '<td style="width:18px;"><span id="ar_'+rid+'" class="text-zinc-400">▸</span></td>'+cells+'</tr>';
    h+='<tr id="br_'+rid+'" hidden><td></td><td colspan="'+(nCol-1)+'" id="bc_'+rid+'" style="background:#fafaf7;padding:.5rem .8rem;"></td></tr>';
  });
  if(!gs.length)h+='<tr><td colspan="'+nCol+'" class="text-center py-10 text-zinc-400 text-sm">Nothing here yet.</td></tr>';
  h+='</tbody></table></div></div>';
  // Organisations that GAVE with no grant record (e.g. a DAF gift): received money, Committed only.
  if(isCmt){
    var insts=(entData.institutions||[]).filter(function(i){
      if(!(i.cur_fy||0))return false;          // gave inside the picked year (`total` is lifetime)
      if(CUR_NEEDS&&!(counts[i.account_id]||0))return false;
      if(CUR_DSH_Q&&(((i.account_name||'')+' '+(i.fr_poc||'')+' '+_who(i.fr_poc)).toLowerCase().indexOf(CUR_DSH_Q)<0))return false;
      if(_dshActive().some(function(x){return !_DSH_ANYROW[x.f];}))return false;   // same rule as _indFilt
      if(_dshActive().some(function(x){return _dshSel(x.f).indexOf(String(i[x.f]||''))<0;}))return false;
      return true;});
    if(insts.length){
      var itot=insts.reduce(function(s,i){return s+(i.cur_fy||0);},0);
      var igifts=insts.reduce(function(s,i){return s+(i.cur_fy_count||0);},0);
      h+='<div class="card ring-soft overflow-hidden mt-4">'+
        '<div class="px-5 py-3 flex items-center justify-between border-b border-zinc-100 bg-zinc-50/40"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500">Organisations that gave — no grant record <span class="text-zinc-400 font-normal normal-case">· '+insts.length+' accounts · '+igifts+' gifts</span></div><div class="num font-semibold">'+esc(money(itot,cur))+'</div></div>'+
        '<div class="overflow-x-auto scroll-thin"><table class="modern"><thead><tr><th>Account</th><th title="Funder type, from the account type — these accounts hold no grant to carry one.">Type</th><th>POC</th><th class="text-right">Gifts</th><th>Last gift</th><th class="text-right">'+esc(entData.fy_prev_label||'Prior')+'</th><th class="text-right">'+esc(entData.fy_cur_label||'Current')+'</th><th class="text-right">Lifetime</th></tr></thead><tbody>';
      insts.forEach(function(i){var ic=i.currency||cur;
        h+='<tr class="click" onclick="go(\'donor\',\''+esc(i.account_id)+'\')">'+
          '<td class="font-medium"><a class="text-teal-700 hover:underline cursor-pointer">'+esc(i.account_name)+'</a></td>'+
          '<td>'+_gtypeCell(i.grant_type)+'</td><td class="text-zinc-500">'+esc(_who(i.fr_poc))+'</td>'+
          '<td class="text-right num text-zinc-700">'+(i.cur_fy_count||0)+'</td><td class="text-zinc-500 num">'+esc(i.last_date||'')+'</td>'+
          '<td class="text-right num" data-sort="'+_sortAmt(i.prev_fy,ic)+'">'+(i.prev_fy?esc(money(i.prev_fy,ic)):_dash())+'</td>'+
          '<td class="text-right num" data-sort="'+_sortAmt(i.cur_fy,ic)+'">'+(i.cur_fy?esc(money(i.cur_fy,ic)):_dash())+'</td>'+
          '<td class="text-right num font-medium" data-sort="'+_sortAmt(i.total,ic)+'">'+esc(money(i.total,ic))+'</td></tr>';});
      h+='</tbody></table></div></div>';
    }
    h+=_givingPendingPanel(entData.pending,cur);
  }
  // ── Individuals: collapsed by default, total in the header line ──
  // Rendered whenever this view has individuals OR a location filter is on, so the filter can
  // never hide the section (and its own dropdown) with no way back.
  var _curLoc=window.CUR_DSH_LOC||'';
  if(!isCult&&(curInd.length||_curLoc||(isPipe&&nLapsed))){
    var inds=curInd, io=window.CUR_IND_OPEN===true;
    var hdTot=inds.reduce(function(s,i){return s+(isPipe?_indPipeVal(i):_indCmtVal(i));},0);
    h+='<div id="dshIndSec" class="mt-5" style="scroll-margin-top:1rem"><button id="dshIndBtn" onclick="_dshToggleInd(this)" aria-expanded="'+io+'" class="card ring-soft w-full flex items-center gap-2 px-5 py-3 text-sm font-semibold text-zinc-700 hover:bg-zinc-50 mb-2">'+
       '<span class="ind-caret text-zinc-400">'+(io?'▾':'▸')+'</span>Individuals · '+inds.length+' '+(isPipe?('renewal'+(inds.length===1?'':'s')+' due'):('donor'+(inds.length===1?'':'s')))+
       '<span class="ind-act ml-2 px-2 py-0.5 rounded-full bg-teal-50 text-teal-800 text-xs font-medium">'+(io?'Hide':'Show')+'</span>'+
       '<span class="flex-1"></span><span class="num">'+esc(money(hdTot,cur))+'</span></button><div id="dshIndBody"'+(io?'':' hidden')+'>';
    var _locs={};(entData.individuals||[]).forEach(function(i){if(i.loc_key)_locs[i.loc_key]=1;});
    var _locList=Object.keys(_locs).sort();
    var lapsedLink=(isPipe&&nLapsed)?'<button onclick="_dshLapsed()" class="text-xs text-teal-700 hover:underline" title="Renewal asks whose donor last gave before '+esc(lapCut)+'">'+(window.CUR_DSH_LAPSED?'Hide':'Show')+' '+nLapsed+' lapsed (no gift in '+_DSH_LAPSE_YEARS+' years)</button>':'';
    if(_locList.length||lapsedLink)h+='<div class="mb-3 flex items-center gap-3 text-sm">'+(_locList.length?'<select onchange="window.CUR_DSH_LOC=this.value;renderDash();" class="px-3 py-2 rounded-lg border border-zinc-200 text-sm"><option value="">All locations</option>'+_locList.map(function(l){return '<option value="'+esc(l)+'"'+(l===_curLoc?' selected':'')+'>'+esc(l)+'</option>';}).join('')+'</select>':'')+lapsedLink+'</div>';
    if(!inds.length)h+='<div class="card ring-soft p-10 text-center text-zinc-400 text-sm">No '+(isPipe?'renewals due':'individual donors')+(CUR_DSH_Q||CUR_NEEDS||_curLoc?' match the filter':'')+'.</div>';
    else{
      var grantTag='<span class="ml-1 text-[10px] px-1 rounded bg-teal-50 text-teal-700" title="Grant money this donor holds — it supersedes their gifts and their target ask in every total on this page">grant</span>';
      h+='<div class="card ring-soft overflow-hidden"><div class="overflow-x-auto scroll-thin"><table class="modern"><thead><tr><th style="width:18px;"></th><th>Account</th><th>POC</th><th>Last gift</th>'+
        '<th class="text-right">'+esc(entData.fy_prev_label||'Prior')+'</th>'+
        (isPipe?'<th class="text-right" title="Their open grant if they hold one, else the target ask">Ask</th>':
          '<th class="text-right" title="Given this year, or their grant for the year when they hold one">'+esc(entData.fy_cur_label||'Current')+'</th><th class="text-right">Target ask</th>')+
        '</tr></thead><tbody>';
      inds.forEach(function(i,idx){var rid='in_'+idx,ic=i.currency||cur;
        var v=isPipe?_indPipeVal(i):_indCmtVal(i),viaGrant=isPipe?(i.grant_open||0)>0:(i.grant_cur||0)>0;
        h+='<tr class="click" onclick="_dshExpand(\''+rid+'\',\''+esc(i.account_id)+'\',event)">'+
          '<td style="width:18px;"><span id="ar_'+rid+'" class="text-zinc-400">▸</span></td>'+
          '<td class="font-medium" data-label="Account">'+(i.account_id?'<a class="text-teal-700 hover:underline cursor-pointer" onclick="event.stopPropagation();go(\'donor\',\''+esc(i.account_id)+'\')">'+esc(i.account_name)+'</a>':esc(i.account_name))+'</td>'+
          '<td class="text-zinc-500" data-label="POC">'+esc(_who(i.fr_poc))+'</td>'+
          '<td class="text-zinc-500 num" data-label="Last gift">'+(i.last_date?esc(i.last_date):_dash())+'</td>'+
          '<td class="text-right num" data-sort="'+_sortAmt(i.prev_fy,ic)+'">'+(i.prev_fy?esc(money(i.prev_fy,ic)):_dash())+'</td>'+
          '<td class="text-right num font-medium'+(isPipe?' text-teal-700':'')+'" data-sort="'+_sortAmt(v,ic)+'">'+(v?esc(money(v,ic))+(viaGrant?grantTag:''):_dash())+'</td>'+
          (isPipe?'':'<td class="text-right num text-zinc-500" data-sort="'+_sortAmt(i.target_amount,ic)+'">'+(i.target_amount?esc(money(i.target_amount,ic)):_dash())+'</td>')+'</tr>';
        h+='<tr id="br_'+rid+'" hidden><td></td><td colspan="'+(isPipe?5:6)+'" id="bc_'+rid+'" style="background:#fafaf7;padding:.5rem .8rem;"></td></tr>';});
      h+='</tbody></table></div></div>';
    }
    h+='</div></div>';
  }
  setView(h);
  // The pill panels are built empty; fill their checkbox lists now the DOM exists.
  (window._lvF_dsh||[]).forEach(function(f){if(document.getElementById('dsh_'+f.id+'_list'))_lvMsList('dsh',f.id,'');});
}
// Show/hide the Individuals section in place (no re-render, so expanded org rows survive);
// the choice is kept on window for the next render.
function _dshToggleInd(btn){
  var body=document.getElementById('dshIndBody');if(!body)return;
  var open=body.hasAttribute('hidden');
  if(open)body.removeAttribute('hidden');else body.setAttribute('hidden','');
  window.CUR_IND_OPEN=open;
  var c=btn.querySelector('.ind-caret');if(c)c.textContent=open?'▾':'▸';
  var a=btn.querySelector('.ind-act');if(a)a.textContent=open?'Hide':'Show';
  btn.setAttribute('aria-expanded',open);}
// The "Individuals ↓" pill above the organisations: open the section and scroll to it.
function _dshJumpInd(){
  var body=document.getElementById('dshIndBody'),btn=document.getElementById('dshIndBtn');
  if(body&&btn&&body.hasAttribute('hidden'))_dshToggleInd(btn);
  var sec=document.getElementById('dshIndSec');if(sec)sec.scrollIntoView({behavior:'smooth',block:'start'});}
// The ▸ drawer: the account's full grant history with every issue per grant, the reasons in
// words, and donations by year. Lazy-loads getDonations(aid), cached in window._dshCache.
function _dshExpand(rid,aid,ev){
  if(ev&&ev.stopPropagation)ev.stopPropagation();
  var b=document.getElementById('br_'+rid),a=document.getElementById('ar_'+rid),c=document.getElementById('bc_'+rid);
  if(!b)return;
  if(!b.hasAttribute('hidden')){b.setAttribute('hidden','');if(a)a.textContent='▸';return;}
  b.removeAttribute('hidden');if(a)a.textContent='▾';
  window._dshCache=window._dshCache||{};
  function render(p){
    // Only the viewed entity's grants: on AF India, a US donor's AF USA grants are the other book's
    // business (and its money is in the other currency). Switch the entity to see those.
    var ent=window.CUR_ENT||'AF India';
    var grants=((p&&p.grants)||[]).filter(function(g){return (g.entity||'AF India')===ent;}),byYear=(p&&p.by_year)||[],totals=(p&&p.totals_by_currency)||[];
    var amt=function(list){return list.map(function(t){return esc(money(t.amount,t.currency));}).join(' · ');};
    var s='<div class="flex items-center justify-between mb-2">'+
      (aid?'<a class="text-teal-700 hover:underline cursor-pointer text-sm font-medium" onclick="go(\'donor\',\''+aid+'\')">Open account →</a>':'<span class="text-zinc-400 text-sm">No linked account</span>')+
      '<div class="text-sm text-zinc-500">lifetime: <b class="num text-zinc-900">'+(amt(totals)||'—')+'</b></div></div>';
    if(grants.length){
      // Columns are PERIODS, not year numbers: the two years before the viewed one, the viewed
      // year, and the year after it (so FY28 shows while FY27 is current). Each grant reads its
      // own book's column for that period (_dshPeriodCols): AF India's FY27 sits beside AF USA's
      // CY26, the same pairing the page's year picker uses. One shared year number put a USA
      // grant's CY27 money under the FY27 column, a year off.
      var ents={};grants.forEach(function(g){ents[g.entity||'AF India']=1;});var ek=Object.keys(ents);
      var yrs=_dshPeriodCols(ek,window.CUR_DSH_BACK||0);
      var ylab=function(c){return ek.map(function(e){return _yLabel(e,c[e]);}).join(' / ');};
      s+='<div class="text-xs uppercase tracking-wider font-semibold text-zinc-500 mb-1">'+esc(ent)+' grants · every year <span class="font-normal normal-case text-zinc-400">(the row counts only this view)</span></div>'+
        '<table class="modern" style="margin:0 0 .5rem;"><thead><tr><th>Grant</th><th>Status</th><th style="min-width:14rem">Issues</th><th>POC</th>'+
        yrs.map(function(y){return '<th class="text-right">'+esc(ylab(y))+'</th>';}).join('')+'</tr></thead><tbody>';
      grants.forEach(function(g){var gc=g.currency||'';var open=g.grant_id?' class="click" title="Open grant" onclick="event.stopPropagation();go(\'grant\',\''+esc(g.grant_id)+'\')"':'';
        s+='<tr'+open+'><td class="font-medium" style="max-width:16rem;word-break:break-word">'+esc(g.grant_name||'')+(g.grant_id?' <span class="text-zinc-300">→</span>':'')+_gcodeTag(g.grant_code)+'</td>'+
          '<td>'+statusPill(g.status,g.grant_type)+'</td>'+
          '<td><div class="flex items-start gap-1.5">'+(g.health?'<span class="mt-1">'+_healthDot(g.health)+'</span>':'')+_issuesCell(g)+'</div></td>'+
          '<td class="text-zinc-500">'+(g.fr_poc?esc(_who(g.fr_poc)):_dash())+'</td>'+
          yrs.map(function(c){var n=gnum(g['fy'+c[g.entity||'AF India']+'_amount']);return '<td class="text-right num">'+(n?esc(money(n,gc)):'—')+'</td>';}).join('')+'</tr>';});
      s+='</tbody></table>';
      var whys=grants.map(_whyBlock).filter(Boolean);
      if(whys.length)s+='<div class="mb-3 px-1">'+whys.join('')+'</div>';
    }
    if(byYear.length){
      s+='<div class="text-xs uppercase tracking-wider font-semibold text-zinc-500 mb-1">Donations by year</div>'+
        '<table class="modern" style="margin:0;"><thead><tr><th>Year</th><th class="text-right">Amount</th></tr></thead><tbody>';
      byYear.forEach(function(y){s+='<tr><td>'+esc(y.year)+'</td><td class="text-right num font-medium">'+amt(y.currencies||[])+'</td></tr>';});
      s+='</tbody></table>';
    }
    if(!grants.length&&!byYear.length)s+='<div class="text-zinc-400 text-sm">No grant or donation history.</div>';
    c.innerHTML=s;
  }
  if(window._dshCache[aid]){render(window._dshCache[aid]);return;}
  c.innerHTML='<div class="text-zinc-400 text-sm py-2">loading…</div>';
  run('getDonations',[aid],function(p){window._dshCache[aid]=p;render(p);});
}
