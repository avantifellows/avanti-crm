// A box on the grant page: box(key, title, html, {results}) (grant page redesign, PR 4, Dec 2026).
//
// Every box is open: no collapse, nothing remembered in the browser. Each box checks itself: the
// flag results getGrantPage put in it (grant_view.py, `flags[key]`) decide how it looks.
//   - An open flag (`r.open`: fired, not switched off, red or amber) gives the box a 2px red
//     outline and a red title with the count, and a banner at its top listing what fired, with
//     "Don't flag…" when a person may switch it off (flag_ui.js opens the dialog).
//   - A switched-off flag (`r.switched_off`) is one grey line: "Not flagged: <label>. “note” ·
//     who, date", with Undo and edit. A default for a kind of grant reads "Not needed (default
//     for AF USA)", and only an admin sees its Undo.
// The browser decides none of this: `open` and `switched_off` come from the server, so a box, the
// Needs attention list, the rail's dot and the Giving counts always agree.
//
// The box's own content is unchanged (PRs 5–7 rebuild them). A card drawn inside a box loses its
// own frame, so the box is the one card. Tables inside a box get the phone layout from
// ui_table.js (table.uit): _boxTables labels each cell with its column name, so a hand-built table
// stacks into cards under 700px instead of scrolling sideways.
//
// opts: {results: [flag result], group: 'top'|'money'|'delivery'|'relationship' (the rail's
//        heading), count: a number the rail shows (Tasks), sub: text on the right of the title,
//        hideIfEmpty: the content fills in later and the box is dropped if it loads empty}

(function(){
  var REG=[];   // the boxes drawn on the current page, in order: page_rail.js reads it

  function css(){
    if(document.getElementById('gboxCss'))return;
    var s=document.createElement('style');s.id='gboxCss';
    s.textContent=
      '.gbox{background:#fff;border:1px solid #e4e4e7;border-radius:12px;padding:20px;margin-bottom:16px;scroll-margin-top:var(--pg-top,72px);min-width:0}'+
      '.gbox.gbox-red{border:2px solid #dc2626;padding:19px}'+
      '.gbox-h{display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:8px;margin-bottom:12px}'+
      '.gbox-t{margin:0;font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:#52525b;font-weight:600}'+
      '.gbox-red>.gbox-h .gbox-t{color:#b91c1c}'+
      '.gbox-ban{padding:9px 12px;border-radius:8px;font-size:14px;display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:12px;border:1px solid}'+
      '.gbox-ban.red{background:#fef2f2;border-color:#fecaca;color:#b91c1c}.gbox-ban.amber{background:#fffbeb;border-color:#fde68a;color:#92400e}'+
      '.gbox-ban a{color:inherit;text-decoration:underline;white-space:nowrap;cursor:pointer}'+
      '.gbox-ban ul{margin:0;padding:0;list-style:none}.gbox-ban li+li{margin-top:4px}.gbox-ban .d{font-size:12px;opacity:.85}'+
      '.gbox-off{padding:8px 12px;border-radius:8px;background:#f4f4f5;color:#52525b;font-size:13px;display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:8px}'+
      '.gbox-off .acts{white-space:nowrap}.gbox-off .acts a{color:#0f766e;cursor:pointer}.gbox-off .acts a:hover{text-decoration:underline}'+
      '.gbox-body>.card,.gbox-body>[id]>.card,.gbox-body>.gbox-flat{background:transparent;border:0;box-shadow:none;padding:0;margin:0;border-radius:0}'+
      '.gbox-body{min-width:0}'+
      // Key/value grids drop to one column under 900px (design board: tables that work on a phone).
      '@media (max-width:900px){.gbox-body .grid{grid-template-columns:minmax(0,1fr)!important}}'+
      '@media (max-width:700px){.gbox{padding:14px}.gbox.gbox-red{padding:13px}.gbox-ban,.gbox-off{flex-wrap:wrap}}';
    document.head.appendChild(s);
  }

  function plural(n,w){return n+' '+w+(n===1?'':'s');}
  function fdate(s){s=String(s||'').slice(0,10);return (window.fmtDate&&s)?fmtDate(s):s;}

  // The grey line for one switched-off result.
  window._boxOffLine=function(r){
    var o=r.switched_off||{},dflt=o.source==='default';
    var head=dflt?'Not needed (default for '+(o.default_for||'this kind of grant')+')':(o.kind==='not_needed'?'Not needed':'Not flagged');
    var who=[o.by_name||o.by||'',fdate(o.at)].filter(Boolean).join(', ');
    var can=dflt?!!(window.ME&&ME.can_admin):_canEdit();
    var acts=can?'<span class="acts"><a onclick="_flagUndo('+aesc(JSON.stringify(o.id||''))+')">Undo</a>'+
      (dflt?'':' · <a onclick="_flagDialog('+aesc(JSON.stringify(r.page_box||''))+','+aesc(JSON.stringify({code:r.code,item:r.item||'',kind:o.kind,note:o.note,until:o.until||''}))+')">edit</a>')+'</span>':'';
    return '<div class="gbox-off" data-off="'+aesc(r.code)+'"><span>'+esc(head)+': '+esc(r.label||r.code)+'. '+
      (o.note?'“'+esc(o.note)+'”':'')+(who?' · '+esc(who):'')+(o.until?' · until '+esc(fdate(o.until)):'')+'</span>'+acts+'</div>';
  };

  window.box=function(key,title,html,o){
    o=o||{};css();
    var rs=o.results||[],open=rs.filter(function(r){return r.open;}),off=rs.filter(function(r){return r.switched_off;});
    if(!html&&!open.length&&!off.length)return '';
    REG.push({key:key,title:title,group:o.group||'top',open:open.length,off:off.length,count:o.count,
      red:open.some(function(r){return r.severity==='red';}),hideIfEmpty:!!o.hideIfEmpty});
    var t='<h2 class="gbox-t">'+esc(title)+(open.length?' · '+plural(open.length,'flag'):'')+'</h2>';
    var ban='';
    if(open.length){
      var sw=open.some(function(r){return r.suppressible;})&&_canEdit();
      ban='<div class="gbox-ban '+(open.some(function(r){return r.severity==='red';})?'red':'amber')+'" role="status"><ul>'+
        open.map(function(r){return '<li><b>'+esc((r.family==='concern'?'Donor: ':'')+(r.label||r.code))+'.</b>'+
          (r.detail?' <span class="d">'+esc(String(r.detail).split(' — an AI read')[0])+'</span>':'')+
          (typeof _flagTaskLink==='function'&&_flagTaskLink(r)?' <span class="d">· '+_flagTaskLink(r)+'</span>':'')+'</li>';}).join('')+'</ul>'+
        (sw?'<a onclick="_flagDialog('+aesc(JSON.stringify(key))+')">Don\u2019t flag…</a>':'')+'</div>';
    }
    return '<section id="gsec-'+aesc(key)+'" data-box="'+aesc(key)+'"'+(o.hideIfEmpty?' data-box-hide-empty':'')+
      ' class="gbox'+(open.length?' gbox-red':'')+'">'+
      '<div class="gbox-h">'+t+(o.sub?'<span class="text-xs text-zinc-500">'+o.sub+'</span>':'')+'</div>'+
      ban+off.map(_boxOffLine).join('')+'<div class="gbox-body">'+(html||'')+'</div></section>';
  };

  // Start a page: forget the last page's boxes.
  window._boxStart=function(){REG=[];css();};
  window._boxList=function(){return REG.slice();};

  // A late-filling box (the AI read) that loads empty and has no flag is dropped, rail entry too.
  function emptyCheck(root){
    (root||document).querySelectorAll('.gbox[data-box-hide-empty]').forEach(function(sec){
      var l=sec.querySelector('.gbox-body [data-loaded]');if(!l)return;
      var empty=!l.innerHTML.trim()&&!sec.querySelector('.gbox-ban,.gbox-off'),key=sec.getAttribute('data-box');
      sec.style.display=empty?'none':'';
      document.querySelectorAll('[data-rail="'+key+'"]').forEach(function(a){a.style.display=empty?'none':'';});
    });
  }

  // Give every hand-built table in a box the phone layout of ui_table.js: each cell labelled with
  // its column, the first cell the row's title, an Actions column last, and on a phone only the first
  // PHONE_ROWS rows until "Show all" (a table marked data-phone-all keeps every row). Idempotent.
  window._boxTables=function(root){
    (root||document).querySelectorAll('.gbox table.modern:not(.uit)').forEach(function(t){
      var heads=[].map.call(t.querySelectorAll('thead th'),function(th){return th.textContent.trim();});
      t.classList.add('uit');
      var w=t.parentElement;if(w&&/overflow-x-auto/.test(w.className))w.classList.add('uit-wrap');
      t.querySelectorAll('tbody tr').forEach(function(tr){
        [].forEach.call(tr.children,function(td,i){
          if(td.tagName!=='TD'||td.hasAttribute('colspan'))return;
          var h=heads[i]||'';
          if(!td.hasAttribute('data-label'))td.setAttribute('data-label',h);
          if(i===0&&!/\b(lead|mark|acts)\b/.test(td.className))td.classList.add('lead');
          else if(/^actions?$/i.test(h)||(!h&&i===tr.children.length-1&&i>0))td.classList.add('acts');
        });
      });
      var n=window.PHONE_ROWS||3,rows=[].filter.call(t.querySelectorAll('tbody tr'),function(tr){
        return [].some.call(tr.children,function(td){return td.tagName==='TD'&&!td.hasAttribute('colspan');});});
      if(!t.hasAttribute('data-phone-all')&&rows.length>n+1){
        rows.slice(n).forEach(function(tr){tr.classList.add('uit-x');});
        t.insertAdjacentHTML('afterend','<button type="button" class="uit-more mt-1 text-sm text-teal-700 hover:underline" onclick="_uitAll(this)">Show all '+rows.length+'</button>');}
    });
  };

  var OBS=null;
  window._boxInit=function(main){
    main=main||document.getElementById('gMain');if(!main)return;
    _boxTables(main);emptyCheck(main);
    if(OBS)OBS.disconnect();
    // Cards that load after the page draws (disbursements, the AI read, a redrawn reporting card).
    OBS=new MutationObserver(function(){_boxTables(main);emptyCheck(main);});
    OBS.observe(main,{childList:true,subtree:true,attributes:true,attributeFilter:['data-loaded']});
  };
})();

if(typeof module!=='undefined'&&module.exports)module.exports={box:window.box,_boxStart:window._boxStart,_boxList:window._boxList,_boxOffLine:window._boxOffLine};
