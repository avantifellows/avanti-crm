// Contact page: "EA to" (whom this contact is the executive assistant of) and, on the person they
// assist, who assists them. Backend: ea_links.py (contacts.ea_to_contact_id, read through
// getContactFull's p.ea; setContactEA writes it). contact_page.js calls _eaToHtml / _eaOfHtml by name.
// A pick redraws the EA to box in place.
(function(){
  function link(x){return '<a class="text-teal-700 hover:underline cursor-pointer" onclick="go(\'contact\',\''+esc(x.id)+'\')">'+esc(x.name||x.id)+'</a>';}
  function cell(ea){
    var to=ea&&ea.ea_to;
    return (to?link(to):'<span class="ct-none">not set</span>')+
      (_canEdit()?'<button type="button" class="chg" id="ct-ea_to_contact_id" onclick="_eaPick()">'+(to?'Change':'Set')+'</button>':'');
  }
  window._eaToHtml=function(p){
    window._eaCur={cid:(p.contact||{}).contact_id||'',ea:p.ea||{}};
    return '<span id="eaToCell" style="display:contents">'+cell(p.ea)+'</span>';
  };
  // Who assists this person: links, or '' when nobody does.
  window._eaOfHtml=function(p){return (((p.ea||{}).eas)||[]).map(link).join(', ');};
  // Contacts are never created here: an EA links to someone already in the CRM.
  window._eaPick=function(){
    var cid=(window._eaCur||{}).cid;
    _cpDialog({title:'EA to whom?',hint:'Search the person they assist: name / company / email…',exclude:cid,
      unlink:!!(window._eaCur.ea||{}).ea_to,pick:function(tid){_eaSet(cid,tid);}});
  };
  window._eaSet=function(cid,tid){
    run('setContactEA',[cid,tid],function(r){
      if(!r||!r.ok){_toast('Save failed',true);return;}
      if((window._eaCur||{}).cid!==cid)return;
      window._eaCur.ea={ea_to:r.ea_to,eas:r.eas};
      var a=document.getElementById('eaToCell');if(a)a.innerHTML=cell(window._eaCur.ea);
      _toast(tid?('EA to '+((r.ea_to||{}).name||'')):'EA link removed');
    });
  };
})();
