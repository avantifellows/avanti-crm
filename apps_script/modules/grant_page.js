// The grant page, #grant/<id> (renderGrant). One column since 18 Dec 2026; since PR 4 of the
// redesign (Dec 2026) it is drawn from ONE call, getGrantPage (grant_view.py), which brings the
// grant, its boxes' data, its flags grouped by box with switch-offs applied, the Issues counts and
// this grant's tasks. The page draws; the server decides.
//
// Top to bottom: the header (status once, in its stage colour; FR POC and Board POC), then every
// box open, each from box() (modules/box.js), with the "On this page" rail beside them
// (modules/page_rail.js):
//   Needs attention · Tasks · Details ·
//   Money: Committed and received (modules/grant_money.js, PR 6), Budget and utilisation ·
//   Delivery: Documents, Reporting, MoU summary ·
//   Relationship: Meetings, Comms plan, Notes, AI read, Activity log.
// A box with an open flag is outlined red with the flag listed at its top (modules/flag_ui.js has
// the Needs attention list and the Don't flag dialog). Every field still edits in place.
// Details (by stage) and Documents (Needed / Not needed) are drawn by their own modules since
// PR 7: grant_details.js and grant_documents.js. The other boxes' contents are PRs 5-6.
//
// [key, title, rail group]. The keys are the server's page boxes (grant_view.PAGE_BOX).
var GBOXES=[['attention','Needs attention','top'],['tasks','Tasks','top'],['details','Details','top'],
  ['money','Committed and received','money'],['budget','Budget and utilisation','money'],
  ['documents','Documents','delivery'],['reporting','Reporting','delivery'],['mou','MoU summary','delivery'],
  ['meetings','Meetings','relationship'],['comms','Comms plan','relationship'],['notes','Notes','relationship'],['ai','AI read','relationship'],
  ['log','Activity log','relationship']];
function renderGrant(gid){busy();run('getGrantPage',[gid],function(p){
  var g=(p&&p.grant)||{};window._dGrantRaw=g;window._GP=p;
  var id=g.grant_id||'';var cur=g.currency||'';
  // Option lists from Admin → Lists, with fallbacks: modules/grant_details.js (_gOpts).
  var opt=_gOpts(g),GS=opt.GS;
  var acct=p.account_id?('<a class="text-teal-700 hover:underline cursor-pointer" onclick="go(\'donor\',\''+esc(p.account_id)+'\')">'+esc(p.account_name||g.account||'')+'</a>'):esc(g.account||'—');
  var endd=String(g.end_date||'').slice(0,10);   // the header's "ends" date
  // header — name inline-editable, status/account/people in the meta line
  // The way to the account is a breadcrumb above the name and a button beside it (Akshay, 18 Dec
  // 2026: "an explicit clear way on grant to go to account"); ← Back still goes where you came from.
  var toAcct=p.account_id?'<button onclick="go(\'donor\',\''+esc(p.account_id)+'\')" class="px-3 py-2 rounded-lg border border-teal-600 text-teal-700 text-sm font-medium hover:bg-teal-50" title="Open this donor\u2019s account page">Open account: '+esc(p.account_name||g.account||'')+' →</button>':'';
  var h='<div class="mb-4"><div class="flex items-center gap-2 text-sm"><a onclick="history.length>1?history.back():go(\'donors\')" class="text-teal-700 hover:underline cursor-pointer">← Back</a>'+
    (p.account_id?'<span class="text-zinc-300">|</span><a onclick="go(\'donor\',\''+esc(p.account_id)+'\')" class="text-teal-700 hover:underline cursor-pointer">Account: '+esc(p.account_name||g.account||'')+'</a><span class="text-zinc-400">› this grant</span>':'')+'</div>'+
    '<div class="mt-2 flex flex-wrap items-start justify-between gap-4"><div class="min-w-0">'+
      '<div class="flex items-center gap-3 flex-wrap"><h1 class="text-2xl md:text-3xl font-semibold">'+_inlineText('grant',id,'grant_name',g.grant_name,'(unnamed grant)')+'</h1>'+_archBadge(g.archived)+'</div>'+
      '<div class="mt-1 flex flex-wrap items-center gap-2 text-sm text-zinc-500">'+statusMenu(g,GS)+' <span>·</span> <span>'+acct+'</span>'+(g.entity?' <span>·</span> <span>'+esc(g.entity)+'</span>':'')+(g.grant_code?' <span>·</span> <span>'+esc(g.grant_code)+'</span>':'')+
        '<span id="gHeadTotal">'+_gHeadTotal(g)+'</span>'+   // below
        (endd?' <span>·</span> <span>ends '+esc(endd)+'</span>':'')+'</div>'+
      // Key facts: who looks after it. Board POC is the account's, read-only here (Akshay, Dec 2026).
      '<div class="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-zinc-500" data-keyfacts>'+
        '<span>FR POC <b class="font-medium text-zinc-700">'+esc(_who(p.fr_poc)||'—')+'</b></span><span>·</span>'+
        '<span>Ops POC <b class="font-medium text-zinc-700">'+esc(_who(g.ops_poc)||'—')+'</b></span><span>·</span>'+
        '<span title="Set on the account">Board POC <b class="font-medium text-zinc-700" data-board-poc>'+esc(_who(p.board_poc)||p.board_poc||'—')+'</b></span></div></div>'+
      '<div class="flex items-center gap-3 flex-wrap">'+toAcct+
        // A button like its neighbours, not bare text between them (Akshay, 21 Dec 2026: it read as gone).
        (_canEdit()?'<button data-edit-grant onclick="openForm(\'Grants\',\''+id+'\',function(){route();})" class="px-3 py-2 rounded-lg border border-teal-600 text-teal-700 text-sm font-medium hover:bg-teal-50" title="The full grant form: every field">Edit grant</button>':'')+
        '<button onclick="mergeGrantInto(\''+id+'\',_dGrantRaw&&_dGrantRaw.grant_name||\'\')" class="px-3 py-2 rounded-lg border border-amber-300 text-amber-800 text-sm hover:bg-amber-50">Merge…</button>'+
        (g.folder_link?'<a href="'+esc(g.folder_link)+'" target="_blank" class="px-3 py-2 rounded-lg border border-zinc-200 text-sm hover:bg-zinc-50">📁 Drive</a>':'')+
        _grantArchiveBtn(id,_arch(g.archived))+
      '</div></div></div>';
  window._gAllCentres=p.centres||[];window._gCC=g.cost_centre||'';   // the cost-centre picker reads these
  var _comms=(p.comms||[]).filter(function(r){return r.status!=='Dismissed';});
  var titles={};GBOXES.forEach(function(b){titles[b[0]]=b[1];});
  var att=_attentionHtml(p,titles);   // modules/flag_ui.js
  // Each box's body. The cards from the other modules keep their own inner heading and actions;
  // box.js flattens their frame. PRs 5-7 rebuild them.
  var body={
    attention:[att.html,{count:(p.attention||[]).length,sub:att.sub}],
    // This grant's tasks only (FR, 21 Dec 2026); the account's other tasks stay on the account page.
    // Ticked, edited and closed in place (PR 5, modules/task_list.js).
    tasks:[_grantTasksHtml(p,g),{count:((p.tasks||{}).items||[]).length}],
    details:[_gDetailsHtml(p,opt)],   // by stage: modules/grant_details.js
    // Committed, received, pending and scheduled, then payouts and gifts in one table; it took in
    // the Budget by year and Disbursement schedule boxes (PR 6).
    money:[_gMoneyHtml(p.money,g),{sub:'received = gifts linked to this grant'}],
    budget:[_gBudgetBody(p,g)],   // modules/grant_budget.js
    // Documents: Needed / Not needed with the note on the row (modules/grant_documents.js).
    documents:[_gDocumentsHtml(p,opt)],
    reporting:[_reportingCard('grant',id,p.reporting||[],g.reporting_frequency||'')],
    // The MoU summary sits below Reporting (Akshay, 18 Dec 2026: at the bottom of the delivery part).
    // MoU status moved to Documents (field_stages.py); the summary stays here.
    mou:[_inlineArea('grant',id,'mou_summary',g.mou_summary,'No summary yet — paste or draft from the MoU.')],
    meetings:[_gMovedRow(p,opt,'meetings')+_meetingsCard(id,p.meetings||[],{ops_poc:g.ops_poc||'',fr_poc:p.fr_poc||'',grant_name:g.grant_name||'',account_name:g.account||''})],
    comms:[_commsPlanCard(id,g,p.comms||[])],
    notes:[_inlineArea('grant',id,'notes',g.notes,'—')],
    // The AI read fills after the page draws; an empty one with no flag is dropped (box.js).
    ai:[_summaryCard('grant',id),{hideIfEmpty:true}],
    // Who did what on this grant, newest first; fetched after the page draws (modules/grant_log.js).
    log:[_gLogHtml(id)]
  };
  _boxStart();
  var boxes=GBOXES.map(function(b){var x=body[b[0]]||[''],o=x[1]||{};
    o.group=b[2];o.results=b[0]==='documents'?_gDocResults(p):((p.flags||{})[b[0]]||[]);
    // Needs attention lists the flags; its own outline stays plain.
    if(b[0]==='attention')o.results=[];
    return box(b[0],b[0]==='documents'&&p.documents?p.documents.title:b[1],x[0],o);}).join('');
  setView(h+_pgShell(boxes));   // modules/page_rail.js
  _pgInit();
  _gLogLoad(id);
});}


// The grant's total in the page header: "$50K in CY26", "₹1.2Cr over FY26–FY27". Budgeted
// amounts only. Drawn again when one changes (_gmAmountSaved).
function _gHeadTotal(g){
  var ys=[21,22,23,24,25,26,27,28,29,30,31,32].filter(function(y){return gnum(g['fy'+y+'_amount'])>0;});if(!ys.length)return '';
  var yl=function(y){return esc(_yLabel(g.entity,y));};
  return ' <span>·</span> <span class="num">'+esc(money(ys.reduce(function(s,y){return s+gnum(g['fy'+y+'_amount']);},0),g.currency||''))+
    (ys.length>1?' over '+yl(ys[0])+'–'+yl(ys[ys.length-1]):' in '+yl(ys[0]))+'</span>';}

// The Budget box's content; drawn again when a yearly amount changes (_gmBudgetRedraw).
// AF USA books grants on the CALENDAR year (fyNN_amount column = CY20NN, current = fy26); AF India on
// the FISCAL year (current = fy27). Display only: the stored columns do not change.
function _gBudgetBody(p,g){
  return _grantBudgetHtml(p.budget,{g:g,id:g.grant_id||'',cur:g.currency||'',curY:g.entity==='AF USA'?26:27,
    yl:function(y){return _yLabel(g.entity,y);},utilised:p.utilised});}

// The Tasks box (PR 5): task_list.js, told which flags fire, how to switch one off and how to add
// a task here. A sync error (grant_view.grant_tasks) shows above the list.
function _grantTasksHtml(p,g){
  var t=p.tasks||{},fl=p.flags||{};
  var firing=function(code,item){
    var hit=null;Object.keys(fl).forEach(function(k){(fl[k]||[]).forEach(function(r){
      if(!hit&&r.code===code&&(r.item||'')===(item||'')&&r.state==='fired'&&!r.switched_off)hit=r;});});
    return hit;};
  var err=t.sync&&t.sync.error?'<div class="mb-2 text-sm text-rose-700" role="alert">'+esc(t.sync.error)+'</div>':'';
  return err+taskList({key:'gTasks',items:t.items||[],done:t.done||[],firing:firing,
    dontFlag:function(code,item){var r=firing(code,item);_flagDialog(r?r.page_box:'tasks',{code:code,item:item});},
    addTask:function(){window._formPrefill={account:g.account||'',grant:g.grant_name||''};openForm('Tasks',null,function(){_routeKeep();});},
    go:function(r){if(r.store==='meeting')_pgJump('meetings');else _pgJump('details');},
    onChange:function(){_routeKeep();}});
}
