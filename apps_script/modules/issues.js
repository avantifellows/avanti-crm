// Issues and needs, as counts you click to see (18 Dec 2026).
//
// A grant's flags (compliance.py: docs / reporting / budget / concern) are summed into THREE
// counts everywhere they show: documents missing, reports overdue, and other issues. The same
// rule (_issueBuckets) feeds the Giving summary line, the Giving sheet's three count columns,
// the account Overview and the grant page, so the numbers agree wherever you read them.
//
// The ▸ drawer on Giving was removed in favour of this: a grant row opens the grant page and a
// donor row the account page, where the counts and the account's open needs (getTodos) sit at
// the top, one line each, and a click on a line shows its detail.

// The three buckets. Info flags ("No reporting dates", "due in 9d" is amber, not info) stay out.
// Two kinds of flag are ACCOUNT-level and ride on every committed grant of the account: the AI
// concern (concerns.py) and an overdue report not tied to a grant. Each is counted once per
// account, not once per grant, or one untied row would read as "×6".
var _ISS_KEYS=[['docs','Documents missing','document missing'],['overdue','Reports overdue','report overdue'],['other','Other issues','other issue']];
// "1 report overdue", "3 reports overdue".
function _issLabel(k,n){return n===1?k[2]:k[1].toLowerCase();}
function _issueBucket(f){
  if(f.family==='docs')return 'docs';
  if(f.family==='reporting'&&/overdue/i.test(f.label||''))return 'overdue';
  return 'other';}
function _issueBuckets(grants){
  var out={docs:[],overdue:[],other:[]},seen={};
  (grants||[]).forEach(function(g){(g.flags||[]).forEach(function(f){
    if((f.rank||0)<2)return;                                   // red and amber only
    var acctWide=f.family==='concern'||(f.family==='reporting'&&/account-level/.test(f.detail||''));
    var k=acctWide?[g.account_id||g.account||'',f.family,f.label,f.detail].join('|'):'';
    if(k){if(seen[k])return;seen[k]=1;}
    out[_issueBucket(f)].push({g:g,f:f});});});
  return out;}

// Three counts as buttons. A zero reads as a faint 0, so the three always line up. Clicking a
// count lists what is behind it in #<key>_list (toggles).
function _issueCounts(b,key,opts){
  opts=opts||{};window._ISS=window._ISS||{};window._ISS[key]={b:b,showGrant:!!opts.showGrant};
  return '<span class="inline-flex items-center gap-1 flex-wrap">'+_ISS_KEYS.map(function(k){
    var n=b[k[0]].length;
    return n?'<button class="px-2 py-0.5 rounded-md border text-sm '+(k[0]==='other'?'border-zinc-200 text-zinc-700':'border-amber-200 bg-amber-50 text-amber-800')+
        ' hover:ring-1 hover:ring-teal-300" onclick="event.stopPropagation();_issToggle(\''+key+'\',\''+k[0]+'\')"><b>'+n+'</b> '+esc(_issLabel(k,n))+'</button>'
      :'<span class="px-2 py-0.5 text-sm text-zinc-400"><b>0</b> '+esc(_issLabel(k,0))+'</span>';}).join('')+'</span>';}
function _issToggle(key,bucket){
  var el=document.getElementById(key+'_list'),d=(window._ISS||{})[key];if(!el||!d)return;
  if(el.getAttribute('data-open')===bucket){el.innerHTML='';el.removeAttribute('data-open');return;}
  el.setAttribute('data-open',bucket);
  var label=(_ISS_KEYS.filter(function(k){return k[0]===bucket;})[0]||[])[1]||'';
  el.innerHTML='<div class="mt-2 rounded-lg border border-zinc-200 bg-white p-3 text-sm"><div class="text-[11px] uppercase tracking-wider font-semibold text-zinc-500 mb-1">'+esc(label)+'</div>'+
    _issueLines(d.b[bucket],d.showGrant)+'</div>';}

// One line per issue; the reason underneath. showGrant names the grant (account and Giving
// views, where several grants are listed); the grant page leaves it off.
var _ISS_DOT={red:'bg-rose-500',amber:'bg-amber-500'};
function _issueLines(items,showGrant){
  if(!items||!items.length)return '<div class="text-zinc-400">None.</div>';
  return items.map(function(e){var f=e.f,g=e.g,ai=f.family==='concern';
    var who=showGrant&&g.grant_id?'<a class="text-teal-700 hover:underline cursor-pointer" onclick="event.stopPropagation();go(\'grant\',\''+esc(g.grant_id)+'\')">'+
      esc(_issGrantName(g))+'</a> · ':'';
    return '<div class="flex items-start gap-2 py-1 border-t border-zinc-100 first:border-0"><span class="inline-block w-2 h-2 rounded-full mt-1.5 shrink-0 '+(_ISS_DOT[f.severity]||'bg-zinc-300')+'"></span>'+
      '<div class="min-w-0">'+who+'<span class="text-zinc-800">'+esc((ai?'Donor: ':'')+(f.label||''))+'</span>'+
      (f.detail?'<div class="text-xs text-zinc-500">'+(ai?'<span class="uppercase tracking-wide text-zinc-400 mr-1">AI read of the channel</span>':'')+esc(String(f.detail).split(' — an AI read')[0])+'</div>':'')+
      '</div></div>';}).join('');}
// The start of the grant's name: what people call it. The code is for the budget app.
function _issGrantName(g){var n=String(g.grant_name||'').trim();return n||g.grant_code||'grant';}

// ── Open needs: the account's tasks, follow-ups and AI suggestions (getTodos) ──
// One line each, its own tasks first ("To do", the Tasks page's My focus lane) and the AI
// suggestions after. Click a line for the evidence, Open and ✓ Done (the Tasks card's own
// handlers, so a Done updates the same cached list the account page counts from).
function _needItems(todos){
  return ((todos&&todos.items)||[]).filter(function(t){return _taskIsOpen(t)&&t.near_term!==false&&t.store!=='concern';});}
function _needLines(items,gid){
  window._NF=window._NF||[];
  var focus=items.filter(function(t){return t.lane==='focus';}),sug=items.filter(function(t){return t.lane!=='focus';});
  var line=function(t){var i=window._NF.push(t)-1,late=t.overdue;
    var mine=gid&&t.grant_id===gid?'<span class="text-[10px] uppercase tracking-wide text-teal-700 mr-1">this grant</span>':'';
    return '<div class="task-row border-t border-zinc-100 first:border-0">'+
      '<div class="flex items-start gap-2 py-1.5 cursor-pointer" onclick="var d=this.nextSibling;d.hidden=!d.hidden">'+
        '<div class="flex-1 min-w-0 text-zinc-800">'+mine+esc(t.text||'')+'</div>'+
        (t.deadline?'<span class="text-xs whitespace-nowrap '+(late?'text-rose-700 font-medium':'text-zinc-500')+'">'+(late?'overdue · ':'due ')+esc(String(t.deadline).slice(0,10))+'</span>':'')+
      '</div><div hidden class="pb-2 pl-1 text-xs text-zinc-600">'+
        (t.evidence?'<div class="mb-1 whitespace-pre-wrap">'+esc(String(t.evidence).slice(0,600))+'</div>':'')+
        '<div class="flex items-center gap-3 text-zinc-500">'+esc(_who(t.owner)||'Unassigned')+(t.source?' · '+esc(t.source):'')+
          '<a class="text-teal-700 hover:underline cursor-pointer" onclick="_taskOpen(window._NF['+i+'])">Open</a>'+
          (_canEdit()?'<a class="text-teal-700 hover:underline cursor-pointer" onclick="_taskDone('+aesc(JSON.stringify(t.store||'account_tasks'))+','+aesc(JSON.stringify(t.task_id||''))+',event)">✓ Done</a>':'')+
        '</div></div></div>';};
  var h='';
  if(focus.length)h+='<div class="text-[11px] uppercase tracking-wider font-semibold text-zinc-500 mt-1">To do · '+focus.length+'</div>'+focus.map(line).join('');
  if(sug.length)h+='<div class="text-[11px] uppercase tracking-wider font-semibold text-zinc-500 mt-3">Suggested from email and Discord (AI) · '+sug.length+'</div>'+sug.map(line).join('');
  return h||'<div class="text-zinc-400">Nothing open.</div>';}

// The card: three issue counts (click to list), then the open needs. On the account Overview
// it is a <details id="dTasks">, the id _taskDone redraws the account page for, so a ✓ Done
// moves this card, the Tasks tab count and the Next-action tile together.
function _needsFlagsHtml(grants,todos,key,gid){   // the account Overview card; the grant page uses _grantIssuesHtml
  var b=_issueBuckets(grants),needs=_needItems(todos);
  return '<div class="flex items-center gap-2 flex-wrap"><span class="text-xs uppercase tracking-wider font-semibold text-zinc-500 mr-1">Issues</span>'+_issueCounts(b,key,{showGrant:!gid})+'</div>'+
    '<div id="'+key+'_list"></div>'+
    '<div class="mt-3"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500">Open needs · '+needs.length+'</div>'+_needLines(needs,gid)+'</div>';}
function _needsFlagsCard(p){
  var grants=((p.donations||{}).grants||[]).filter(function(g){return !_arch(g.archived);});
  return '<details id="dTasks" open class="card ring-soft p-5 mb-4"><summary class="cursor-pointer list-none text-xs uppercase tracking-wider font-semibold text-zinc-500 mb-2">Issues and needs</summary>'+
    _needsFlagsHtml(grants,p.todos,'aIss','')+'</details>';}

// The grant page: this grant's issues and the account's tasks (this grant's first), drawn by
// _grantIssuesHtml below. getGrantFull carries neither, so it loads after the page draws: the flags from the
// Giving payload when you came from Giving, else getDonations (which decorates its grants),
// and the needs from getTodos.
function _nfSlot(aid,gid){
  if(!aid)return '';
  setTimeout(function(){
    var el=document.getElementById('gNF');if(!el)return;
    var put=function(g,todos){
      var t=(todos&&todos.items)||[];t=t.filter(function(x){return x.grant_id===gid;}).concat(t.filter(function(x){return x.grant_id!==gid;}));
      el.innerHTML='<div class="card ring-soft p-5 mb-4">'+_grantIssuesHtml(g,{items:t},gid)+'</div>';};
    var fromDash=typeof _shGrant==='function'?_shGrant(gid):null,todos=null,grant=fromDash&&fromDash.flags?fromDash:null,left=grant?1:2;
    var done=function(){if(--left===0)put(grant,todos);};
    run('getTodos',[aid],function(d){todos=d;done();});
    if(!grant)run('getDonations',[aid],function(p){grant=((p&&p.grants)||[]).filter(function(x){return x.grant_id===gid;})[0]||null;done();});
  },0);
  return '<div id="gNF"><div class="card ring-soft p-5 mb-4 text-sm text-zinc-400">Loading issues and tasks…</div></div>';}

// The grant page's own version (18 Dec 2026): every issue on one line, with a link to the
// section where it is fixed, then the tasks. Same flags and the same three buckets as the counts
// on Giving and the account page, so "Issues · 4" here is their sum. The section's jump chip
// takes the two counts once they load.
var _ISS_WHERE={docs:['docs','Documents'],reporting:['reporting','Reporting'],budget:['funds','Budget'],concern:['ai','AI read'],renewal:['details','Renewal']};
function _grantIssuesHtml(g,todos,gid){
  var b=_issueBuckets(g?[g]:[]),all=b.docs.concat(b.overdue,b.other),needs=_needItems(todos);
  var rows=all.length?all.map(function(e){var f=e.f,ai=f.family==='concern',w=_ISS_WHERE[f.family]||['details','Details'];
    return '<div class="flex items-start gap-2 py-1.5 border-t border-zinc-100 first:border-0"><span class="inline-block w-2 h-2 rounded-full mt-1.5 shrink-0 '+(_ISS_DOT[f.severity]||'bg-zinc-300')+'"></span>'+
      '<div class="flex-1 min-w-0"><span class="text-zinc-800">'+esc((ai?'Donor: ':'')+(f.label||''))+'</span>'+
      (f.detail?'<div class="text-xs text-zinc-500">'+(ai?'<span class="uppercase tracking-wide text-zinc-400 mr-1">AI read of the channel</span>':'')+esc(String(f.detail).split(' — an AI read')[0])+'</div>':'')+'</div>'+
      '<a class="shrink-0 text-xs text-teal-700 hover:underline cursor-pointer whitespace-nowrap pt-0.5" onclick="_gSecJump(\''+w[0]+'\')">'+esc(w[1])+' ↓</a></div>';}).join('')
    :'<div class="text-sm text-zinc-400">None.</div>';
  var c=document.querySelector('[data-gchip="tasks"]');if(c)c.textContent='Issues '+all.length+' · Tasks '+needs.length;
  return '<div class="text-xs uppercase tracking-wider font-semibold text-zinc-500 mb-1">Issues · '+all.length+'</div>'+rows+
    '<div class="mt-4 text-sm"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500">Tasks · '+needs.length+'</div>'+_needLines(needs,gid)+'</div>';}
