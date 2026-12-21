// Gifts not linked to a grant (#unlinked-gifts), for finance. Backend: unlinked_gifts.py.
// A grant's "Received to date" (grant_money.js) adds up only the gifts linked to it, so a gift
// left unlinked makes the grant read short. This lists gifts in the bank from an account that holds
// a committed grant of the same entity, dated inside that grant's term, and linked to no grant.
// "Link" ties one to a grant through donation_grants.setDonationGrant, the one write path.
// Not every gift belongs to a grant: an account's own giving stays unlinked on purpose.
// No nav entry: reached from the grant page's money box ("Gifts not linked to a grant →").
(function(){
  (window._PAGES=window._PAGES||{})['unlinked-gifts']=renderUnlinkedGifts;
  var META={};

  function renderUnlinkedGifts(){
    _renderListView({
      key:'ug', rpc:'listUnlinkedGifts',
      extract:function(d){d=d||{};META=d;return d.rows||[];},
      title:'Gifts not linked to a grant',
      subtitle:'Gifts from accounts with a committed grant, dated inside the grant\u2019s term and tied to no grant. A grant counts only linked gifts as received.',
      headerExtra:'<span id="ugCov" class="text-sm text-zinc-500"></span>',
      prep:function(){setTimeout(function(){var el=document.getElementById('ugCov');
        if(el&&META.committed_grants)el.textContent=META.with_linked_gift+' of '+META.committed_grants+' committed grants have a linked gift';},0);},
      searchPlaceholder:'Search account / grant…',
      searchText:function(r){return [r.account_name,r.donation_id,r.via].concat((r.grants||[]).map(function(g){return g.grant_name+' '+g.grant_code;})).join(' ');},
      tabs:[
        {key:'all', label:'All', filter:function(){return true;}},
        {key:'india', label:'AF India', filter:function(r){return r.entity!=='AF USA';}},
        {key:'usa', label:'AF USA', filter:function(r){return r.entity==='AF USA';}},
      ],
      defaultSort:{sortKey:'date', sortDir:'desc'},
      emptyMsg:'Every gift that fits a committed grant is linked.',
      rowClick:function(r){return r.account_id?"go('donor','"+aesc(r.account_id)+"')":'';},
      columns:[
        {key:'date', label:'Date', cell:function(r){return '<td class="whitespace-nowrap tabular-nums">'+esc(fmtDate(r.date))+'</td>';}},
        {key:'account_name', label:'Account', cell:function(r){return '<td class="font-medium">'+esc(r.account_name||'—')+'<div class="text-xs text-zinc-500 font-normal">'+esc(r.entity)+(r.via?' · '+esc(r.via):'')+'</div></td>';}},
        {key:'amount', label:'Amount', thClass:'text-right', cell:function(r){return '<td class="text-right tabular-nums whitespace-nowrap">'+esc(fmtMoney(r.amount,r.currency))+'</td>';}},
        {key:'has_receipt', label:'Receipt', sortVal:function(r){return r.has_receipt?1:0;}, cell:function(r){return '<td class="text-xs '+(r.has_receipt?'text-zinc-600':'text-zinc-400')+'">'+(r.has_receipt?'On file':'None')+'</td>';}},
        {key:'grants', label:'Link to grant', nosort:true, cell:function(r){
          return '<td onclick="event.stopPropagation()">'+(r.grants||[]).map(function(g){
            var lbl=g.grant_code||g.grant_name||g.grant_id;
            return '<div class="flex items-center gap-2 py-0.5"><a class="text-teal-700 hover:underline cursor-pointer text-sm truncate" onclick="go(\'grant\',\''+aesc(g.grant_id)+'\')" title="'+aesc(g.grant_name)+'">'+esc(lbl)+'</a>'+
              (_canEdit()?'<button class="px-2 py-0.5 rounded-md border border-teal-600 text-teal-700 text-xs hover:bg-teal-50" onclick="_ugLink(\''+aesc(r.donation_id)+'\',\''+aesc(g.grant_id)+'\',\''+aesc(lbl)+'\')">Link</button>':'')+'</div>';}).join('')+'</td>';}},
      ],
    });
  }

  window._ugLink=function(did,gid,lbl){
    _confirm('Link this gift to '+lbl+'? It then counts as received on the grant, and no longer as the account\u2019s own giving.',function(){
      run('setDonationGrant',[did,gid],function(r){if(!r||!r.ok){_toast('Could not link the gift',true);return;}
        _toast('Linked to '+lbl,false,true);renderUnlinkedGifts();});});};
  window.renderUnlinkedGifts=renderUnlinkedGifts;
})();
