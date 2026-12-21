// The CRM's one table-sort engine (Dec 2026). Every sortable table goes through it, so every
// table sorts by the same rules:
//
//   - a blank ('' / null / undefined / NaN, or a lone dash or ellipsis) goes LAST, whichever way
//     the column is sorted;
//   - numbers sort as numbers, and so does text that is a number ("₹4.27Cr", "$1.3K", "45,000",
//     "-3.5"), scaled by its unit, so ₹75,000 sorts below ₹9.6L;
//   - an ISO date ("2026-12-21") sorts in date order; other text ignores case and puts numbers
//     inside it in number order ("item 9" before "item 10");
//   - rows that tie keep their order (the sort is stable).
//
// Three ways in, one rule underneath (_tsCmp):
//
// 1. A table drawn from data, declared by its columns: the way to add sorting to a new table.
//      var cols=[{id:'name', label:'Account', val:function(r){return r.name;}},
//                {id:'amt',  label:'Amount',  val:function(r){return r.amount;}, cls:'text-right'},
//                {id:'x',    label:''}];                    // no label (or nosort:true): not sortable
//      rows=_tsRows('my-table',rows,cols);                   // in the sorted order, or as given
//      '<thead><tr>'+_tsHead('my-table',cols,{redraw:'myRedraw'})+'</tr></thead>'
//    A header click cycles ascending → descending → the table's own order, and calls the global
//    function named by `redraw` to draw the table again. The state lives in window._tsState under
//    the table's key, so the sort holds through every redraw and tab change until a reload.
//    Used by the Giving sheet (giving_sheet.js) and its Money on its way table (account_gifts.js).
//    _tsSort / _tsTh are the same two steps for a table that builds its own headers.
//
// 2. The list engine (_renderListView) and the Bank Recon tables: Preview.html's _sortArr and
//    _wireSort, which keep their {sortKey, sortDir} state and click cycle (descending first, two
//    states, since each of those tables has a default sort) and order rows through _tsOrder here.
//
// 3. Any other `.modern` table: Preview.html's _autoSortable reorders its drawn rows, comparing
//    cells with _tsCmp.
//
// No server code: every table sorts in the browser. A table paged on the server would need the
// sort in its RPC instead.

function _tsW(){return typeof window!=='undefined'?window:globalThis;}
function _tsSt(){var w=_tsW();return w._tsState||(w._tsState={});}
function _tsGet(key){return _tsSt()[key]||null;}

function _tsBlank(v){return v===null||v===undefined||v===''||(typeof v==='number'&&isNaN(v));}

// Text that is a number, as that number ("₹4.27Cr" → 42700000); else null. The whole text must be
// the number: "4 Pillars Foundation" stays text. Units: K, M, B (dollars), L and Cr (rupees).
var _TS_UNIT={k:1e3,m:1e6,b:1e9,l:1e5,cr:1e7};
function _tsNum(s){
  var m=/^(?:[≈~]\s*)?([-−]?)\s*[₹$]?\s*([\d,]*\.?\d+)\s*(k|m|b|l|cr)?$/i.exec(String(s).trim());
  if(!m)return null;
  var n=parseFloat(m[2].replace(/,/g,''));if(isNaN(n))return null;
  if(m[3])n*=_TS_UNIT[m[3].toLowerCase()];
  return m[1]?-n:n;}

// A value made ready to compare: a number, '' for blank, or trimmed text.
function _tsVal(v){
  if(typeof v==='number')return isNaN(v)?'':v;
  if(_tsBlank(v))return '';
  var s=String(v).trim();
  if(/^[—–\-…·\s]*$/.test(s))return '';
  var n=_tsNum(s);return n===null?s:n;}

// The comparison every table uses. dir: 1 ascending, -1 descending. Blanks last both ways.
function _tsCmp(a,b,dir){
  a=_tsVal(a);b=_tsVal(b);
  var ba=a==='',bb=b==='';
  if(ba||bb)return ba&&bb?0:(ba?1:-1);
  if(typeof a==='number'&&typeof b==='number')return (a-b)*dir;
  return String(a).localeCompare(String(b),undefined,{numeric:true,sensitivity:'base'})*dir;}

// `rows` ordered by valOf(row), stable. The building block of the three ways in.
function _tsOrder(rows,valOf,dir){
  return rows.map(function(r,i){return {r:r,i:i,v:valOf(r)};})
    .sort(function(a,b){return _tsCmp(a.v,b.v,dir)||(a.i-b.i);})
    .map(function(x){return x.r;});}

// `rows` in the order of the table's sorted column, or as given when none is sorted.
// valOf(row, col) gives a row's sort value in a column.
function _tsSort(key,rows,valOf){
  var s=_tsGet(key);if(!s)return rows;
  return _tsOrder(rows,function(r){return valOf(r,s.col);},s.dir==='desc'?-1:1);}

// The visible text of a cell's HTML, for a column that sorts by what it shows.
function _tsText(html){
  var t=String(html==null?'':html).replace(/<[^>]*>/g,' ')
    .replace(/&nbsp;/g,' ').replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&quot;/g,'"').replace(/&#39;/g,"'").replace(/&amp;/g,'&')
    .replace(/\s+/g,' ').trim();
  return _tsVal(t)===''?'':t;}

// The arrow on a sorted header: ▴ ascending, ▾ descending, nothing when not sorted.
function _tsArrow(dir){return dir==='desc'?' ▾':(dir==='asc'?' ▴':'');}

// A header cell that sorts the table. o.redraw = the name of the global function that redraws
// the table (called with no arguments); o.cls / o.title as on any <th>.
function _tsTh(key,col,label,o){
  o=o||{};var s=_tsGet(key),on=s&&String(s.col)===String(col);
  return '<th class="'+(o.cls||'')+'" style="cursor:pointer;user-select:none"'+(o.title?' title="'+esc(o.title)+'"':'')+
    ' aria-sort="'+(on?(s.dir==='desc'?'descending':'ascending'):'none')+'"'+
    ' onclick="_tsClick('+aesc(JSON.stringify(key))+','+aesc(JSON.stringify(col))+','+aesc(JSON.stringify(o.redraw||''))+')">'+
    label+'<span class="sk-arrow text-zinc-400 text-xs">'+(on?_tsArrow(s.dir):'')+'</span></th>';}

// Ascending → descending → the table's own order.
function _tsClick(key,col,redraw){
  var s=_tsGet(key);
  if(!s||String(s.col)!==String(col))_tsSt()[key]={col:col,dir:'asc'};
  else if(s.dir==='asc')s.dir='desc';
  else delete _tsSt()[key];
  var fn=redraw&&_tsW()[redraw];if(typeof fn==='function')fn();}

// ── Declared by its columns (way 1) ──
// cols: [{id, label (HTML), val(row) → sort value, cls, title, nosort}]. A column with no label,
// or nosort, draws a plain header; one with no val sorts as blank (give it one).
function _tsSortable(c){return !!(c&&c.label&&!c.nosort);}
function _tsHead(key,cols,o){o=o||{};
  return (cols||[]).map(function(c){
    return _tsSortable(c)?_tsTh(key,c.id,c.label,{redraw:o.redraw,cls:c.cls,title:c.title})
      :'<th class="'+(c.cls||'')+'"'+(c.title?' title="'+esc(c.title)+'"':'')+'>'+(c.label||'')+'</th>';}).join('');}
function _tsRows(key,rows,cols){
  var by={};(cols||[]).forEach(function(c){if(_tsSortable(c))by[String(c.id)]=c;});
  return _tsSort(key,rows,function(r,col){var c=by[String(col)];return c&&c.val?c.val(r):'';});}
