// Contact pickers: "Assign existing" on an account page, "Add contact" on an institution, and the
// contact page's EA to and Partner (_cpDialog).
// Both search on the server as you type (contact_picker.pickContacts): the dialog opens with its
// search box ready and the first 60 contacts arrive in a fraction of a second. They used to wait
// for listContacts (the whole Contacts page, ~2.2 s and 3.7 MB on prod) before showing anything.
// Lives here because Preview.html may only shrink; the account and institution pages call
// _openAssignContact / _addContactToInst by name.

var _cpSeq=0,_cpTimer=null;
// Ask for contacts matching q (leaving out anyone already on `acct`). draw(rows,total) runs only
// for the newest request, so a slow early answer never overwrites results for what is now typed.
function _cpSearch(q,acct,draw,now){
  clearTimeout(_cpTimer);
  var my=++_cpSeq;
  var go=function(){run('pickContacts',[q,acct||''],function(r){
    if(my!==_cpSeq)return;
    draw((r&&r.rows)||[],(r&&r.total)||0);
  });};
  if(now)go();else _cpTimer=setTimeout(go,150);
}
// The result list. `pick` names the global called with the clicked contact's id; showAcct adds
// the contact's current accounts (or "unassigned") on the right.
function _cpList(rows,total,pick,showAcct){
  if(!rows.length)return '<div class="text-zinc-400 px-3 py-6 text-center">No matching contacts.</div>';
  var h=rows.map(function(c){
    var meta=!showAcct?'':(c.account?'<span class="text-zinc-400 text-xs whitespace-nowrap">'+esc(c.account)+'</span>':'<span class="text-teal-600 text-xs whitespace-nowrap">unassigned</span>');
    return '<div class="px-3 py-2 rounded-lg hover:bg-zinc-50 cursor-pointer flex items-center justify-between gap-3" data-cid="'+aesc(c.id)+'" onclick="'+pick+'(this.dataset.cid)"><div class="min-w-0"><div class="font-medium truncate">'+esc(c.name||'(no name)')+'</div><div class="text-xs text-zinc-500 truncate">'+esc(c.org||c.email||'')+'</div></div>'+meta+'</div>';
  }).join('');
  if(total>rows.length)h+='<div class="text-center text-zinc-400 text-xs py-2">+ '+(total-rows.length)+' more — refine search</div>';
  return h;
}

// "Pick one contact" dialog, for a link from the open contact to another (EA to, Partner).
// o: {title, hint, exclude: a contact id to leave out, unlink: offer Unlink, create: offer to use a
//     typed name nobody has, pick(v)}. pick gets a contact id, the typed name, or '' for Unlink.
function _cpDialog(o){
  var old=document.getElementById('cpdlg');if(old)old.remove();
  var ov=document.createElement('div');ov.id='cpdlg';
  ov.className='fixed inset-0 z-50 bg-black/40 backdrop-blur-sm grid place-items-center p-4';
  ov.innerHTML='<div role="dialog" aria-modal="true" aria-label="'+aesc(o.title)+'" class="w-full max-w-lg max-h-[80vh] flex flex-col bg-white rounded-xl shadow-xl">'+
    '<div class="px-6 py-4 border-b border-zinc-100 flex items-center justify-between"><h3 class="text-lg font-semibold">'+esc(o.title)+'</h3><button data-x aria-label="Close" class="text-zinc-400 hover:text-zinc-600 text-2xl leading-none">×</button></div>'+
    '<div class="px-6 py-3 border-b border-zinc-100"><input class="w-full px-3 py-2 rounded-lg border border-zinc-200 text-sm" placeholder="'+aesc(o.hint)+'"></div>'+
    '<div data-list class="px-3 py-2 overflow-y-auto scroll-thin text-sm"><div class="text-zinc-400 px-3 py-6 text-center">loading…</div></div>'+
    (o.unlink?'<div class="px-6 py-3 border-t border-zinc-100 flex justify-end"><button data-unlink class="text-sm text-rose-600 hover:underline">Unlink</button></div>':'')+'</div>';
  document.body.appendChild(ov);
  var inp=ov.querySelector('input'),list=ov.querySelector('[data-list]');
  var done=function(v){ov.remove();o.pick(v);};
  window._cpDlgPick=done;
  ov.onclick=function(e){
    if(e.target===ov||e.target.closest('[data-x]'))ov.remove();
    else if(e.target.closest('[data-unlink]'))done('');
    else if(e.target.closest('[data-new]'))done(inp.value.trim());
  };
  ov.onkeydown=function(e){if(e.key==='Escape')ov.remove();};
  var draw=function(rows,total){
    var q=inp.value.trim(),same=rows.some(function(c){return String(c.name||'').toLowerCase()===q.toLowerCase();});
    var kept=rows.filter(function(c){return c.id!==o.exclude;});
    list.innerHTML=_cpList(kept,total-(rows.length-kept.length),'_cpDlgPick',true)+
      (o.create&&q.split(/\s+/).length>1&&!same?'<div data-new class="px-3 py-2 rounded-lg hover:bg-teal-50 cursor-pointer text-teal-700 font-medium">+ Create “'+esc(q)+'”</div>':'');
  };
  inp.oninput=function(){_cpSearch(inp.value,'',draw);};
  _cpSearch('','',draw,true);
  setTimeout(function(){inp.focus();},40);
}

// Assign an EXISTING contact to this account. Appends (contacts.account is a comma-separated
// list) so a contact can sit on several accounts. Contacts with no account yet come first.
function _openAssignContact(acctName){
  acctName=acctName||'';
  var ov=document.getElementById('cpick');
  if(!ov){
    ov=document.createElement('div'); ov.id='cpick';
    ov.className='fixed inset-0 z-50 bg-black/40 backdrop-blur-sm grid place-items-center p-4';
    ov.onclick=function(e){if(e.target===ov)ov.setAttribute('hidden','');};
    ov.innerHTML='<div class="w-full max-w-lg max-h-[80vh] flex flex-col bg-white rounded-xl shadow-xl"><div class="px-6 py-4 border-b border-zinc-100 flex items-center justify-between"><h3 class="text-lg font-semibold">Assign contact</h3><button onclick="document.getElementById(\'cpick\').setAttribute(\'hidden\',\'\')" class="text-zinc-400 hover:text-zinc-600 text-2xl leading-none">×</button></div><div class="px-6 py-3 border-b border-zinc-100"><input id="cpq" class="w-full px-3 py-2 rounded-lg border border-zinc-200 text-sm" placeholder="Search name / company / email…"></div><div id="cplist" class="px-3 py-2 overflow-y-auto scroll-thin text-sm"></div></div>';
    document.body.appendChild(ov);
  }
  ov.removeAttribute('hidden'); ov.dataset.acct=acctName;
  var inp=document.getElementById('cpq'), list=document.getElementById('cplist');
  var draw=function(rows,total){window._cpShown={};rows.forEach(function(c){window._cpShown[c.id]=c;});list.innerHTML=_cpList(rows,total,'_cpAssign',true);};
  list.innerHTML='<div class="text-zinc-400 px-3 py-6 text-center">loading…</div>';
  inp.value='';
  inp.oninput=function(){_cpSearch(inp.value,acctName,draw);};
  inp.focus();
  _cpSearch('',acctName,draw,true);
}
// Adds the contact to the open account page's Contacts card from the row already in hand and
// redraws from the cached page (_drawDonor), so the page does not refetch getDonorFull. When the
// server filed some of the contact's emails under the account (email_rekey.py), the page's timeline
// changed too, so it refetches in place instead (_routeKeep keeps the scroll position).
function _cpAssign(cid){
  var ov=document.getElementById('cpick'); var acct=(ov&&ov.dataset.acct)||'';
  var c=(window._cpShown||{})[cid];
  run('assignContact',[cid,acct],function(res){
    ov.setAttribute('hidden','');
    var p=window._dP,nm=(res&&res.emails)>0?res.emails:0;
    if(nm){_routeKeep();_toast('Assigned '+((c&&c.name)||'contact')+' to '+acct+', with '+nm+' of their email'+(nm===1?'':'s'));return;}
    if(!c||!p||!p.account||p.account.account_name!==acct){route();return;}
    p.contacts=(p.contacts||[]).filter(function(x){return x.contact_id!==cid;})
      .concat([{contact_id:cid,full_name:c.name,job_title:c.role||'',primary_email:c.email||''}]);
    var y=window.scrollY||0; _drawDonor(); window.scrollTo(0,y);
    _toast('Assigned '+(c.name||'contact')+' to '+acct);
  });
}

// Add an existing contact (or create a new one) to an institution.
function _addContactToInst(iid){
  var old=document.getElementById('aci'); if(old)old.remove();
  var ov=document.createElement('div'); ov.id='aci';
  ov.style.cssText='position:fixed;inset:0;background:rgba(0,0,0,.3);display:grid;place-items:center;z-index:60;';
  ov.onclick=function(e){if(e.target===ov)ov.remove();};
  ov.innerHTML='<div style="background:#fff;border-radius:12px;box-shadow:0 10px 40px rgba(0,0,0,.2);width:min(540px,92vw);max-height:80vh;display:flex;flex-direction:column" onclick="event.stopPropagation()">'+
    '<div class="px-5 py-4 border-b border-zinc-100 font-semibold">Add contact to institution</div>'+
    '<div class="p-3"><input id="aciq" placeholder="Search or type a new name…" class="w-full px-3 py-2 rounded-lg border border-zinc-200 text-sm" oninput="window._aciFilt()"></div>'+
    '<div id="acilist" class="overflow-y-auto px-2 pb-2" style="max-height:52vh"><div class="px-3 py-4 text-sm text-zinc-400">loading…</div></div>'+
    '<div class="px-5 py-3 border-t border-zinc-100 flex justify-end"><button onclick="document.getElementById(\'aci\').remove()" class="px-3 py-1.5 text-sm rounded-lg border border-zinc-200 hover:bg-zinc-50">Cancel</button></div>'+
    '</div>';
  document.body.appendChild(ov);
  window._aciAdd=function(cid){run('setContactInstitution',[cid,iid],function(){document.getElementById('aci').remove();_toast('Contact added');route();});};
  window._aciCreate=function(name){name=String(name||'').trim();if(!name)return;run('saveRecord',[{table:'Contacts',values:{full_name:name}}],function(r){if(!r||!r.id){_toast('Create failed',true);return;}window._aciAdd(r.id);});};
  var draw=function(rows,total){
    var el=document.getElementById('acilist'); if(!el)return;   // closed while the search was in flight
    var raw=(document.getElementById('aciq').value||'').trim();
    var h=rows.length?_cpList(rows,total,'window._aciAdd',false):'<div class="px-3 py-4 text-sm text-zinc-400">No match.</div>';
    if(raw)h+='<div onclick="window._aciCreate(\''+esc(raw).replace(/\x27/g,"\\\x27")+'\')" class="px-3 py-2 rounded-lg hover:bg-teal-50 cursor-pointer border-t border-zinc-200 text-sm text-teal-700 font-medium">+ Create “'+esc(raw)+'” as a new contact</div>';
    el.innerHTML=h;
  };
  window._aciFilt=function(){_cpSearch(document.getElementById('aciq').value||'','',draw);};
  _cpSearch('','',draw,true);
  setTimeout(function(){var el=document.getElementById('aciq');if(el)el.focus();},40);
}
