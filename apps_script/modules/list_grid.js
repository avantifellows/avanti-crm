// Spreadsheet behaviour for any list-engine table built with cfg.grid (it carries data-grid="1"):
// the comms grid, and the Tasks page in Grid mode.
//
// Keys. Tab / Shift-Tab move to the next / previous editable cell. Enter and ↓ move down a row in
// the same column, ↑ up. On a focused text or date cell, Enter or F2 opens it for editing, and
// typing a character opens a text cell with that character typed, as in Sheets. An open cell
// saves when you leave it (the inline editors already save on blur / change).
//
// Paste. A block copied from Sheets or Excel arrives as tab-separated lines. Pasted on a cell,
// it fills right and down from there, across the cells that can take it, and saves in ONE call:
// setInlineCells (task_grid.py), which runs every cell through setInlineField, so the whitelist,
// validation and change log are the ones a single edit gets. A cell knows what it saves to from
// data-cell="kind|id|field", stamped by _inlineSel / _inlineSelKV / _inlineText / _inlineDateCell.
// A value that cannot go in its cell (a status the list doesn't have, a date that isn't one) is
// outlined in rose and left as it was; the rest are saved.
//
// Frozen columns, for any table.modern (Dec 2026). A table with data-freeze="1" keeps its first
// column in place while the rest scrolls sideways; data-freeze="2" keeps the first two (a select
// checkbox and the name, or Giving's Account and Stage), "3" the first three (Giving with Select on). The list engine sets it on every table (cfg.freeze:false to opt out),
// and so does the Giving sheet. The second column's offset is the first column's real width,
// measured into --fz1 after each draw (freezeCols), since padding makes it differ per table; the
// third's is the first two's, --fz2.
// Phones (≤768px) stack rows into cards instead, so nothing is frozen there.
(function(){
  document.head.insertAdjacentHTML('beforeend','<style>'+
    'table[data-grid] td.lvg-ok{box-shadow:inset 0 0 0 2px #14b8a6}'+
    'table[data-grid] td.lvg-bad{box-shadow:inset 0 0 0 2px #e11d48}'+
    'table[data-grid] td .ed:focus,table[data-grid] td select:focus{outline:2px solid #0f766e;outline-offset:1px}'+
    '@media (min-width:769px){'+
    'table[data-freeze] tr{background:#fff}'+
    'table[data-freeze] tr>:first-child,table[data-freeze="2"] tr>:nth-child(2),table[data-freeze="3"] tr>:nth-child(2),table[data-freeze="3"] tr>:nth-child(3){position:sticky;left:0;z-index:1;background:inherit}'+
    'table[data-freeze="2"] tr>:nth-child(2),table[data-freeze="3"] tr>:nth-child(2){left:var(--fz1,2rem)}'+
    'table[data-freeze="3"] tr>:nth-child(3){left:var(--fz2,4rem)}'+
    'table[data-freeze="1"] tr>:first-child,table[data-freeze="2"] tr>:nth-child(2),table[data-freeze="3"] tr>:nth-child(3){box-shadow:inset -1px 0 0 #e4e4e7}'+
    'table[data-freeze] thead tr>:first-child,table[data-freeze="2"] thead tr>:nth-child(2),table[data-freeze="3"] thead tr>:nth-child(2),table[data-freeze="3"] thead tr>:nth-child(3){z-index:3}'+
    // A first cell spanning several columns (a group's total line, "nothing here") would slide
    // over the cells beside it, so it scrolls with the rest.
    'table[data-freeze] tr>td[colspan]:first-child{position:static;box-shadow:none}}</style>');
  function freezeCols(){
    [].forEach.call(document.querySelectorAll('table[data-freeze="2"],table[data-freeze="3"]'),function(t){
      var r=t.rows[0],c=r&&r.cells[0],d=r&&r.cells[1];if(!c)return;
      t.style.setProperty('--fz1',c.offsetWidth+'px');if(d)t.style.setProperty('--fz2',(c.offsetWidth+d.offsetWidth)+'px');});}
  var pend=false;
  if(typeof MutationObserver!=='undefined'){        // a browser; the node test harness has none
    new MutationObserver(function(){if(pend)return;pend=true;requestAnimationFrame(function(){pend=false;freezeCols();});})
      .observe(document.documentElement,{childList:true,subtree:true});
    window.addEventListener('resize',freezeCols);}
  function gridOf(el){var t=el&&el.closest&&el.closest('table[data-grid]');return t||null;}
  function editables(tbl){return [].slice.call(tbl.querySelectorAll('tbody td .ed, tbody td input, tbody td select'));}
  function editableIn(td){return td&&td.querySelector('.ed, input, select');}
  // The editable in the same column, `d` rows down (skipping rows with nothing editable there).
  function vertical(el,d){
    var td=el.closest('td'),tr=td&&td.parentElement;if(!tr)return null;
    var col=td.cellIndex,row=tr;
    for(;;){row=d>0?row.nextElementSibling:row.previousElementSibling;if(!row)return null;
      var c=row.cells[col],e=editableIn(c);if(e)return e;}
  }
  function focusCell(e){if(!e)return;e.focus();if(e.select)try{e.select();}catch(_){}}

  document.addEventListener('keydown',function(e){
    var tbl=gridOf(e.target);if(!tbl||e.metaKey||e.ctrlKey||e.altKey)return;
    var el=e.target,span=el.classList&&el.classList.contains('ed')&&el.tagName==='SPAN';
    if(span&&(e.key==='Enter'||e.key==='F2')){e.preventDefault();el.click();return;}
    if(span&&e.key.length===1&&el.classList.contains('_itv')){
      // Type-to-edit: open the cell and replace its value with what was typed.
      e.preventDefault();var td=el.closest('td');el.click();
      var inp=td&&td.querySelector('input');if(inp){inp.value=e.key;}
      return;
    }
    var next=null;
    if(e.key==='Tab'){var l=editables(tbl),i=l.indexOf(el);if(i<0)return;next=l[i+(e.shiftKey?-1:1)];}
    else if(e.key==='Enter'||e.key==='ArrowDown'){if(e.key!=='Enter'&&el.type==='date')return;next=vertical(el,1);}
    else if(e.key==='ArrowUp'){if(el.type==='date')return;next=vertical(el,-1);}
    else return;
    if(next){e.preventDefault();focusCell(next);}
  },true);

  // dd/mm/yyyy (how the team types dates) or ISO → ISO; anything else → null.
  function isoDate(v){
    v=String(v||'').trim();if(!v)return '';
    var m=v.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/);if(m)return m[1]+'-'+('0'+m[2]).slice(-2)+'-'+('0'+m[3]).slice(-2);
    m=v.match(/^(\d{1,2})[\/.-](\d{1,2})[\/.-](\d{4})$/);if(m)return m[3]+'-'+('0'+m[2]).slice(-2)+'-'+('0'+m[1]).slice(-2);
    return null;
  }
  // A pasted value for a <select>: its value or its label, ignoring case. null = not an option.
  function optionFor(sel,v){
    v=String(v||'').trim().toLowerCase();
    var o=[].filter.call(sel.options,function(o){return o.value.toLowerCase()===v||o.text.trim().toLowerCase()===v;})[0];
    return o?o.value:(v===''?'':null);
  }
  function parse(txt){
    return String(txt).replace(/\r/g,'').replace(/\n$/,'').split('\n').map(function(l){return l.split('\t');});
  }
  window._lvGridParse=parse; window._lvGridDate=isoDate;   // for tests

  function mark(el,cls,title){
    var td=el.closest('td');if(!td)return;
    td.classList.remove('lvg-ok','lvg-bad');td.classList.add(cls);
    if(title)td.title=title;else td.removeAttribute('title');
    if(cls==='lvg-ok')setTimeout(function(){td.classList.remove('lvg-ok');},1500);
  }
  function show(el,val){
    if(el.tagName==='SELECT'){el.value=val;return;}
    if(el.classList.contains('_idc')){el.innerHTML=val?esc(_dmy(val)):'<span class="text-zinc-400">—</span>';return;}
    el.innerHTML=val?esc(val):'<span class="text-zinc-400">—</span>';
  }

  document.addEventListener('paste',function(e){
    var tbl=gridOf(e.target);if(!tbl)return;
    var txt=(e.clipboardData||window.clipboardData).getData('text')||'';
    if(!/[\t\n]/.test(txt.replace(/\n$/,'')))return;   // one plain value: let the cell take it normally
    e.preventDefault();
    var td0=e.target.closest('td'),tr0=td0&&td0.parentElement;if(!tr0)return;
    var rows=[].slice.call(tr0.parentElement.children),r0=rows.indexOf(tr0);
    // Columns to the right of the start cell that can take a value, in order.
    var start=td0.cellIndex,cells=[],els=[],bad=0;
    parse(txt).forEach(function(line,dr){
      var tr=rows[r0+dr];if(!tr)return;
      var c=start;
      line.forEach(function(v){
        // the next cell in this row that has an editor at all
        var td,el;while((td=tr.cells[c])&&!(el=editableIn(td)))c++;
        c++;
        if(!td||!el)return;
        var meta=(el.getAttribute('data-cell')||'').split('|');
        if(meta.length!==3){mark(el,'lvg-bad','This cell can’t be pasted into: change it on its own');bad++;return;}
        var val=String(v).trim();
        if(el.tagName==='SELECT'){val=optionFor(el,val);if(val==null){mark(el,'lvg-bad','“'+v+'” is not one of the options');bad++;return;}}
        else if(el.classList.contains('_idc')||meta[2]==='deadline'){val=isoDate(val);if(val==null){mark(el,'lvg-bad','“'+v+'” is not a date');bad++;return;}}
        cells.push({kind:meta[0],id:meta[1],field:meta[2],value:val});els.push(el);
      });
    });
    if(!cells.length){_toast(bad?'Nothing pasted: '+bad+' cell(s) did not fit':'Nothing to paste here',!!bad);return;}
    run('setInlineCells',[cells],function(res){
      res=res||{};var failed={};(res.failed||[]).forEach(function(f){failed[f.i]=f.error;});
      cells.forEach(function(c,i){
        if(failed[i]!=null){mark(els[i],'lvg-bad',failed[i]);return;}
        show(els[i],c.value);_lvPatchCache(c.kind,c.id,c.field,c.value);mark(els[i],'lvg-ok');
      });
      var nf=(res.failed||[]).length+bad,n=res.saved||0;
      _toast(n+' of '+(n+nf)+' cells saved'+(nf?' · rose cells kept their old value (hover for why)':''),nf>0&&!n);
    });
  },true);
})();
