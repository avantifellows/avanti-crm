// Giving sheet (Dec 2026): the Giving page's one compact table. It replaced the organisations
// table (one row per account), the "Organisations that gave — no grant record" panel and the
// collapsed Individuals section, which people kept missing (the AF USA lead, 4 Dec 2026).
//
//   - One row per GRANT, because a grant's stage, likelihood, FC / NFC, decision date and
//     yearly amounts live on the grant and are changed here, in place.
//   - Plus one row per donor whose money is gifts, not a grant: an organisation that gave with
//     no grant record, or an individual. A donor whose money IS a grant appears by that grant
//     only; their gifts are payment against it (the rule getPipeline's ind_grant applies).
//   - A person being asked with no grant is a row in the stage of that ask (person_stage.js).
//   - Three year columns on every stage: the viewed year, the one before and the one after.
//     The ROWS are still the viewed year's (giving_export.in_view); the side years are context.
//   - Rows are grouped by lane (Committed / Pipeline / Cultivation), each with per-year totals.
//
// _dashView (giving_view.js) builds the lists and calls _givingSheet; edits save through
// setInlineField, patch the cached payload and redraw from it, so a grant moved to another
// stage moves to its lane at once, without a reload.
//
// Read like a sheet, edit like a sheet (18 Dec 2026): a cell shows its value as text, and a
// click opens ONE editor in its place. The first version drew a live dropdown or date box in
// every cell, about 480 of them on All stages, which buried the money under chevrons and made
// a stray arrow key a stage change. A stage change offers Undo.
//
// No drawer (18 Dec 2026): a grant row opens the grant page and a donor row the account page,
// where every edit already lives. A grant's issues are three counts (Docs, Overdue, Other; one
// rule, issues.js) and the Grant column shows the start of the grant's name, not its code.

// The six stages, in funnel order (21 Dec 2026): Prospecting (a qualified lead, outreach made),
// Cultivation (in conversation, a concept note), Pipeline (open asks), Renewals (what
// ends this year, and the asks that renew it), Committed, Lapsed (did not renew). The server
// sends the renewal and lapsed rows (giving_stages.py); _shLane places every grant row.
var _SH_LANE_LABEL={prospecting:'Prospecting',cultivation:'Cultivation',pipeline:'Pipeline',renewals:'Renewals',committed:'Committed',lapsed:'Lapsed'};

// Sheet density: 13 px type, 28 px rows, the viewed year shaded. Its own <style> because
// Preview.html may only shrink. Column widths and wrapping are in giving_widths.js.
if(typeof document!=='undefined'&&document.head)document.head.insertAdjacentHTML('beforeend','<style>'+
  'table.gsheet{font-size:13px}table.gsheet th,table.gsheet td{padding:5px 10px;white-space:nowrap;vertical-align:middle}'+
  // An account row: the name, and under it one faint line (its grant, or how many). Its grants open
  // under it as single compact lines, indented past the chevron with a guide line down the left.
  'table.gsheet tr.gacct td{padding-top:6px;padding-bottom:6px;border-top:1px solid #f4f4f5}table.gsheet tr.gacct td.gname{line-height:1.3}table.gsheet .gsub{font-size:11px;line-height:1.3;color:#a1a1aa;padding-left:.75rem;overflow:hidden;text-overflow:ellipsis}'+
  'table.gsheet tr.gkid td{padding-top:3px;padding-bottom:3px;font-size:12px;border-bottom-color:#f4f4f5}'+
  'table.gsheet tr.gkid td.gname{padding-left:2rem;background-image:linear-gradient(#d4d4d8,#d4d4d8)!important;background-size:1px 100%!important;background-repeat:no-repeat!important;background-position:15px 0!important}'+
  'table.gsheet .gterm{font-size:11px;color:#a1a1aa;margin-left:6px}'+
  'table.gsheet .gcur{background:#f6f6f2}table.gsheet tr.gtotal td{background:#fafaf7;font-size:12px;font-weight:600;color:#52525b;padding-top:4px;padding-bottom:6px}table.gsheet tr.glane td{background:#fafaf7;font-size:11px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:#71717a;padding-top:9px;padding-bottom:7px}table.gsheet tr.gcultgrp td{background:#fff;font-size:12px;font-weight:600;color:#52525b;padding-top:10px;padding-bottom:4px;border-bottom:1px solid #e4e4e7}'+
  'table.gsheet .gcode{max-width:10rem;overflow:hidden;text-overflow:ellipsis;color:#52525b}table.gsheet .giss{text-align:right;min-width:2.4rem}'+
  'table.gsheet .gneeds{min-width:3.2rem!important}'+
  'table.gsheet tr.gkid td{background:#fcfcfb}table.gsheet tr.ghist td{color:#a1a1aa}table.gsheet tr.gghost td{font-style:italic;opacity:.8}'+
  // An editable value: plain text until the row is hovered, then a dotted underline.
  'table.gsheet .she{cursor:pointer;border-bottom:1px dotted transparent}table.gsheet tr:hover .she{border-bottom-color:#a1a1aa}'+
  'table.gsheet .she:focus{outline:2px solid #5eead4;outline-offset:1px;border-radius:3px}table.gsheet .shph{color:transparent}table.gsheet tr:hover .shph{color:#a1a1aa}'+
  'table.gsheet .shc{font-size:13px;padding:1px 3px;border:1px solid #d4d4d8;border-radius:4px;background:#fff;max-width:11rem}table.gsheet input.shc[type=date]{width:8rem;font-size:12px}'+
  '</style>');

// Which lane a grant sits in. The one rule: _dashView's filters and the "moved to …" note both
// read it, so the sheet cannot disagree with itself after an edit. An ended grant counts as
// Committed only while it carries money in the viewed year; Rejected and the like drop off.
// An ask that renews an earlier grant sits in the lane of its own status, like any other (Akshay, 22 Dec
// 2026): Renewals holds the grants that end this year until their renewal is settled, which
// the server sends (giving_stages.py). A Qualified lead or Outreach made is Prospecting, so Cultivation starts with a
// conversation.
var _SH_PROSPECT=/^\s*(qualified lead|outreach made)\s*$/i;
function _shLane(g){
  if(g.ask)return g.ask.lane;   // a person asked with no grant: person_stage.js
  var s=g.status||'',b=_gfBucket(s),ended=/^(grant complete \/ ended|closed)$/i.test(s);  // 'closed' = pre-rename spelling
  if((b==='committed'||ended)&&(!ended||(g.amount||0)>0))return 'committed';
  if(b!=='pipeline'&&b!=='cultivation')return '';
  // A renewal ask on the AF USA mirror (giving_stages.is_mirror) is in no stage: its donors renew on the AF USA view.
  if(g.mirror==='1'&&g.renews_grant_id)return '';
  return b==='cultivation'&&_SH_PROSPECT.test(s)?'prospecting':b;}

// The two-digit years of the three columns (the server's _gyear for the viewed year, ±1).
function _shYears(ent,back){var y=_dshYearNum(ent,back);return [y-1,y,y+1];}

// The grant-status, likelihood and FC / NFC options, from the admin Lists like the grant page.
function _shOpts(name,fb){var l=(window.ME&&ME.lists&&ME.lists[name])||[];
  return l.length?l:fb.map(function(x){return {value:x,label:x};});}

// Is this row a person's? The ACCOUNT's type decides, with or without a grant (a grant's own type can
// say Foundation for a person). It picks the Individuals group, and "N people" on the tiles.
function _shIsPerson(r){return !!r&&r.type==='Individual';}

function _shGrantRow(g,lane){
  var b=g.yr_budgeted||[0,g.budgeted||0,0],c=g.yr_carry||[0,g.carry_forward||0,0];
  return {k:'grant',lane:lane,ind:_shIsPerson(g),g:g,id:g.grant_id||'',aid:g.account_id||'',acct:g.account||'',
          type:g.grant_type||'',poc:g.fr_poc||'',v:[b[0]+c[0],b[1]+c[1],b[2]+c[2]],b:b,c:c};}

// A gift-only donor's gifts by year (giving_stages.people_years), keyed by two-digit year.
function _shBy(i,yy){var b=i&&i.by_year;return (b&&+b[String(yy)])||0;}
// Where a gift-only donor stands in the viewed year yy: 'committed' (gave in yy), 'renewals'
// (gave the year before, not yet this year), 'lapsed' (last gave two or three years before, or
// marked Not renewing), '' (none of these: never gave, longer ago, or gave to the other entity more
// recently, which then renews them: `elsewhere`). Without by_year (an older
// server) only Committed is known.
function _shPersonLane(i,yy){
  if((i.cur_fy||0)>0||_shBy(i,yy)>0)return 'committed';
  if(!i.by_year)return '';
  if(i.elsewhere==='1'||i.pool==='1')return '';   // pool: the anonymous gifts, nobody to ask again
  var last=_shBy(i,yy-1)>0,before=_shBy(i,yy-2)>0||_shBy(i,yy-3)>0;
  if(last)return i.no_renewal==='1'?'lapsed':'renewals';
  return before?'lapsed':'';}
// The year a lapsed donor last gave in, and how much.
function _shLastGave(i,yy){for(var k=1;k<=3;k++){var v=_shBy(i,yy-k);if(v)return {yy:yy-k,v:v};}return {yy:0,v:0};}
// A renewal or lapsed grant from the server (giving_stages._brief) as a row. Its three years are
// the grant's own money.
function _shBriefRow(b,lane){
  var v=(b.yr||[0,0,0]).slice();
  return {k:'ren',lane:lane,ind:_shIsPerson(b),id:b.grant_id,g:b,aid:b.account_id||'',acct:b.account||'',type:b.grant_type||'',poc:b.fr_poc||'',v:v,
          exp:lane==='lapsed'?(b.last_amount||0):((b.yr||[])[1]||b.last_amount||0)};}

// Rows for one lane: grants grouped by account (biggest account first), then the server's renewal
// or lapsed grants, then gift-only donors. yy = the viewed year (two digits).
function _shLaneRows(lane,grants,gifts,people,briefs,yy){
  var out=[];
  _grpByAcct((grants||[]).slice().sort(function(a,b){return (b.amount||0)-(a.amount||0);})).forEach(function(grp){
    grp.grants.map(function(g){return _shGrantRow(g,lane);})
      .sort(function(a,b){return b.v[1]-a.v[1];}).forEach(function(r){out.push(r);});});
  var byCur=function(a,b){return b.v[1]-a.v[1];},tail=[];
  (briefs||[]).forEach(function(b){out.push(_shBriefRow(b,lane));});
  // A gift-only donor in Renewals or Lapsed: what they gave, when, and what we expect again.
  var due=function(i,r){
    if(lane==='renewals'){r.v=[_shBy(i,yy-1),_shBy(i,yy),0];r.exp=i.expected||_shBy(i,yy-1);
      r.stage=i.recurring==='1'?'Gives regularly':'Gave';r.due=true;r.tip='Expected: '+money(r.exp,window._shCur)+(i.expected_set==='1'?', set on the account page':i.recurring==='1'?', as last year':', the same as their last gift')+' · '+'Gave '+money(_shBy(i,yy-1),window._shCur)+' last year, nothing yet this year · last gift '+(i.last_date||'—');}
    else if(lane==='lapsed'){var l=_shLastGave(i,yy);r.v=[_shBy(i,yy-1),0,0];r.exp=l.v;r.last=l;
      r.stage=i.no_renewal==='1'?'Not renewing':'Lapsed';r.tip='Last gift '+(i.last_date||'—')+(i.no_renewal==='1'?' · marked Not renewing':'');}
    return r;};
  (gifts||[]).forEach(function(i){tail.push(due(i,{k:'gift',lane:lane,i:i,aid:i.account_id,acct:i.account_name||'',
    type:i.grant_type||'',poc:i.fr_poc||'',v:[i.prev_fy||0,i.cur_fy||0,0],
    stage:'Gave · no grant',tip:(i.cur_fy_count||0)+' gift'+(i.cur_fy_count===1?'':'s')+' this year · last '+(i.last_date||'—')}));});
  // A donor who holds a grant in this lane shows by that grant (above), not a second time here:
  // their gifts are payment against it.
  var hasGrant={};(grants||[]).forEach(function(g){if(g.account_id)hasGrant[g.account_id]=1;});
  var asking=lane==='prospecting'||lane==='cultivation'||lane==='pipeline';
  (people||[]).forEach(function(i){
    if(hasGrant[i.account_id])return;
    if(asking){if(i.ask)tail.push(_psRow(i,lane));return;}
    tail.push(due(i,{k:'person',lane:lane,ind:true,i:i,aid:i.account_id,acct:i.account_name||'',type:'Individual',poc:i.fr_poc||'',
      v:[i.prev_fy||0,i.cur_fy||0,0],stage:i.recurring==='1'?'Gives regularly':'Gave',
      tip:'Last gift '+(i.last_date||'—')+(i.location?' · '+i.location:'')}));});
  var byExp=function(a,b){return (b.exp||0)-(a.exp||0)||b.v[1]-a.v[1];};
  return out.concat(tail.sort(lane==='renewals'||lane==='lapsed'?byExp:byCur));}

// Stage reads as a pill coloured by lane, so All stages shows a grant's lane at a glance. The
// colours are the account stage chips' (_stageChip).
var _SH_CHIP={committed:'bg-emerald-100 text-emerald-800',pipeline:'bg-teal-100 text-teal-800',renewals:'bg-amber-100 text-amber-800',
  cultivation:'bg-sky-100 text-sky-800',prospecting:'bg-indigo-50 text-indigo-700',lapsed:'bg-zinc-100 text-zinc-600'};
// The Stage cell of a Renewals or Lapsed grant. Renewals: the grant's own status, and nothing about
// its renewal, which is the Renewal column's (committed_renewal.js _crField). Lapsed: Did not
// renew, or Not renewing when someone decided so.
function _shRenChip(b,lane){
  if(lane!=='lapsed')return _shChip(b);
  return '<span class="inline-flex text-xs px-2 py-0.5 rounded-full font-medium bg-zinc-100 text-zinc-600" title="'+
    esc('Ended '+_shDate(b.end_date)+(b.state==='not_renewing'?'; marked No renewal needed':'; no renewal, and nothing live with this donor this year'))+'">'+
    (b.state==='not_renewing'?'No renewal needed':'Did not renew')+'</span>';}
function _shChip(g){return '<span class="inline-flex text-xs px-2 py-0.5 rounded-full font-medium '+(_SH_CHIP[_shLane(g)]||'bg-zinc-100 text-zinc-600')+'">'+esc(g.status||'—')+'</span>';}
function _shDate(d){if(!d)return '';var t=new Date(String(d).slice(0,10)+'T00:00:00');
  return isNaN(t)?String(d):t.toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'2-digit'});}
// One editable value. html = what it shows; an empty value shows a faint — on row hover only.
function _shEd(id,field,html,title){
  return '<span class="she'+(html?'':' shph')+'" tabindex="0" data-id="'+esc(id)+'" data-f="'+field+'"'+(title?' title="'+esc(title)+'"':'')+
    ' onclick="_shOpen(this,event)" onkeydown="if(event.key===\'Enter\')_shOpen(this,event)">'+(html||'—')+'</span>';}

// A click anywhere in a cell that holds an editable value edits that value. An empty value is
// a faint — about 11×16 px in a cell several times that size, and a click on the rest of the
// cell used to fall through to the row and open the grant (FR call, 21 Dec 2026). The row's
// onclick asks this first; true = the click went to the cell's editor. The account name cell
// keeps its own link and caret.
function _shCell(ev){
  var t=ev&&ev.target,td=t&&t.closest?t.closest('td'):null;
  if(!td||td.classList.contains('gname'))return false;
  if(td.querySelector('select,input,textarea'))return true;   // its editor is open: stay on the page
  var el=td.querySelector('.she');if(!el)return false;
  el.click();return true;}

// What the Last interaction date was (giving_history last_heard_from, set by last_heard.py).
function _shHeardTip(src){return {meeting:'Meeting held',note:'Note written up',whatsapp:'WhatsApp from them'}[src]||'Email from them';}

function _shAmt(r,i,yy,cur,edit){
  var v=r.v[i],shown=v?esc(money(v,cur)):'';
  var cls=v?(r.lane==='committed'?'font-medium text-zinc-900':'text-teal-700'):'';
  var tip=r.c&&r.c[i]?money(r.b[i],cur)+' budgeted + '+money(r.c[i],cur)+' carry forward':'';
  // Gifts made in another currency (USD to AF India's Benevity listing) arrive converted at a fixed rate (fx.py).
  var fx=r.i&&r.i.fx;if(v&&fx){shown='≈ '+shown;tip='Given in '+fx+'; converted at the CRM\'s fixed rate, so approximate';}
  if(r.k==='ask'&&edit&&i===1)return '<span class="'+cls+'">'+_psCell(r.aid,r.g.ask,'amount',shown,'What we expect to ask for. Click to change; blank is fine.')+'</span>';
  if(!edit||r.k!=='grant'||!r.id)return v?'<span class="'+cls+'"'+(tip?' title="'+esc(tip)+'"':'')+'>'+shown+'</span>':'<span class="text-zinc-300">—</span>';
  return '<span class="'+cls+'">'+_shEd(r.id,'fy'+yy+'_amount',shown,(tip?tip+'\n':'')+'Click to edit the budgeted amount for '+_yLabel(window.CUR_ENT,yy))+'</span>';}

// The options a clicked cell offers, shared with the Cultivation sheet (cultivation.js).
function _shSetOpts(cur){
  var GS=_shOpts('grant_status',['Qualified lead','Outreach made','In conversation','Concept note','Sent','Final stages of approval','Approved','Signed','Grant Complete / Ended','Rejected','Deprioritized','On hold']);
  window._SH_OPTS={status:GS,likelihood:_shOpts('likelihood',['High','Medium','Low']),fc_nfc:_shOpts('fc_nfc',['FC','NFC']),
    grant_type:_shOpts('grant_type',['CSR','Foundation','Corporate','Individual','Other'])};window._shCur=cur;}

// The sheet (Dec 2026): one table per lane, one row per ACCOUNT, every grant a click away.
// ctx = {ent, cur, back, lanes:[{lane, rows}], counts, sel, d (the Giving payload)}. A row is the account: its money
// added up, its most advanced stage, and Giving till date (what it has given this entity, ever).
// ▸ expands it to one row per grant: the grants live in this lane first (editable in place),
// then every other grant the account has had, old and ended ones included, greyed, so a
// renewal sits beside the grants it continues. An account with a single live grant keeps that
// grant's cells editable on its own row. The history comes from getGivingHistory (giving_history.py),
// read once per Giving payload (_shHist). Each lane has its own columns (_shCols): Committed
// counts paperwork; Pipeline and Cultivation owe none yet and show what moves an ask instead
// (the 17 Cultivation lead fields, one column each, in the same order on both).
function _shHist(d){
  if(!window._shHistFor||window._shHistFor!==d){window._shHistFor=d;window._shHistX=null;
    var ids={},P=(d&&d.pipeline)||{};
    Object.keys(P).forEach(function(e){var E=P[e]||{};
      (E.grants||[]).concat(E.individuals||[],E.institutions||[],E.renewals||[],E.lapsed||[]).forEach(function(r){if(r.account_id)ids[r.account_id]=1;});});
    // Redraw when the answer lands later (always, in the app); an answer that comes back at once is used as is.
    var now=true;
    run('getGivingHistory',[Object.keys(ids)],function(r){if(window._shHistFor!==d)return;window._shHistX=r||{accounts:{},grants:{}};if(!now)_shRedraw();});
    now=false;}
  return window._shHistX;}

// Expanded accounts, kept across redraws.
function _shExpd(){return window._shExp||(window._shExp={});}
function _shIndToggle(lane){var s=window._shIndShut||(window._shIndShut={});if(s[lane])delete s[lane];else s[lane]=1;_shRedraw();}
function _shToggle(aid){_shExpd();if(window._shExp[aid])delete window._shExp[aid];else window._shExp[aid]=1;_shRedraw();}
function _shExpandAll(lane,on){_shExpd();(window._shLaneAids&&window._shLaneAids[lane]||[]).forEach(function(a){if(on)window._shExp[a]=1;else delete window._shExp[a];});_shRedraw();}

// The ladder, lowest first: an account row shows its most advanced live grant.
var _SH_RANK=['qualified lead','outreach made','in conversation','concept note','sent','final stages of approval','approved','signed'];
function _shRank(g){var s=String(g.status||'').toLowerCase();return _SH_RANK.indexOf(g.ask&&s==='asked'?'sent':s);}   // Asked: a person's Sent
// Stage as a sort value: the ladder's rung, an ended grant above Signed.
function _shStageSort(g){var r=_shRank(g);if(r>=0)return r;
  return /^(grant complete \/ ended|closed)$/i.test(g.status||'')?_SH_RANK.length:(g.status||'');}

// A grant from the history as a child row: its money in the three viewed years. `live` = it is
// still in play in another stage (an open ask, or Approved / Signed), not old or ended: it shows
// in full colour, and the account row names its stage ("also Approved").
function _shHistRow(b,yrs,lane){
  return {k:'hist',lane:lane,id:b.grant_id,g:b,live:_shRank(b)>=0,v:yrs.map(function(y){return (b.fy||{})[String(y)]||0;})};}
// What a grant has brought in up to the viewed year: its committed money, year by year.
var _SH_WON={approved:1,signed:1,'grant complete / ended':1,closed:1};
function _shWonToDate(b,yy){
  if(!b||!_SH_WON[String(b.status||'').toLowerCase()])return 0;
  var t=0;Object.keys(b.fy||{}).forEach(function(y){if(+y<=yy)t+=b.fy[y];});return t;}

// Giving till date. Money received (donations; giving_history.past_giving) when the account has
// any recorded; else, for a funder whose grant money was never entered as gifts, what its won
// grants committed up to the viewed year. Never the two added: a grant's tranches are its gifts.
function _shGiven(A,ent){var g=A.x&&A.x.given&&A.x.given[ent];return g?g.total:0;}
// Given in one year (yy = 26): gifts received in that year; with no gifts recorded at all, what
// the won grants committed in it (the same fallback as Giving till date).
function _shGivenIn(A,ent,yy){var g=A.x&&A.x.given&&A.x.given[ent];
  if(g)return (g.by_fy||{})[String(yy)]||0;
  return ((A.x&&A.x.grants)||[]).reduce(function(s,b){
    return s+((!b.entity||b.entity===ent)&&_SH_WON[String(b.status||'').toLowerCase()]?((b.fy||{})[String(yy)]||0):0);},0);}
function _shGrantsWon(A,c){return ((A.x&&A.x.grants)||[]).reduce(function(s,b){
  return s+((!b.entity||b.entity===c.ent)?_shWonToDate(b,c.yrs[1]):0);},0);}

// Group a lane's rows (_shLaneRows) into accounts, and attach each account's history.
function _shAccounts(rows,X,ent,yrs,lane){
  var m={},order=[],A=(X&&X.accounts)||{};
  rows.forEach(function(r){var k=r.aid||r.acct;
    if(!m[k]){m[k]={k:'acct',lane:lane,aid:r.aid,acct:r.acct,type:r.type,poc:r.poc,rs:[],v:[0,0,0],exp:0};order.push(k);}
    var a=m[k];a.rs.push(r);if(r.ind)a.ind=true;if(r.k!=='ghost')[0,1,2].forEach(function(j){a.v[j]+=r.v[j]||0;});
    a.exp+=r.exp!=null?r.exp:(r.k==='grant'?(r.v[1]||r.v[2]||0):0);});
  return order.map(function(k){var a=m[k];
    a.x=a.aid?A[a.aid]:null;
    a.gs=a.rs.filter(function(r){return r.k==='grant'||r.k==='ask';}).sort(function(p,q){return _shRank(q.g)-_shRank(p.g)||q.v[1]-p.v[1];});
    a.ghosts=a.rs.filter(function(r){return r.k==='ghost';});
    // Renewal and lapsed grants (giving_stages): the most urgent first, the soonest ending.
    a.rens=a.rs.filter(function(r){return r.k==='ren';}).sort(function(p,q){return String(p.g.end_date).localeCompare(String(q.g.end_date));});
    a.lead=a.gs[0]||null;a.one=a.rs.length===1&&a.rs[0].k!=='ghost'?a.rs[0]:null;
    var live={};a.gs.concat(a.rens).forEach(function(r){live[r.g.grant_id||r.id]=1;});
    a.briefs={};((a.x&&a.x.grants)||[]).forEach(function(b){a.briefs[b.grant_id]=b;});
    a.hist=((a.x&&a.x.grants)||[]).filter(function(b){return !live[b.grant_id]&&(!b.entity||b.entity===ent);})
      .map(function(b){return _shHistRow(b,yrs,lane);})
      .sort(function(p,q){return (q.live?1:0)-(p.live?1:0)||(q.live?_shRank(q.g)-_shRank(p.g):0);});
    a.others=a.hist.filter(function(r){return r.live;});
    return a;}).sort(lane==='renewals'||lane==='lapsed'?function(p,q){return q.exp-p.exp||q.v[1]-p.v[1];}:function(p,q){return q.v[1]-p.v[1]||q.v[2]-p.v[2]||q.v[0]-p.v[0];});}

// Money cell, read-only: grey for history, teal for an ask.
// Utilised, in a grant row's hover: the grant page's figure (budget_utilisation.utilised): actuals
// from the daily Budget pull, or the hand-entered amount for a grant the pull does not carry.
function _shUtilTip(g){if(!g||g.utilised_pct===''||g.utilised_pct==null)return '';
  var m=/^(\d{4})-(\d{2})$/.exec(g.utilised_through||''),mon=m?['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][+m[2]-1]+' '+m[1]:'';
  return '\nUtilised '+g.utilised_pct+'% of '+_yLabel(window.CUR_ENT,g.utilised_year)+' funds available ('+
    (g.utilised_source==='budget_app'?'actuals through '+mon+', Budget app':'as of '+(g.utilised_through||'—')+', entered by hand')+')';}
function _shMoney(v,cur,cls,tip){return v?'<span class="'+(cls||'')+'"'+(tip?' title="'+esc(tip)+'"':'')+'>'+esc(money(v,cur))+'</span>':'<span class="text-zinc-300">—</span>';}

// The columns after Account, per lane (the Status column and the received line are in
// giving_status.js). Each: h (header), tip, num (right-aligned), cur (the
// shaded viewed year), a(A) = the account row's cell, g(R) = a grant row's cell (R.k is 'grant'
// for a live grant, 'hist' for the history, 'ghost' for a renewal not started), t(rows) = the total,
// s(A) = the account row's sort value when its header is clicked (table_sort.js), where the text it
// shows would sort wrong: money and counts as numbers, dates as ISO dates, stage and priority by
// rank. A column without one sorts by its cell's text.
function _shCols(lane,c){
  var cur=c.cur,ed=function(R,f,html){return c.edit&&R.k==='grant'&&R.id?_shEd(R.id,f,html):html;};
  var one=function(A,fn){return A.one&&A.one.k==='grant'?fn(A.one):null;};
  var X=c.X,GX=(X&&X.grants)||{},wait='<span class="text-zinc-300">…</span>';
  var cols=[
    {h:'Type',a:function(A){var o=one(A,function(R){return ed(R,'grant_type',esc(R.g.grant_type||''));});
       return o!==null?o:'<span class="text-zinc-500">'+esc(A.type||'')+'</span>';},
     g:function(R){return R.k==='grant'?ed(R,'grant_type',esc(R.g.grant_type||'')):(R.k==='ren'?'<span class="text-zinc-500">'+esc(R.g.grant_type||'')+'</span>':'');}},
    {h:'FC',tip:'Which FCRA account the money lands in. Set per grant.',
     a:function(A){var o=one(A,function(R){return ed(R,'fc_nfc',esc(R.g.fc_nfc||''));});if(o!==null)return o;
       var f={};A.gs.forEach(function(r){if(r.g.fc_nfc)f[r.g.fc_nfc]=1;});var k=Object.keys(f).sort();return esc(k.length>1?'FC + NFC':(k[0]||''));},
     g:function(R){return R.k==='grant'?ed(R,'fc_nfc',esc(R.g.fc_nfc||'')):'<span class="text-zinc-400">'+esc(R.g.fc_nfc||'')+'</span>';}},
    // The account's FR POC (a grant's owner is its account's: server._grant_fr_poc). The loaded
    // history carries the account's own value, so an edit here shows at once.
    {h:'FR POC',tip:'The account’s FR POC: one person accountable for moving it. Click to change.',
     a:function(A){var v=A.x&&typeof A.x.fr_poc==='string'?A.x.fr_poc:A.poc,h='<span class="text-zinc-500 gpoc" title="'+esc(_who(v))+'">'+esc(_who(v))+'</span>';
       return c.edit&&A.aid&&A.x?_shAE(A,'fr_poc',v?h:''):h;},g:function(){return '';}},
    {h:lane==='renewals'?'Grant stage':'Stage',tip:'The account’s most advanced live grant; expand the row for every grant',
     s:function(A){var g=A.one&&A.one.k==='grant'?A.one.g:(A.lead&&A.lead.g);return g?_shStageSort(g):'';},
     a:function(A){var o=one(A,function(R){return ed(R,'status',_shChip(R.g));});if(o!==null)return o;
       if(A.lead&&A.lead.k==='ask')return _psStageCell(A.aid,A.lead.g.ask,c.edit);
       if(A.lead)return _shChip(A.lead.g)+(A.gs.length>1?' <span class="text-xs text-zinc-400">+'+(A.gs.length-1)+'</span>':'');
       if(A.rens.length)return _shRenChip(A.rens.slice().sort(function(p,q){return _shRank(q.g)-_shRank(p.g);})[0].g,lane)+(A.rens.length>1?' <span class="text-xs text-zinc-400">+'+(A.rens.length-1)+'</span>':'');
       if(!A.rs.length||A.rs[0].k==='ghost')return '<span class="text-amber-700 text-xs">Renewal not started</span>';
       return '<span class="text-zinc-500" title="'+esc(A.rs[0].tip||'')+'">'+esc(A.rs[0].stage||'')+'</span>';},
     g:function(R){if(R.k==='ren')return _shRenChip(R.g,lane);if(R.k==='ghost')return '<span class="text-amber-700 text-xs" title="'+esc('Ended '+R.g.end_date+'; no renewal linked. Open it to start the renewal or mark it Not renewing.')+'">Renewal not started</span>';
       return R.k==='grant'?ed(R,'status',_shChip(R.g)):(R.live?_shChip(R.g):'<span class="opacity-70">'+_shChip(R.g)+'</span>');}}];
  // Committed: each year is the committed amount (funds available, editable), with what has come in
  // that year under it (giving_status.js); next year's column shows where a renewal stands when
  // nothing is committed for it yet (committed_renewal.js). Pipeline calls the years "Ask".
  var crc=lane==='committed'?_crCol(c,GX,X,wait):null;
  var yearCols=function(pre){return c.yrs.map(function(yy,i){return {h:(pre||'')+c.labs[i],num:1,cur:i===1,
     tip:lane==='committed'?(i<2?'Committed for '+c.labs[i]+' (funds available: budgeted + carry forward). Under it, what came in that year: the account’s gifts, or on a grant row the gifts linked to the grant.':
       'Committed for '+c.labs[i]+'. For a grant ending in '+c.labs[1]+' with nothing committed yet: where its renewal stands.'):
       (i===1?'The viewed year: the ask':'For context: the year before and after'),
     s:function(A){return A.v[i]||'';},
     a:function(A){var m=A.one?_shAmt(A.one,i,yy,cur,c.edit):_shMoney(A.v[i],cur,lane==='committed'?'font-medium text-zinc-900':'text-teal-700',A.rs.length+' added together');
       if(!crc)return m;if(i===2&&!A.v[2])return crc.a(A);
       return m+(i<2&&X?_gsRecv(A.v[i],_gsAcctRcv(A,c.ent,yy),cur,'Received in '+c.labs[i]+' from this account'):'');},
     g:function(R){if(R.k==='grant'){var m=_shAmt(R,i,yy,cur,c.edit);if(!crc)return m;if(i===2&&!R.v[2])return crc.g(R);
         return m+(i<2?_gsRecv(R.v[i],_gsGrantRcv(R.g,yy),cur,'Gifts linked to this grant, received in '+c.labs[i]):'');}
       if(R.k==='ghost')return i===1&&R.last?'<span class="text-zinc-400 text-xs" title="Last year’s amount, for reference">last '+esc(money(R.last,cur))+'</span>':'';
       return _shMoney(R.v[i],cur,R.live||R.k==='ren'?'text-zinc-700':'text-zinc-400');},
     t:function(rows){return rows.reduce(function(s,A){return s+(A.v[i]||0);},0);}};});};
  var given={h:'Giving till date',num:1,tip:'What this account has given '+c.ent+' so far, across all its grants and gifts (money received). On a grant row: the grant’s committed money up to the viewed year.',
     s:function(A){return X?(_shGiven(A,c.ent)||_shGrantsWon(A,c)||''):'';},
     a:function(A){if(!X)return wait;var w=_shGrantsWon(A,c);
       return w&&!_shGiven(A,c.ent)?_shMoney(w,cur,'text-zinc-500','No gifts are recorded for this account, so this is what its grants committed up to '+c.labs[1]+'. Gifts and grant money are not added together: a grant\u2019s tranches are usually its gifts.')+' <span class="text-[10px] text-zinc-400">grants</span>':_askGiven(A.x,c.ent,cur);},
     g:function(R){if(R.k==='ghost')return '';var b=R.k==='hist'?R.g:(R.brief||null);var v=_shWonToDate(b,c.yrs[1]);
       return v?_shMoney(v,cur,'text-zinc-500','Committed to this grant up to '+c.labs[1]):'';},
     t:function(rows){return rows.reduce(function(s,A){return s+(_shGiven(A,c.ent)||_shGrantsWon(A,c));},0);}};
  // Given in the year before the viewed year and in the viewed year: money received, by year.
  var givenYr=function(i){var yy=c.yrs[i];return {h:'Given '+c.labs[i],num:1,tip:'What this account gave '+c.ent+' in '+c.labs[i]+' (money received). With no gifts recorded: what its won grants committed that year.',
     s:function(A){return X?(_shGivenIn(A,c.ent,yy)||''):'';},
     a:function(A){if(!X)return wait;var v=_shGivenIn(A,c.ent,yy);if(!v)return '';
       return _shMoney(v,cur,_shGiven(A,c.ent)?'text-zinc-700':'text-zinc-500')+(_shGiven(A,c.ent)?'':' <span class="text-[10px] text-zinc-400">grants</span>');},
     g:function(){return '';},t:function(rows){return rows.reduce(function(s,A){return s+_shGivenIn(A,c.ent,yy);},0);}};};
  var type=cols[0],fc=cols[1],owner=cols[2],stage=cols[3];
  // Account-level cells read the account's history (giving_history); '…' until it lands.
  var acc=function(fn){return function(A){return A.x?fn(A.x,A):(X?'':wait);};},none=function(){return '';};
  var txt=function(v,cls){return v?'<span class="'+(cls||'text-zinc-600')+'" title="'+esc(v)+'">'+esc(v)+'</span>':'';};
  // Click to edit an account value (giving_edit.js); read-only for viewers.
  var ae=function(A,f,html){return c.edit?_shAE(A,f,html):html;};
  // The Cultivation lead fields (Dec 2026 sheet "Cultivation lead fields", #1–#17), one column
  // each. Introduced by, Priority, its reason and Funder interests are set on the account page's
  // Cultivation card; the next step and its owner are the account's soonest open task.
  var intro={h:'Introduced by',tip:'Who brought us to this funder. Click to edit.',a:acc(function(x,A){return ae(A,'introduced_by',txt(x.introduced_by));}),g:none};
  // Board POC: the board member who sponsors the account (a staff id, a name, or a pair; _who names them).
  var board={h:'Board POC',tip:'The board member who sponsors this account. Click to edit.',
     a:acc(function(x,A){return ae(A,'board_poc',x.board_poc?txt(_who(x.board_poc)):'');}),g:none};
  var actor={h:'Next step owner',tip:'Who does the next step: the assignee of the soonest open task',
     a:acc(function(x,A){return ae(A,'task',x.next_step&&x.next_step.assignee?txt(_who(x.next_step.assignee)):'');}),g:none};
  var pri={h:'Priority',tip:'How much we want this funder: H / M / L. Click to edit.',
     s:function(A){return (A.x&&{H:3,M:2,L:1}[A.x.priority])||'';},
     a:acc(function(x,A){return ae(A,'priority',x.priority?_cultPri({priority:x.priority}):'');}),g:none};
  var why={h:'Priority reason',tip:'Why this priority: size of potential gift, strong fit, warm intro, timing, low fit, unresponsive, small ticket',
     a:acc(function(x,A){return ae(A,'priority_reason',txt(x.priority_reason,'text-zinc-500 text-xs'));}),g:none};
  var step={h:'Next step',tip:'The soonest open task on this account, with its due date (red when late). Click to open it, or to add one.',
     s:function(A){var t=A.x&&A.x.next_step;return t?(t.deadline||''):'';},   // by due date, soonest first
     a:function(A){return A.x?ae(A,'task',_askStep(A.x.next_step)):(X?_askStep(null):wait);},g:none};
  var heardS=function(A){return (A.x&&A.x.last_heard)||'';};
  var heardTip='The last real contact: an email or WhatsApp from them, a note written up on the account or one of its contacts, or a meeting held. What we sent with no reply does not count.';
  // Days since the last interaction, "never" when there has been none; the date is in the hover.
  var since={h:'Days since',num:1,tip:'Days since the last interaction; amber past 90. '+heardTip,
     s:function(A){var n=A.x&&A.x.last_heard?A.x.last_heard_days:null;return n==null?'':+n;},
     a:acc(function(x){return x.last_heard?'<span title="'+esc(_shDate(x.last_heard)+' · '+_shHeardTip(x.last_heard_from))+'">'+_askDays(x.last_heard_days,90)+'</span>':
       '<span class="text-zinc-400 text-xs" title="No email or WhatsApp from them, no note and no meeting held">never</span>';}),g:none};
  var interests={h:'Funder interests',tip:'What they fund: geography, theme, grade, ticket size. Click to edit.',
     a:acc(function(x,A){return ae(A,'funder_interests',txt(x.funder_interests,'text-zinc-500 text-xs'));}),g:none};
  var dm={h:'Decision maker',tip:'The person tagged Decision maker on the account, else its Grant Lead',
     a:acc(function(x,A){return ae(A,'decision_maker',x.decision_maker?'<span class="text-zinc-600" title="'+esc(x.decision_maker_role)+'">'+esc(x.decision_maker)+'</span>':'');}),g:none};
  var inStage={h:'In stage since',tip:'The date the stage last changed, and days since (the history starts in June 2026; amber past 90 days)',
     s:function(A){var gx=A.lead&&(A.lead.g.ask||GX[A.lead.id]);return (gx&&gx.stage_since)||'';},
     a:function(A){var gx=A.lead&&(A.lead.g.ask||GX[A.lead.id]);if(!gx)return X?'':wait;return '<span class="text-zinc-500 text-xs">'+esc(_shDate(gx.stage_since))+'</span> '+_askDays(gx.in_stage_days,90);},
     g:function(R){var gx=R.k==='grant'&&GX[R.id];return gx?'<span class="text-zinc-500 text-xs">'+esc(_shDate(gx.stage_since))+'</span> '+_askDays(gx.in_stage_days,90):'';}};
  var decision={h:'Decision date',tip:'When the donor decides: the funder’s budget cycle (the soonest, with several asks)',
     s:function(A){return A.gs.map(function(r){return r.g.decision_date||'';}).filter(Boolean).sort()[0]||'';},
     a:function(A){var o=one(A,function(R){return ed(R,'decision_date',esc(_shDate(R.g.decision_date)));});if(o!==null)return o;
       return esc(_shDate(A.gs.map(function(r){return r.g.decision_date||'';}).filter(Boolean).sort()[0]||''));},
     g:function(R){return R.k==='grant'?ed(R,'decision_date',esc(_shDate(R.g.decision_date))):'';}};
  // Committed: the last interaction as one cell, date and days (Dec 2026).
  var heard={h:'Last interaction',tip:heardTip,s:heardS,
     a:acc(function(x){return x.last_heard?'<span class="text-zinc-500 text-xs" title="'+esc(_shHeardTip(x.last_heard_from))+'">'+esc(_shDate(x.last_heard))+'</span> '+_askDays(x.last_heard_days,90):'<span class="text-zinc-400 text-xs">never</span>';}),g:none};
  // Renewals and Lapsed (giving_stages): when a grant ends or ended, and what is at stake.
  var ends={h:lane==='lapsed'?'Last gave':'Ends',tip:lane==='lapsed'?'When the grant ended, or the donor\u2019s last gift':'When the grant ends (days left; rose inside six months)',
     s:function(A){var r=A.rens[0];return r?r.g.end_date:((A.rs[0]&&A.rs[0].i&&A.rs[0].i.last_date)||'');},
     a:function(A){var r=A.rens[0];if(r)return '<span class="text-zinc-600 text-xs">'+esc(_shDate(r.g.end_date))+'</span>'+(lane==='renewals'?' '+_askDays(r.g.days_left,null):'');
       var i=A.rs[0]&&A.rs[0].i;return i&&i.last_date?'<span class="text-zinc-500 text-xs">'+esc(_shDate(i.last_date))+'</span>':'';},
     g:function(R){return R.k==='ren'?'<span class="text-zinc-500 text-xs">'+esc(_shDate(R.g.end_date))+'</span>':'';}};
  var upFor={h:lane==='lapsed'?'Last amount':'Up for renewal',num:1,
     tip:lane==='lapsed'?'What the grant held in its last year, or what the donor gave in the last year they gave':
       'What we expect to renew: this year\u2019s amount; for a donor, the amount set on their page, else their last gift again',
     s:function(A){return A.exp||'';},
     a:function(A){return _shMoney(A.exp,cur,lane==='lapsed'?'text-zinc-600':'font-medium text-amber-800');},
     g:function(R){return R.exp?_shMoney(R.exp,cur,'text-zinc-600'):'';},
     t:function(rows){return rows.reduce(function(s,A){return s+(A.exp||0);},0);}};
  // Status (committed): red / amber / green and the flags behind it (giving_status.js).
  var gsOf=function(A){return A.gs.map(function(r){return r.g;});};
  var status={h:'Status',tip:'Red / amber / green: the worst health of the account’s committed grants, then the open flags behind it, red first (reports, documents, budget, renewal, a donor concern from the channel). Hover for every flag and its detail.',
     s:function(A){return _gsSort(gsOf(A));},a:function(A){return _gsCell(gsOf(A));},g:function(R){return R.k==='grant'?_gsCell([R.g]):'';}};
  // Weighted (pipeline): each ask at its stage's probability (giving_stages `w`), what the tile adds up.
  var wsum=function(A){return A.gs.reduce(function(s,r){return s+(r.g.w||0);},0);};
  var weighted={h:'Weighted',num:1,tip:'The ask at its stage’s probability of landing: what the Pipeline tile adds up',
     s:function(A){return wsum(A)||'';},a:function(A){return _shMoney(wsum(A),cur,'text-zinc-600');},
     g:function(R){return R.k==='grant'&&R.g.w?_shMoney(R.g.w,cur,'text-zinc-600'):'';},
     t:function(rows){return rows.reduce(function(s,A){return s+wsum(A);},0);}};
  // The next move (giving_status.js) and the AI summary's standing (Donor summary), both from
  // the account's history.
  var move={h:'Next move',tip:'The most urgent step for this account, chosen by the CRM from its tasks, reports, renewal dates, decision dates and last contact: red now, amber soon, green on track. Hover for the CRM\u2019s own line.',
     s:function(A){return _gmSort(A.x);},a:acc(function(x,A){return _gmCell(x,A.aid);}),g:none};
  var dsum={h:'Donor summary',tip:'Where the relationship stands: the AI account summary, refreshed overnight',
     a:acc(function(x){return txt(x.summary,'text-zinc-500 text-xs');}),g:none};
  var needs={h:'',a:function(A){return A.aid?_needsSlot(A.aid,(c.counts||{})[A.aid]||0):'';},g:none};
  // Every stage starts with Stage (frozen beside Account); the order after it is the Dec 2026
  // mock-up's, worked through with the FR team.
  // The Renewal field (committed_renewal.js): Renewal required, or the renewal grant and its stage.
  var renewal={h:'Renewal stage',tip:'Renewal required, or Renewal grant created with a link to that grant and the stage it has reached. A grant stays here until its renewal is approved, or it is marked No renewal needed. Click to change. Separate from the grant\u2019s own status.',
     a:function(A){if(A.rens.length>1)return '<span class="text-xs text-zinc-600">'+esc(_crCount(A.rens.map(function(r){return r.g;}),A.ind))+'</span>';
       if(A.rens.length)return _crField(A.rens[0].g,A.rens[0].ind,c.edit&&!!X);
       if(A.rs[0]&&A.rs[0].due&&A.rs[0].i.ask)return _psStageCell(A.aid,A.rs[0].i.ask,c.edit);   // asked already
       return A.rs[0]&&A.rs[0].due?'<span class="text-zinc-500" title="'+esc(A.rs[0].tip||'')+'">'+_crNotStarted(true)+'</span>':'';},
     g:function(R){return R.k==='ren'?_crField(R.g,R.ind,c.edit&&!!X):'';}};
  if(lane==='renewals'){
    cols=[stage,renewal,move,step,actor,owner,ends,upFor].concat(yearCols()).concat([type,fc,heard,given]);
  }else if(lane==='lapsed'){
    cols=[stage,move,ends,upFor,owner,heard,given,type,fc,step,actor];
  }else if(lane==='committed'){
    cols=[stage,status,move,step,actor,given].concat(yearCols()).concat([type,fc,owner,heard,needs]);
  }else if(lane==='pipeline'){
    var yc=yearCols('Ask ');
    cols=[stage,yc[1],weighted,move,step,actor,decision,since,inStage,dsum,owner,board,pri,dm,given,givenYr(0),givenYr(1),yc[0],yc[2],fc,type,intro,interests,why];
  }else{
    var askI=function(A){return A.v[1]?1:(A.v[2]?2:1);};
    var ask={h:'Potential ask',num:1,cur:1,tip:'What we expect to ask, in the year we expect it: '+c.labs[1]+', else '+c.labs[2],
       s:function(A){return A.v[askI(A)]||'';},
       a:function(A){var i=askI(A);return A.one?_shAmt(A.one,i,c.yrs[i],cur,c.edit):_shMoney(A.v[i],cur,'text-teal-700');},
       g:function(R){return R.k==='grant'?_shAmt(R,R.v[1]?1:2,c.yrs[R.v[1]?1:2],cur,c.edit):'';},
       t:function(rows){return rows.reduce(function(s,A){return s+(A.v[askI(A)]||0);},0);}};
    var close={h:'Expected closure',tip:'The year the ask sits in. Move the amount to another year to change it.',
       s:function(A){var i=askI(A);return A.v[i]?c.yrs[i]:'';},
       a:function(A){var i=askI(A);return A.v[i]?'<span class="text-zinc-600">'+esc(c.labs[i])+'</span>':'';},
       g:function(R){var i=R.v[1]?1:(R.v[2]?2:0);return R.k==='grant'&&R.v[i]?esc(c.labs[i]):'';}};
    cols=lane==='prospecting'?[stage,move,pri,dsum,since,step,actor,owner,board,intro,inStage,interests,why,type,given]:
      [stage,move,pri,dsum,since,step,actor,owner,board,inStage,given,ask,why,dm,givenYr(0),givenYr(1),type,fc,close,decision];
  }
  return cols;}

function _givingSheet(ctx){
  var yrs=_shYears(ctx.ent,ctx.back),labs=[ctx.back+1,ctx.back,ctx.back-1].map(function(b){return _fyLabel(ctx.ent,b);});
  var X=_shHist(ctx.d||window._dashData||{}),c={ent:ctx.ent,cur:ctx.cur,yrs:yrs,labs:labs,edit:_canEdit(),counts:ctx.counts||{},X:X};
  _shSetOpts(ctx.cur);window._shLaneAids={};
  var h='';
  ctx.lanes.forEach(function(L){
    var rows=(L.rows||[]).slice();
    if(!rows.length&&ctx.lanes.length>1)return;
    var accts=_shAccounts(rows,X,ctx.ent,yrs,L.lane),cols=_shSized(_shCols(L.lane,c));
    // A clicked header sorts the account rows (table_sort.js); each account's grants stay under it.
    // The sort columns: Account, then the lane's columns by position (a blank header, the needs
    // slot, does not sort), each sorting by its s(A), else by the text it shows.
    var sk='gsheet:'+L.lane,tcols=[{id:'acct',label:'Account',val:function(A){return A.acct||'';},
      title:'Click to sort; again to reverse; a third time for the sheet\u2019s own order'}].concat(cols.map(function(k,i){
      return {id:i,label:esc(k.h),cls:(k.num?'text-right':'')+(k.cur?' gcur':'')+' '+k.cls,title:k.tip,
              val:function(A){return k.s?k.s(A):_tsText(k.a(A));}};}));
    var srt=function(list){return _tsRows(sk,list,tcols);};
    // Prospecting: those we have reached out to first, then the qualified leads
    // (modules/cultivation_split.js). A sort orders each group on its own, so the two headings stay.
    // Individuals (Dec 2026): people sit in one group at the end of every stage, whether their money
    // is gifts or a grant. The two Prospecting groups are the organisations'.
    var inds=srt(accts.filter(function(A){return A.ind;})),orgs=accts.filter(function(A){return !A.ind;});
    var cs=L.lane==='prospecting'?_cultOrder(orgs):null;
    orgs=cs?srt(cs.accts.slice(0,cs.nWorked)).concat(srt(cs.accts.slice(cs.nWorked))):srt(orgs);if(cs)cs.accts=orgs;
    accts=orgs.concat(inds);
    window._shLaneAids[L.lane]=accts.map(function(a){return a.aid;}).filter(Boolean);
    var nCol=cols.length+1+(ctx.sel?1:0);
    h+='<div class="card ring-soft mb-4 overflow-hidden"><div class="overflow-x-auto scroll-thin"><table class="modern no-sort gsheet" data-lane="'+L.lane+'" data-freeze="'+(ctx.sel?3:2)+'"><thead><tr>'+
      (ctx.sel?'<th style="width:26px;"></th>':'')+_tsHead(sk,tcols,{redraw:'_shRedraw'})+'</tr></thead><tbody>';
    var nAsk=accts.reduce(function(s,a){return s+a.rs.filter(function(r){return r.k!=='ghost';}).length;},0);
    var exp=_shExpd(),anyOpen=accts.some(function(a){return exp[a.aid];});
    // The stage's name on a line of its own across the table, then its totals on a short Total row:
    // the name in the Account column would stretch it (the giving columns come right after it).
    h+='<tr class="glane"><td colspan="'+nCol+'">'+esc(_SH_LANE_LABEL[L.lane]||L.lane)+' · '+accts.length+' account'+(accts.length===1?'':'s')+
      (nAsk!==accts.length?', '+nAsk+' rows':'')+
      ' <a class="normal-case font-normal text-teal-700 hover:underline cursor-pointer ml-2" onclick="_shExpandAll(\''+L.lane+'\','+(anyOpen?'false':'true')+')">'+(anyOpen?'collapse all':'expand all')+'</a></td></tr>';
    if(cols.some(function(k){return k.t;}))
      h+='<tr class="gtotal">'+(ctx.sel?'<td></td>':'')+'<td>Total</td>'+
        cols.map(function(k){var v=k.t?k.t(accts):0;return '<td class="'+(k.num?'text-right num':'')+(k.cur?' gcur':'')+'">'+(v?esc(money(v,ctx.cur)):'')+'</td>';}).join('')+'</tr>';
    var drawAcct=function(A,i,ind){
      if(!ind)h+=_cultHead(cs,i,nCol);
      // Expandable when there is more than the row already shows: a second grant, an earlier one, a renewal to start.
      var open=!!exp[A.aid],canOpen=A.aid&&(A.gs.length+A.ghosts.length+A.rens.length+A.hist.length>(A.one&&A.one.k!=='gift'&&A.one.k!=='person'?1:0));
      var ids=A.gs.map(function(r){return r.id;}).filter(Boolean).join(',');
      var chev=canOpen?'<span class="inline-block w-3 text-zinc-400">'+(open?'▾':'▸')+'</span>':'<span class="inline-block w-3"></span>';
      var sub=A.gs.length>1?A.gs.length+' grants':(A.gs.length?(A.gs[0].k==='ask'?'':_issGrantName(A.gs[0].g)):(A.ghosts.length?_issGrantName(A.ghosts[0].g):
        (A.rens.length>1?A.rens.length+' grants':(A.rens.length?_issGrantName(A.rens[0].g):''))));
      var nOld=A.hist.length-A.others.length;
      // A placeholder grant named after its stage ("Cultivation") says nothing the row does not.
      if(String(sub).toLowerCase()===String(_SH_LANE_LABEL[L.lane]||L.lane).toLowerCase())sub='';
      if(A.others.length)sub+=(sub?' · ':'')+A.others.length+' other stage'+(A.others.length>1?'s':'');
      if(nOld)sub+=(sub?' · ':'')+nOld+' earlier';
      var link=A.aid?'<a class="text-teal-700 hover:underline cursor-pointer" onclick="event.stopPropagation();go(\'donor\',\''+esc(A.aid)+'\')">'+esc(A.acct)+'</a>':esc(A.acct);
      var to=canOpen?"_shToggle('"+esc(A.aid)+"')":(A.one&&(A.one.k==='grant'||A.one.k==='ren')?"go('grant','"+esc(A.one.id)+"')":(A.aid?"go('donor','"+esc(A.aid)+"')":''));
      h+='<tr class="gacct'+(to?' click':'')+(A.rs.every(function(r){return r.k==='ghost';})?' gghost':'')+'"'+(to?' onclick="if(!_shCell(event))'+to+'"':'')+'>'+
        (ctx.sel?'<td onclick="event.stopPropagation()">'+(ids?'<input type="checkbox" title="Select this account’s grants" onchange="_gtoggleMany(\''+esc(ids)+'\',this.checked)">':'')+'</td>':'')+
        '<td class="gname'+(ind?' pl-6':'')+'" title="'+esc(A.acct)+'">'+chev+link+
          (A.gs.some(function(r){return (r.g||{}).mirror==='1';})?' '+_crMirrorChip():'')+(sub?'<div class="gsub" title="'+esc(sub)+'">'+esc(sub)+'</div>':'')+'</td>'+
        cols.map(function(k){return '<td class="'+(k.num?'text-right':'')+(k.cur?' gcur':'')+(k.cls?' '+k.cls:'')+'">'+k.a(A)+'</td>';}).join('')+'</tr>';
      if(!open)return;
      A.gs.filter(function(r){return r.k==='grant';}).concat(A.ghosts,A.rens,A.hist).forEach(function(R){
        R.brief=R.brief||A.briefs[R.id]||null;
        var g=R.g||{},b=R.brief||g,ren=b.renews_grant_id&&A.briefs[b.renews_grant_id];
        var nm=_issGrantName(g),term=[g.start_date,g.end_date].filter(Boolean).map(function(d){return String(d).slice(0,7);}).join(' → ');
        h+='<tr class="gkid click'+(R.k==='hist'&&!R.live?' ghist':'')+(R.k==='ghost'?' gghost':'')+'" onclick="if(!_shCell(event))go(\'grant\',\''+esc(R.id)+'\')">'+
          (ctx.sel?'<td onclick="event.stopPropagation()">'+(R.k==='grant'?'<input type="checkbox" title="Select grant" onchange="_gtoggleMany(\''+esc(R.id)+'\',this.checked)">':'')+'</td>':'')+
          '<td class="gname" title="'+esc((g.grant_name||'')+(g.grant_code?' ('+g.grant_code+')':'')+(term?'\n'+term:'')+(ren?'\nRenews '+(ren.grant_name||ren.grant_code):'')+_shUtilTip(g))+'">'+
            '<span class="text-zinc-600">'+esc(nm)+'</span>'+(ren?' <span class="text-[11px] text-teal-700" title="Renews '+esc(ren.grant_name||'')+'">↻</span>':'')+
            (g.mirror==='1'?' '+_crMirrorChip():'')+
            (term?'<span class="gterm">'+esc(term)+'</span>':'')+'</td>'+
          cols.map(function(k){return '<td class="'+(k.num?'text-right':'')+(k.cur?' gcur':'')+(k.cls?' '+k.cls:'')+'">'+k.g(R)+'</td>';}).join('')+'</tr>';});
    };
    // The Individuals group: open by default, its row carrying their sums.
    orgs.forEach(function(A,i){drawAcct(A,i);});
    if(inds.length){var shut=(window._shIndShut||{})[L.lane];
      h+='<tr class="gacct gindgrp click" onclick="_shIndToggle(\''+L.lane+'\')">'+(ctx.sel?'<td></td>':'')+
        '<td class="gname" title="Individual donors: click to '+(shut?'show':'hide')+' them"><span class="inline-block w-3 text-zinc-400">'+(shut?'\u25b8':'\u25be')+'</span><b>Individuals</b>'+
        '<div class="gsub">'+inds.length+' '+(inds.length===1?'person':'people')+'</div></td>'+
        cols.map(function(k){var v=k.t?k.t(inds):0;return '<td class="'+(k.num?'text-right num':'')+(k.cur?' gcur':'')+'">'+(v?'<b>'+esc(money(v,ctx.cur))+'</b>':'')+'</td>';}).join('')+'</tr>';
      if(!shut)inds.forEach(function(A,i){drawAcct(A,i,1);});}
    if(!accts.length)h+='<tr><td colspan="'+nCol+'" class="text-center py-10 text-zinc-400 text-sm">Nothing here yet.</td></tr>';
    h+='</tbody></table></div></div>';});
  if(!h)h='<div class="card ring-soft mb-4 p-10 text-center text-zinc-400 text-sm">Nothing here yet.</div>';
  return h;}

// ── Editing ──
function _shGrant(id){var d=window._dashData,p=d&&d.pipeline,out=null;
  Object.keys(p||{}).forEach(function(e){(p[e].grants||[]).forEach(function(g){if(g.grant_id===id)out=g;});});return out;}
// Redraw from the cached payload, holding the scroll position.
// Redraw the sheet in place: the page's scroll AND each lane's own sideways scroll. The sheets are
// wider than the screen, so restoring only window.scrollY snapped every edit back to the first
// column (FR call, 21 Dec 2026).
function _shScrollers(){var o={};(document.querySelectorAll?document.querySelectorAll('table.gsheet'):[]).forEach(function(t){
  var w=t.parentNode;if(w)o[t.getAttribute('data-lane')||'']=w;});return o;}
function _shRedraw(){var y=window.scrollY,x={},b=_shScrollers();
  Object.keys(b).forEach(function(k){x[k]=b[k].scrollLeft;});
  _dashView(window._dashData);
  var a=_shScrollers();Object.keys(x).forEach(function(k){if(a[k]&&x[k])a[k].scrollLeft=x[k];});
  window.scrollTo(0,y);}
// A stage change is the one edit that moves a row out of sight, so it offers Undo for 6 s.
function _shUndoToast(msg,undo){
  var t=document.createElement('div');
  t.className='fixed bottom-5 left-1/2 -translate-x-1/2 z-[80] px-4 py-2 rounded-lg shadow-lg text-sm bg-emerald-700 text-white flex items-center gap-3';
  t.innerHTML='<span></span><button class="px-2 py-0.5 rounded border border-white/60 font-medium hover:bg-white/10">Undo</button>';
  t.firstChild.textContent='✓ '+msg;
  var gone=function(){if(t.parentNode)t.remove();};
  t.lastChild.onclick=function(){gone();undo();};
  document.body.appendChild(t);setTimeout(gone,6000);}
function _shSave(id,field,val,el,after,noUndo){
  if(el)el.disabled=true;
  var g0=_shGrant(id),prev=g0?(g0[field]||''):'';
  runF('setInlineField',['grant',id,field,val],function(res){
    if(el)el.disabled=false;
    if(!res||!res.ok){_toast('Save failed',true);_shRedraw();return;}
    var g=_shGrant(id);if(!g){_toast(field.replace(/_/g,' ')+' saved');return;}
    var from=_shLane(g);g[field]=val;if(after)after(g);
    var to=_shLane(g),name=g.grant_code||g.grant_name||'Grant';
    if(field==='status'){
      var msg=name+' → '+val+(from===to?'':(to?' · moved to '+_SH_LANE_LABEL[to]:' · left the open stages'));
      if(noUndo)_toast(msg,false,true);else _shUndoToast(msg,function(){_shSave(id,'status',prev,null,null,true);});
      _shRedraw();}
    else{_shRedraw();_toast(field.replace(/_/g,' ')+' saved',false,true);}},
    function(){if(el)el.disabled=false;_shRedraw();});}
// Click (or Enter) on a value: swap in ONE editor. A choice saves; Esc or leaving the editor
// unchanged puts the text back.
function _shOpen(el,ev){
  if(ev){ev.stopPropagation();ev.preventDefault&&ev.preventDefault();}
  var id=el.getAttribute('data-id'),f=el.getAttribute('data-f'),g=_shGrant(id);if(!g)return;
  var m=/^fy(\d+)_amount$/.exec(f);if(m)return _shAmtEdit(el,id,+m[1]);
  var cur=g[f]||'',ctl,done=false,back=function(){if(!done){done=true;if(ctl.parentNode)ctl.replaceWith(el);}};
  if(f==='decision_date'){ctl=document.createElement('input');ctl.type='date';ctl.value=String(cur).slice(0,10);}
  else{
    ctl=document.createElement('select');
    var opts=(window._SH_OPTS||{})[f]||[],h='';
    if(f==='status'){
      // Grouped by the lane each stage lands in, so where a row will move is plain before it moves.
      // The groups come from _shLane's answers, so a lane missing from the order below still shows, last.
      var G={},order=['committed','renewals','pipeline','cultivation','prospecting','lapsed',''];
      opts.forEach(function(o){var l=_shLane({status:o.value,amount:1});(G[l]=G[l]||[]).push(o);});
      order.concat(Object.keys(G).filter(function(l){return order.indexOf(l)<0;})).forEach(function(l){
        if(G[l])h+='<optgroup label="'+esc(l?_SH_LANE_LABEL[l]||l:'Off the sheet')+'">'+G[l].map(function(o){
          return '<option value="'+esc(o.value)+'"'+(o.value===cur?' selected':'')+'>'+esc(o.label)+'</option>';}).join('')+'</optgroup>';});
    }else h='<option value=""'+(cur?'':' selected')+'>—</option>'+opts.map(function(o){
      return '<option value="'+esc(o.value)+'"'+(o.value===cur?' selected':'')+'>'+esc(o.label)+'</option>';}).join('');
    if(cur&&!opts.some(function(o){return o.value===cur;}))h+='<option value="'+esc(cur)+'" selected>'+esc(cur)+'</option>';
    ctl.innerHTML=h;}
  ctl.className='shc';
  ctl.onclick=function(e){e.stopPropagation();};
  ctl.onchange=function(){if(done)return;var v=ctl.value;if(v===String(cur).slice(0,f==='decision_date'?10:undefined)){back();return;}done=true;_shSave(id,f,v,ctl);};
  ctl.onkeydown=function(e){if(e.key==='Escape'){e.stopPropagation();back();}};
  ctl.onblur=function(){setTimeout(back,150);};
  el.replaceWith(ctl);ctl.focus();
  try{if(ctl.showPicker)ctl.showPicker();}catch(e){}}
// A year cell: edits the BUDGETED half (fyNN_amount). The cell shows budgeted + carry, so a
// grant with a carry forward shows more than the number being typed; the hover says so.
function _shAmtEdit(span,id,yy){
  var g=_shGrant(id);if(!g)return;
  var i=yy-_shYears(window.CUR_ENT||'AF India',window.CUR_DSH_BACK||0)[0],b=(g.yr_budgeted||[])[i]||0;
  var inp=document.createElement('input');inp.type='number';inp.step='any';inp.value=b||'';inp.className='shc text-right';inp.style.width='7rem';
  var done=false;
  var finish=function(save){if(done)return;done=true;var v=inp.value.trim();
    if(!save||String(+v||0)===String(b)){inp.replaceWith(span);return;}
    _shSave(id,'fy'+yy+'_amount',v,inp,function(g){var n=+v||0;g['fy'+yy+'_amount']=v;
      g.yr_budgeted=(g.yr_budgeted||[0,0,0]).slice();g.yr_budgeted[i]=n;
      if(i===1){g.budgeted=n;g.amount=n+((g.yr_carry||[])[1]||0);}});};
  inp.onclick=function(e){e.stopPropagation();};
  inp.onkeydown=function(e){if(e.key==='Enter')finish(true);if(e.key==='Escape')finish(false);};
  inp.onblur=function(){finish(true);};
  span.replaceWith(inp);inp.focus();inp.select();}
