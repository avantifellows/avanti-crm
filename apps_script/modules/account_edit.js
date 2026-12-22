// Edit an account where its fields stand (22 Dec 2026; the server side is account_edit.py).
//
// WHY. The name, website domain, Drive folder, location note, Discord channel and imported notes
// were only in the "Edit account" form. They now sit on the account page and save one at a time,
// so the page has no Edit button; the form (openForm) is for adding an account.
//
//   _aName       the h1: click it, type, Enter. A rename carries every grant, contact and task.
//   _aDetails    the Details box: every field with its label above it, three to a row (one on a
//                phone); the rarely used ones under "Show 3 more fields".
//   _aImported   the notes that came with the account, folded, under the team's notes.
//   _aArchiveBtn archive, or restore, after a question. The same setArchived the form called.
//
// A value the server refuses goes back to what it was, with the reason under the field. Someone
// who can't edit sees values only.
(function(){
  function css(){
    if(document.getElementById('acdCss'))return;
    var s=document.createElement('style');s.id='acdCss';
    s.textContent=
      '.acd{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px 18px}'+
      '.acd-c{display:flex;flex-direction:column;gap:4px;min-width:0;font-size:15px}'+
      '.acd-l{font-size:13px;color:#52525b}'+
      '.acd-v{min-height:40px;display:flex;align-items:center;flex-wrap:wrap;gap:4px 6px;min-width:0;overflow-wrap:anywhere}'+
      '.acd select,.acd input,.acd textarea,.acd ._itv{box-sizing:border-box;width:100%;min-height:40px;border:1px solid #c4c4cc!important;border-radius:8px;background:#fff;color:#141413;font-size:15px;padding:7px 10px}'+
      '.acd ._itv{display:block}.acd textarea{resize:vertical;line-height:1.4}'+
      '.acd select:hover,.acd input:hover,.acd textarea:hover,.acd ._itv:hover{border-color:#a1a1aa!important}'+
      '.acd select:focus,.acd input:focus,.acd textarea:focus,.acd ._itv:focus,.a-name:focus{outline:2px solid #0d9488;outline-offset:1px}'+
      '.acd input::placeholder,.acd textarea::placeholder{color:#a1a1aa}'+
      '.acd-2{display:flex;gap:6px;width:100%}.acd-2 select{flex:1 1 0;width:auto;min-width:0}'+
      '.acd-err{font-size:13px;color:#b91c1c}.acd-err:empty{display:none}'+
      '.acd-more{margin-top:14px}.acd-more>summary{display:inline-flex;align-items:center;min-height:32px;color:#0f766e;font-size:14px;font-weight:500;cursor:pointer;list-style:none}'+
      '.acd-more>summary::-webkit-details-marker{display:none}.acd-more>summary:hover{text-decoration:underline}'+
      '.acd-more[open]>summary .c,.acd-more:not([open])>summary .o{display:none}.acd-more>.acd{margin-top:10px}';
    document.head.appendChild(s);
  }
  function page(){return window._dP||{};}
  function acct(){return page().account||{};}

  // ── The name ──
  window._aName=function(a){css();
    var n=esc(a.account_name||'');
    return _canEdit()?'<span class="a-name _itv ed inline-block rounded px-1.5 -ml-1.5 border border-transparent hover:border-zinc-200 cursor-text" tabindex="0" title="Click to rename" onclick="_aNameEdit(this)" onkeydown="if(event.key===\'Enter\'){event.preventDefault();_aNameEdit(this);}">'+n+'</span>':n;};
  window._aNameEdit=function(span){
    var old=acct().account_name||'',aid=acct().account_id,err=document.getElementById('aNameErr');
    var inp=document.createElement('input');inp.value=old;inp.setAttribute('aria-label','Account name');
    inp.className='px-1.5 -ml-1.5 rounded border border-teal-300';
    inp.style.font='inherit';inp.style.maxWidth='100%';inp.size=Math.max(12,old.length+2);
    if(err)err.textContent='';
    var done=false,close=function(save){
      if(done)return;done=true;
      var nv=inp.value.trim();inp.replaceWith(span);
      if(!save||nv===old)return;
      span.textContent=nv||old;
      runF('renameAccount',[aid,nv],function(r){
        _toast(r.links?'Renamed. '+r.links+' linked record'+(r.links===1?'':'s')+' moved to the new name':'Renamed');
        _routeKeep();   // grants, contacts and the page's own buttons carry the name
      },function(e){span.textContent=old;if(err)err.textContent=(e&&e.message)||'Not saved';});
    };
    inp.onkeydown=function(e){if(e.key==='Enter')close(true);else if(e.key==='Escape')close(false);};
    inp.onblur=function(){close(true);};
    span.replaceWith(inp);inp.focus();inp.select();
  };

  // ── One text field: an input that saves when you leave it ──
  window._aField=function(f,o){o=o||{};
    var v=(page().own||{})[f]||'';
    if(!_canEdit()){
      if(f==='folder_link'&&/^https?:/i.test(v))return '<a href="'+esc(v)+'" target="_blank" rel="noopener" class="text-teal-700 hover:underline">'+esc(v)+'</a>';
      return v?'<span class="whitespace-pre-line">'+esc(v)+'</span>':'<span class="text-zinc-400">—</span>';}
    var at=' data-af="'+f+'" aria-label="'+aesc(o.label||f)+'" placeholder="'+aesc(o.ph||'not set')+'" onchange="_aFieldSave(this)"';
    return (o.rows?'<textarea rows="'+o.rows+'"'+at+'>'+esc(v)+'</textarea>'
      :'<input type="'+(o.type||'text')+'"'+at+' value="'+esc(v)+'" onkeydown="if(event.key===\'Enter\')this.blur()">')+
      '<span class="acd-err" role="alert"></span>';};
  window._aFieldSave=function(el){
    var f=el.getAttribute('data-af'),own=page().own=page().own||{},was=own[f]||'',err=el.nextElementSibling;
    if(err)err.textContent='';
    if(el.value===was)return;
    el.readOnly=true;
    runF('setAccountField',[acct().account_id,f,el.value],function(r){
      el.readOnly=false;el.value=own[f]=r.value;acct()[f]=r.value;
      var d=document.getElementById('aDrive');if(d&&f==='folder_link')d.innerHTML=_aDrive(r.value);
      _toast('Saved');
    },function(e){el.readOnly=false;el.value=was;if(err)err.textContent=(e&&e.message)||'Not saved';});
  };
  window._aDrive=function(link){
    return link?'<a href="'+esc(link)+'" target="_blank" rel="noopener" class="px-3 py-1.5 rounded-lg text-sm text-zinc-600 hover:bg-zinc-100">📁 Drive</a>':'';};

  // ── Details ── cells: [label, html, isControl]. A control's label is a <label>, so clicking the
  // words focuses it; a value with links in it is a plain block.
  function cell(c){var t=c[2]?'label':'div';
    return '<'+t+' class="acd-c"><span class="acd-l">'+esc(c[0])+'</span><span class="acd-v">'+(c[1]||'<span class="text-zinc-400">—</span>')+'</span></'+t+'>';}
  function grid(cells){return '<div class="grid acd">'+cells.map(cell).join('')+'</div>';}
  // more: [name in the summary, is it filled, cell]
  window._aDetails=function(cells,more){css();
    var n=more.filter(function(m){return m[1];}).length;
    return '<div class="card ring-soft p-5 mb-4">'+(_canEdit()?'<div class="text-xs text-zinc-500 mb-3">Every field saves when you leave it.</div>':'')+grid(cells)+
      '<details class="acd-more"><summary><span class="c">Show '+more.length+' more fields: '+esc(more.map(function(m){return m[0];}).join(', '))+(n?' · '+n+' filled in':'')+'</span>'+
      '<span class="o">Show fewer fields</span></summary>'+grid(more.map(function(m){return m[2];}))+'</details></div>';};

  // ── Imported notes ──
  window._aImported=function(){css();
    var v=(page().own||{}).notes||'';
    if(!v&&!_canEdit())return '';
    var rows=Math.min(16,Math.max(4,v.split('\n').length+Math.floor(v.length/110)));
    return '<details class="acd-more" data-imported-notes><summary><span class="c">Show imported notes'+(v?'':' · none')+'</span><span class="o">Hide imported notes</span></summary>'+
      '<div class="grid acd" style="grid-template-columns:minmax(0,1fr)"><div class="acd-c"><span class="acd-l">Saved on the account itself, apart from the dated notes above.</span>'+
      _aField('notes',{rows:rows,label:'Imported notes'})+'</div></div></details>';};

  // ── Archive and restore ──
  window._aArchiveBtn=function(a){
    if(!_canEdit())return '';
    return _arch(a.archived)
      ?'<button data-archive onclick="_aArchive(false)" class="px-3 py-1.5 rounded-lg border border-amber-300 text-amber-800 text-sm hover:bg-amber-50" title="Put this account back in the active lists">Unarchive</button>'
      :'<button data-archive onclick="_aArchive(true)" class="px-3 py-1.5 rounded-lg border border-zinc-200 text-sm hover:bg-zinc-50" title="Take this account out of the active lists">Archive</button>';};
  window._aArchive=function(on){
    var a=acct(),n='“'+(a.account_name||'this account')+'”';
    _confirm(on?'Archive '+n+'?\nIt leaves the active lists. Nothing is deleted: search still finds it, and Unarchive on this page or the Bin puts it back.'
      :'Unarchive '+n+'?\nIt returns to the active lists.',function(){
      run('setArchived',['Accounts',a.account_id,on],function(r){
        if(!r||!r.ok){_toast((r&&r.error)||'Not saved',true);return;}
        _toast(on?'Archived':'Unarchived');_routeKeep();});});
  };
})();
