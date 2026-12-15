// Account page: "Who to talk to" — the contacts tagged on this account: six roles (decision
// maker, executive sponsor, champion, programme/CSR, EA, finance/compliance) and two
// markers (Grant Lead — one per account — and Cultivate as Individual Donor), plus the free-text accounts.reach_notes. Backend: account_people.py (setAccountPerson; getDonorFull returns
// p.people). Lives here because Preview.html may only shrink: renderDonor calls
// _acctPeopleCard (right rail), _acctRoleChips (the markers beside a Contacts-tab name) and
// _acctRoleCell (the Contacts tab's Role column, a dropdown; setAccountPersonRole) by name.
// Edits redraw the card and the chips in place (no route() reload). A person with an "EA to" link
// (ea_links.py) shows whom they assist, in the card and beside an EA's Role.
(function(){
  // Order = account_people.ROLES (lead first, to cultivate last).
  var ROLES=[['lead','Grant Lead'],['decision_maker','Decision maker'],['executive_sponsor','Executive sponsor'],
             ['champion','Champion'],['programme_csr','Programme / CSR'],['ea','EA'],
             ['finance_compliance','Finance / compliance'],['to_cultivate','Cultivate as Individual Donor']];
  var HINT={lead:'The one person you go to first on the grant (one per account; setting it moves it)',
            decision_maker:'Approves or renews the money; signs',
            executive_sponsor:'Senior leader whose backing matters, even if they don\'t run the grant',
            champion:'Inside advocate, e.g. the deal team',programme_csr:'Day-to-day: reporting, visits',
            ea:'An executive assistant: the way in to someone (EA to whom: set on their contact page)',finance_compliance:'Receipts, UCs, FCRA paperwork. Never on thank-you lists',
            to_cultivate:'Someone here to cultivate as an individual donor'};
  function P(){return window._dP||{};}
  function people(){return P().people||[];}
  function aid(){return (P().account||{}).account_id||'';}

  function rowHtml(x){
    var name=x.full_name||x.contact_id;
    return '<div class="flex items-start justify-between gap-2 py-0.5">'+
      '<div class="min-w-0 text-sm">'+(x.thank_you?'<span class="text-emerald-500 mr-1" title="On the thank-you / festival list">●</span>':'')+'<a onclick="go(\'contact\',\''+esc(x.contact_id)+'\')" class="text-teal-700 hover:underline cursor-pointer">'+esc(name)+'</a>'+
      (x.job_title?' <span class="text-zinc-400 text-xs">· '+esc(x.job_title)+'</span>':'')+eaTo(x)+
      (x.note?'<div class="text-xs text-zinc-500">'+esc(x.note)+'</div>':'')+'</div>'+
      (_canEdit()?'<span class="shrink-0 flex gap-1.5 text-xs">'+
        '<button title="Edit the note" onclick="_apOpen(\''+esc(x.contact_id)+'\',\''+x.role+'\')" class="text-zinc-300 hover:text-teal-700">✎</button>'+
        '<button title="Remove this tag" onclick="_apSet(\''+esc(x.contact_id)+'\',\''+x.role+'\',false,\'\')" class="text-zinc-300 hover:text-rose-600">×</button></span>':'')+
      '</div>';
  }
  // "EA to <name>" (contacts.ea_to_contact_id, ea_links.py): whom an EA assists.
  function eaTo(x){
    if(!x||!x.ea_to_contact_id)return '';
    return '<div class="text-xs text-zinc-500">EA to <a onclick="event.stopPropagation();go(\'contact\',\''+esc(x.ea_to_contact_id)+'\')" class="text-teal-700 hover:underline cursor-pointer">'+esc(x.ea_to_name||x.ea_to_contact_id)+'</a></div>';
  }
  function body(){
    var ps=people(),h='';
    ROLES.forEach(function(r){
      var xs=ps.filter(function(x){return x.role===r[0];});
      if(!xs.length)return;
      h+='<div class="mb-2"><div class="text-[11px] uppercase tracking-wider font-semibold text-zinc-500" title="'+esc(HINT[r[0]])+'">'+esc(r[1])+'</div>'+xs.map(rowHtml).join('')+'</div>';
    });
    if(!h)h='<div class="text-sm text-zinc-400 mb-2">No one tagged yet.'+(_canEdit()?' Tag the lead, the decision maker and the champions so nobody has to ask.':'')+'</div>';
    var rn=(P().account||{}).reach_notes||'';
    h+='<div class="border-t border-zinc-100 pt-2 mt-1"><div class="text-[11px] uppercase tracking-wider font-semibold text-zinc-500 mb-1">How to reach them</div>'+
      (_canEdit()?'<div id="apReach" class="ed rounded px-1.5 py-1 border border-transparent hover:border-zinc-200 cursor-text" title="Click to edit" onclick="_apReachEdit()">'+
        (rn.trim()?'<div class="md text-sm leading-relaxed">'+md(rn)+'</div>':'<span class="text-zinc-400 text-sm">— e.g. the gift came through the EA; the CFO is the relationship</span>')+'</div>'
       :(rn.trim()?'<div class="md text-sm leading-relaxed">'+md(rn)+'</div>':'<span class="text-zinc-400 text-sm">—</span>'))+
      '</div><div id="apForm"></div>';
    return h;
  }
  window._acctPeopleCard=function(){
    return '<div id="acctPeopleCard" class="card ring-soft p-4"><div class="flex items-center justify-between mb-2">'+
      '<span class="text-xs uppercase tracking-wider font-semibold text-zinc-500">Who to talk to</span>'+
      (_canEdit()?'<button onclick="_apOpen(\'\',\'\')" class="text-xs text-teal-700 hover:underline">+ Tag a person</button>':'')+
      '</div><div id="apBody">'+body()+'</div></div>';
  };
  // Name cell: only the lead / to-cultivate markers, small, since they sit on top of a role.
  // The role itself has its own column (_acctRoleCell), a dropdown of the six roles.
  var MARK={lead:1,to_cultivate:1};
  function chips(cid){
    var xs=people().filter(function(x){return x.contact_id===cid&&MARK[x.role];});
    return xs.map(function(x){return '<span class="ml-1 text-[11px] px-1.5 py-0.5 rounded-full bg-indigo-50 text-indigo-700 font-normal whitespace-nowrap inline-block" title="'+esc(x.note||HINT[x.role]||'')+'">'+esc(x.role_label||x.role)+'</span>';}).join('');
  }
  function roleSel(cid){
    var cur=people().filter(function(x){return x.contact_id===cid&&!MARK[x.role];})[0]||{};
    var rs=ROLES.filter(function(r){return !MARK[r[0]];});
    if(!_canEdit())return cur.role?'<span class="text-zinc-700" title="'+esc(cur.note||HINT[cur.role]||'')+'">'+esc(cur.role_label||cur.role)+'</span>':'<span class="text-zinc-300">—</span>';
    return '<select onclick="event.stopPropagation()" onchange="_apRole(\''+esc(cid)+'\',this.value,this)" title="'+esc(cur.note||HINT[cur.role]||'Their role on this account')+'" '+
      'class="ed px-2 py-1 rounded-md border border-transparent hover:border-zinc-200 focus:border-zinc-300 bg-transparent text-sm cursor-pointer'+(cur.role?'':' text-zinc-400')+'">'+
      '<option value="">—</option>'+rs.map(function(r){return '<option value="'+r[0]+'"'+(r[0]===cur.role?' selected':'')+' title="'+esc(HINT[r[0]])+'">'+esc(r[1])+'</option>';}).join('')+'</select>';
  }
  window._acctRoleChips=function(a,p,c){return '<span data-apr="'+esc(c.contact_id)+'">'+chips(c.contact_id)+'</span>';};
  function roleCell(cid){
    var ea=people().filter(function(x){return x.contact_id===cid&&x.role==='ea';})[0];
    return roleSel(cid)+eaTo(ea);
  }
  window._acctRoleCell=function(c){return '<span data-aprole="'+esc(c.contact_id)+'">'+roleCell(c.contact_id)+'</span>';};
  window._apRole=function(cid,role,el){
    if(el)el.disabled=true;
    run('setAccountPersonRole',[aid(),cid,role],function(r){
      if(!r||!r.ok){_toast('Save failed',true);redraw();return;}
      P().people=r.people;redraw();_toast(role?'Role saved':'Role cleared');});
  };
  function redraw(){
    var b=document.getElementById('apBody');if(b)b.innerHTML=body();
    [].forEach.call(document.querySelectorAll('[data-apr]'),function(el){el.innerHTML=chips(el.getAttribute('data-apr'));});
    [].forEach.call(document.querySelectorAll('[data-aprole]'),function(el){el.innerHTML=roleCell(el.getAttribute('data-aprole'));});
  }
  window._apSet=function(cid,role,on,note){
    run('setAccountPerson',[aid(),cid,role,on,note||''],function(r){
      if(!r||!r.ok){_toast('Save failed',true);return;}
      P().people=r.people;redraw();_toast(on?'Tagged':'Tag removed');});
  };
  window._apOpen=function(cid,role){
    var f=document.getElementById('apForm');if(!f)return;
    var cur=people().filter(function(x){return x.contact_id===cid&&x.role===role;})[0]||{};
    var cs=(P().contacts||[]).slice().sort(function(x,y){return String(x.full_name||'').localeCompare(String(y.full_name||''));});
    if(cid&&!cs.some(function(c){return c.contact_id===cid;}))cs.unshift({contact_id:cid,full_name:cur.full_name||cid});
    var sel='px-2 py-1 rounded border border-zinc-200 text-sm w-full';
    if(!role)role='decision_maker';
    f.innerHTML='<div class="border-t border-zinc-100 pt-2 mt-2 space-y-1.5">'+
      '<select id="apC" class="'+sel+'"><option value="">Contact on this account…</option>'+cs.map(function(c){return '<option value="'+esc(c.contact_id)+'"'+(c.contact_id===cid?' selected':'')+'>'+esc(c.full_name||c.contact_id)+'</option>';}).join('')+'</select>'+
      '<select id="apR" class="'+sel+'">'+ROLES.map(function(r){return '<option value="'+r[0]+'"'+(r[0]===role?' selected':'')+' title="'+esc(HINT[r[0]])+'">'+esc(r[1])+'</option>';}).join('')+'</select>'+
      '<input id="apN" class="'+sel+'" placeholder="Note (optional) — e.g. book his time through her" value="'+esc(cur.note||'')+'">'+
      '<div class="flex justify-end gap-3 text-xs"><button onclick="document.getElementById(\'apForm\').innerHTML=\'\'" class="text-zinc-500 hover:underline">Cancel</button>'+
      '<button onclick="_apSave()" class="text-teal-700 font-medium hover:underline">Save</button></div></div>';
    f.scrollIntoView({block:'nearest'});
    (cid?document.getElementById('apR'):document.getElementById('apC')).focus();
  };
  window._apSave=function(){
    var cid=document.getElementById('apC').value,role=document.getElementById('apR').value,note=document.getElementById('apN').value;
    if(!cid){_toast('Pick a contact',true);return;}
    _apSet(cid,role,true,note);
  };
  window._apReachEdit=function(){
    var view=document.getElementById('apReach');if(!view)return;
    var a=P().account||{},raw=a.reach_notes||'';
    var ta=document.createElement('textarea');ta.value=raw;ta.className='w-full px-2 py-1.5 rounded border border-teal-300 text-sm';
    ta.rows=Math.min(10,Math.max(3,raw.split('\n').length+1));ta.placeholder='Who to message and how — anything that is not a role above';
    var done=false;
    ta.onkeydown=function(e){if(e.key==='Escape'){done=true;redraw();}};
    ta.onblur=function(){if(done)return;done=true;var nv=ta.value;
      run('setInlineField',['account',a.account_id,'reach_notes',nv],function(res){
        if(!res||!res.ok){_toast('Save failed',true);return;}
        a.reach_notes=nv;redraw();_toast('Saved');});};
    view.replaceWith(ta);ta.focus();
  };
})();
