// People at a company who are donors or prospects in their own right (backend: company_people.py).
//   _companyPeopleCard(p)  account page, in a company's People box: the people at its institution who
//                          have their own account, with stage, next step and owner. account_page.js
//                          calls it by name; '' on a person's page or when there is nobody to show.
//   _ownAccount(cid)       contact page, "Make individual account": shows what will happen (the
//                          server's plan), lets the user change the name and untick a task, then does it.
//   _movedToast(res)       a new task that went to the person's own account: says so.
//   _npPick, _npCreate     the last step of "Mark for outreach" (Preview.html _newProspect): the account
//                          picked or made. A person's own account takes them off the company's.
function _companyPeopleCard(p){
  var i=p.institution||{},ps=i.people||[];if(!ps.length&&!i.no_account)return '';
  var name=esc(i.legal_name||i.domain||'this institution');
  var more=i.no_account?'<div class="text-xs text-zinc-500 mt-3">'+i.no_account+' more contact'+(i.no_account===1?'':'s')+' at '+name+' '+(i.no_account===1?'is':'are')+
    ' on no account. <a onclick="go(\'institution\',\''+esc(i.institution_id)+'\')" class="text-teal-700 hover:underline cursor-pointer">See them ↗</a></div>':'';
  return '<div id="coPeople" class="card ring-soft p-5 mb-4">'+
    _aHead('People here with their own account',String(ps.length),'')+
    '<div class="text-xs text-zinc-500 mb-3">Donors and prospects at '+name+'. Their tasks and grants are on their own account, not this one.</div>'+
    (ps.length?table([
      {label:'Name',kind:'lead',cell:function(x){return '<a onclick="go(\'donor\',\''+esc(x.account_id)+'\')" class="font-medium text-teal-700 hover:underline cursor-pointer">'+esc(x.account_name)+'</a>';}},
      {label:'Stage',kind:'mark',cell:function(x){return _stageChip(x.stage);}},
      {label:'Next step',cell:function(x){var s=x.next_step;return s?esc(s.title)+(s.deadline?' <span class="text-xs text-zinc-500 whitespace-nowrap">· '+esc(s.deadline)+'</span>':''):'<span class="text-zinc-400">None</span>';}},
      {label:'FR POC',cls:'text-zinc-500',cell:function(x){return esc(_who(x.fr_poc))||'<span class="text-zinc-400">—</span>';}}
    ],ps):'<div class="text-sm text-zinc-400">Nobody yet. On a contact’s page, <b>Make individual account</b> starts one.</div>')+more+'</div>';
}
function _movedToast(res){if(res&&res.moved_to)_toast('Task added on '+res.moved_to+': they have their own account');}
function _ownAccount(cid){
  runF('makeIndividualAccount',[cid],function(p){
    var ov=document.createElement('div');ov.id='ownAcct';ov.className='fixed inset-0 z-[80] bg-black/40 grid place-items-center p-4';
    var on=(p.companies||[]).map(esc).join(', '),ts=p.tasks||[],inst=esc(p.institution||'');
    var line=function(h){return '<li>'+h+'</li>';};
    ov.innerHTML='<div role="dialog" aria-modal="true" aria-label="Make individual account" class="w-full max-w-lg max-h-[85vh] flex flex-col bg-white rounded-xl shadow-xl">'+
      '<div class="px-6 py-4 border-b border-zinc-100 flex items-center justify-between"><h3 class="text-lg font-semibold">Make individual account</h3><button data-x aria-label="Close" class="text-zinc-400 hover:text-zinc-600 text-2xl leading-none">×</button></div>'+
      '<div class="px-6 py-4 overflow-y-auto scroll-thin text-sm">'+
        (p.existing?'<p class="mb-3"><b>'+esc(p.name)+'</b> already has an individual account. This moves them to it. If that is a different person with the same name, close this and rename one of them first.</p>'
          :'<label for="oaName" class="block text-xs text-zinc-500 mb-1">Account name (for a couple, use both names)</label><input id="oaName" class="w-full px-3 py-2 rounded-lg border border-zinc-200 mb-3" value="'+esc(p.name)+'">')+
        '<ul class="list-disc pl-5 space-y-1 text-zinc-600">'+
          (inst?line('It is linked to <b>'+inst+'</b>.'):line('No institution is set, so it is not linked to a company.'))+
          (p.existing?'':line('It takes the FR and Board POC of the contact, or of the company.'))+
          line('No stage is set. Use <b>Mark for outreach</b> on their page when you want to ask them; it adds no grant.')+'</ul>'+
        (on?'<label class="flex items-start gap-2 mt-4"><input id="oaKeep" type="checkbox" class="mt-0.5"'+(p.keep?' checked':'')+'><span>Also keep them as a contact on '+on+'<span class="block text-xs text-zinc-500">Tick this if they work with us on its grants.</span></span></label>':'')+
        (ts.length?'<div class="mt-4 mb-1 font-medium">Open tasks to move with them</div>'+ts.map(function(t){
          return '<label class="flex items-start gap-2 py-1"><input type="checkbox" data-task="'+esc(t.task_id)+'" class="mt-0.5" checked><span>'+esc(t.title)+(t.deadline?' <span class="text-xs text-zinc-500">· '+esc(t.deadline)+'</span>':'')+'</span></label>';}).join(''):'')+
      '</div><div class="px-6 py-3 border-t border-zinc-100 flex justify-end gap-2"><button data-x class="px-3 py-2 rounded-lg border border-zinc-200 text-sm hover:bg-zinc-50">Cancel</button>'+
      '<button data-ok class="px-3 py-2 rounded-lg bg-teal-700 text-white text-sm font-medium hover:bg-teal-800">'+(p.existing?'Move to their account':'Make account')+'</button></div></div>';
    document.body.appendChild(ov);
    var ok=ov.querySelector('[data-ok]'),nm=ov.querySelector('#oaName'),kp=ov.querySelector('#oaKeep');
    (nm||ok).focus();
    ov.onkeydown=function(e){if(e.key==='Escape')ov.remove();};
    ov.onclick=function(e){
      if(e.target===ov||e.target.closest('[data-x]')){ov.remove();return;}
      if(!e.target.closest('[data-ok]'))return;
      ok.disabled=true;
      var ids=[].filter.call(ov.querySelectorAll('[data-task]'),function(x){return x.checked;}).map(function(x){return x.dataset.task;});
      runF('makeIndividualAccount',[cid,nm?nm.value:p.name,ids,kp?kp.checked:false,true],function(r){
        ov.remove();_toast((p.existing?'Moved to ':'Made ')+r.account_name+(r.tasks_moved?' · '+r.tasks_moved+' task'+(r.tasks_moved===1?'':'s')+' moved':''));
        go('donor',r.account_id);
      },function(){ok.disabled=false;});
    };
  });
}
function _npPick(aid,aname,atype){
  var go2=function(){_startChasingAsk(aid,aname,atype);};
  // A person's own account takes them off the company's (company_people.py).
  if(window._npContact){var cid=window._npContact.cid,own=atype==='Individual'&&window._npType==='Individual';window._npContact=null;
    if(own)runF('makeIndividualAccount',[cid,aname,null,null,true],go2);else run('assignContact',[cid,aname||''],function(){go2();});}
  else go2();
}
function _npCreate(){
  var name=(document.getElementById('npName').value||'').trim();if(!name)return;
  var b=document.getElementById('npNewBtn');if(b){b.disabled=true;b.textContent='Creating…';}
  var type=window._npType||'Foundation';
  var reset=function(){if(b){b.disabled=false;b.textContent='+ Create new account';}};
  // A refused name (e.g. one with a comma — account_names.py) toasts the server's reason; reset the button.
  if(window._npContact&&type==='Individual'){runF('makeIndividualAccount',[window._npContact.cid,name,null,null,true],function(r){window._npContact=null;_startChasingAsk(r.account_id,r.account_name,'Individual');},reset);return;}
  runF('saveRecord',[{table:'Accounts',values:{account_name:name,type:type}}],function(res){
    if(!res||!res.id){reset();_toast('Could not create account.',true);return;}
    var aid=res.id;
    var done=function(){_startChasingAsk(aid,name,type);};
    if(window._npContact){var cid=window._npContact.cid;window._npContact=null;run('assignContact',[cid,name],function(){done();});}
    else done();
  },reset);
}
