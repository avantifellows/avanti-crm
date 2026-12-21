// The account page, #donor/<id> (renderDonor / _drawDonor). Moved out of Preview.html on
// 18 Dec 2026, when it became ONE column like the grant page (Akshay: "do a similar redesign of
// the account page"; mock: the "Account page: single column" canvas). Top to bottom:
//   Issues and tasks · Details · People · Asks and grants · Giving · Fundraisers · Reporting ·
//   Meetings and events · Comms · Notes · Summary (AI, collapsed) · Activity (collapsed).
// An individual donor's page puts Giving before Asks and leaves out what is empty for them.
//
// What went where: the five KPI tiles became one summary line under the name (each figure
// jumps to its section); the nine tabs became sections with a sticky strip of jump chips
// (modules/grant_sections.js: _gSec / _gSecStrip / _gSecInit, the grant page's own); the right
// rail (Who to talk to, Cultivation, Details, Engagement, Institution) became Details and People;
// each header button moved into the section it acts on (+ Add ask in Asks and grants, + Contact
// and Assign in People, Giving page in Giving, KB in Summary). Every field still edits in place,
// through the same RPCs as before: nothing new is stored.
//
// Section keys start with "a" so a section collapsed on a grant page ("notes", "comms") stays
// open here: _gSec remembers collapse per key, in this browser.

// Old tab names still arrive from elsewhere (window._dTab='comms' from the Comms plan grid,
// 'giving' when a target gift is opened from Tasks): each now jumps to its section.
var _A_TAB={overview:'atasks',tasks:'atasks',giving:'agrants',reporting:'areporting',events:'ameetings',
  comms:'acomms',contacts:'apeople',activity:'aactivity',fundraisers:'afundraisers'};

function renderDonor(aid){busy();run('getDonorFull',[aid],function(p){
  p._aid=aid;window._dP=p;
  if(window._scrollToActivity){window._scrollToActivity=false;window._dTab='activity';}
  if(window._openTg)window._dTab='giving';
  _drawDonor();
  if(window._openTg){var _tg=window._openTg;window._openTg=null;_tgEditScroll(_tg,aid);}
});}
// Kept for callers of the old tabs: opens and scrolls to that section.
function _dTabSet(t){var k=_A_TAB[t]||t;if(window._gSecJump)_gSecJump(k);}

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

// A section heading: the uppercase label is also _gSec's collapse handle; buttons on the right.
function _aHead(title,sub,btns){
  return '<div class="flex items-center justify-between gap-3 flex-wrap mb-2"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500">'+title+
    (sub?' <span class="text-zinc-400 font-normal normal-case">· '+sub+'</span>':'')+'</div>'+(btns?'<div class="flex items-center gap-2 flex-wrap">'+btns+'</div>':'')+'</div>';}
function _aBtn(onc,label,primary,title){
  return '<button onclick="'+onc+'" class="px-3 py-1.5 rounded-lg text-sm '+(primary?'bg-teal-700 text-white font-medium hover:bg-teal-800':'border border-zinc-200 hover:bg-zinc-50')+'"'+(title?' title="'+aesc(title)+'"':'')+'>'+label+'</button>';}

// ── Issues: one row per issue, its grant linked, a way to fix it ──
// The same flags and buckets as the counts on Giving (_issueBuckets, modules/issues.js), so the
// totals agree; red first. Cleanup to-dos (grants missing required detail) are issues too.
function _aIssues(p){
  var grants=((p.donations||{}).grants||[]).filter(function(g){return !_arch(g.archived);});
  var b=_issueBuckets(grants),rows=b.overdue.concat(b.docs,b.other);
  rows.sort(function(x,y){return (x.f.severity==='red'?0:1)-(y.f.severity==='red'?0:1);});
  var out=rows.map(function(e){var f=e.f,g=e.g,ai=f.family==='concern',wide=ai||/account-level/.test(f.detail||'');
    return {dot:_ISS_DOT[f.severity]||'bg-zinc-300',label:(ai?'Donor: ':'')+(f.label||''),
      detail:f.detail?((ai?'AI read of the channel: ':'')+String(f.detail).split(' — an AI read')[0]):'',
      gid:wide?'':(g.grant_id||''),gname:wide?'':_issGrantName(g)};});
  (p.cleanup||[]).forEach(function(c){
    out.push({dot:'bg-amber-500',label:'Missing on the grant: '+(c.missing||[]).join(' · '),detail:'',gid:c.grant_id||'',gname:c.grant_name||''});});
  return out;}
function _aIssuesHtml(list){
  var h=_aHead('Issues · '+list.length,'they come from this account\u2019s grants and email; each clears when its field is fixed');
  if(!list.length)return h+'<div class="text-sm text-zinc-400">None.</div>';
  return h+list.map(function(x){
    var where=x.gid?'<a onclick="go(\'grant\',\''+esc(x.gid)+'\')" class="text-teal-700 hover:underline cursor-pointer">'+esc(x.gname)+' ↗</a>':'<span class="text-zinc-400">whole account</span>';
    var fix=x.gid?'<button onclick="go(\'grant\',\''+esc(x.gid)+'\')" class="shrink-0 text-xs text-teal-700 hover:underline whitespace-nowrap pt-0.5">Fix on the grant →</button>':'';
    return '<div class="flex items-start gap-2 py-1.5 border-t border-zinc-100 first:border-0 text-sm"><span class="inline-block w-2 h-2 rounded-full mt-1.5 shrink-0 '+x.dot+'"></span>'+
      '<div class="flex-1 min-w-0"><span class="text-zinc-800">'+esc(x.label)+'</span>'+(x.detail?'<div class="text-xs text-zinc-500">'+esc(x.detail)+'</div>':'')+'</div>'+
      '<div class="shrink-0 text-xs text-right" style="max-width:40%">'+where+'</div>'+fix+'</div>';}).join('');}

// A grant's total over every year column, and its term as year labels on its own entity's
// calendar (AF USA = CY, AF India = FY: _yLabel), e.g. "FY26–FY27".
var _A_YS=[21,22,23,24,25,26,27,28,29,30,31,32];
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
  // Funds available = budgeted + carry forward. Both hardcoded to FY27, matching the column
  // below — when the year rolls they move together, rather than one silently mis-pairing.
  function _gavail(g){return gnum(g.fy27_amount)+gnum(g.fy27_carry);}
  var totals=(p.donations&&p.donations.totals_by_currency)||[];
  var lifeArr=totals.map(function(t){return t.display;});var lifetimeStr=(lifeArr.join(' · ')||'—')+_pendingSuffix(p.donations);
  var lastGift=donations.filter(function(d){return d.kind!=='pending';})[0];var _lgDate=lastGift?String(lastGift.date||'').slice(0,10):'';
  var _lgSum=lastGift?donations.reduce(function(s,x){return s+(String(x.date||'').slice(0,10)===_lgDate?(+x.amount||0):0);},0):0;
  var live=gActive.filter(function(g){return LIVE[g.status];});
  var pipe=gActive.filter(function(g){return _gfBucket(g.status)==='pipeline';}).sort(function(x,y){return _gtotal(y)-_gtotal(x);});var topAsk=pipe[0];
  // AF India donors book grant money in INR (USD grants converted). India = any grant not
  // explicitly AF USA (grant entity defaults to AF India). What counts as given: account_given.js.
  var FX_USD_INR=83;
  var isIndia=gActive.some(function(g){return (g.entity||'AF India')!=='AF USA';});
  function _toInr(v,cur){return (String(cur||'').toUpperCase()==='USD')?(v*FX_USD_INR):v;}
  function _gcur(g){return isIndia?'INR':(g.currency||'');}
  function _gconv(g,v){return isIndia?_toInr(v,g.currency):v;}
  var liveAvail=live.reduce(function(s,g){return s+_gconv(g,_gavail(g));},0);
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
  var issues=_aIssues(p);
  var addAsk='_addAskFor(\''+aesc(a.account_name||'')+'\',\''+esc(aid)+'\',\''+esc(a.account_type||a.type||'')+'\')';
  var jump=function(k,label,title){return '<a onclick="_gSecJump(\''+k+'\')" class="text-teal-700 hover:underline cursor-pointer"'+(title?' title="'+aesc(title)+'"':'')+'>'+label+'</a>';};

  // ── Header: name, chips, one meta line, one summary line. Drive / Merge / Unarchive beside it.
  var meta=[esc(a.type||'—')];
  if(p.funder_type)meta.push(_gtypeCell(p.funder_type));
  meta.push('FR POC '+esc(_who(a.fr_poc)||'—'));
  if(a.location)meta.push(esc(a.location));
  if(a.last_contact_on)meta.push('last contact '+esc(String(a.last_contact_on).slice(0,10)));
  var sum=[];
  sum.push(G.kind==='none'?jump('agiving','<span class="text-zinc-400">Not given yet</span>','No gifts recorded and no approved or signed grant'):
    jump('agiving',G.label+' '+G.big+(G.sub?' <span class="text-zinc-400">('+G.sub+')</span>':''),G.note||'Lifetime giving'));
  if(G.kind==='given'&&lastGift)sum.push(jump('agiving','Last gift '+G.lastBig+(G.lastSub?' · '+G.lastSub:'')));
  if(live.length)sum.push(jump('agrants',live.length+' live grant'+(live.length===1?'':'s')+(liveAvail?' · '+esc(money(liveAvail,liveCur))+' available in FY27':'')));
  sum.push(topAsk?jump('agrants','Open ask '+esc(money(askTot,askCur))+' · '+esc(topAsk.status)):'<a onclick="'+addAsk+'" class="text-teal-700 hover:underline cursor-pointer">+ Add an ask</a>');
  sum.push(nextT?jump('atasks','Next: '+esc((nextT.text||'').slice(0,60))+(nextT.deadline?' <span class="text-zinc-400">due '+esc(String(nextT.deadline).slice(0,10))+'</span>':'')):'<span class="text-zinc-400">No open tasks</span>');
  var h='<div class="mb-4"><a onclick="_back(\'donors\')" class="text-sm text-teal-700 hover:underline cursor-pointer">← Accounts</a>'+
    '<div class="mt-2 flex flex-wrap items-start justify-between gap-4"><div class="min-w-0">'+
    '<div class="flex items-center gap-3 flex-wrap"><h1 class="text-2xl md:text-3xl font-semibold">'+esc(a.account_name||'')+'</h1>'+_archBadge(a.archived)+(engChip?'<span>'+engChip+'</span>':'')+(p.derived_stage?'<span>'+_stageChip(p.derived_stage)+'</span>':'')+(window._frCameVia?_frCameVia(p):'')+'</div>'+
    '<div class="mt-1 flex flex-wrap items-center gap-2 text-sm text-zinc-500">'+meta.join(' <span>·</span> ')+'</div>'+
    '<div class="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">'+sum.join('')+'</div></div>'+
    '<div class="flex gap-2 flex-wrap items-center">'+
    (a.folder_link?'<a href="'+esc(a.folder_link)+'" target="_blank" class="px-3 py-1.5 rounded-lg text-sm text-zinc-600 hover:bg-zinc-100">📁 Drive</a>':'')+
    // Merge is irreversible: quiet, set apart from anything that looks like a peer action.
    '<button onclick="mergeAccountInto(\''+esc(aid)+'\',_curAcct)" class="px-3 py-1.5 rounded-lg text-zinc-400 text-sm hover:text-amber-800 hover:bg-amber-50" title="Merge this account into another — irreversible">Merge…</button>'+
    (_arch(a.archived)?_unarchiveBtn('Accounts',aid,'account'):'')+
    '</div></div></div>';

  // ── Issues and tasks (first) ──
  var tasksSec='<div class="card ring-soft p-5 mb-4">'+_aIssuesHtml(issues)+'</div>'+
    _tasksCard(p.todos,a.account_name,true,'dTasks');   // id dTasks: a ✓ Done redraws this page (_taskDone)

  // ── Details: what was the right rail ──
  function grp(title,rows){return '<div><div class="text-[11px] uppercase tracking-wider font-semibold text-zinc-400 mb-0.5">'+title+'</div>'+rows+'</div>';}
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
  var instVal=inst?('<a onclick="go(\'institution\',\''+esc(inst.institution_id||'')+'\')" class="text-teal-700 hover:underline cursor-pointer">'+esc(inst.legal_name||inst.domain||'')+' ↗</a> <span class="text-xs text-zinc-400 font-normal">'+inst.member_count+' member'+(inst.member_count!=1?'s':'')+'</span> '+
      '<a onclick="changeAccountInstitution(\''+esc(aid)+'\')" class="text-xs text-teal-700 hover:underline cursor-pointer font-normal">Change</a> · <a onclick="clearAccountInstitution(\''+esc(aid)+'\')" class="text-xs text-zinc-400 hover:text-zinc-700 cursor-pointer font-normal">Remove</a>')
    :'<button onclick="changeAccountInstitution(\''+esc(aid)+'\')" class="text-xs text-teal-700 hover:underline">Map…</button>';
  var ccs=p.cost_centres||[];
  var ccVal=ccs.length?'<span class="inline-flex flex-wrap gap-1 justify-end">'+ccs.map(function(cc){var ok=cc.confirmed;return '<span onclick="go(\'costcentres\')" title="Open cost centres" class="text-xs px-2 py-0.5 rounded-full cursor-pointer font-normal '+(ok?'bg-emerald-50 text-emerald-700':'bg-teal-50 text-teal-700')+'">'+esc(cc.name)+(ok?'':' · pipeline')+'</span>';}).join('')+'</span>':'<span class="text-zinc-400">—</span>';
  var txt=function(f,ph,multi){var v=a[f]||'';
    if(!can)return '<div class="text-sm '+(v?'text-zinc-700':'text-zinc-400')+' whitespace-pre-line">'+esc(v||'—')+'</div>';
    return '<'+(multi?'textarea rows="2"':'input')+' class="w-full px-2 py-1 rounded border border-zinc-200 hover:border-zinc-300 focus:border-teal-300 text-sm bg-white" placeholder="'+esc(ph)+'"'+
      (multi?'':' value="'+esc(v)+'"')+' onchange="_cultSet(\''+esc(aid)+'\',\''+f+'\',this.value)">'+(multi?esc(v)+'</textarea>':'');};
  var wide=function(label,ctl){return '<div class="py-1.5 text-sm"><div class="text-zinc-600 mb-1">'+esc(label)+'</div>'+ctl+'</div>';};
  var det='<div class="card ring-soft p-5 mb-4">'+_aHead('Details','every field saves when you change it',
      '<a onclick="openForm(\'Accounts\',\''+esc(aid)+'\',function(){route();})" class="text-xs text-teal-700 hover:underline cursor-pointer" title="The full account form: name, website and every other field">All fields…</a>')+
    '<div class="grid grid-cols-1 md:grid-cols-2 gap-x-10 gap-y-5">'+
    grp('Status',dotChip('Stage',_stageSelect(aid,(a.account_name||''),(a.type||''),p.derived_stage))+
      dotChip('Priority','<span class="inline-flex items-center gap-1 flex-wrap justify-end">'+_inlineSel('account',aid,'priority',a.priority||'',['','H','M','L'])+reason+'</span>')+
      dotChip('Engagement',engVal)+dotChip('Last contact',esc(a.last_contact_on||'—'),true))+
    grp('Ownership',dotChip('FR POC',_inlineSelKV('account',aid,'fr_poc',a.fr_poc,(window.ME&&ME.all_people)||[]))+
      dotChip('Board POC',_inlineSelKV('account',aid,'board_poc',a.board_poc,_boardOpts(a.board_poc))))+
    grp('Profile',dotChip('Type',typeCtl)+(isInd?'':dotChip('Giving vehicle',vehCtl))+
      (p.funder_type?dotChip('Funder type',_gtypeCell(p.funder_type)):'')+
      dotChip('Location',_inlineGeo('account',aid,a.geoname_id,a.location))+
      dotChip('FC / NFC',fc?'<span class="text-teal-700" title="Set on each grant">'+esc(fc)+'</span>':'—')+
      dotChip('Institution',instVal)+dotChip('Cost centres funded',ccVal))+
    grp('Cultivation',wide('Introduced by',txt('introduced_by','Who brought us to them'))+
      wide('Funder interests',txt('funder_interests','What they fund: geography, theme, grade, ticket size',true)))+
    '</div></div>';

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
  var peopleSec='<div class="card ring-soft p-5 mb-4">'+_aHead('People',contacts.length+' contact'+(contacts.length===1?'':'s')+' · the role edits in the row',peopleBtns)+
    (pRows?'<div class="overflow-x-auto scroll-thin"><table class="modern"><thead><tr><th>Name</th><th>Role here</th><th>Email</th><th>Engagement</th><th></th></tr></thead><tbody>'+pRows+'</tbody></table></div>':'<div class="text-sm text-zinc-400 py-2">No contacts yet.</div>')+
    '</div><div class="mb-4">'+_acctPeopleCard()+'</div>';

  // ── Asks and grants: every row opens its grant page ──
  var _tgs=p.target_gifts||[];var nAsks=gActive.length+_tgs.length;
  var flagged={};((p.donations||{}).grants||[]).forEach(function(g){flagged[g.grant_id]=g;});
  var gRows=gActive.map(function(g){var cur=_gcur(g),total=_gtotal(g),avail=_gavail(g),gid=esc(g.grant_id||'');
    var fb=flagged[g.grant_id]?_issueBuckets([flagged[g.grant_id]]):{docs:[],overdue:[],other:[]};
    var iss=[];if(fb.overdue.length)iss.push('<span class="text-rose-700">'+fb.overdue.length+' overdue</span>');if(fb.docs.length)iss.push('<span class="text-amber-700">'+fb.docs.length+' doc'+(fb.docs.length===1?'':'s')+' missing</span>');if(fb.other.length)iss.push(fb.other.length+' other');
    var sub=[esc(g.grant_code||''),esc(g.entity||'')].filter(Boolean).concat(iss).join(' · ');
    return '<tr><td><a onclick="go(\'grant\',\''+gid+'\')" class="font-medium text-teal-700 hover:underline cursor-pointer">'+esc(g.grant_name||g.grant_code||'(unnamed grant)')+'</a>'+(sub?'<div class="text-xs text-zinc-500">'+sub+'</div>':'')+(_gbChips(g.budget_flags)?'<div class="mt-0.5">'+_gbChips(g.budget_flags)+'</div>':'')+'</td>'+
      '<td>'+statusPill(g.status,g.grant_type)+'</td><td class="text-zinc-500 whitespace-nowrap">'+esc(_gterm(g))+'</td>'+
      '<td class="text-right num">'+(total?esc(money(_gconv(g,total),cur)):'—')+'</td><td class="text-right num font-semibold">'+(avail?esc(money(_gconv(g,avail),cur)):'<span class="text-zinc-300 font-normal">—</span>')+'</td>'+
      '<td class="text-right"><button onclick="go(\'grant\',\''+gid+'\')" class="px-2.5 py-1 rounded-lg border border-teal-600 text-teal-700 text-xs font-medium hover:bg-teal-50 whitespace-nowrap">Open grant →</button></td></tr>';}).join('');
  var grantsSec='<div class="card ring-soft p-5 mb-4">'+_aHead(isInd?'Asks':'Asks and grants',gActive.length?'each row opens its grant page':'',can?_aBtn(addAsk,'+ Add ask',true):'');
  if(p.needs_grant_record)grantsSec+='<div class="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">⚠ This account has received gifts but has <b>no grant record</b>. The giving still rolls up; add a grant so it\u2019s tracked.</div>';
  if(!nAsks)grantsSec+='<div class="py-4 text-center text-sm text-zinc-400">No asks yet'+(can?' · <button onclick="'+addAsk+'" class="text-teal-700 hover:underline">add the first ask</button>':'')+'</div>';
  if(gRows)grantsSec+='<div class="overflow-x-auto scroll-thin mb-3"><table class="modern"><thead><tr><th>Grant</th><th>Status</th><th>Term</th><th class="text-right">Total</th><th class="text-right" title="FY27 budgeted + carry forward">FY27 available</th><th></th></tr></thead><tbody>'+gRows+'</tbody></table></div>';
  grantsSec+=_targetGiftsBlock(a,_tgs,true);   // individual gift targets (the + Add ask chooser owns adds)
  if((p.archived_grants||[]).length){
    grantsSec+='<details class="mt-2"><summary class="text-xs text-zinc-400 hover:text-zinc-600 cursor-pointer select-none">Show archived grants · '+p.archived_grants.length+'</summary>'+
      '<div class="overflow-x-auto scroll-thin mt-2"><table class="modern"><thead><tr><th>Grant</th><th>Code</th><th>Status</th><th>Entity</th></tr></thead><tbody>'+
      p.archived_grants.map(function(x){return '<tr class="click" title="Open grant" onclick="go(\'grant\',\''+esc(x.id)+'\')"><td class="font-medium text-zinc-500">'+esc(x.label||'')+'</td><td class="num text-zinc-500">'+esc(x.grant_code||'')+'</td><td>'+statusPill(x.stage,x.grant_type)+'</td><td class="text-zinc-500">'+esc(x.entity||'')+'</td></tr>';}).join('')+
      '</tbody></table></div></details>';}
  grantsSec+='</div>';

  // ── Giving: what came in ──
  var givingSec='<div class="card ring-soft p-5 mb-4">'+_aHead('Giving',G.note||'',_aBtn('_openGivingPage(\''+esc(aid)+'\')','Giving page ↗',false,'The donor\u2019s public giving page: a no-login link with their AF USA and AF India gifts and receipt downloads'))+
    '<div class="flex flex-wrap gap-x-10 gap-y-2 text-sm"><div><div class="text-xs text-zinc-500">'+G.cardLabel+'</div><div class="text-lg font-semibold num">'+(G.kind==='none'?'<span class="text-zinc-400 font-normal">Not given yet</span>':G.big)+'</div>'+(G.sub?'<div class="text-xs text-zinc-500">'+G.sub+'</div>':'')+'</div>'+
    '<div><div class="text-xs text-zinc-500">'+G.lastLabel+'</div><div class="text-lg font-semibold num">'+G.lastBig+'</div>'+(G.lastSub?'<div class="text-xs text-zinc-500">'+G.lastSub+'</div>':'')+'</div></div></div>';
  if(donations.length){givingSec+='<div class="card ring-soft mb-4 overflow-hidden"><div class="px-5 py-4 flex items-center justify-between border-b border-zinc-100"><div class="font-semibold">Donations <span class="text-zinc-400 font-normal">· '+(p.donations.total_rows||donations.length)+'</span></div><div class="text-sm text-zinc-500">'+esc(lifetimeStr)+'</div></div><div class="overflow-x-auto scroll-thin"><table class="modern"><thead><tr><th>Date</th><th>Platform</th><th>Entity</th><th>Legal entity</th><th>Tag</th><th class="text-right">Amount</th><th>Receipt</th></tr></thead><tbody>';
    var _byId={};donations.forEach(function(d){_byId[d.donation_id]=d;});var _wmKids={};
    var _isKid=function(d){return (d.tag_type==='Workplace-Match')&&d.parent_donation_id&&_byId[d.parent_donation_id];};
    donations.forEach(function(d){if(_isKid(d))(_wmKids[d.parent_donation_id]=_wmKids[d.parent_donation_id]||[]).push(d);});
    var _donRow=function(r){var tgt=_donTarget(r);var src=(r.source_link||'').trim();var platCell=_giftPlatform(r)+(src?' <span class="text-teal-600">↗</span>':'');var tr=tgt?'<tr class="click" onclick="'+tgt+'">':'<tr>';return tr+'<td class="num text-zinc-500">'+esc(String(r.date||'').slice(0,10))+'</td><td>'+platCell+'</td><td class="text-zinc-500">'+esc(r.entity||'')+'</td><td class="text-zinc-500">'+esc(r.legal_entity||'')+'</td><td>'+_giftTag(r)+'</td><td class="text-right num font-medium" data-sort="'+_sortAmt(r.amount,r.currency)+'">'+esc(money(r.amount,r.currency))+'</td><td>'+_giftReceiptCell(r)+'</td></tr>';};
    var _wmSubRow=function(k){return '<tr class="text-zinc-500"><td></td><td colspan="4" class="pl-6 text-xs">↳ '+esc(k.company||k.legal_entity||'employer')+' match</td><td class="text-right num text-xs">'+esc(money(k.amount,k.currency))+'</td><td>'+_giftReceiptCell(k)+'</td></tr>';};
    donations.filter(function(d){return !_isKid(d);}).forEach(function(r){givingSec+=_donRow(r);(_wmKids[r.donation_id]||[]).forEach(function(k){givingSec+=_wmSubRow(k);});});
    if((p.donations.total_rows||0)>donations.length)givingSec+='<tr><td colspan="7" class="text-center text-zinc-400 text-sm">Newest '+donations.length+' of '+p.donations.total_rows+'</td></tr>';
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
  var kb=p.kb||{};var _pin=((p.notes||[]).filter(function(n){return n.pinned==='1';})[0]||{}).note||'';
  var kbCard='<div class="card ring-soft p-5 mb-4">'+_aHead('Summary',kb.updated?'KB updated '+esc(String(kb.updated).slice(0,10)):'',_aBtn('go(\'kb\',\''+esc(aid)+'\')','🧠 Open KB'))+
    (_pin?'<div class="text-sm leading-relaxed mb-3 p-3 rounded-lg bg-amber-50/60 border border-amber-100"><div class="text-xs uppercase tracking-wider font-semibold text-amber-700 mb-1">★ Pinned · steers the KB</div><div class="md">'+md(_pin)+'</div></div>':'')+
    (kb.facts?aiBadge('AI-written KB summary — steer it by pinning a note')+'<div class="md text-sm leading-relaxed overflow-y-auto pr-1 mt-1" style="max-height:520px">'+md(kb.facts)+'</div>':'<div class="text-sm text-zinc-400">No KB summary yet — <button onclick="go(\'kb\',\''+esc(aid)+'\')" class="text-indigo-700 hover:underline">open the KB</button> and Refresh to build it.</div>')+'</div>';
  var nRep=(p.reporting||[]).length,nMtg=(p.meetings||[]).length+(p.events||[]).length,nComms=(p.comms||[]).length,nFr=((p.fundraisers||{}).count)||0;
  // People holds "+ Contact" and "Assign existing", so an editor always sees it, even on an
  // individual with no contacts yet (hiding it left no way to add the first one from the page).
  var showRep=nRep||gActive.length,showComms=!isInd||nComms,showPeople=!isInd||contacts.length>1||ppl.length||can;

  h+=_gSecStrip();
  h+='<div id="gMain" class="min-w-0 max-w-5xl">';   // gMain: _gSecInit hooks the collapse handles here
  h+=_gSec('atasks','Issues and tasks',tasksSec,{count:issues.length+' · '+todos.length});
  h+=_gSec('adetails','Details',det);
  if(showPeople)h+=_gSec('apeople','People',peopleSec,{count:contacts.length||''});
  // An individual: past gifts first, then the ask. An organisation: the asks and grants first.
  // (_gSec registers its jump chip when called, so call them in page order.)
  var asksF=function(){return _gSec('agrants',isInd?'Asks':'Asks and grants',grantsSec,{count:nAsks||''});};
  var givF=function(){return _gSec('agiving','Giving',givingSec,{count:donations.length?(p.donations.total_rows||donations.length):''});};
  if(isInd){h+=givF();h+=asksF();}else{h+=asksF();h+=givF();}
  if(nFr&&window._frTabBody)h+=_gSec('afundraisers','Fundraisers','<div class="mb-1">'+_aHead('Fundraisers')+'</div>'+_frTabBody(p),{count:nFr});   // modules/fundraiser_links.js
  if(showRep)h+=_gSec('areporting','Reporting',_reportingCard('account',aid,p.reporting||[]),{count:nRep||''});
  h+=_gSec('ameetings','Meetings and events','<div class="mb-1">'+_aHead('Meetings and events')+'</div>'+_acctMeetingsCard(p.meetings||[],p.grants||[],aid)+_eventsCard(p.events),{count:nMtg||''});
  if(showComms)h+=_gSec('acomms','Comms',_acctCommsPlanCard(a,p.grants||[],contacts)+_commsCard(a,p.comms||[]),{count:nComms||''});
  h+=_gSec('anotes','Notes',_notesCard('Donor_Profile','account_id',aid,p.notes),{count:(p.notes||[]).length||''});
  // Long and read-only: collapsed until someone opens them (each person's choice is remembered).
  h+=_gSec('asummary','Summary',_summaryCard('account',aid)+kbCard,{closed:true,hint:'AI-written · show'});
  h+=_gSec('aactivity','Activity','<div class="mb-1">'+_aHead('Activity')+'</div>'+_feedCard(p.feed,true),{closed:true,hint:'Email, Discord and notes · show'});
  h+='</div>';
  setView(h);
  _gSecInit();
  // Came here for one section (an old tab name or a deep link): open it and scroll to it, once.
  var want=window._dTab;window._dTab=null;
  if(want&&want!=='overview'){var k=_A_TAB[want]||want;setTimeout(function(){if(document.getElementById('gsec-'+k))_gSecJump(k);},0);}
}
