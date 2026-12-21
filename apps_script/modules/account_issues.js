// The account page's Needs attention, grouped by grant (grant page redesign, PR 8, Dec 2026).
//
// Akshay (21 Dec 2026): "On the accounts page the issues likely need to be grouped by grant and
// clicking should take us to the box in the grant." The server works the list out
// (grant_view.getAccountIssues, sent as getDonorFull's `issues`); this draws it:
//   - one group per grant with something open, most red first: a header line (the grant, its
//     status, its money and term, a count by colour) and one row per flag. A row's "Opens" link is
//     go('grant', id, '#box'): the grant page opens AT the box where the flag is fixed (page_rail.js).
//   - "Whole account" last: the AI concern and an overdue report not tied to a grant, ONCE each.
//     They open this page's own box (Summary, where a concern is resolved; Reporting).
//   - the committed grants with nothing open, and the flags switched off on purpose, with notes.
// The counts are the ones Giving shows for these grants (FLAGS.md, problem 5): the old "Missing on
// the grant" rows for Cultivation, Rejected and Paused grants are not issues any more.
// The table is ui_table.js's, so on a phone each row stacks into a card.

// An account-wide flag opens a box on THIS page.
var _AI_ACCT_BOX={concern:['summary','Summary'],reporting:['reporting','Reporting']};

// The grant page's title for a box key (GBOXES, grant_page.js), so the link reads like the box.
function _aiBoxTitle(k){
  var b=(window.GBOXES||[]).filter(function(x){return x[0]===k;})[0];
  return b?b[1]:(String(k||'details').charAt(0).toUpperCase()+String(k||'details').slice(1));}

function _aiTally(x){
  var p=[];
  if(x.red)p.push('<span class="text-rose-700 font-semibold">'+x.red+' red</span>');
  if(x.amber)p.push('<span class="text-amber-800 font-semibold">'+x.amber+' amber</span>');
  return p.join(' · ');}

// One group's rows. `open(i)` returns [onclick, link text] for a row.
function _aiRows(issues,open){
  // The dot sits in the flag's own cell, so on a phone it stays beside the title (a `mark` cell
  // drops under it, which suits a status pill, not a dot).
  return table([
    {label:'Flag',kind:'lead',cell:function(i){var ai=i.family==='concern';
      return '<div class="flex items-start gap-2"><span class="inline-block w-2 h-2 rounded-full mt-1.5 shrink-0 '+((window._ISS_DOT||{})[i.severity]||'bg-zinc-300')+'"></span><div class="min-w-0">'+
        '<span class="text-zinc-800">'+esc((ai?'Donor: ':'')+(i.label||i.code))+'</span>'+
        (i.detail?'<div class="text-xs text-zinc-500 font-normal">'+(ai?'<span class="uppercase tracking-wide text-zinc-400 mr-1">AI read of the channel</span>':'')+
          esc(String(i.detail).split(' — an AI read')[0])+'</div>':'')+'</div></div>';}},
    {label:'Opens',cls:'whitespace-nowrap',cell:function(i){var o=open(i);
      return '<a class="text-teal-700 hover:underline cursor-pointer" onclick="'+o[0]+'">'+esc(o[1])+'</a>';}}
  ],issues,{phoneAll:true});}   // flags: every one shows on a phone

function _aiGroup(head,tally,rows){
  return '<div class="mt-3 first:mt-0 rounded-lg border border-zinc-200 overflow-hidden">'+
    '<div class="flex justify-between items-center gap-3 flex-wrap px-3.5 py-2.5 bg-zinc-50 border-b border-zinc-200">'+
      '<div class="min-w-0">'+head+'</div><span class="text-sm">'+tally+'</span></div>'+
    '<div class="px-3.5">'+rows+'</div></div>';}

// The box's body. iss: getAccountIssues' answer. meta(gid): the grant's money and term, as text.
function _acctIssuesHtml(iss,meta){
  iss=iss||{};meta=meta||function(){return '';};
  var groups=iss.groups||[],whole=(iss.account||{}).issues||[],clear=iss.clear||[],off=iss.switched_off||[];
  var h='';
  groups.forEach(function(g){
    var gid=String(g.grant_id||''),m=meta(gid);
    var head='<a class="font-semibold text-zinc-900 hover:text-teal-700 cursor-pointer" onclick="go(\'grant\','+aesc(JSON.stringify(gid))+')">'+esc(g.grant_name||gid)+'</a>'+
      ' <span class="text-sm text-zinc-500">· '+esc(g.status||'')+(m?' · '+esc(m):'')+'</span>';
    h+=_aiGroup(head,_aiTally(g),_aiRows(g.issues||[],function(i){
      return ['go(\'grant\','+aesc(JSON.stringify(gid))+','+aesc(JSON.stringify('#'+(i.page_box||'details')))+')',_aiBoxTitle(i.page_box)+' →'];}));
  });
  if(whole.length)h+=_aiGroup('<span class="font-semibold">Whole account</span>',_aiTally(iss.account),_aiRows(whole,function(i){
    var b=_AI_ACCT_BOX[i.family]||['summary','Summary'];return ['_pgJump(\''+b[0]+'\')',b[1]+' ↓'];}));
  if(!h)h='<div class="text-sm text-zinc-400">Nothing open on this account\u2019s grants.</div>';
  var foot=[];
  if(clear.length&&(groups.length||whole.length))
    foot.push(clear.length+' more grant'+(clear.length===1?'':'s')+' with nothing open: '+clear.map(function(c){
      return '<a class="text-teal-700 hover:underline cursor-pointer" onclick="go(\'grant\','+aesc(JSON.stringify(String(c.grant_id||'')))+')">'+esc(c.grant_name||c.grant_id)+'</a>';}).join(' · ')+'.');
  if(off.length)
    foot.push('<details class="inline"><summary class="inline cursor-pointer text-teal-700">'+off.length+' flag'+(off.length===1?'':'s')+' not flagged on purpose</summary>'+
      '<ul class="mt-1 space-y-1">'+off.map(function(s){
        var head=s.source==='default'?'Not needed (default for '+(s.default_for||'this kind of grant')+')':(s.source==='account'?'Not a concern':(s.kind==='not_needed'?'Not needed':'Not flagged'));
        var who=[s.by_name||s.by||'',String(s.at||'').slice(0,10)].filter(Boolean).join(', ');
        var to=s.grant_id?'go(\'grant\','+aesc(JSON.stringify(String(s.grant_id)))+','+aesc(JSON.stringify('#'+(s.page_box||'details')))+')':'_pgJump(\'summary\')';   // a whole-account one: the AI summary card
        return '<li><a class="text-teal-700 hover:underline cursor-pointer" onclick="'+to+'">'+esc(s.grant_name||s.grant_id)+'</a>: '+
          esc(head)+', '+esc(s.label||s.code)+(s.note?'. “'+esc(s.note)+'”':'')+(who?' · '+esc(who):'')+'</li>';}).join('')+'</ul></details>');
  if(foot.length)h+='<div class="mt-3 text-sm text-zinc-500 space-y-1">'+foot.map(function(f){return '<div>'+f+'</div>';}).join('')+'</div>';
  return h;}

// The Flags cell of a grant in Asks and grants: its open count in its worst colour, else —.
function _acctGrantFlags(iss,gid){
  var g=((iss&&iss.groups)||[]).filter(function(x){return x.grant_id===gid;})[0];
  if(!g)return '<span class="text-zinc-300">—</span>';
  var n=(g.issues||[]).length;
  return '<a class="cursor-pointer font-semibold '+(g.red?'text-rose-700':'text-amber-800')+'" title="'+aesc(_aiTally(g).replace(/<[^>]+>/g,''))+'" onclick="_pgJump(\'attention\')">● '+n+'</a>';}

if(typeof module!=='undefined'&&module.exports)module.exports={_acctIssuesHtml:_acctIssuesHtml,_acctGrantFlags:_acctGrantFlags};
