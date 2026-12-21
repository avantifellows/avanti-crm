// Issues, as counts you click to see (18 Dec 2026; the rule moved to the server in the grant page
// redesign's cleanup PR, Dec 2026).
//
// A grant's flags are summed into THREE counts everywhere they show: documents missing, reports
// overdue, and other issues. The SERVER decides which flag lands in which count and which flags
// are account-wide (flag_engine.issue_items): each Giving grant row carries `issues`, one item per
// counted flag with its count (`issue`) and a `key`. The browser only counts distinct keys
// (_issSum), so Giving's summary line and its three count columns, the grant page
// (getGrantPage.counts) and the account page (getAccountIssues.counts) all read one rule.
// Switched-off flags (Don't flag / Not needed) are not in `issues`, so they are not counted.
//
// The ▸ drawer on Giving was removed in favour of this: a grant row opens the grant page and a
// donor row the account page.

var _ISS_KEYS=[['docs','Documents missing','document missing'],['overdue','Reports overdue','report overdue'],['other','Other issues','other issue']];
// "1 report overdue", "3 reports overdue".
function _issLabel(k,n){return n===1?k[2]:k[1].toLowerCase();}
// {docs, overdue, other} -> [{g, f}] for a set of Giving grant rows: their server-made items, an
// account-wide one (same key on every grant of the account) once.
function _issSum(grants){
  var out={docs:[],overdue:[],other:[]},seen={};
  (grants||[]).forEach(function(g){(g.issues||[]).forEach(function(f){
    if(!out[f.issue]||seen[f.key])return;seen[f.key]=1;out[f.issue].push({g:g,f:f});});});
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
