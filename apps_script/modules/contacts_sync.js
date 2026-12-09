// Team page "Contacts sync" column, and the push report for your own Google account.
// Backend: google_contacts.py (contactsSyncStatus, contactsPushReport, contactsPushDryRun,
// setContactsSyncLive). Plan: the internal PLAN-google-contacts-sync doc, not in this repo, Phase 2.
// renderTeam leaves a <td data-csync="<team_id>"> per member and calls _contactsSyncFill(list).
// Lives here because Preview.html may only shrink.
(function(){
  var tag=function(cls,txt,title){return '<span class="text-[10px] px-1.5 py-0.5 rounded '+cls+'"'+(title?' title="'+aesc(title)+'"':'')+'>'+txt+'</span>';};
  var day=function(s){return esc(String(s||'').slice(0,10));};
  function countsLine(c){
    if(!c||!c.push_set)return '';
    return 'link '+(c.link||0)+' · create '+(c.create||0)+' · update '+((c.update||0)+(c.update_on_link||0))+
      ' · duplicates '+(c.possible_duplicates||0)+(c.conflicts?' · conflicts '+c.conflicts:'')+
      (c.created!=null?' — last run created '+c.created+', updated '+c.updated+(c.deferred?', '+c.deferred+' waiting':''):'');
  }
  function cell(r,disabled){
    var c={};try{c=JSON.parse(r.push_counts||'{}');}catch(_){}
    var b=[];
    if(r.status==='error')b.push(tag('bg-rose-50 text-rose-700','error',r.error));
    else if(disabled)b.push(tag('bg-zinc-100 text-zinc-500','paused (kill switch)'));
    else if(r.live==='1')b.push(tag('bg-emerald-50 text-emerald-700','✓ live'+(r.last_push_at?' · '+day(r.last_push_at):''),countsLine(c)));
    else if(r.push_mode==='dry-run')b.push(tag('bg-amber-50 text-amber-700','dry run · '+day(r.last_push_at),countsLine(c)));
    else b.push(tag('bg-zinc-100 text-zinc-500','pulled · '+day(r.last_ok_at)));
    var o=aesc(r.owner);
    if(r.mine)b.push('<button class="text-[11px] text-teal-700 hover:underline" onclick="_contactsSyncReport()">Report</button>');
    if(r.live==='1')b.push('<button class="text-[11px] text-zinc-500 hover:underline" onclick="_contactsSyncLive(\''+o+'\',false)">Pause</button>');
    else if(r.push_counts)b.push('<button class="text-[11px] text-teal-700 hover:underline" onclick="_contactsSyncLive(\''+o+'\',true)">Go live</button>');
    return '<div class="flex items-center gap-1.5 flex-wrap py-0.5">'+(r.owner?'<span class="text-zinc-400 text-[11px]">'+esc(r.owner)+'</span>':'')+b.join(' ')+'</div>';
  }
  window._contactsSyncFill=function(list){
    run('contactsSyncStatus',[],function(st){
      var by={};(st&&st.rows||[]).forEach(function(r){by[String(r.owner||'').toLowerCase()]=r;});
      (list||[]).forEach(function(m){
        var td=document.querySelector('[data-csync="'+String(m.team_id||m.initials).replace(/"/g,'\\"')+'"]');
        if(!td)return;
        var emails=[m.email].concat((m.identities||[]).map(function(d){return d.email;})).map(function(e){return String(e||'').toLowerCase();});
        var rows=emails.filter(function(e,i){return e&&emails.indexOf(e)===i&&by[e];}).map(function(e){return by[e];});
        td.innerHTML=rows.length?rows.map(function(r){return cell(r,st.disabled);}).join(''):'<span class="text-[11px] text-zinc-400">not connected</span>';
      });
    });
  };
  window._contactsSyncLive=function(owner,on){
    _confirm(on?('Start writing to '+owner+'\'s Google Contacts?\n\nEvery CRM contact goes into their "Avanti CRM" group. Matching contacts are updated in place (each one backed up first); nothing is deleted. Read their dry-run report first.')
               :('Pause the contacts push for '+owner+'? Nothing already on their phone is removed.'),function(){
      run('setContactsSyncLive',[owner,on],function(){_toast(on?'Live — the next hourly run writes':'Paused');renderTeam();});
    });
  };
  function modal(html){
    var old=document.getElementById('csyncModal');if(old)old.remove();
    var ov=document.createElement('div');ov.id='csyncModal';
    ov.className='fixed inset-0 bg-black/30 flex items-center justify-center p-4 z-[70]';
    ov.onclick=function(e){if(e.target===ov)ov.remove();};
    ov.innerHTML='<div class="bg-white rounded-xl shadow-xl w-full max-w-3xl max-h-[86vh] overflow-y-auto p-5 text-sm">'+html+'</div>';
    document.body.appendChild(ov);
  }
  function short(v){v=String(v==null?'':v);return v.length>160?v.slice(0,160)+'…':v;}
  function draw(reps){
    if(!reps.length){modal('<div class="font-semibold mb-2">Contacts push</div><div class="text-zinc-500 mb-3">No report yet for your account.</div>'+
      '<button class="px-3 py-2 rounded-lg bg-teal-700 text-white" onclick="_contactsSyncDryRun(this)">Run a dry run now</button>');return;}
    var h='';
    reps.forEach(function(x){
      var r=x.report||{},c=r.counts||x.counts||{};
      h+='<div class="mb-5"><div class="flex items-baseline justify-between"><div class="font-semibold text-base">'+esc(x.owner)+'</div>'+
        '<div class="text-xs text-zinc-500">'+(x.live?'live':'dry run')+(x.at?' · '+esc(x.at):'')+'</div></div>'+
        '<div class="grid grid-cols-3 sm:grid-cols-6 gap-2 my-3">'+
        [['CRM contacts',c.push_set],['link existing',c.link],['create new',c.create],['update',(c.update||0)+(c.update_on_link||0)],
         ['possible duplicates',c.possible_duplicates],['conflicts',c.conflicts]].map(function(k){
          return '<div class="rounded-lg bg-zinc-50 p-2"><div class="text-lg font-semibold num">'+esc(k[1]||0)+'</div><div class="text-[11px] text-zinc-500">'+k[0]+'</div></div>';}).join('')+'</div>'+
        (r.runs_needed?'<div class="text-xs text-zinc-500 mb-2">Group "Avanti CRM": '+esc(c.group||'')+'. At the hourly write limit this takes about '+r.runs_needed+' run(s).</div>':'');
      if((r.sample_updates||[]).length){
        h+='<div class="font-medium mt-3 mb-1">Sample changes to contacts already in your book</div><table class="modern text-xs"><thead><tr><th>Contact</th><th>Field</th><th>Now</th><th>After</th></tr></thead><tbody>';
        r.sample_updates.forEach(function(u){Object.keys(u.changes||{}).forEach(function(f,i){
          h+='<tr><td>'+(i?'':esc(u.name))+'</td><td>'+esc(f)+'</td><td class="text-zinc-500 whitespace-pre-line">'+esc(short(u.changes[f][0]))+'</td><td class="whitespace-pre-line">'+esc(short(u.changes[f][1]))+'</td></tr>';});});
        h+='</tbody></table>';
      }
      if((r.sample_creates||[]).length)h+='<div class="font-medium mt-3 mb-1">Sample new contacts</div><ul class="text-xs list-disc pl-5">'+r.sample_creates.map(function(d){
        return '<li>'+esc(d.name)+(d.title?' — '+esc(d.title):'')+(d.emails&&d.emails.length?' · '+esc(d.emails.join(', ')):'')+'</li>';}).join('')+'</ul>';
      if((r.possible_duplicates||[]).length)h+='<div class="font-medium mt-3 mb-1">Possible duplicates in your book</div><div class="text-[11px] text-zinc-500 mb-1">Sync links the best match; merge the others with Google Contacts\' Merge &amp; fix.</div><ul class="text-xs list-disc pl-5">'+
        r.possible_duplicates.map(function(d){return '<li>'+esc(d.name)+(d.why?': not linked to '+esc((d.also||[]).join(', '))+' ('+esc(d.why)+') — created new':': linked “'+esc(d.linked)+'”, also '+esc((d.also||[]).join(', ')))+'</li>';}).join('')+'</ul>';
      if((r.conflicts||[]).length)h+='<div class="font-medium mt-3 mb-1">Not pushed: the matching contact is already linked to another CRM contact</div><ul class="text-xs list-disc pl-5">'+
        r.conflicts.map(function(d){return '<li>'+esc(d.name)+' ('+esc(d.contact_id)+') — '+esc((d.already_linked_to||[]).join(', '))+'</li>';}).join('')+'</ul>';
      h+='</div>';
    });
    modal(h+'<button class="px-3 py-2 rounded-lg border border-zinc-200 hover:bg-zinc-50" onclick="_contactsSyncDryRun(this)">Run a fresh dry run</button>');
  }
  window._contactsSyncReport=function(){run('contactsPushReport',[],function(r){draw((r&&r.reports)||[]);});};
  window._contactsSyncDryRun=function(btn){
    if(btn){btn.disabled=true;btn.textContent='Reading your Google Contacts…';}
    runF('contactsPushDryRun',[],function(r){draw((r&&r.reports)||[]);},function(){if(btn){btn.disabled=false;btn.textContent='Run a dry run now';}});
  };
})();
