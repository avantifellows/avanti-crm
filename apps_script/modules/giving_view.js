// Giving page (#dash) view: the header, the stage tiles, the filters and the summary line. The
// table itself is the sheet in giving_sheet.js. renderDash (giving_load.js) fetches; this draws.
//
// Reworked Nov 2026 (gs://avantifellows-avanti-crm/local-state/repo-scrub-2026-12/docs/GIVING-REVIEW-2026-11.md):
// a row answers "how much, and does it need me?" in one line. Dec 2026: the per-account tables
// and the Individuals section became one sheet, and the ▸ drawer gave way to the grant and
// account pages. Open needs land after the rows (getNeedsCounts is slow), so they
// go in a fixed-width slot that _dshPatchNeeds fills in place, so the page does not jump.

// The four filters a fundraiser actually slices by stay visible; the rest sit behind "More".
var _DSH_MAIN_F={fr_poc:1,status:1,grant_type:1,cost_centre:1};

function _needsText(n){return n?(n+' need'+(n===1?'':'s')):'';}
// Fixed-width slot, filled when getNeedsCounts lands (see _dshPatchNeeds).
function _needsSlot(aid,n){
  return '<span class="gneeds inline-block text-right text-xs text-zinc-500 whitespace-nowrap hover:text-teal-700 hover:underline cursor-pointer" style="min-width:4.5rem" data-aid="'+esc(aid||'')+
    '" title="Open needs on this account (tasks and follow-ups): click to see them on the account page" onclick="event.stopPropagation();go(\'donor\',\''+esc(aid||'')+'\')">'+esc(_needsText(n))+'</span>';}
function _dshPatchNeeds(c){
  [].forEach.call(document.querySelectorAll('#view .gneeds[data-aid]'),function(el){
    el.textContent=_needsText((c||{})[el.getAttribute('data-aid')]||0);});}
// Freshness of the Budget-app numbers behind the Budget flags (budget_api.feed_status).
// Two ages on purpose: "No budget" rides the live API pull; the mismatch flags compare against
// the Committed line budgets, which arrive with the daily Budget connector pull (budget_utilisation).
function _budgetFeedLine(st){
  if(!st||(window.CUR_DSH_BACK||0))return '';
  var live=st.live_at?_projAge(st.live_at):'';
  var stale=st.live_at&&(Date.parse(st.live_at)||0)<(Date.now()-36*3600000);
  var h='<span id="gbfeed" class="text-xs text-zinc-500 inline-flex items-center gap-1 flex-wrap">Budget app: '+
    (live?'<span class="'+(stale?'text-amber-700':'')+'">'+(stale?'⚠ ':'')+'live pull '+esc(live)+'</span>':'<span class="text-amber-700">no live pull yet</span>')+
    (st.committed_at?' · <span title="Budget mismatch and Under-allocated compare against these: the donor line budgets, pulled from the Budget connector each morning. FR checks each grant\u2019s against its MoU on the grant page.">committed line budgets pulled '+esc(_projAge(st.committed_at))+'</span>':'');
  return h+'</span>';}
// No ↻ here since 18 Dec 2026 (Akshay): the Budget numbers arrive by the scheduled pulls only.
function _dshMore(){window.CUR_DSH_MORE=!window.CUR_DSH_MORE;renderDash();}
function _dshSelMode(){window.CUR_GSEL=!window.CUR_GSEL;renderDash();}
// Two-digit year number for a `fyNN_amount` column, in the entity's own booking year.
function _dshYearNum(ent,back){var l=_fyLabel(ent,back);return ent==='AF USA'?(parseInt(l,10)%100):parseInt(l.slice(2),10);}
function _dash(){return '<span class="text-zinc-300">—</span>';}

function _dashView(d){
  d=d||{};var pipe=d.pipeline||{};var counts=d.counts||{};
  window._gsel={};window._gbulkStage='';  // grant bulk-select state, fresh each render
  var ent=pipe[CUR_ENT]?CUR_ENT:Object.keys(pipe)[0]||'AF India'; CUR_ENT=ent;
  var entData=pipe[ent]||{Sent:0,Final:0,Approved:0,Signed:0,grants:[],individuals:[],currency:'INR'};
  var cur=entData.currency||(ent==='AF USA'?'USD':'INR');
  var _back=window.CUR_DSH_BACK||0, yl=_fyLabel(ent,_back);
  // Funnel lanes come from the server's grant_funnel (_gfBucket): Pipeline = Sent +
  // Final stages of approval (+ any status Lists maps to pipeline); Committed = Approved + Signed
  // grants + individual donations. Every grant is its own row on the sheet; Rejected drops off. gAny keeps individual-account grants too, because the CSV carries both.
  var gAny=(entData.grants||[]);
  var _noInd=function(g){return !_shIsPerson(g);};
  var gAll=gAny.filter(_noInd);
  // Six lanes (giving_sheet.js _shLane): each grant row in one. The server adds the grants that
  // end this year (Renewals) and those that did not renew (Lapsed): giving_stages.py.
  var LANES=['prospecting','cultivation','pipeline','renewals','committed','lapsed'];
  var aL={};LANES.forEach(function(l){aL[l]=gAny.filter(function(g){return _shLane(g)===l;});});
  var yy=_dshYearNum(ent,_back);
  var bRen=(entData.renewals||[]),bLap=(entData.lapsed||[]);
  // Headline totals are taken before the needs/search filters (below, from these copies).
  var aAll={};LANES.forEach(function(l){aAll[l]=aL[l];});
  // Needs / search / filter narrowing, written ONCE for the tables and the export alike.
  var _gq=function(g){return ((g.account||'')+' '+(g.grant_name||'')+' '+(g.status||'')+' '+(g.grant_code||'')+' '+(g.fr_poc||'')+' '+_who(g.fr_poc)+' '+(g.cost_centre||'')).toLowerCase().indexOf(CUR_DSH_Q)>=0;};
  // The location filter is the individuals': it narrows a person's grant like their gifts, and never
  // an organisation's.
  var _locOn=window.CUR_DSH_LOC||'',_locOf={};
  (entData.individuals||[]).forEach(function(i){_locOf[i.account_id]=i.loc_key||'';});
  var _dshNarrow=function(list){
    if(_locOn)list=list.filter(function(g){return !_shIsPerson(g)||_locOf[g.account_id]===_locOn;});
    if(CUR_NEEDS)list=list.filter(function(g){return (counts[g.account_id]||0)>0;});
    if(CUR_DSH_Q)list=list.filter(_gq);
    if(_dshActive().length)list=list.filter(_dshMatch);
    return list;};
  LANES.forEach(function(l){aL[l]=_dshNarrow(aL[l]);});
  var nRen=_dshNarrow(bRen),nLap=_dshNarrow(bLap);
  var gCmt=aL.committed.filter(_noInd);
  gCmt.sort(function(a,b){return (b.amount||0)-(a.amount||0);});
  var gCmtGrp=_grpByAcct(gCmt);
  // The CSV exports exactly these rows (see _exportGivingCsv): the server cannot re-derive the
  // lanes, so the ids are stashed from here.
  window._dshExportIds={};LANES.forEach(function(l){window._dshExportIds[l]=_gids(aL[l]);});
  window._dshExportIds.renewals=window._dshExportIds.renewals.concat(_gids(nRen));
  window._dshExportIds.lapsed=_gids(nLap);
  // Gift-only donors (individuals, and organisations that gave with no grant) by where they stand
  // in the viewed year (_shPersonLane): gave this year, gave last year only, or lapsed.
  var _indFilt=function(arr){
    // These rows carry only the `any:true` fields; any OTHER active filter empties the list.
    if(_dshActive().some(function(x){return !_DSH_ANYROW[x.f];}))return [];
    _dshActive().forEach(function(x){arr=arr.filter(function(i){return _dshSel(x.f).indexOf(String(i[x.f]||''))>=0;});});
    if(CUR_NEEDS)arr=arr.filter(function(i){return (counts[i.account_id]||0)>0;});
    if(CUR_DSH_Q)arr=arr.filter(function(i){return ((i.account_name||'')+' '+(i.fr_poc||'')+' '+_who(i.fr_poc)+' '+(i.location||'')).toLowerCase().indexOf(CUR_DSH_Q)>=0;});
    if(window.CUR_DSH_LOC)arr=arr.filter(function(i){return (i.loc_key||'')===window.CUR_DSH_LOC;});
    return arr.slice();};
  // An individual's own GRANT is the commitment; their gifts are payment against it. Grant money
  // wins per donor; neither is added to the other.
  var _indCmtVal=function(i){return (i.grant_cur||0)>0?i.grant_cur:(i.cur_fy||0);};
  var people=entData.individuals||[],insts=entData.institutions||[];
  var _noGrant=function(i){return !((i.grant_cur||0)>0)&&!((i.grant_open||0)>0);};
  var _pl=function(arr,l){return arr.filter(function(i){return _noGrant(i)&&_shPersonLane(i,yy)===l;});};
  var indCmtAll=people.filter(function(i){return _indCmtVal(i)>0;});
  // Someone being asked is not Lapsed; one due to renew stays on Renewals too, until they give.
  var indRenAll=_pl(people,'renewals'),indLapAll=_pl(people,'lapsed').filter(function(i){return !i.ask;});
  // People asked with no grant, by the stage of the ask (person_stage.js).
  var askAll={},asks={};['prospecting','cultivation','pipeline'].forEach(function(l){askAll[l]=_psIn(people,l);asks[l]=_indFilt(askAll[l]);});
  var instRenAll=_pl(insts,'renewals'),instLapAll=_pl(insts,'lapsed');
  // A past donor is in Renewals or Lapsed, and drops off once three years have passed with no gift.
  var indCmt=_indFilt(indCmtAll), indRen=_indFilt(indRenAll), indLap=_indFilt(indLapAll);
  // Institutional gifts with no grant that landed this year count in Committed (no double
  // count: these accounts hold no grant in this entity).
  var instCmtAll=insts.filter(function(i){return (i.cur_fy||0)>0;});
  var instCmt=_indFilt(instCmtAll);
  // The tiles add up the same rows the sheet shows (giving_sheet.js _shLaneRows), unfiltered, so
  // a tile and its lane's total row always agree: every grant once, a donor's gifts only where
  // the donor holds no grant in that lane.
  var _laneSum=function(rows,k){return rows.reduce(function(s,r){return s+(k?(r[k]||0):(r.v[1]||0));},0);};
  var pipeTotal=_laneSum(_shLaneRows('pipeline',aAll.pipeline,[],askAll.pipeline,[],yy));
  var cmtTotal=_laneSum(_shLaneRows('committed',aAll.committed,instCmtAll,indCmtAll,[],yy));
  var renRows=_shLaneRows('renewals',aAll.renewals,instRenAll,indRenAll,bRen,yy);
  var lapRows=_shLaneRows('lapsed',[],instLapAll,indLapAll,bLap,yy);
  var renTotal=renRows.reduce(function(s,r){return s+(r.exp!=null?r.exp:(r.v[1]||r.v[2]||0));},0),lapTotal=_laneSum(lapRows,'exp');
  // Weighted pipeline: each open ask's Budgeted × its stage's probability, weighed on the server
  // (giving_stages.weight) and added up for the lane's own rows.
  var _w=function(list){return list.reduce(function(s,g){return s+(g.w||0);},0);};
  var _aw=function(l){return askAll[l].reduce(function(s,i){return s+(i.ask.w||0);},0);};
  var pipeWeighted=(!gAny.length||gAny.some(function(g){return g.w!=null;})?_w(aAll.pipeline)+_aw('pipeline'):(entData.weighted||0));
  var cultWeighted=_w(aAll.cultivation)+_aw('cultivation');   // renewals under way weigh at least 70% here too
  var _nA=function(list){var o={};list.forEach(function(r){o[r.account_id||r.aid||r.account||r.acct]=1;});return Object.keys(o).length;};
  // A tile's "N orgs · N people" splits its lane as the sheet does: a person is a person with or
  // without a grant, and counts once.
  var nPipePeople=_nA(aAll.pipeline.filter(_shIsPerson).concat(askAll.pipeline));
  var nRenPeople=_nA(bRen.filter(_shIsPerson).concat(indRenAll));
  var nStarted=bRen.filter(function(b){return b.state==='started';}).length;
  var nCmtPeople=_nA(aAll.committed.filter(_shIsPerson).concat(indCmtAll)),nLapPeople=_nA(bLap.filter(_shIsPerson).concat(indLapAll));
  var prosT=_cultSplit(aAll.prospecting.concat(askAll.prospecting.map(function(i){return {account_id:i.account_id,status:i.ask.stage};})));

  // ── Header: entity + year, then the stage tiles ──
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
  // The Renewals tile sits last in its own colour (Akshay, 22 Dec 2026), so it reads as apart from the
  // funnel's teal. Not red or amber: those mean late or at risk on this page.
  var _TILE={teal:{on:'bg-teal-700 text-white',off:'bg-white border border-zinc-200 hover:bg-zinc-50',sub:'text-zinc-500'},
             violet:{on:'bg-violet-700 text-white',off:'bg-violet-50 border border-violet-200 hover:bg-violet-100',sub:'text-violet-800'}};
  function subBtn(k,label,big,sub,tip,tone){var on=CUR_DTAB===k,T=_TILE[tone||'teal'];return '<button onclick="_dshSetTab(\''+k+'\')"'+(tip?' title="'+esc(tip)+'"':'')+' class="px-3 py-2.5 text-left rounded-lg min-w-0 '+(on?T.on:T.off)+'"><div class="text-xs uppercase tracking-wider font-semibold '+(on?'opacity-80':T.sub)+'">'+label+'</div><div class="num text-lg font-semibold mt-0.5 truncate">'+esc(big)+'</div>'+(sub?'<div class="text-xs mt-0.5 '+(on?'opacity-75':T.sub)+'">'+esc(sub)+'</div>':'')+'</button>';}
  var nPeople=function(n){return n+' '+(n===1?'person':'people');},nAcc=function(n){return n+' account'+(n===1?'':'s');};
  h+='<div class="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-7 gap-2 mb-4">'+
    subBtn('prospecting','Prospecting', nAcc(prosT.worked+prosT.leads), prosT.worked+' reached out · '+prosT.leads+' lead'+(prosT.leads===1?'':'s'),'Qualified leads, and those we have reached out to: no conversation yet')+
    subBtn('cultivation','Cultivation', nAcc(_nA(aAll.cultivation.concat(askAll.cultivation))), (cultWeighted?money(cultWeighted,cur)+' weighted · ':'')+'in conversation or a concept note','In conversation, or working on a concept note. The money is each ask at its chance of landing: 20% or 40% by stage, and at least 70% when it renews an earlier grant.')+
    subBtn('pipeline','Pipeline', money(pipeWeighted,cur)+' weighted', 'raw '+money(pipeTotal,cur)+' · '+_nAccts(_grpByAcct(aAll.pipeline.filter(_noInd)))+' orgs'+(nPipePeople?' · '+nPeople(nPipePeople):''),'Open asks, new or renewing: proposal sent or final approval')+
    subBtn('committed','Committed', money(cmtTotal,cur), (_nAccts(_grpByAcct(aAll.committed.filter(_noInd)))+instCmtAll.length)+' orgs · '+nPeople(nCmtPeople))+
    subBtn('lapsed','Lapsed', _nA(bLap.concat(instLapAll,indLapAll))+' donor'+(_nA(bLap.concat(instLapAll,indLapAll))===1?'':'s'), money(lapTotal,cur)+' last time · '+nPeople(nLapPeople),'Grants that ended in the last three years with no renewal and nothing else live with the donor, and donors who have missed a year or more')+
    subBtn('all','All stages', LANES.reduce(function(s,l){return s+aAll[l].length;},0)+' grants', 'every stage on one sheet')+
    // Last, after All stages, named for the year AFTER the viewed one (Akshay, 22 Dec 2026): a grant ending
    // in FY27 is renewed for FY28. It also holds donors who gave last year and are due in the viewed year.
    subBtn('renewals','Renewals due for&nbsp;'+esc(_yLabel(ent,yy+1)), money(renTotal,cur), _nA(bRen.filter(_noInd).concat(instRenAll))+' orgs'+' · '+nPeople(nRenPeople)+(nStarted?' · '+nStarted+' started':''),'Grants ending this year whose renewal is not won yet ('+nStarted+' of '+bRen.length+' have a renewal grant started), and donors who gave last year but not yet this year','violet')+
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

  var isAll=CUR_DTAB==='all', isCmt=CUR_DTAB==='committed'||LANES.indexOf(CUR_DTAB)<0&&!isAll;
  var early=CUR_DTAB==='prospecting'||CUR_DTAB==='cultivation';
  h+='<div id="gbulk"></div>';
  // ── One status line: the three issue counts (issues.js; click one to list it), budget feed ──
  if(isCmt||isAll){
    var cg=[];gCmtGrp.forEach(function(grp){cg=cg.concat(grp.grants);});
    var part=cg.length?[_issueCounts(_issSum(cg),'dIss',{showGrant:true}),
      '<a class="text-teal-700 hover:underline cursor-pointer" onclick="go(\'agreements\')">Fix paperwork on Agreements →</a>']:[];
    var feed=_budgetFeedLine(d.budget_feed);
    if(part.length||feed)h+='<div class="mb-3 px-1"><div class="flex items-center gap-x-3 gap-y-1 flex-wrap text-sm text-zinc-600">'+part.join('<span class="text-zinc-300">·</span>')+'<div class="flex-1"></div>'+feed+'</div><div id="dIss_list"></div></div>';
  }
  // Individuals' location and the lapsed renewals: one line above the sheet, when they apply.
  var _curLoc=window.CUR_DSH_LOC||'',_locs={};(entData.individuals||[]).forEach(function(i){if(i.loc_key)_locs[i.loc_key]=1;});
  var _locList=Object.keys(_locs).sort(),tools=[];
  if(!early&&(_locList.length||_curLoc))tools.push('<select onchange="window.CUR_DSH_LOC=this.value;renderDash();" title="Where individual donors live" class="px-3 py-1.5 rounded-lg border border-zinc-200 text-sm"><option value="">Individuals: all locations</option>'+_locList.map(function(l){return '<option value="'+esc(l)+'"'+(l===_curLoc?' selected':'')+'>'+esc(l)+'</option>';}).join('')+'</select>');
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
  var lane={committed:{lane:'committed',rows:_shLaneRows('committed',aL.committed,gifts,indCmt,[],yy)},
            renewals:{lane:'renewals',rows:_shLaneRows('renewals',aL.renewals,_indFilt(instRenAll),indRen,nRen,yy)},
            pipeline:{lane:'pipeline',rows:_shLaneRows('pipeline',aL.pipeline,[],asks.pipeline,[],yy)},
            cultivation:{lane:'cultivation',rows:_shLaneRows('cultivation',aL.cultivation,[],asks.cultivation,[],yy)},
            prospecting:{lane:'prospecting',rows:_shLaneRows('prospecting',aL.prospecting,[],asks.prospecting,[],yy)},
            lapsed:{lane:'lapsed',rows:_shLaneRows('lapsed',[],_indFilt(instLapAll),indLap,nLap,yy)}};
  // One table per lane, one row per account (giving_sheet.js); All stages stacks them, the money first.
  h+=_givingSheet({ent:ent,cur:cur,back:_back,counts:counts,sel:!!window.CUR_GSEL,d:d,
                   lanes:isAll?['committed','renewals','pipeline','cultivation','prospecting','lapsed'].map(function(l){return lane[l];}):[lane[lane[CUR_DTAB]?CUR_DTAB:'committed']]});
  if(isCmt||isAll)h+=_givingPendingPanel(entData.pending,cur)+_corpusPanel(entData.corpus,cur,yl);   // corpus.js: outside every total
  setView(h);
  // The pill panels are built empty; fill their checkbox lists now the DOM exists.
  (window._lvF_dsh||[]).forEach(function(f){if(document.getElementById('dsh_'+f.id+'_list'))_lvMsList('dsh',f.id,'');});
}
