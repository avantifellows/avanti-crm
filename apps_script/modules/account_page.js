// The account page, #donor/<id> (renderDonor / _drawDonor). Moved out of Preview.html on
// 18 Dec 2026, when it became ONE column like the grant page (Akshay: "do a similar redesign of
// the account page"); since PR 8 of the grant page redesign (21 Dec 2026) it is drawn like the
// grant page: every box open (box.js), the "On this page" rail on the left (page_rail.js, a
// "Jump to" dropdown under 1100px). Top to bottom:
//   Needs attention · Tasks · Details · People · Grants · Giving · Fundraisers ·
//   Reporting · Meetings and events · Comms · Notes · Summary · Activity.
// An individual donor's page puts Giving before Asks and leaves out what is empty for them.
//
// Needs attention is the account's flags grouped by grant (account_issues.js, from
// grant_view.getAccountIssues): each line opens the grant AT the box that fixes it, the AI concern
// and an account-level report show once under "Whole account", and the counts are Giving's.
// Board POC sits beside FR POC, in the header and in Details.
//
// What went where (18 Dec): the five KPI tiles became one summary line under the name (each
// figure jumps to its box); the nine tabs became boxes; the right rail (Who to talk to,
// Cultivation, Details, Engagement, Institution) became Details and People; each header button
// moved into the box it acts on (+ Add grant in Grants, + Contact and Assign in People,
// Giving page in Giving, KB in Summary). Every field edits in place; since 22 Dec 2026 that
// includes the name, website domain, Drive folder, location note, Discord channel and imported
// notes, and archiving (account_edit.js), so there is no Edit account button: the form is for
// adding an account.

// Old tab names still arrive from elsewhere (window._dTab='comms' from the Comms plan grid):
// each now jumps to its section.
// The 18 Dec keys (atasks, agrants…) still arrive from old links: each maps to its box.
var _A_TAB={overview:'attention',tasks:'tasks',giving:'grants',reporting:'reporting',events:'meetings',
  comms:'comms',contacts:'people',activity:'activity',fundraisers:'fundraisers',
  atasks:'tasks',adetails:'details',apeople:'people',agrants:'grants',agiving:'giving',afundraisers:'fundraisers',
  areporting:'reporting',ameetings:'meetings',acomms:'comms',anotes:'notes',asummary:'summary',aactivity:'activity'};

function renderDonor(aid){busy();run('getDonorFull',[aid],function(p){
  p._aid=aid;window._dP=p;
  if(window._scrollToActivity){window._scrollToActivity=false;window._dTab='activity';}
  _drawDonor();
});}
// Kept for callers of the old tabs: opens and scrolls to that section.
function _dTabSet(t){var k=_A_TAB[t]||t;if(window._pgJump)_pgJump(k);}

// Giving vehicle (giving_vehicle.py): a family foundation / named DAF that is really one
// person giving. The people behind it count as individual donors for comms; its staff don't.
function _setGivingVehicle(aid,val){
  run('setGivingVehicle',[aid,val],function(r){
    if(!r||r.error){_toast(r&&r.error?r.error:'Failed',true);return;}
    var _a=(window._dP||{}).account;if(_a){_a.giving_vehicle=r.giving_vehicle;_a.vehicle_people=r.vehicle_people;}
    _toast(r.giving_vehicle?'Marked as '+r.giving_vehicle+' — tick the person behind it in People':'No longer a giving vehicle');
    _aRedraw();
  });
}
function _setVehiclePerson(aid,cid,on){
  run('setVehiclePerson',[aid,cid,on],function(r){
    if(!r||r.error){_toast(r&&r.error?r.error:'Failed',true);return;}
    var _a=(window._dP||{}).account;if(_a){_a.giving_vehicle=r.giving_vehicle;_a.vehicle_people=r.vehicle_people;}
    _toast(on?'Counted as an individual donor':'No longer counted as a donor here');
    _aRedraw();
  });
}
function _setAccountType(aid,val){
  run('setAccountType',[aid,val],function(r){
    if(!r||r.error){_toast(r&&r.error?r.error:'Failed',true);return;}
    if(window._curAcctObj)window._curAcctObj.type=r.type;
    var _a=(window._dP||{}).account;if(_a)_a.type=r.type;
    _toast('Account type set to '+(r.type||'—'));
  });
}
// Open the donor's public giving page (no-login link showing their giving + receipt
// downloads). AF USA and AF India donors alike: the page carries each organisation's own
// gifts, total and branding (donor_portal.py). Visible to every user.
function _openGivingPage(aid){
  run('getDonorPageUrl',[aid],function(r){
    if(!r||r.error){_toast(r&&r.error?r.error:'Failed',true);return;}
    window.open(location.origin+r.path,'_blank');
  });
}
// Redraw from the cached payload, keeping the scroll position (an edit should not jump the page).
function _aRedraw(){var y=window.scrollY||0;_drawDonor();window.scrollTo(0,y);}

// A line at the top of a box: a sub-heading (blank inside a box, whose own title says it), a
// quiet note, and the box's buttons on the right.
function _aHead(title,sub,btns){
  if(!title&&!sub&&!btns)return '';
  return '<div class="flex items-center justify-between gap-3 flex-wrap mb-2"><div class="text-xs '+(title?'uppercase tracking-wider font-semibold text-zinc-500':'text-zinc-500')+'">'+(title||'')+
    (sub?(title?' <span class="text-zinc-400 font-normal normal-case">· ':'<span>')+sub+'</span>':'')+'</div>'+(btns?'<div class="flex items-center gap-2 flex-wrap">'+btns+'</div>':'')+'</div>';}
function _aBtn(onc,label,primary,title){
  return '<button onclick="'+onc+'" class="px-3 py-1.5 rounded-lg text-sm '+(primary?'bg-teal-700 text-white font-medium hover:bg-teal-800':'border border-zinc-200 hover:bg-zinc-50')+'"'+(title?' title="'+aesc(title)+'"':'')+'>'+label+'</button>';}

// A grant's total over every year column, and its term as year labels on its own entity's
// calendar (AF USA = CY, AF India = FY: _yLabel), e.g. "FY26–FY27".
var _A_YS=[21,22,23,24,25,26,27,28,29,30,31,32];
// {items, elsewhere}: the open todos tied to no live grant, and a line naming the grants that
// hold the rest. A row is a grant's when its grant_id is a live grant, or, for a manual task,
// when its Grant field holds a live grant's id or name (the Tasks form stores the name).
function _aAccountTasks(todos,grants){
  var by={},named={};(grants||[]).forEach(function(g){by[g.grant_id]=g;if(g.grant_name)named[g.grant_name]=g;});
  var items=[],per={};
  (todos||[]).forEach(function(t){
    var g=by[t.grant_id]||(t.store==='tasks'?(by[t.grant]||named[t.grant]):null);
    if(!g){items.push(t);return;}
    (per[g.grant_id]=per[g.grant_id]||{g:g,n:0}).n++;});
  var gs=Object.keys(per).map(function(k){return per[k];});
  var elsewhere=gs.length?'<div class="mt-2 text-sm text-zinc-500">On grant pages: '+gs.map(function(x){
      return '<a class="text-teal-700 hover:underline cursor-pointer" onclick="go(\'grant\',\''+esc(x.g.grant_id)+'\',\'#tasks\')">'+
        esc(x.g.grant_name||x.g.grant_code||'grant')+'</a> · '+x.n;}).join('<span class="text-zinc-300 mx-1">|</span>')+'</div>':'';
  return {items:items,elsewhere:elsewhere};}

// One figure of a grant's money summary (grant_money.summary on getDonorFull's grants), in the
// page's currency: "≈" when a gift was converted, a faint dash for none.
function _aMoneyCell(g,k,cur,conv){var m=g.money||{},v=+m[k]||0;
  if(!v)return '<span class="text-zinc-300">—</span>';
  return (m.approx&&k==='received'?'<span class="text-zinc-400" title="Includes a gift converted from another currency">≈</span>':'')+
    esc(money(conv({currency:m.currency||g.currency},v),cur(g)));}
function _gtotal(g){var s=0;_A_YS.forEach(function(y){s+=gnum(g['fy'+y+'_amount']);});return s;}
function _gterm(g){var fys=_A_YS.map(function(y){return {y:y,v:gnum(g['fy'+y+'_amount'])};}).filter(function(x){return x.v>0;});return fys.length?(fys.length===1?_yLabel(g.entity,fys[0].y):(_yLabel(g.entity,fys[0].y)+'–'+_yLabel(g.entity,fys[fys.length-1].y))):'—';}

function _drawDonor(){
  var p=window._dP||{};var a=p.account||{};var aid=a.account_id||'';
  var donations=(p.donations&&p.donations.rows)||[];
  var grants=p.grants||[];var gActive=grants.filter(function(g){return !_arch(g.archived);});
  var contacts=p.contacts||[];var isInd=(a.type==='Individual');
  window._curAcct=a.account_name||'';
  var LIVE={'Approved':1,'Signed':1};
  var YS=_A_YS;
  // Funds available = budgeted + carry forward, in the grant's own current year (this_year, from
  // the server: AF USA and AF India roll on different dates).
  function _gavail(g){var y=g.this_year.nn;return gnum(g['fy'+y+'_amount'])+gnum(g['fy'+y+'_carry']);}
  var totals=(p.donations&&p.donations.totals_by_currency)||[];
  var lifeArr=totals.map(function(t){return t.display;});var lifetimeStr=(lifeArr.join(' · ')||'—')+_pendingSuffix(p.donations);
  var lastGift=donations.filter(function(d){return d.kind!=='pending';})[0];var _lgDate=lastGift?String(lastGift.date||'').slice(0,10):'';
  var _lgSum=lastGift?donations.reduce(function(s,x){return s+(String(x.date||'').slice(0,10)===_lgDate?(+x.amount||0):0);},0):0;
  var live=gActive.filter(function(g){return LIVE[g.status]&&!_isCorpusInterest(g);});
  var pipe=gActive.filter(function(g){return _gfBucket(g.status)==='pipeline';}).sort(function(x,y){return _gtotal(y)-_gtotal(x);});var topAsk=pipe[0];
  // AF India donors book grant money in INR (USD grants converted). India = any grant not
  // explicitly AF USA (grant entity defaults to AF India). What counts as given: account_given.js.
  var FX_USD_INR=83;
  var isIndia=gActive.some(function(g){return (g.entity||'AF India')!=='AF USA';});
  function _toInr(v,cur){return (String(cur||'').toUpperCase()==='USD')?(v*FX_USD_INR):v;}
  function _gcur(g){return isIndia?'INR':(g.currency||'');}
  function _gconv(g,v){return isIndia?_toInr(v,g.currency):v;}
  // One total per year label, so FY27 and 2027 money are never added under one year's name.
  var availBy={};live.forEach(function(g){var v=_gconv(g,_gavail(g)),l=g.this_year.label;if(v)availBy[l]=(availBy[l]||0)+v;});
  var oneYear=gActive.every(function(g){return g.this_year.label===gActive[0].this_year.label;});
  var liveCur=isIndia?'INR':((live[0]&&live[0].currency)||'');
  // Giving summary: gifts received, else what its approved / signed grants commit, else
  // "Not given yet" (modules/account_given.js).
  var committed=live.reduce(function(s,g){return s+_gconv(g,_gtotal(g));},0);
  var _ly=0;YS.forEach(function(y){if(live.some(function(g){return gnum(g['fy'+y+'_amount'])>0;}))_ly=y;});
  var lastAmt=_ly?live.reduce(function(s,g){return s+_gconv(g,gnum(g['fy'+_ly+'_amount']));},0):0;
  var G=_aGiven({gifts:totals.map(function(t){return esc(t.amount!=null?money(t.amount,t.currency):t.display);}),lastGift:lastGift?esc(money(_lgSum,lastGift.currency)):'',lastGiftDate:lastGift?esc(_lgDate):'',
    committed:committed?esc(money(committed,liveCur)):'',lastYear:_ly?esc(money(lastAmt,liveCur)):'',lastYearSub:_ly?esc(_yLabel(live[0].entity,_ly))+' committed':''});
  var askTot=topAsk?_gconv(topAsk,_gtotal(topAsk)):0;var askCur=isIndia?'INR':(topAsk?topAsk.currency:'');
  var todos=((p.todos&&p.todos.items)||[]).filter(_taskIsOpen);
  todos.sort(function(x,y){var xd=x.deadline||'9999',yd=y.deadline||'9999';return xd<yd?-1:xd>yd?1:0;});
  var nextT=todos[0];var engChip=_engBadge(a.engagement,a.engagement_tier,true)||'';
  var iss=p.issues||{};   // grant_view.getAccountIssues: Needs attention, grouped by grant
  var renRows=(p.renewal&&p.renewal.rows)||[];
  var addAsk='_grantQuickCreate(\''+aesc(a.account_name||'')+'\',\''+esc(((p.ask||{}).open||{}).entity||(renRows[0]||{}).entity||(lastGift||{}).entity||'')+'\')';
  var jump=function(k,label,title){return '<a onclick="_pgJump(\''+k+'\')" class="text-teal-700 hover:underline cursor-pointer"'+(title?' title="'+aesc(title)+'"':'')+'>'+label+'</a>';};

  // ── Header: name, chips, one meta line, one summary line. Drive / Merge / Unarchive beside it.
  var meta=[esc(a.type||'—')];
  if(p.funder_type)meta.push(_gtypeCell(p.funder_type));
  meta.push('FR POC '+esc(_who(a.fr_poc)||'—'));
  meta.push('Board POC '+esc(_who(a.board_poc)||'—'));
  if(a.location)meta.push(esc(a.location));
  if(a.last_contact_on)meta.push('last contact '+esc(String(a.last_contact_on).slice(0,10)));
  var sum=[];
  sum.push(G.kind==='none'?jump('giving','<span class="text-zinc-400">Not given yet</span>','No gifts recorded and no approved or signed grant'):
    jump('giving',G.label+' '+G.big+(G.sub?' <span class="text-zinc-400">('+G.sub+')</span>':''),G.note||'Lifetime giving'));
  if(G.kind==='given'&&lastGift)sum.push(jump('giving','Last gift '+G.lastBig+(G.lastSub?' · '+G.lastSub:'')));
  if(live.length)sum.push(jump('grants',live.length+' live grant'+(live.length===1?'':'s')+Object.keys(availBy).map(function(l){return ' · '+esc(money(availBy[l],liveCur))+' available in '+esc(l);}).join('')));
  var psSum=_psSummary(a,p.ask);   // person_stage.js: a person's ask, which has no grant
  if(psSum)sum.push(psSum);else if(topAsk||_canEdit())sum.push(topAsk?jump('grants','In pipeline '+esc(money(askTot,askCur))+' · '+esc(topAsk.status)):'<a onclick="'+addAsk+'" class="text-teal-700 hover:underline cursor-pointer">+ Add a grant</a>');
  sum.push(nextT?jump('tasks','Next: '+esc((nextT.text||'').slice(0,60))+(nextT.deadline?' <span class="text-zinc-400">due '+esc(String(nextT.deadline).slice(0,10))+'</span>':'')):'<span class="text-zinc-400">No open tasks</span>');
  var h='<div class="mb-4"><a onclick="_back(\'donors\')" class="text-sm text-teal-700 hover:underline cursor-pointer">← Accounts</a>'+
    '<div class="mt-2 flex flex-wrap items-start justify-between gap-4"><div class="min-w-0">'+(window._pageKind?_pageKind('account'):'')+   // modules/page_kind.js
    '<div class="flex items-center gap-3 flex-wrap"><h1 class="text-2xl md:text-3xl font-semibold min-w-0">'+_aName(a)+'</h1>'+_archBadge(a.archived)+(engChip?'<span>'+engChip+'</span>':'')+(p.derived_stage?'<span>'+_stageChip(p.derived_stage)+'</span>':'')+(window._frCameVia?_frCameVia(p):'')+'</div>'+
    '<div id="aNameErr" role="alert" class="text-sm text-rose-700"></div>'+
    '<div class="mt-1 flex flex-wrap items-center gap-2 text-sm text-zinc-500">'+meta.join(' <span>·</span> ')+'</div>'+
    '<div class="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">'+sum.join('')+'</div></div>'+
    '<div class="flex gap-2 flex-wrap items-center">'+
    '<span id="aDrive">'+_aDrive(a.folder_link)+'</span>'+
    // Merge is irreversible: quiet, set apart from anything that looks like a peer action.
    (_canEdit()?'<button onclick="mergeAccountInto(\''+esc(aid)+'\',_curAcct)" class="px-3 py-1.5 rounded-lg text-zinc-400 text-sm hover:text-amber-800 hover:bg-amber-50" title="Merge this account into another — irreversible">Merge…</button>':'')+
    _aArchiveBtn(a)+
    '</div></div></div>';

  // ── Needs attention (first), grouped by grant; then the account's tasks ──
  var attSec=_acctIssuesHtml(iss,function(gid){var g=gActive.filter(function(x){return x.grant_id===gid;})[0];if(!g)return '';
    var t=_gtotal(g);return [t?money(_gconv(g,t),_gcur(g)):'',_gterm(g)!=='—'?_gterm(g):''].filter(Boolean).join(' · ');});   // modules/account_issues.js
  // Tasks: the account's own, the ones tied to no live grant (task_list.js, as on the grant page).
  // A grant's tasks are on its grant page (plan section 8, FR team, 21 Dec 2026); one line says
  // how many each grant has and opens it.
  var acctT=_aAccountTasks(todos,gActive);
  var tasksSec=taskList({key:'dTasks',items:acctT.items,addTask:function(){_addTaskFor(a.account_name);},
    addLabel:'+ Task on this account',go:_taskOpen,onChange:_routeKeep})+acctT.elsewhere;

  // ── Details: what was the right rail ──
  var can=_canEdit();
  // Account type drives receipt classification (a Foundation gets the confirmation letter, not a
  // tax receipt). The current value stays an option even if it is a legacy one, so opening the
  // dropdown never silently changes it.
  var _atypes=['Corporate','Foundation','Individual','Other'],_acur=(a.type||'');
  var _aopts=((_acur&&_atypes.indexOf(_acur)<0)?[_acur]:[]).concat(_atypes);
  var selCls='class="ed px-2 py-1 rounded-md border border-transparent hover:border-zinc-200 bg-transparent text-sm cursor-pointer"';
  var typeCtl=can?'<select onchange="_setAccountType(\''+esc(aid)+'\',this.value)" '+selCls+' title="Drives receipt classification (Foundation → confirmation letter, not a tax receipt)">'+_aopts.map(function(o){return '<option value="'+aesc(o)+'"'+(o===_acur?' selected':'')+'>'+esc(o||'— set type —')+'</option>';}).join('')+'</select>':esc(a.type||'—');
  var _gv=a.giving_vehicle||'';
  var vehCtl=can?'<select onchange="_setGivingVehicle(\''+esc(aid)+'\',this.value)" '+selCls+' title="A family foundation or DAF that is really a person giving. The people behind it (★ in People) count as individual donors for invites and newsletters; receipts and giving totals are unchanged.">'+['','Family foundation','DAF'].map(function(o){return '<option value="'+aesc(o)+'"'+(o===_gv?' selected':'')+'>'+esc(o||'Not a giving vehicle')+'</option>';}).join('')+'</select>':esc(_gv||'—');
  // FC/NFC is set per grant (grant_fcra.py): roll the live grants up, else the account's own.
  var _fcv={};gActive.forEach(function(g){if(g.fc_nfc)_fcv[g.fc_nfc]=1;});var _fck=Object.keys(_fcv).sort(),fc=_fck.length>1?'FC + NFC':(_fck[0]||a.fc_nfc||'');
  var reason=can?'<select '+selCls+' onchange="_cultSet(\''+esc(aid)+'\',\'priority_reason\',this.value)">'+
      [''].concat(_CULT_REASONS).map(function(o){return '<option value="'+esc(o)+'"'+(o===(a.priority_reason||'')?' selected':'')+'>'+esc(o||'— why?')+'</option>';}).join('')+'</select>':esc(a.priority_reason||'');
  var er=_engRows(a.engagement,a.engagement_tier,a.engagement_detail);
  var engVal=(engChip||'<span class="text-zinc-400">—</span>')+(er?' <details class="inline-block align-middle"><summary class="cursor-pointer list-none text-xs text-teal-700 inline">why</summary><div class="mt-2 text-left">'+er+'</div></details>':'');
  var inst=p.institution;
  var instVal=inst?('<a onclick="go(\'institution\',\''+esc(inst.institution_id||'')+'\')" class="text-teal-700 hover:underline cursor-pointer">'+esc(inst.legal_name||inst.domain||'')+' ↗</a> '+(inst.member_count?'<span class="text-xs text-zinc-400 font-normal">'+inst.member_count+' other account'+(inst.member_count!=1?'s':'')+'</span> ':'')+(can?
      '<a onclick="changeAccountInstitution(\''+esc(aid)+'\')" class="text-xs text-teal-700 hover:underline cursor-pointer font-normal">Change</a> · <a onclick="clearAccountInstitution(\''+esc(aid)+'\')" class="text-xs text-zinc-400 hover:text-zinc-700 cursor-pointer font-normal">Remove</a>':''))
    :(can?'<button onclick="changeAccountInstitution(\''+esc(aid)+'\')" class="text-sm text-teal-700 hover:underline">Map…</button>':'');
  var ccs=p.cost_centres||[];
  var ccVal=ccs.length?'<span class="inline-flex flex-wrap gap-1 justify-end">'+ccs.map(function(cc){var ok=cc.confirmed;return '<span onclick="go(\'costcentres\')" title="Open cost centres" class="text-xs px-2 py-0.5 rounded-full cursor-pointer font-normal '+(ok?'bg-emerald-50 text-emerald-700':'bg-teal-50 text-teal-700')+'">'+esc(cc.name)+(ok?'':' · pipeline')+'</span>';}).join('')+'</span>':'<span class="text-zinc-400">—</span>';
  var txt=function(f,ph,multi){var v=a[f]||'';
    if(!can)return '<div class="text-sm '+(v?'text-zinc-700':'text-zinc-400')+' whitespace-pre-line">'+esc(v||'—')+'</div>';
    return '<'+(multi?'textarea rows="2"':'input')+' class="w-full px-2 py-1 rounded border border-zinc-200 hover:border-zinc-300 focus:border-teal-300 text-sm bg-white" placeholder="'+esc(ph)+'"'+
      (multi?'':' value="'+esc(v)+'"')+' onchange="_cultSet(\''+esc(aid)+'\',\''+f+'\',this.value)">'+(multi?esc(v)+'</textarea>':'');};
  // Each cell: [label, value or control, true when it is one control]. FC/NFC is read-only: it is
  // set on each grant (grant_fcra.py).
  var det=_aDetails([
    ['Stage',_stageSelect(aid,(a.account_name||''),(a.type||''),p.derived_stage,p.ask)],
    ['Type',typeCtl,can],
    ['Priority','<span class="acd-2">'+_inlineSelKV('account',aid,'priority',a.priority||'',[{value:'H',label:'High'},{value:'M',label:'Medium'},{value:'L',label:'Low'}])+reason+'</span>'],
    ['FR POC',_inlineSelKV('account',aid,'fr_poc',a.fr_poc,(window.ME&&ME.all_people)||[]),can],
    ['Board POC',_inlineSelKV('account',aid,'board_poc',a.board_poc,_boardOpts(a.board_poc)),can]].concat(
    isInd?[]:[['Giving vehicle',vehCtl,can]],[
    ['Institution',instVal],
    ['Location',_inlineGeo('account',aid,a.geoname_id,a.geoname_id?a.location:'')],   // with no place set, location is the note's text
    ['Location note',_aField('location_note',{label:'Location note'}),can],
    ['Website domain',_aField('domain',{label:'Website domain',ph:'example.org'}),can],
    ['Drive folder link',_aField('folder_link',{label:'Drive folder link',ph:'https://…'}),can],
    ['FC or NFC',fc?'<span title="'+(_fck.length?'Set on each grant':'Set when the account was added; its first grant starts with it')+'">'+esc(fc)+(_fck.length?', from its grants':'')+'</span>':''],
    ['Engagement',engVal],
    ['Last contact',esc(a.last_contact_on||'')]],
    p.funder_type?[['Funder type',_gtypeCell(p.funder_type)]]:[],
    [['Cost centres funded',ccVal]]),[
    ['introduced by',!!a.introduced_by,['Introduced by',txt('introduced_by','Who brought us to them'),can]],
    ['funder interests',!!a.funder_interests,['Funder interests',txt('funder_interests','What they fund: geography, theme, grade, ticket size',true),can]],
    ['Discord channel',!!(p.own||{}).discord_channel,['Discord handle or channel',_aField('discord_channel',{label:'Discord handle or channel'}),can]]]);

  // ── People: the Who-to-talk-to roles and the contacts, one table (account_people.js) ──
  var _vp=a.giving_vehicle?String(a.vehicle_people||'').split(',').filter(Boolean):null;
  var ppl=p.people||[],inT={};contacts.forEach(function(c){inT[c.contact_id]=1;});
  var extra=[];ppl.forEach(function(x){if(!inT[x.contact_id]){inT[x.contact_id]=1;extra.push({contact_id:x.contact_id,full_name:x.full_name,job_title:x.job_title,_tagged:1});}});
  var peopleBtns=can?(_aBtn('_openAssignContact(_curAcct)','Assign existing')+_aBtn('_addContactFor(_curAcct)','+ Contact')):'';
  var pRows=contacts.concat(extra).map(function(c){var _on=_vp&&_vp.indexOf(c.contact_id)>=0;
    var star=_vp?' <button onclick="event.stopPropagation();_setVehiclePerson(\''+esc(aid)+'\',\''+esc(c.contact_id)+'\','+(!_on)+')" class="ml-1 text-xs '+(_on?'text-amber-600':'text-zinc-300 hover:text-amber-600')+'" title="'+(_on?'Person behind this '+esc(a.giving_vehicle)+' — counted as an individual donor. Click to undo.':'Mark as the person behind this '+esc(a.giving_vehicle)+' (staff stay unticked)')+'"'+(can?'':' disabled')+'>'+(_on?'★ gives through this':'☆')+'</button>':'';
    return '<tr><td><a onclick="go(\'contact\',\''+esc(c.contact_id)+'\')" class="font-medium text-teal-700 hover:underline cursor-pointer">'+esc(c.full_name||c.contact_id)+'</a>'+(window._acctRoleChips?_acctRoleChips(a,p,c):'')+star+
      (c.job_title?'<div class="text-xs text-zinc-500">'+esc(c.job_title)+'</div>':'')+'</td>'+
      '<td>'+(window._acctRoleCell?_acctRoleCell(c):'')+'</td><td class="text-zinc-500">'+esc(c.primary_email||'')+'</td><td>'+(c._tagged?'<span class="text-xs text-zinc-400">not on this account</span>':_engBadge(c.engagement,c.engagement_tier))+'</td>'+
      '<td class="text-right">'+(c._tagged||!can?'':'<button onclick="_unassignContact(\''+esc(c.contact_id)+'\',\''+aesc(c.full_name||'')+'\')" class="text-xs text-zinc-400 hover:text-rose-600">Unassign</button>')+'</td></tr>';}).join('');
  // Then the "Who to talk to" card as it was on the rail (account_people.js): the tags grouped by
  // role with their notes, the thank-you ●, ✎ and × per tag, + Tag a person, How to reach them.
  var peopleSec='<div class="card ring-soft p-5 mb-4">'+_aHead('',contacts.length+' contact'+(contacts.length===1?'':'s')+' · the role edits in the row',peopleBtns)+
    (pRows?'<div class="overflow-x-auto scroll-thin"><table class="modern"><thead><tr><th>Name</th><th>Role here</th><th>Email</th><th>Engagement</th><th></th></tr></thead><tbody>'+pRows+'</tbody></table></div>':'<div class="text-sm text-zinc-400 py-2">No contacts yet.</div>')+
    '</div>'+(window._companyPeopleCard?_companyPeopleCard(p):'')+'<div class="mb-4">'+_acctPeopleCard()+'</div>';

  // ── Grants: every row opens its grant page ──
  var nAsks=gActive.length;
  // ui_table.js: on a phone each grant stacks into a card. Flags: its open count from Needs attention.
  var gTable=gActive.length?table([
    {label:'Grant',kind:'lead',cell:function(g){var sub=[esc(g.grant_code||''),esc(g.entity||'')].filter(Boolean).join(' · ');
      return '<a onclick="go(\'grant\',\''+esc(g.grant_id||'')+'\')" class="font-medium text-teal-700 hover:underline cursor-pointer">'+esc(g.grant_name||g.grant_code||'(unnamed grant)')+'</a>'+
        (sub?'<div class="text-xs text-zinc-500 font-normal">'+sub+'</div>':'')+(_gbChips(g.budget_flags)?'<div class="mt-0.5">'+_gbChips(g.budget_flags)+'</div>':'');}},
    {label:'Status',kind:'mark',cell:function(g){return statusPill(g.status,g.grant_type);}},
    {label:'Term',cls:'text-zinc-500 whitespace-nowrap',cell:function(g){return esc(_gterm(g));}},
    {label:'Total',kind:'num',cell:function(g){var t=_gtotal(g);return t?esc(money(_gconv(g,t),_gcur(g))):'—';}},
    // Received and Pending: grant_money.summary, the grant page's Committed and received box
    // (cleanup PR). Display only: money is written by the RPCs that own it, never from here.
    {label:'Received',kind:'num',cell:function(g){return _aMoneyCell(g,'received',_gcur,_gconv);}},
    {label:'Pending',kind:'num',cell:function(g){return _aMoneyCell(g,'pending',_gcur,_gconv);}},
    {label:(oneYear?gActive[0].this_year.label+' available':'Available this year'),kind:'num',cls:'font-semibold',cell:function(g){var v=_gavail(g);return v?esc(money(_gconv(g,v),_gcur(g)))+(oneYear?'':'<div class="text-xs text-zinc-500 font-normal">'+esc(g.this_year.label)+'</div>'):'<span class="text-zinc-300 font-normal">—</span>';}},
    {label:'Flags',cell:function(g){return _acctGrantFlags(iss,g.grant_id);}},   // modules/account_issues.js
    {label:'',kind:'acts',cell:function(g){return '<button onclick="go(\'grant\',\''+esc(g.grant_id||'')+'\')" class="px-2.5 py-1 rounded-lg border border-teal-600 text-teal-700 text-xs font-medium hover:bg-teal-50 whitespace-nowrap">Open grant →</button>';}}
  ],gActive):'';
  var grantsSec='<div class="card ring-soft p-5 mb-4">'+_aHead('',gActive.length?'each row opens its grant page':'',can?_aBtn(addAsk,'+ Add grant',true):'');
  if(p.needs_grant_record)grantsSec+='<div class="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">⚠ This account has received gifts but has <b>no grant record</b>. The giving still rolls up; add a grant so it\u2019s tracked.</div>';
  if(!nAsks)grantsSec+='<div class="py-4 text-center text-sm text-zinc-400">No grants yet'+(isInd?'. A person needs one only for something specific, or an agreement':'')+(can?' · <button onclick="'+addAsk+'" class="text-teal-700 hover:underline">add the first grant</button>':'')+'</div>';
  if(gTable)grantsSec+='<div class="mb-3">'+gTable+'</div>';
  if((p.archived_grants||[]).length){
    grantsSec+='<details class="mt-2"><summary class="text-xs text-zinc-400 hover:text-zinc-600 cursor-pointer select-none">Show archived grants · '+p.archived_grants.length+'</summary>'+
      '<div class="overflow-x-auto scroll-thin mt-2"><table class="modern"><thead><tr><th>Grant</th><th>Code</th><th>Status</th><th>Entity</th></tr></thead><tbody>'+
      p.archived_grants.map(function(x){return '<tr class="click" title="Open grant" onclick="go(\'grant\',\''+esc(x.id)+'\')"><td class="font-medium text-zinc-500">'+esc(x.label||'')+'</td><td class="num text-zinc-500">'+esc(x.grant_code||'')+'</td><td>'+statusPill(x.stage,x.grant_type)+'</td><td class="text-zinc-500">'+esc(x.entity||'')+'</td></tr>';}).join('')+
      '</tbody></table></div></details>';}
  grantsSec+='</div>';

  // ── Giving: what came in, and for a donor with no grant, their renewal (donor_renewal.js) ──
  var givingSec=_corpusCard(p.corpus)+_personAskCard(aid,p.ask)+_donorRenewalCard(aid,p.renewal)+'<div class="card ring-soft p-5 mb-4">'+_aHead('',G.note||'',_aBtn('_openGivingPage(\''+esc(aid)+'\')','Giving page ↗',false,'The donor\u2019s public giving page: a no-login link with their AF USA and AF India gifts and receipt downloads'))+
    '<div class="flex flex-wrap gap-x-10 gap-y-2 text-sm"><div><div class="text-xs text-zinc-500">'+G.cardLabel+'</div><div class="text-lg font-semibold num">'+(G.kind==='none'?'<span class="text-zinc-400 font-normal">Not given yet</span>':G.big)+'</div>'+(G.sub?'<div class="text-xs text-zinc-500">'+G.sub+'</div>':'')+'</div>'+
    '<div><div class="text-xs text-zinc-500">'+G.lastLabel+'</div><div class="text-lg font-semibold num">'+G.lastBig+'</div>'+(G.lastSub?'<div class="text-xs text-zinc-500">'+G.lastSub+'</div>':'')+'</div></div></div>';
  var _glCol=_glHasCol(donations,grants);   // which grant each gift pays (gift_link.js)
  if(donations.length){givingSec+='<div class="card ring-soft mb-4 overflow-hidden"><div class="px-5 py-4 flex items-center justify-between border-b border-zinc-100"><div class="font-semibold">Donations <span class="text-zinc-400 font-normal">· '+(p.donations.total_rows||donations.length)+'</span></div><div class="text-sm text-zinc-500">'+esc(lifetimeStr)+'</div></div><div class="overflow-x-auto scroll-thin"><table class="modern"><thead><tr><th>Date</th><th>Platform</th><th>Entity</th><th>Legal entity</th><th>Tag</th><th class="text-right">Amount</th>'+(_glCol?'<th>Grant</th>':'')+'<th>Receipt</th></tr></thead><tbody>';
    var _byId={};donations.forEach(function(d){_byId[d.donation_id]=d;});var _wmKids={};
    var _isKid=function(d){return (d.tag_type==='Workplace-Match')&&d.parent_donation_id&&_byId[d.parent_donation_id];};
    donations.forEach(function(d){if(_isKid(d))(_wmKids[d.parent_donation_id]=_wmKids[d.parent_donation_id]||[]).push(d);});
    var _donRow=function(r){var tgt=_donTarget(r);var src=(r.source_link||'').trim();var platCell=_giftPlatform(r)+(src?' <span class="text-teal-600">↗</span>':'');var tr=tgt?'<tr class="click" onclick="'+tgt+'">':'<tr>';return tr+'<td class="num text-zinc-500">'+esc(String(r.date||'').slice(0,10))+'</td><td>'+platCell+'</td><td class="text-zinc-500">'+esc(r.entity||'')+'</td><td class="text-zinc-500">'+esc(r.legal_entity||'')+'</td><td>'+_giftTag(r)+'</td><td class="text-right num font-medium" data-sort="'+_sortAmt(r.amount,r.currency)+'">'+esc(money(r.amount,r.currency))+'</td>'+(_glCol?_glCell(r,grants):'')+'<td>'+_giftReceiptCell(r)+'</td></tr>';};
    var _wmSubRow=function(k){return '<tr class="text-zinc-500"><td></td><td colspan="4" class="pl-6 text-xs">↳ '+esc(k.company||k.legal_entity||'employer')+' match</td><td class="text-right num text-xs">'+esc(money(k.amount,k.currency))+'</td>'+(_glCol?'<td></td>':'')+'<td>'+_giftReceiptCell(k)+'</td></tr>';};
    donations.filter(function(d){return !_isKid(d);}).forEach(function(r){givingSec+=_donRow(r);(_wmKids[r.donation_id]||[]).forEach(function(k){givingSec+=_wmSubRow(k);});});
    if((p.donations.total_rows||0)>donations.length)givingSec+='<tr><td colspan="'+(_glCol?8:7)+'" class="text-center text-zinc-400 text-sm">Newest '+donations.length+' of '+p.donations.total_rows+'</td></tr>';
    givingSec+='</tbody></table></div></div>';}
  // Workplace matches this account funded AS EMPLOYER — SOFT CREDIT (credited to the
  // employee, NOT counted in this account's giving). Shows on the employer's page, collapsed.
  if((p.workplace_matches||[]).length){
    var _wm=p.workplace_matches,_wmT={};
    _wm.forEach(function(m){var c=m.currency||'';_wmT[c]=(_wmT[c]||0)+(+m.amount||0);});
    var _wmSum=Object.keys(_wmT).map(function(c){return money(_wmT[c],c);}).join(' + ');
    givingSec+='<details class="card ring-soft mb-4 overflow-hidden"><summary class="px-5 py-4 cursor-pointer flex items-center justify-between"><span class="font-semibold">Workplace matches <span class="text-zinc-400 font-normal">· '+_wm.length+'</span></span><span class="text-sm text-zinc-500" title="Soft credit — credited to the employee, not counted in this account\'s totals">soft credit · '+esc(_wmSum)+' ▸</span></summary>'+
      '<div class="px-5 pt-2 text-xs text-zinc-400">Matches triggered by this organisation\'s employees. Credited to the employee (donor-primary): shown for context, <b>not</b> counted in this account\'s giving.</div>'+
      '<div class="overflow-x-auto scroll-thin"><table class="modern"><thead><tr><th>Date</th><th>Employee</th><th class="text-right">Match</th></tr></thead><tbody>'+
      _wm.slice(0,30).map(function(m){return '<tr class="click" title="Open employee" onclick="go(\'donor\',\''+esc(m.employee_account_id)+'\')"><td class="num text-zinc-500">'+esc(m.date||'')+'</td><td class="font-medium">'+esc(m.employee_name||'')+'</td><td class="text-right num font-medium">'+esc(money(m.amount,m.currency))+'</td></tr>';}).join('')+
      (_wm.length>30?'<tr><td colspan="3" class="text-center text-zinc-400 text-sm">+ '+(_wm.length-30)+' more</td></tr>':'')+
      '</tbody></table></div></details>';}

  // ── The rest: the existing cards, each in its own section ──
  // The pinned note steers the AI summary, so it shows on top of the Summary box. (A KB summary
  // card sat under the AI summary until the donor KB was retired in Dec 2026.)
  var _pin=((p.notes||[]).filter(function(n){return n.pinned==='1';})[0]||{}).note||'';
  var pinCard=(_pin?'<div class="text-sm leading-relaxed mb-3 p-3 rounded-lg bg-amber-50/60 border border-amber-100"><div class="text-xs uppercase tracking-wider font-semibold text-amber-700 mb-1">★ Pinned · steers the summary</div><div class="md">'+md(_pin)+'</div></div>':'');
  var nRep=(p.reporting||[]).length,nMtg=(p.meetings||[]).length+(p.events||[]).length,nComms=(p.comms||[]).length,nFr=((p.fundraisers||{}).count)||0;
  // People holds "+ Contact" and "Assign existing", so an editor always sees it, even on an
  // individual with no contacts yet (hiding it left no way to add the first one from the page).
  var showRep=nRep||gActive.length,showComms=!isInd||nComms,showPeople=!isInd||contacts.length>1||ppl.length||can;

  // Every box open (box.js), the rail beside them (page_rail.js). box() registers its rail entry
  // when called, so call them in page order; _pgShell then draws the rail from that list.
  _boxStart();
  var B='',n=function(x){return x||'';};
  if(gActive.length||iss.total)B+=box('attention','Needs attention',attSec,{group:'top',count:iss.total||0,
    sub:(iss.groups||[]).length?'by grant · each line opens the grant at the box where it is fixed':''});
  B+=box('tasks','Tasks',tasksSec,{group:'top',count:acctT.items.length});
  B+=box('details','Details',det,{group:'top'});
  if(showPeople)B+=box('people','People',peopleSec,{group:'top',count:n(contacts.length)});
  // An individual: past gifts first, then grants. An organisation: grants first.
  var asksF=function(){return box('grants','Grants',grantsSec,{group:'money',count:n(nAsks)});};
  var givF=function(){return box('giving','Giving',givingSec,{group:'money',count:donations.length?(p.donations.total_rows||donations.length):''});};
  if(isInd){B+=givF();B+=asksF();}else{B+=asksF();B+=givF();}
  if(nFr&&window._frTabBody)B+=box('fundraisers','Fundraisers',_frTabBody(p),{group:'money',count:nFr});   // modules/fundraiser_links.js
  if(showRep)B+=box('reporting','Reporting',_reportingCard('account',aid,p.reporting||[]),{group:'delivery',count:n(nRep)});
  B+=box('meetings','Meetings and events',_acctMeetingsCard(p.meetings||[],p.grants||[],aid)+_eventsCard(p.events),{group:'relationship',count:n(nMtg)});
  if(showComms)B+=box('comms','Comms',_acctCommsPlanCard(a,p.grants||[],contacts)+_commsCard(a,p.comms||[]),{group:'relationship',count:n(nComms)});
  B+=box('notes','Notes',_notesCard('Donor_Profile','account_id',aid,p.notes)+_aImported(),{group:'relationship',count:n((p.notes||[]).length)});
  B+=box('summary','Summary',pinCard+_summaryCard('account',aid),{group:'relationship',sub:'AI-written'});
  B+=box('activity','Activity',_feedCard(p.feed,true),{group:'relationship',sub:'email, Discord and notes'});
  setView(h+_pgShell(B));if(window._pageTitle)_pageTitle('account',a.account_name);
  // Came here for one box (an old tab name, an old key or a deep link): _pgInit scrolls there.
  var want=window._dTab;window._dTab=null;
  if(want&&want!=='overview')window._goBox=_A_TAB[want]||want;
  _pgInit();
}
