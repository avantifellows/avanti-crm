// Giving page (#dash) view: the header, the stage tiles, the filters, and the ▸ drawer. The
// table itself is the sheet in giving_sheet.js. renderDash (giving_load.js) fetches; this draws.
//
// Reworked Nov 2026 (gs://avantifellows-avanti-crm/local-state/repo-scrub-2026-12/docs/GIVING-REVIEW-2026-11.md):
// a row answers "how much, and does it need me?" in one line, and the drawer is the one place
// for detail: every flag, the paperwork sentence and the "From the channel" AI read, each
// labelled. Dec 2026: the per-account tables and the Individuals section became one sheet.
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
  // grants + individual donations. Every grant is its own row on the sheet; Rejected drops off. gAny keeps individual-account grants too, because the CSV carries both.
  var gAny=(entData.grants||[]);
  var _noInd=function(g){return g.type!=='Individual';};
  var gAll=gAny.filter(_noInd);
  // The lane rule is _shLane's (giving_sheet.js): the sheet's "moved to …" note reads it too.
  var aPipe=gAny.filter(function(g){return _shLane(g)==='pipeline';});
  var aCmt=gAny.filter(function(g){return _shLane(g)==='committed';});
  var aCult=gAny.filter(function(g){return _shLane(g)==='cultivation';});
  var gPipe=aPipe.filter(_noInd), gCmt=aCmt.filter(_noInd), gCult=aCult.filter(_noInd);
  // Headline totals are taken before the needs/search filters (below, from these copies).
  var aPipeAll=aPipe, aCmtAll=aCmt;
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
  var indCmtAll=(entData.individuals||[]).filter(function(i){return _indCmtVal(i)>0;});
  var lapCut=_dshLapseCut(_back);
  var indDue=(entData.individuals||[]).filter(function(i){return (i.grant_open||0)>0||!!i.ask_due;});
  var nLapsed=indDue.filter(function(i){return _indLapsed(i,lapCut);}).length;
  // Lapsed asks leave the list AND the Pipeline tile together, so the two always agree.
  var indPipeAll=window.CUR_DSH_LAPSED?indDue:indDue.filter(function(i){return !_indLapsed(i,lapCut);});
  var indCmt=_indFilt(indCmtAll), indPipe=_indFilt(indPipeAll);
  // Open individual GRANTS are weighted server-side; only the target-ask half is weighted here.
  var indPipeAskTotal=indPipeAll.reduce(function(s,i){return s+((i.grant_open||0)>0?0:(i.target_amount||0));},0);
  // Institutional gifts with no grant that landed this year count in Committed (no double
  // count: these accounts hold no grant in this entity).
  var instCmtAll=(entData.institutions||[]).filter(function(i){return (i.cur_fy||0)>0;});
  var instCmt=_indFilt(instCmtAll);
  // The tiles add up the same rows the sheet shows (giving_sheet.js _shLaneRows), unfiltered, so
  // a tile and its lane's total row always agree: every grant once, a donor's gifts only where
  // the donor holds no grant in that lane.
  var _laneSum=function(rows){return rows.reduce(function(s,r){return s+(r.v[1]||0);},0);};
  var pipeTotal=_laneSum(_shLaneRows('pipeline',aPipeAll,[],indPipeAll));
  var cmtTotal=_laneSum(_shLaneRows('committed',aCmtAll,instCmtAll,indCmtAll));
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
  h+='<div class="grid grid-cols-1 sm:grid-cols-4 gap-3 mb-4">'+
    subBtn('cultivation','Cultivation', gCultGrp.length+(gCultGrp.length===1?' chase':' chases'), 'being worked, before a proposal')+
    subBtn('pipeline','Pipeline', money(pipeWeighted,cur)+' weighted', 'raw '+money(pipeTotal,cur)+' · '+_nAccts(gPipeGrp)+' orgs'+(nRenDue?' ('+nRenDue+' renewal due)':'')+' · '+indPipe.length+' renewal'+(indPipe.length===1?'':'s'))+
    subBtn('committed','Committed', money(cmtTotal,cur), (_nAccts(gCmtGrp)+instCmt.length)+' orgs · '+indCmt.length+' people')+
    subBtn('all','All stages', (aCmt.length+aPipe.length+aCult.length)+' grants', 'every stage on one sheet')+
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

  var isAll=CUR_DTAB==='all', isPipe=CUR_DTAB==='pipeline', isCult=CUR_DTAB==='cultivation', isCmt=!isAll&&!isPipe&&!isCult;
  h+='<div id="gbulk"></div>';
  // ── One status line: health counts (non-zero only), overdue reports, budget feed ──
  if(isCmt||isAll){
    var hTot=gCmtGrp.reduce(function(a,grp){var w=_worstHealth(grp.grants);if(w)a[w]++;
      grp.grants.forEach(function(g){(g.flags||[]).forEach(function(f){if(f.family==='reporting'&&/overdue/.test(f.label))a.overdue++;});});
      return a;},{red:0,amber:0,ok:0,overdue:0});
    var part=[];
    if(hTot.red||hTot.amber)part.push('<b>'+(hTot.red+hTot.amber)+'</b> need attention'+(hTot.red?' <span class="inline-flex items-center gap-1 ml-1">'+_healthDot('red')+hTot.red+'</span>':'')+(hTot.amber?' <span class="inline-flex items-center gap-1 ml-1">'+_healthDot('amber')+hTot.amber+'</span>':''));
    if(hTot.overdue)part.push('<b>'+hTot.overdue+'</b> report'+(hTot.overdue===1?'':'s')+' overdue');
    if(hTot.red||hTot.amber||hTot.ok)part.push('<a class="text-teal-700 hover:underline cursor-pointer" onclick="go(\'agreements\')">Fix paperwork on Agreements →</a>');
    var feed=_budgetFeedLine(d.budget_feed);
    if(part.length||feed)h+='<div class="mb-3 px-1 flex items-center gap-x-3 gap-y-1 flex-wrap text-sm text-zinc-600">'+part.join('<span class="text-zinc-300">·</span>')+'<div class="flex-1"></div>'+feed+'</div>';
  }
  // Individuals' location and the lapsed renewals: one line above the sheet, when they apply.
  var _curLoc=window.CUR_DSH_LOC||'',_locs={};(entData.individuals||[]).forEach(function(i){if(i.loc_key)_locs[i.loc_key]=1;});
  var _locList=Object.keys(_locs).sort(),tools=[];
  if(!isCult&&(_locList.length||_curLoc))tools.push('<select onchange="window.CUR_DSH_LOC=this.value;renderDash();" title="Where individual donors live" class="px-3 py-1.5 rounded-lg border border-zinc-200 text-sm"><option value="">Individuals: all locations</option>'+_locList.map(function(l){return '<option value="'+esc(l)+'"'+(l===_curLoc?' selected':'')+'>'+esc(l)+'</option>';}).join('')+'</select>');
  if((isPipe||isAll)&&nLapsed)tools.push('<button onclick="_dshLapsed()" class="text-xs text-teal-700 hover:underline" title="Renewal asks whose donor last gave before '+esc(lapCut)+'">'+(window.CUR_DSH_LAPSED?'Hide':'Show')+' '+nLapsed+' lapsed (no gift in '+_DSH_LAPSE_YEARS+' years)</button>');
  if(tools.length)h+='<div class="mb-2 px-1 flex items-center gap-3 text-sm">'+tools.join('')+'</div>';
  // Organisations that GAVE with no grant record (e.g. a DAF gift): received money, Committed only.
  // Not location-filtered: the location is the individual donors'.
  var gifts=(entData.institutions||[]).filter(function(i){
      if(!(i.cur_fy||0))return false;          // gave inside the picked year (`total` is lifetime)
      if(CUR_NEEDS&&!(counts[i.account_id]||0))return false;
      if(CUR_DSH_Q&&(((i.account_name||'')+' '+(i.fr_poc||'')+' '+_who(i.fr_poc)).toLowerCase().indexOf(CUR_DSH_Q)<0))return false;
      if(_dshActive().some(function(x){return !_DSH_ANYROW[x.f];}))return false;   // same rule as _indFilt
      if(_dshActive().some(function(x){return _dshSel(x.f).indexOf(String(i[x.f]||''))<0;}))return false;
      return true;});
  var lane={committed:{lane:'committed',rows:_shLaneRows('committed',aCmt,gifts,indCmt)},
            pipeline:{lane:'pipeline',rows:_shLaneRows('pipeline',aPipe,[],indPipe)},
            cultivation:{lane:'cultivation',rows:_shLaneRows('cultivation',aCult,[],[])}};
  h+=_givingSheet({ent:ent,cur:cur,back:_back,counts:counts,sel:!!window.CUR_GSEL,
                   lanes:isAll?[lane.committed,lane.pipeline,lane.cultivation]:[lane[isPipe?'pipeline':isCult?'cultivation':'committed']]});
  if(isCmt||isAll)h+=_givingPendingPanel(entData.pending,cur);
  setView(h);
  // The pill panels are built empty; fill their checkbox lists now the DOM exists.
  (window._lvF_dsh||[]).forEach(function(f){if(document.getElementById('dsh_'+f.id+'_list'))_lvMsList('dsh',f.id,'');});
}
// The ▸ drawer of a GIFT-ONLY row (an individual, or an organisation with no grant record):
// the donor's grants in this book, if any, and their donations by year. A grant row opens its
// own drawer instead (_shDrawer, giving_sheet.js). Lazy-loads getDonations(aid), cached in
// window._dshCache.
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
