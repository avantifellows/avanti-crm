// The grant page's Documents box (grant page redesign, PR 7, Dec 2026).
//
// One row per document: the name, Needed or Not needed, and the link (edits in place). A grant
// that will never have one of them (an internal transfer has no proposal) marks it Not needed
// with a note, and the note shows on the row: “note” · who, date · edit. The server works out
// each row (grant_documents.py) and sends p.documents = {rows, needed, have, title}; the box
// title reads "Documents · N of M needed".
//
// Not needed is PR 3's switch-off, stored once as DOC-NEEDED with the document's link column as
// the item (flag_suppressions.setNotNeeded). It needs a note, here and on the server, and it
// also clears today's "No MoU" / "No budget" flags for that document. "Needed again" lifts it
// (flag_ui.js _flagUndo, which asks why). A default for a kind of grant (an admin's
// setFlagDefault) reads "Not needed (default for AF USA)" and only an admin can lift it.
// KPIs and the Drive folder are optional: shown with their link, never counted.

var _GDOC_CODE='DOC-NEEDED';

function _gDocState(r){
  var o=r.off||{};
  if(r.state==='not_needed'){
    var head=o.source==='default'?'Not needed (default for '+(o.default_for||'this kind of grant')+')':(o.kind==='dont_flag'?'Not flagged':'Not needed');
    var who=[o.by_name||o.by||'',String(o.at||'').slice(0,10)].filter(Boolean).join(', ');
    var can=o.source==='default'?!!(window.ME&&ME.can_admin):_canEdit();
    var acts=can?(o.source==='default'?'':' · <a class="text-teal-700 hover:underline cursor-pointer" onclick="_gDocNotNeeded('+aesc(JSON.stringify(r.col))+')">edit</a>')+
      ' · <a class="text-teal-700 hover:underline cursor-pointer" onclick="_flagUndo('+aesc(JSON.stringify(o.id||''))+')">Needed again</a>':'';
    return '<div class="text-zinc-600 whitespace-nowrap">'+esc(head)+'</div>'+
      '<div class="text-xs text-zinc-500" data-doc-note>'+(o.note?'“'+esc(o.note)+'”':'')+(who?' · '+esc(who):'')+acts+'</div>';
  }
  if(r.state==='optional')return '<span class="text-zinc-400">Optional</span>';
  var tag=r.state==='have'?'<span class="text-zinc-700">Needed</span>':'<span class="text-rose-700 font-medium">Needed · missing</span>';
  return tag+(_canEdit()?' <a class="text-xs text-teal-700 hover:underline cursor-pointer ml-1" onclick="_gDocNotNeeded('+aesc(JSON.stringify(r.col))+')">Not needed…</a>':'');
}

function _gDocumentsHtml(p,o){
  var g=p.grant||{},id=g.grant_id||'',d=p.documents||{rows:[]};
  return _gMovedRow(p,o,'documents')+   // MoU status, at the stages that move it here (grant_details.js)
    table([{label:'Document',kind:'lead',cls:'whitespace-nowrap',cell:function(r){return esc(r.label)+(r.link?' <a href="'+esc(r.link)+'" target="_blank" rel="noopener" class="text-teal-600">↗</a>':'');}},
      {label:'Needed',cell:_gDocState},
      {label:'Link',cls:'text-right',cell:function(r){return '<span class="inline-block truncate align-bottom" style="max-width:min(32rem,100%)">'+_inlineText('grant',id,r.col,r.link||'','— add link')+'</span>';}}],
      d.rows,{id:'gDocs',rowAttr:function(r){return ' data-doc="'+aesc(r.col)+'" data-state="'+aesc(r.state)+'"';}});
}

// The box's flag results, less the switched-off ones a row already shows (its note is on the
// row, so a grey line under the title would say it twice).
function _gDocResults(p){
  var cols={};((p.documents||{}).rows||[]).forEach(function(r){if(r.state==='not_needed')cols[r.col]=1;});
  return ((p.flags||{}).documents||[]).filter(function(r){return !(r.switched_off&&r.item&&cols[r.item]);});
}

// Mark a document Not needed (or edit the note). The note is required; the server refuses a blank
// one too, and a refusal shows in the dialog.
function _gDocNotNeeded(col){
  if(!_canEdit()){_toast('Read-only access — ask an FR admin for edit rights',true);return;}
  var p=window._GP||{},g=p.grant||{};
  var r=((p.documents||{}).rows||[]).filter(function(x){return x.col===col;})[0]||{label:col};
  var pre=(r.off&&r.off.source==='grant')?r.off.note||'':'';
  var ov=_modal('Not needed: '+r.label,
    '<div class="space-y-3 text-sm"><p class="text-zinc-600">This grant does not need its '+esc(String(r.label).toLowerCase())+'. It leaves the count and is never flagged.</p>'+
    '<label class="block"><span class="text-xs text-zinc-500">Why <span class="text-rose-600">(required, shown to everyone)</span></span>'+
    '<textarea data-note rows="3" maxlength="2000" class="mt-1 w-full px-3 py-2 rounded-lg border border-zinc-300 focus:border-teal-500 outline-none" placeholder="For example: an internal transfer, there is no proposal">'+esc(pre)+'</textarea></label>'+
    '<div data-err class="text-rose-700" role="alert" hidden></div>'+
    '<div class="flex justify-end gap-2"><button data-no class="px-3 py-2 rounded-lg border border-zinc-200">Cancel</button><button data-ok class="px-4 py-2 rounded-lg bg-teal-700 text-white font-medium">Save</button></div></div>');
  var q=function(s){return ov.querySelector(s);},err=q('[data-err]'),note=q('[data-note]');
  var showErr=function(m){err.textContent=m;err.hidden=!m;};
  q('[data-no]').onclick=function(){ov.remove();};
  q('[data-ok]').onclick=function(){
    var t=note.value.trim();
    if(!t){showErr('A note is required: say why this grant does not need it.');note.focus();return;}
    var btn=q('[data-ok]');btn.disabled=true;showErr('');
    runF('setNotNeeded',[g.grant_id,_GDOC_CODE,col,t,''],function(res){
      if(!res||res.ok===false){btn.disabled=false;showErr((res&&res.error)||'Could not save');return;}
      ov.remove();_toast('Marked not needed',false,true);if(window._routeKeep)_routeKeep();},
      function(e){btn.disabled=false;showErr((e&&e.message)||String(e||'Could not save'));});
  };
  setTimeout(function(){note.focus();},0);
  return ov;
}

if(typeof module!=='undefined'&&module.exports)module.exports={_gDocumentsHtml:_gDocumentsHtml,_gDocResults:_gDocResults,_gDocNotNeeded:_gDocNotNeeded};
