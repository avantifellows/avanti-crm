// Click-to-sort headers for a table drawn from data (Dec 2026, first used on the Giving page).
//
// The app's other sorter, _autoSortable in Preview.html, reorders a table's DOM rows. That does not
// suit a table that is redrawn from its data on every edit (the sort would be lost at the first
// save), or one whose rows come in groups (an account row with its grants under it, a total row,
// a heading row). Such a table sorts its DATA instead, before drawing:
//
//   rows = _tsSort('my-table', rows, function(row, col){ return <sort value of row in col>; });
//   '<th ...>' → _tsTh('my-table', col, 'Label', {redraw:'myRedrawFn', cls:'text-right', title:'…'})
//
// Click a header: ascending; again: descending; a third time: back to the table's own order.
// The arrow shows on the sorted column. The state lives in window._tsState, so it survives a
// redraw and a tab change, and resets on a reload.
//
// Sort values: a NUMBER for amounts, counts and ranks; an ISO date string ("2026-12-21") for
// dates, which then sorts in date order; any other string sorts as text, ignoring case, with
// numbers inside it in number order. A blank ('' / null / undefined / NaN) goes LAST whichever
// way the column is sorted. Rows that tie keep their order (the sort is stable).

function _tsW(){return typeof window!=='undefined'?window:globalThis;}
function _tsSt(){var w=_tsW();return w._tsState||(w._tsState={});}
function _tsGet(key){return _tsSt()[key]||null;}

function _tsBlank(v){return v===null||v===undefined||v===''||(typeof v==='number'&&isNaN(v));}

// The comparison: blanks last in both directions, numbers as numbers, the rest as text.
function _tsCmp(a,b,dir){
  var ba=_tsBlank(a),bb=_tsBlank(b);
  if(ba||bb)return ba&&bb?0:(ba?1:-1);
  if(typeof a==='number'&&typeof b==='number')return (a-b)*dir;
  return String(a).localeCompare(String(b),undefined,{numeric:true,sensitivity:'base'})*dir;}

// `rows` in the order of the table's sorted column, or as given when no column is sorted.
// valOf(row, col) gives a row's sort value in a column.
function _tsSort(key,rows,valOf){
  var s=_tsGet(key);if(!s)return rows;
  var dir=s.dir==='desc'?-1:1;
  return rows.map(function(r,i){return {r:r,i:i,v:valOf(r,s.col)};})
    .sort(function(a,b){return _tsCmp(a.v,b.v,dir)||(a.i-b.i);})
    .map(function(x){return x.r;});}

// The visible text of a cell's HTML, for a column whose sort value is what it shows. A dash or
// an ellipsis on its own (an empty value, or one still loading) counts as blank.
function _tsText(html){
  var t=String(html==null?'':html).replace(/<[^>]*>/g,' ')
    .replace(/&nbsp;/g,' ').replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&quot;/g,'"').replace(/&#39;/g,"'").replace(/&amp;/g,'&')
    .replace(/\s+/g,' ').trim();
  return /^[—–\-…·\s]*$/.test(t)?'':t;}

// A header cell that sorts the table. o.redraw = the name of the global function that redraws
// the table (it is called with no arguments); o.cls / o.title as on any <th>.
function _tsTh(key,col,label,o){
  o=o||{};var s=_tsGet(key),on=s&&String(s.col)===String(col);
  var arrow=on?(s.dir==='desc'?' ▾':' ▴'):'';
  return '<th class="'+(o.cls||'')+'" style="cursor:pointer;user-select:none"'+(o.title?' title="'+esc(o.title)+'"':'')+
    ' aria-sort="'+(on?(s.dir==='desc'?'descending':'ascending'):'none')+'"'+
    ' onclick="_tsClick('+aesc(JSON.stringify(key))+','+aesc(JSON.stringify(col))+','+aesc(JSON.stringify(o.redraw||''))+')">'+
    label+'<span class="sk-arrow text-zinc-400 text-xs">'+arrow+'</span></th>';}

// Ascending → descending → the table's own order.
function _tsClick(key,col,redraw){
  var s=_tsGet(key);
  if(!s||String(s.col)!==String(col))_tsSt()[key]={col:col,dir:'asc'};
  else if(s.dir==='asc')s.dir='desc';
  else delete _tsSt()[key];
  var fn=redraw&&_tsW()[redraw];if(typeof fn==='function')fn();}
