// Gmail sync health (backend: email_sync.py). Three pieces:
//   _emailSyncBanner(s)  the signed-in member's mailbox needs reconnecting (ME.email_sync) — called by _gmailNag
//   _gmailSyncTag(d,tag) the Team page's per-email Gmail tag, coloured by sync status
//   _emailSyncPanel()    Team page: every connected mailbox, its status, last pull, last check, error
// Lives here because Preview.html may only shrink.
(function(){
  var day=function(s){return esc(String(s||'').slice(0,10));};
  var LOOK={ok:['bg-sky-50 text-sky-700','✉ Gmail'],needs_reauth:['bg-rose-50 text-rose-700','✉ Gmail · needs reconnect'],
    config_error:['bg-rose-50 text-rose-700','✉ Gmail · CRM client error'],error:['bg-amber-50 text-amber-700','✉ Gmail · error'],
    stale:['bg-amber-50 text-amber-700','✉ Gmail · not pulling']};
  function pill(r){
    var l=LOOK[r.status]||LOOK.ok, when=r.status==='ok'?(r.last_pull_at?' · pulled '+day(r.last_pull_at):''):(r.broken_since?' since '+day(r.broken_since):'');
    return '<span class="text-[10px] px-1.5 py-0.5 rounded whitespace-nowrap '+l[0]+'" title="'+aesc(r.error||'')+'">'+l[1]+when+'</span>';
  }
  window._gmailSyncTag=function(d,tag){return d.sync?pill(d.sync):tag('bg-sky-50 text-sky-700','✉ Gmail');};

  window._emailSyncBanner=function(s){
    if(document.getElementById('emailSyncBanner'))return;
    var ov=document.createElement('div');
    ov.id='emailSyncBanner'; ov.className='fixed bottom-3 left-3 right-3 z-[60] md:left-auto md:right-4 md:bottom-4 md:max-w-sm';
    ov.innerHTML='<div class="bg-white shadow-xl p-4 border border-rose-200 rounded-xl">'+
      '<div class="flex items-start justify-between gap-3"><div>'+
      '<div class="font-semibold text-sm text-rose-700">Your Gmail stopped syncing</div>'+
      '<div class="text-xs text-zinc-600 mt-1 leading-relaxed"><b>'+esc(s.email||s.slug)+'</b> hasn\'t synced'+
      (s.broken_since?' since '+day(s.broken_since):'')+', so the CRM can\'t see your donor email. Reconnect once to fix it.</div>'+
      '</div><button onclick="document.getElementById(\'emailSyncBanner\').remove()" class="text-zinc-400 hover:text-zinc-700 text-lg leading-none" title="Hide until next visit">×</button></div>'+
      '<div class="mt-3"><a href="'+aesc(s.auth_url||'/auth')+'" class="px-3 py-1.5 rounded-lg bg-teal-700 text-white text-xs font-medium hover:bg-teal-800">Reconnect Gmail</a></div></div>';
    document.body.appendChild(ov);
  };

  window._emailSyncPanel=function(){
    var body=document.getElementById('teamBody'); if(!body||!(window.ME&&ME.can_admin))return;
    run('emailSyncStatus',[],function(r){
      var rows=(r&&r.rows)||[]; if(!rows.length)return;
      var bad=rows.filter(function(x){return x.status!=='ok';}).length;
      var h='<div id="emailSyncPanel" class="card ring-soft overflow-hidden mt-5"><div class="px-4 py-3 text-sm font-semibold">Gmail sync'+
        ' <span class="font-normal text-zinc-500">· '+(bad?bad+' of '+rows.length+' mailboxes not syncing':'all '+rows.length+' mailboxes syncing')+
        ' · checked daily 08:00 IST</span></div><div class="overflow-x-auto scroll-thin"><table class="modern"><thead><tr>'+
        '<th>Mailbox</th><th>Member</th><th>Status</th><th>Last pull</th><th>Last working</th><th>Owner told</th><th>Error</th></tr></thead><tbody>'+
        rows.map(function(x){
          return '<tr><td>'+esc(x.email||x.slug)+'</td><td>'+esc(x.name||'—')+'</td><td>'+pill(x)+'</td>'+
            '<td class="num">'+day(x.last_pull_at)+'</td><td class="num">'+day(x.last_ok_at)+'</td><td class="num">'+day(x.notified_at)+'</td>'+
            '<td class="text-xs text-zinc-500">'+esc(String(x.error||'').slice(0,140))+'</td></tr>';
        }).join('')+'</tbody></table></div></div>';
      var old=document.getElementById('emailSyncPanel'); if(old)old.remove();
      body.insertAdjacentHTML('beforeend',h);
    });
  };
})();
