// The grant page, #grant/<id> (renderGrant). Moved out of Preview.html on 18 Dec 2026, when it
// became one column (Akshay: "a single column layout - the grant attributes ... up top - actions
// as buttons start renewal etc"). Top to bottom:
//   Issues and tasks · Details (status, term and people, classification, renewal) · the money
//   (funds, budget by year, line items, projection) · Documents · Reporting · Meetings ·
//   Comms plan · Notes · AI read · MoU summary.
// Every section is a collapsible _gSec (modules/grant_sections.js) with a jump chip. The issues
// and tasks load after the page draws (_nfSlot, modules/issues.js); so does the renewal box
// (modules/grant_renewals.js). Every field still edits in place, as before.
function renderGrant(gid){busy();run('getGrantFull',[gid],function(p){
  var g=(p&&p.grant)||{};window._dGrantRaw=g;
  var id=g.grant_id||'';var cur=g.currency||'';
  // Dropdown options come from the admin-managed Lists (webBootstrap.lists), so a relabel /
  // reorder / hide in Admin → Lists takes effect here without a code change (#10 Phase B).
  // [{value,label}] each; a hardcoded fallback keeps the grant page usable if lists are absent.
  var _gl=(window.ME&&ME.lists)||{};
  var _lopt=function(name,fb){var v=_gl[name];return (v&&v.length)?v:(fb||[]).map(function(x){return {value:x,label:x};});};
  var GS=_lopt('grant_status',['Qualified lead','Outreach made','In conversation','Concept note','Renewal due','Sent','Final stages of approval','Approved','Signed','Grant Complete / Ended','Rejected','Deprioritized','On hold']);
  var GT=_lopt('grant_type',['CSR','Corporate','Individual','Foundation','Award']);
  var CD=_lopt('comms_cadence',['None','Monthly','Quarterly','Half-yearly']);
  var ENT=_lopt('entity',['AF India','AF USA']);var CURO=_lopt('currency',['INR','USD']);if(g.entity==='AF USA'&&cur!=='INR')CURO=CURO.filter(function(o){return o.value==='USD';});/* AF USA grants are USD-only (grant_guards.currency_conflict) */var LIA=_lopt('line_item_adherence',['Yes','No']);var UTL=_lopt('utilisation',['Full utilisation','Carry forward allowed']);var MOS=_lopt('mou_status',['Attached','Draft','WIP','No MoU']);var SUR=_lopt('surplus_use',['Yes','No']);var LKL=_lopt('likelihood',['High','Medium','Low']);var FCN=_lopt('fc_nfc',['FC','NFC']);
  var acct=p.account_id?('<a class="text-teal-700 hover:underline cursor-pointer" onclick="go(\'donor\',\''+esc(p.account_id)+'\')">'+esc(p.account_name||g.account||'')+'</a>'):esc(g.account||'—');
  var fysAll=[21,22,23,24,25,26,27,28,29,30,31,32];
  // AF USA books grants on the CALENDAR year (fyNN_amount column = CY20NN, current = fy26);
  // AF India on the FISCAL year (current = fy27). Mirror getPipeline's relabel so the grant page
  // shows CY for USA (display-only — the stored fyNN_amount columns don't change).
  var _usaCal=(g.entity==='AF USA');
  var _yl=function(y){return _yLabel(g.entity,y);};     // per-year column label (shared rule)
  var _curY=_usaCal?26:27;                              // entity-correct current year column
  var fys=fysAll.map(function(y){return {y:y,v:gnum(g['fy'+y+'_amount'])};}).filter(function(x){return x.v>0;});
  var total=fys.reduce(function(s,x){return s+x.v;},0);
  var startd=String(g.start_date||'').slice(0,10),endd=String(g.end_date||'').slice(0,10);
  var term=(startd||endd)?((startd||'?')+' → '+(endd||'?')):'—';
  // header — name inline-editable, status/account/people in the meta line
  // The way to the account is a breadcrumb above the name and a button beside it (Akshay, 18 Dec
  // 2026: "an explicit clear way on grant to go to account"); ← Back still goes where you came from.
  var toAcct=p.account_id?'<button onclick="go(\'donor\',\''+esc(p.account_id)+'\')" class="px-3 py-2 rounded-lg border border-teal-600 text-teal-700 text-sm font-medium hover:bg-teal-50" title="Open this donor\u2019s account page">Open account: '+esc(p.account_name||g.account||'')+' →</button>':'';
  var h='<div class="mb-4"><div class="flex items-center gap-2 text-sm"><a onclick="history.length>1?history.back():go(\'donors\')" class="text-teal-700 hover:underline cursor-pointer">← Back</a>'+
    (p.account_id?'<span class="text-zinc-300">|</span><a onclick="go(\'donor\',\''+esc(p.account_id)+'\')" class="text-teal-700 hover:underline cursor-pointer">Account: '+esc(p.account_name||g.account||'')+'</a><span class="text-zinc-400">› this grant</span>':'')+'</div>'+
    '<div class="mt-2 flex flex-wrap items-start justify-between gap-4"><div class="min-w-0">'+
      '<div class="flex items-center gap-3 flex-wrap"><h1 class="text-2xl md:text-3xl font-semibold">'+_inlineText('grant',id,'grant_name',g.grant_name,'(unnamed grant)')+'</h1>'+_archBadge(g.archived)+'</div>'+
      '<div class="mt-1 flex flex-wrap items-center gap-2 text-sm text-zinc-500">'+statusPill(g.status,g.grant_type)+' <span>·</span> <span>'+acct+'</span>'+(g.entity?' <span>·</span> <span>'+esc(g.entity)+'</span>':'')+(g.grant_code?' <span>·</span> <span>'+esc(g.grant_code)+'</span>':'')+
        (total?' <span>·</span> <span class="num">'+esc(money(total,cur))+(fys.length>1?' over '+_yl(fys[0].y)+'–'+_yl(fys[fys.length-1].y):' in '+_yl(fys[0].y))+'</span>':'')+
        (endd?' <span>·</span> <span>ends '+esc(endd)+'</span>':'')+'</div></div>'+
      '<div class="flex items-center gap-3 flex-wrap">'+toAcct+
        '<a onclick="openForm(\'Grants\',\''+id+'\',function(){route();})" class="text-sm text-teal-700 hover:underline cursor-pointer">Edit</a>'+
        '<button onclick="mergeGrantInto(\''+id+'\',_dGrantRaw&&_dGrantRaw.grant_name||\'\')" class="px-3 py-2 rounded-lg border border-amber-300 text-amber-800 text-sm hover:bg-amber-50">Merge…</button>'+
        (g.folder_link?'<a href="'+esc(g.folder_link)+'" target="_blank" class="px-3 py-2 rounded-lg border border-zinc-200 text-sm hover:bg-zinc-50">📁 Drive</a>':'')+
        _grantArchiveBtn(id,_arch(g.archived))+
      '</div></div></div>';
  function selRow(label,field,opts,val,noBlank){return dotChip(label,_inlineSelKV('grant',id,field,val||'',opts,noBlank));}
  function dateRow(label,field,val){return dotChip(label,_inlineDate('grant',id,field,val));}
  function txtRow(label,field,val,ph){return dotChip(label,_inlineText('grant',id,field,val||'',ph||'—'));}
  // FR POC belongs to the ACCOUNT (one owner per donor relationship), so editing it here
  // reassigns the account and with it every grant on it — the tooltip says so.
  var frPoc=p.account_id?'<span title="FR POC is set on the account: changing it here changes it for all of this donor\u2019s grants">'+_inlineSelKV('account',p.account_id,'fr_poc',p.fr_poc||'',(window.ME&&ME.all_people)||[])+'</span>':esc(_who(p.fr_poc)||'—');
  // Budget editing lives in the dedicated budget app (budget.avantifellows.org) — the
  // single source of truth for line-item budgets/projections. Deep-link to its cost-centre
  // list (the grant's cost centre is shown above); the CRM's budgets view stays read-only.
  var budgetLink=dotChip('Budget','<a href="https://budget.avantifellows.org/cost-centres" target="_blank" rel="noopener" class="text-teal-700 hover:underline">Edit in Budget app ↗</a>');
  // Term on one line: start → end, each date its own click-to-edit picker.
  var termRow=dotChip('Term','<span class="whitespace-nowrap">'+_inlineDateCell('grant',id,'start_date',g.start_date)+' <span class="text-zinc-400">→</span> '+_inlineDateCell('grant',id,'end_date',g.end_date)+'</span>');
  // Details: what used to be the right-hand rail, now the second section. Four groups, two to a
  // row on a wide screen. Renewal's Start renewal / Not renewing buttons sit in their own group.
  function grp(title,rows){return '<div><div class="text-[11px] uppercase tracking-wider font-semibold text-zinc-400 mb-0.5">'+title+'</div>'+rows+'</div>';}
  window._gAllCentres=p.centres||[];window._gCC=g.cost_centre||'';   // the cost-centre picker reads these
  var det='<div class="card ring-soft p-5 mb-4"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500 mb-3">Details</div><div class="grid grid-cols-1 md:grid-cols-2 gap-x-10 gap-y-5">'+
    grp('Status',selRow('Status','status',GS,g.status,true)+selRow('Likelihood','likelihood',LKL,g.likelihood)+
      ((g.status==='Rejected'||g.status==='Deprioritized')?txtRow(g.status==='Deprioritized'?'Reason we passed':'Rejection reason','rejection_reason',g.rejection_reason,g.status==='Deprioritized'?'— why we deprioritised':'— why lost'):'')+
      dateRow('Submission deadline','app_deadline',g.app_deadline)+dateRow('Decision date','decision_date',g.decision_date))+
    grp('Term and people',termRow+dotChip('FR POC',frPoc)+dotChip('Ops POC',_inlineSelKV('grant',id,'ops_poc',g.ops_poc||'',p.ops_team||[]))+selRow('Meeting cadence','comms_cadence',CD,g.comms_cadence))+
    grp('Classification',txtRow('Grant code','grant_code',g.grant_code,'— set code')+selRow('Donor type','grant_type',GT,g.grant_type)+selRow('FC / NFC','fc_nfc',FCN,g.fc_nfc)+selRow('Currency','currency',CURO,cur,true)+selRow('Entity','entity',ENT,g.entity,true)+
      dotChip('Cost centres',_ccDisplay(id,g.cost_centre))+
      txtRow('Flexibility','grant_flexibility',g.grant_flexibility,'— set')+((/^flexible/i.test(String(g.grant_flexibility||'').trim())||g.flexibility_description)?txtRow('If flexible — describe','flexibility_description',g.flexibility_description,'— describe'):'')+
      selRow('Line-item adherence','line_item_adherence',LIA,g.line_item_adherence)+selRow('Utilisation rule','utilisation',UTL,g.utilisation)+selRow('Reserves & surplus','surplus_use',SUR,g.surplus_use)+budgetLink)+
    _grantRenewalCard(p)+   // modules/grant_renewals.js
    '</div></div>';
  h+=_gSecStrip();
  h+='<div id="gMain" class="min-w-0 max-w-5xl">';
  h+=_gSec('tasks','Issues and tasks',_nfSlot(p.account_id,id));   // filled once it loads (modules/issues.js)
  h+=_gSec('details','Details',det);
  // Amounts (inline per FY)
  // Funds available for the current year, as its two stored halves and their sum. The sum is
  // the number people plan against; the halves are why it is that number. Budgeted is the
  // year's own inline field, so editing either row edits the same value the year list shows.
  var _cfv=gnum(g['fy'+_curY+'_carry']),_bgv=gnum(g['fy'+_curY+'_amount']);
  h+=_gSec('funds','Funds','<div class="card ring-soft p-5 mb-4"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500 mb-3">Funds available · '+_yl(_curY)+(cur?' <span class="text-zinc-400 normal-case font-normal">· '+esc(cur)+'</span>':'')+'</div>'+
    '<table class="w-full text-sm" style="max-width:26rem"><tbody>'+
    '<tr><td class="py-1 text-zinc-500">Budgeted</td><td class="py-1 text-right num">'+_inlineText('grant',id,'fy'+_curY+'_amount',_bgv||'','set')+'</td></tr>'+
    '<tr><td class="py-1 text-zinc-500" title="Unspent money this grant brought into the year. It belongs on the grant still spending the money, never on a newer grant that replaced it.">Carry forward</td><td class="py-1 text-right num">'+_inlineText('grant',id,'fy'+_curY+'_carry',_cfv||'','set')+'</td></tr>'+
    '<tr class="border-t border-zinc-200"><td class="py-1 font-semibold">Funds available</td><td class="py-1 text-right num font-semibold">'+esc(money(_bgv+_cfv,cur))+'</td></tr>'+
    // Utilised = SPENT so far, as of a date (grant_mou_utilised.py). The % is read against the
    // funds available of the year the as-of date falls in, on the grant's own calendar — the
    // server works it out, so it may name a different year than the card's.
    '<tr class="border-t border-zinc-200"><td class="py-1 text-zinc-500" title="How much of the grant has been spent, as of the date beside it. Not the Utilisation rule (Full utilisation / Carry forward allowed), which is the donor\u2019s spend policy.">Utilised</td><td class="py-1 text-right num">'+_inlineText('grant',id,'utilised_amount',g.utilised_amount||'','set')+'</td></tr>'+
    '<tr><td class="py-1 text-zinc-500">as of</td><td class="py-1 text-right">'+_inlineDate('grant',id,'utilised_as_of',g.utilised_as_of)+'</td></tr>'+
    '<tr><td></td><td class="py-1 text-right text-xs text-zinc-500" id="gUtilPct">'+_gUtilPct(p.utilised,g.entity)+'</td></tr>'+
    '</tbody></table></div>');
  h+=_gSec('years','Budget by year','<div class="card ring-soft p-5 mb-4"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500 mb-3">Approved Grant Budget by Year'+(cur?' <span class="text-zinc-400 normal-case font-normal">· '+esc(cur)+'</span>':'')+'</div>'+
    '<div class="flex flex-wrap gap-x-6 gap-y-3">'+(fys.length?fys:[{y:_curY,v:0}]).map(function(x){return '<div><div class="text-xs text-zinc-400">'+_yl(x.y)+'</div><div class="num font-medium">'+_inlineText('grant',id,'fy'+x.y+'_amount',x.v||'','set')+'</div></div>';}).join('')+'</div>'+
    '<details class="mt-3"><summary class="cursor-pointer text-xs text-teal-700">Edit all years…</summary>'+
    // Budget AND carry per year, so next year's carry can be entered before that year is the
    // current one — the carry columns run to FY32, same horizon as the amounts.
    '<div class="overflow-x-auto scroll-thin mt-3"><table class="modern" style="margin:0"><thead><tr><th></th>'+fysAll.map(function(y){return '<th class="text-right">'+_yl(y)+'</th>';}).join('')+'</tr></thead><tbody>'+
      '<tr><td class="text-zinc-500">Budgeted</td>'+fysAll.map(function(y){return '<td class="text-right num">'+_inlineText('grant',id,'fy'+y+'_amount',gnum(g['fy'+y+'_amount'])||'','set')+'</td>';}).join('')+'</tr>'+
      '<tr><td class="text-zinc-500">Carry forward</td>'+fysAll.map(function(y){return '<td class="text-right num">'+(y>=26?_inlineText('grant',id,'fy'+y+'_carry',gnum(g['fy'+y+'_carry'])||'','set'):'<span class="text-zinc-300">—</span>')+'</td>';}).join('')+'</tr>'+
      '</tbody></table></div></details></div>');
  // The budget app's line-item budget for this grant (3 measures x 12 months). Long and
  // read-only here, so it starts collapsed (the person's own choice wins once they toggle it).
  h+=_gSec('lines','Line items',_grantAllocCard(p.allocations||{}),{closed:true,hint:'From the Budget app · show'});
  // Budget-Dashboard projection breakdown (per-grant cost-centre × expense-head allocation).
  h+=_gSec('projection','Projection',_grantProjCard(p.projection||{}),{closed:true,hint:'From the Budget Dashboard · show'});
  // Documents (inline urls)
  function docRow(label,field){var v=g[field]||'';return '<div class="flex items-center justify-between gap-3 py-1.5 border-b border-zinc-50 last:border-0"><span class="text-sm text-zinc-600 whitespace-nowrap">'+label+(v?' <a href="'+esc(v)+'" target="_blank" class="text-teal-600">↗</a>':'')+'</span><span class="text-sm text-right truncate" style="max-width:60%">'+_inlineText('grant',id,field,v,'— add link')+'</span></div>';}
  var _docF=['proposal_link','budget_link','mou_link','reports_link','kpi_link','folder_link'];
  h+=_gSec('docs','Documents','<div class="card ring-soft p-5 mb-4"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500 mb-2">Documents</div>'+
    docRow('Proposal','proposal_link')+docRow('Budget','budget_link')+docRow('MoU / grant letter','mou_link')+docRow('Reports','reports_link')+docRow('KPIs','kpi_link')+docRow('Drive folder','folder_link')+'</div>',
    {count:_docF.filter(function(f){return g[f];}).length+'/'+_docF.length});
  h+=_gSec('reporting','Reporting',_reportingCard('grant',id,p.reporting||[],g.reporting_frequency||''),{count:(p.reporting||[]).length||''});
  h+=_gSec('meetings','Meetings',_meetingsCard(id,p.meetings||[],{ops_poc:g.ops_poc||'',fr_poc:p.fr_poc||'',grant_name:g.grant_name||'',account_name:g.account||''}),{count:(p.meetings||[]).length||''});
  var _comms=(p.comms||[]).filter(function(r){return r.status!=='Dismissed';});
  h+=_gSec('comms','Comms plan',_commsPlanCard(id,g,p.comms||[]),{count:_comms.length||''});
  h+=_gSec('notes','Notes','<div class="card ring-soft p-5 mb-4"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500 mb-2">Notes</div>'+_inlineArea('grant',id,'notes',g.notes,'—')+'</div>');
  // The AI read is a pointer, not a record — collapsed until someone asks for it.
  h+=_gSec('ai','AI read',_summaryCard('grant',id),{closed:true,hint:'AI-written · show',hideIfEmpty:true});
  // The MoU summary sits at the bottom (Akshay, 18 Dec 2026).
  h+=_gSec('mou','MoU summary','<div class="card ring-soft p-5 mb-4"><div class="flex items-center justify-between gap-3 mb-2"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500">MoU summary</div><div class="text-sm text-zinc-500">Status '+_inlineSelKV('grant',id,'mou_status',g.mou_status||'',MOS)+'</div></div>'+_inlineArea('grant',id,'mou_summary',g.mou_summary,'No summary yet — paste or draft from the MoU.')+'</div>');
  h+='</div>';
  setView(h);
  _gSecInit();
});}

