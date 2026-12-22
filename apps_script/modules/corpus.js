// Corpus (endowment) gifts on the pages (December 2026). Backend: corpus.py.
//
// The principal of a corpus is kept and only its interest is spent. So neither is giving: the
// principal is on its own line on the donor's page, and the interest is shown by year as money we
// can spend. No total on any page includes either of them.

function _isCorpusInterest(g){return String((g&&g.grant_type)||'').trim().toLowerCase()==='corpus interest';}

// The Corpus card on the account page (p.corpus on getDonorFull; null for everyone else).
function _corpusCard(c){
  if(!c)return '';
  var h=(c.gifts||[]).map(function(g){
    return '<div class="flex items-start justify-between gap-4 py-2"><div><div class="text-sm font-medium">Corpus gift</div><div class="text-xs text-zinc-500">'+
      esc(g.entity)+' · given '+esc(g.date||'(no date)')+'</div></div><div class="text-lg font-semibold num">'+esc(money(g.amount,g.currency))+'</div></div>';}).join('');
  if(!(c.gifts||[]).length)h+='<div class="py-2 text-sm text-amber-800">The gift itself is not recorded yet, only its interest.</div>';
  h+=(c.interest||[]).map(function(i){
    var m=function(v){return v?esc(money(v,i.currency)):'<span class="text-zinc-300">—</span>';};
    return '<div class="mt-3"><div class="text-xs text-zinc-500 mb-1">Interest each year · <a class="text-teal-700 hover:underline cursor-pointer" onclick="go(\'grant\',\''+esc(i.grant_id)+'\')">'+esc(i.grant_name||'its grant page')+' →</a></div>'+
      (i.years.length?'<div class="overflow-x-auto scroll-thin"><table class="modern"><thead><tr><th>Year</th><th class="text-right" title="The interest earned that year, and any corpus money paid back in it">Came in</th><th class="text-right" title="Unspent interest from earlier years">Carried in</th><th class="text-right">Available</th></tr></thead><tbody>'+
        i.years.map(function(y){return '<tr><td>'+esc(_yLabel(i.entity,y.year))+'</td><td class="text-right num">'+m(y.interest)+'</td><td class="text-right num">'+m(y.carry)+'</td><td class="text-right num font-medium">'+m(y.available)+'</td></tr>';}).join('')+
        '</tbody></table></div>':'<div class="text-sm text-zinc-400">No interest entered yet.</div>')+'</div>';}).join('');
  return '<div class="card ring-soft p-5 mb-4" id="dCorpus"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500">Corpus</div>'+
    '<div class="text-xs text-zinc-500 mt-0.5">Kept for good: we spend only the interest. Not counted in giving or in Committed.</div>'+h+'</div>';}

// The Giving page's panel under the Committed sheet: the interest we can spend in the viewed year.
// Same shape as Money on its way (account_gifts.js). Its headers sort it (table_sort.js).
var _CP_COLS=[{id:'acct',label:'Account',val:function(x){return x.account||x.account_id||'';}},
  {id:'int',label:'Came in this year',title:'The interest earned that year, and any corpus money paid back in it',cls:'text-right',val:function(x){return +x.interest||'';}},
  {id:'carry',label:'Carried in',cls:'text-right',val:function(x){return +x.carry||'';}},
  {id:'avail',label:'Available',cls:'text-right',val:function(x){return +x.available||'';}},
  {id:'prin',label:'Corpus gift',cls:'text-right',val:function(x){return +x.principal||'';}}];
function _corpusPanel(list,cur,yl){
  if(!(list||[]).length)return '';
  var tot=list.reduce(function(s,x){return s+(+x.available||0);},0),n={};
  list.forEach(function(x){n[x.account_id||x.account]=1;});n=Object.keys(n).length;
  var m=function(v){return '<td class="text-right num">'+(v?esc(money(v,cur)):'<span class="text-zinc-300">—</span>')+'</td>';};
  return '<div class="card ring-soft overflow-hidden mt-4" id="gCorpus">'+
    '<div class="px-5 py-3 flex items-center justify-between gap-3 border-b border-zinc-100 bg-indigo-50/40"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500">Corpus interest <span class="text-zinc-400 font-normal normal-case">· '+n+' donor'+(n===1?'':'s')+' · money we can spend, not a new gift, so not in the totals above</span></div>'+
    '<div class="num text-sm font-semibold whitespace-nowrap">'+(tot?esc(money(tot,cur)):'—')+' <span class="text-xs text-zinc-500 font-normal">available in '+esc(yl)+'</span></div></div>'+
    '<div class="overflow-x-auto scroll-thin"><table class="modern no-sort"><thead><tr>'+_tsHead('gcorpus',_CP_COLS,{redraw:'_shRedraw'})+'</tr></thead><tbody>'+
    _tsRows('gcorpus',list,_CP_COLS).map(function(x){
      return '<tr class="click" onclick="go(\''+(x.grant_id?'grant':'donor')+'\',\''+esc(x.grant_id||x.account_id)+'\')"><td class="font-medium"><a class="text-teal-700 hover:underline cursor-pointer" onclick="event.stopPropagation();go(\'donor\',\''+esc(x.account_id)+'\')">'+esc(x.account||x.account_id)+'</a></td>'+
        m(x.interest)+m(x.carry)+m(x.available)+m(x.principal)+'</tr>';}).join('')+'</tbody></table></div></div>';}
