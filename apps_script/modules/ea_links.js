// Contact page: "EA to" (whom this contact is the executive assistant of) and, on the person they
// assist, "EA" (who assists them). Backend: ea_links.py — contacts.ea_to_contact_id, read through
// getContactFull's p.ea; setContactEA writes it. Lives here because Preview.html may only shrink:
// renderContact calls _eaRows(p,row) by name inside the header card. A pick redraws the two cells
// in place (no route() reload).
(function(){
  function link(x){return '<a class="text-teal-700 hover:underline cursor-pointer" onclick="go(\'contact\',\''+esc(x.id)+'\')">'+esc(x.name||x.id)+'</a>';}
  function toCell(cid,ea){
    var v=(ea&&ea.ea_to)?link(ea.ea_to):'<span class="text-zinc-400">—</span>';
    if(_canEdit())v+=' <button title="'+((ea&&ea.ea_to)?'Change or unlink':'Set whom they assist')+'" onclick="_eaPick(\''+esc(cid)+'\')" class="text-zinc-300 hover:text-teal-700 text-xs">✎</button>';
    return v;
  }
  function eaCell(ea){
    var xs=(ea&&ea.eas)||[];
    return xs.length?xs.map(link).join(', '):'';
  }
  // The header-card rows. "EA" (the reverse) only when someone assists this person.
  window._eaRows=function(p,row){
    var cid=(p.contact||{}).contact_id||'', ea=p.ea||{};
    window._eaCur={cid:cid,ea:ea};
    var h=row('EA to','<span id="eaToCell">'+toCell(cid,ea)+'</span>');
    var e=eaCell(ea);
    return e?h+row('EA',e):h;   // a pick here changes whom THIS contact assists, never this row
  };
  function redraw(cid,ea){
    window._eaCur={cid:cid,ea:ea};
    var a=document.getElementById('eaToCell');if(a)a.innerHTML=toCell(cid,ea);
  }
  // Picker: search live contacts as you type (contact_picker.pickContacts, the shared search),
  // pick one to link, or Unlink. Contacts are never created here: an EA links to someone already in the CRM.
  window._eaPick=function(cid){
    var old=document.getElementById('eapick');if(old)old.remove();
    var ov=document.createElement('div');ov.id='eapick';
    ov.className='fixed inset-0 z-50 bg-black/40 backdrop-blur-sm grid place-items-center p-4';
    ov.onclick=function(e){if(e.target===ov)ov.remove();};
    var has=!!((window._eaCur||{}).ea||{}).ea_to;
    ov.innerHTML='<div class="w-full max-w-lg max-h-[80vh] flex flex-col bg-white rounded-xl shadow-xl">'+
      '<div class="px-6 py-4 border-b border-zinc-100 flex items-center justify-between"><h3 class="text-lg font-semibold">EA to whom?</h3><button onclick="document.getElementById(\'eapick\').remove()" class="text-zinc-400 hover:text-zinc-600 text-2xl leading-none">×</button></div>'+
      '<div class="px-6 py-3 border-b border-zinc-100"><input id="eaq" class="w-full px-3 py-2 rounded-lg border border-zinc-200 text-sm" placeholder="Search the person they assist: name / company / email…"></div>'+
      '<div id="ealist" class="px-3 py-2 overflow-y-auto scroll-thin text-sm"><div class="text-zinc-400 px-3 py-6 text-center">loading…</div></div>'+
      (has?'<div class="px-6 py-3 border-t border-zinc-100 flex justify-end"><button onclick="_eaSet(\''+esc(cid)+'\',\'\')" class="text-sm text-rose-600 hover:underline">Unlink</button></div>':'')+
      '</div>';
    document.body.appendChild(ov);
    window._eaChoose=function(tid){_eaSet(cid,tid);};
    var draw=function(rows,total){
      var el=document.getElementById('ealist');if(!el)return;
      el.innerHTML=_cpList(rows.filter(function(c){return c.id!==cid;}),total,'_eaChoose',true);
    };
    var inp=document.getElementById('eaq');
    inp.oninput=function(){_cpSearch(inp.value,'',draw);};
    _cpSearch('','',draw,true);
    setTimeout(function(){inp.focus();},40);
  };
  window._eaSet=function(cid,tid){
    run('setContactEA',[cid,tid],function(r){
      var ov=document.getElementById('eapick');if(ov)ov.remove();
      if(!r||!r.ok){_toast('Save failed',true);return;}
      redraw(cid,{ea_to:r.ea_to,eas:r.eas});
      _toast(tid?('EA to '+((r.ea_to||{}).name||'')):'EA link removed');
    });
  };
})();
