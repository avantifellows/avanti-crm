// Bank Recon → Pull latest → Search email…: the mailbox searches an admin starts by hand
// (mail_searches.py). Nothing here runs on a timer; the list shows when each last ran and what it found.
function _mailSearches(){
  _modal('Search email','<div class="text-sm text-zinc-600 mb-3">These look inside mailboxes, so they run only when you press Run. One runs at a time, and the cheque search takes several minutes. You can close this and come back.</div><div id="mailSearches" class="text-sm text-zinc-400">Loading…</div>');
  _mailSearchLoad();
}
function _mailSearchLoad(){
  runF('listMailSearches',[],function(r){
    var el=document.getElementById('mailSearches');if(!el)return;      // the box was closed
    el.innerHTML=_mailSearchRows(r);
    if(r.running)setTimeout(function(){if(document.getElementById('mailSearches'))_mailSearchLoad();},5000);
  },function(){var el=document.getElementById('mailSearches');if(el)el.textContent='Could not load the searches. Close this and try again.';});
}
function _mailSearchRows(r){
  return r.searches.map(function(s){
    var when=s.at?String(s.at).slice(0,10):'';
    var state=s.status==='running'?'<span class="text-teal-700">Running…</span>':
      s.status==='failed'?'<span class="text-rose-700">Failed '+esc(when)+': '+esc(s.result)+'</span>':
      s.status==='stopped'?'<span class="text-amber-700">Stopped before it finished ('+esc(when)+'). Run it again.</span>':
      when?'Last run '+esc(when)+': '+esc(s.result):'Not run yet';
    return '<div class="flex items-start justify-between gap-3 py-3 border-t border-zinc-100"><div class="min-w-0">'+
      '<div class="font-medium text-zinc-800">'+esc(s.name)+'</div><div class="text-zinc-600">'+esc(s.looks_for)+(s.days?', from the last '+s.days+' days':'')+'</div>'+
      '<div class="text-xs text-zinc-500">'+esc(s.whose)+'</div><div class="text-xs text-zinc-500 mt-1 break-words">'+state+'</div></div>'+
      '<button onclick="_mailSearchRun(\''+esc(s.key)+'\')" '+(r.running?'disabled ':'')+'class="shrink-0 px-3 py-1.5 rounded-lg border border-zinc-300 bg-white text-sm text-zinc-800 hover:bg-zinc-50 disabled:opacity-50">Run</button></div>';
  }).join('');
}
function _mailSearchRun(key){run('runMailSearch',[key],function(){_mailSearchLoad();});}
