// Tables that work on a phone (grant page redesign, PR 1, Dec 2026).
//
// table(cols, rows, opts) draws a table.modern whose cells carry what a phone needs: data-label
// (the column name) on each cell, and a class saying what the cell is:
//   lead  the row's title (a payout's due date, a document's name)
//   mark  a status or flag pill
//   acts  the row's buttons
//   num   a figure, right-aligned on a wide screen
// Under 700px the CSS below (UIT_CSS) turns each row into a compact card, with no sideways scroll.
//
// cols: [{label, key?, kind?: 'lead'|'mark'|'acts'|'num', cls?, cell?: fn(row, i) -> html}]
//   cell returns ready HTML; without it the cell is esc(row[key]).
//   sub: a small second line under the heading (wide screens; a phone shows the label alone).
//   sort: fn(row, i) -> number, for a cell whose text does not sort as a number ("8% under").
// opts: {id, cls, empty: 'text when there are no rows', rowAttr: fn(row, i) -> ' attr="…"',
//        foot: extra '<tr>…</tr>' HTML after the rows (build its cells with uiTd),
//        total: one more row object, drawn by the same columns as a bold last row (a <tfoot>, so sorting
//          the table leaves it in place),
//        phoneAll: true to show every row on a phone (a list the reader acts on, all of it)}
// On a phone a table of more than PHONE_ROWS+1 rows shows its first PHONE_ROWS and a "Show all N" button;
// the rest carry class uit-x, which only the phone CSS hides.

function uiTd(c,html,attrs){
  c=c||{};var k=c.kind||'',cls=[k==='num'?'num text-right':k,c.cls||''].join(' ').trim();
  return '<td'+(c.label?' data-label="'+aesc(c.label)+'"':'')+(cls?' class="'+cls+'"':'')+(attrs||'')+'>'+(html==null?'':html)+'</td>';}

// The phone layout (under 700px): one compact card per row. The title (.lead) across the top, a tick box
// (.mark holding a checkbox) to its left, a status pill under it; then the other cells two to a line, each
// with its column name above; the actions (.acts) at the end of the last line. No sideways scroll. Rows past
// PHONE_ROWS (tr.uit-x) wait behind "Show all" (.uit-more) until the table gets .uit-all.
var UIT_CSS=
  '.uit-more{display:none;}'+
  '.uit-sub{font-size:.65rem;font-weight:400;text-transform:none;letter-spacing:0;}'+
  'table.uit tfoot td{font-weight:600;border-top:2px solid #e4e4e7;border-bottom:0;}'+
  '@media (max-width:700px){'+
    'table.uit tfoot td{border-top:0;}'+
    'table.uit,table.uit tbody,table.uit tfoot{display:block;width:100%;min-width:0;}'+
    'table.uit thead{display:none;}'+
    'table.uit tr{display:flex;flex-direction:row;flex-wrap:wrap;align-items:baseline;column-gap:.75rem;row-gap:.15rem;padding:.5rem .7rem;}'+
    'table.uit td{display:block;flex:1 1 6rem;min-width:0;width:auto;margin:0;padding:.1rem 0;text-align:left;overflow-wrap:anywhere;}'+
    'table.uit td[data-label]::before{display:block;margin:0 0 .05rem;font-size:.62rem;}'+
    'table.uit td.lead{order:-2;flex:1 1 100%;font-weight:600;font-size:.95rem;}'+
    'table.uit td.mark{order:-1;flex:1 1 100%;}'+
    'table.uit tr:has(td.mark input[type=checkbox]) td.mark{order:-3;flex:0 0 auto;align-self:flex-start;padding-top:.2rem;}'+
    'table.uit tr:has(td.mark input[type=checkbox]) td.lead{flex:1 1 calc(100% - 2rem);}'+
    'table.uit td.acts{order:9;flex:0 0 auto;margin-left:auto;text-align:right;align-self:flex-end;}'+
    'table.uit td.lead::before,table.uit td.acts::before,table.uit td.mark::before{content:none;}'+
    'table.uit td input:not([type=date]),table.uit td select{max-width:100%;}'+
    '.uit-wrap{overflow-x:visible!important;}'+
    'table.uit:not(.uit-all) tr.uit-x{display:none;}'+
    '.uit-more{display:inline-block;}'+
  '}';
if(typeof document!=='undefined'&&document.head&&document.getElementById&&!document.getElementById('uitCss')){
  var _uitS=document.createElement('style');_uitS.id='uitCss';_uitS.textContent=UIT_CSS;document.head.appendChild(_uitS);}

var PHONE_ROWS=3;
function _uitAll(btn){var t=btn.previousElementSibling;if(t&&t.tagName==='TABLE')t.classList.add('uit-all');btn.remove();}   // the button sits right after its table

function table(cols,rows,o){
  o=o||{};cols=cols||[];rows=rows||[];
  var cap=!o.phoneAll&&rows.length>PHONE_ROWS+1;
  var head='<thead><tr>'+cols.map(function(c){return '<th'+(c.kind==='num'?' class="text-right"':'')+'>'+esc(c.label||'')+(c.sub?'<div class="uit-sub">'+esc(c.sub)+'</div>':'')+'</th>';}).join('')+'</tr></thead>';
  var body=rows.length?rows.map(function(r,i){
      var a=o.rowAttr?o.rowAttr(r,i):'';
      if(cap&&i>=PHONE_ROWS)a=/\bclass="/.test(a)?a.replace(/\bclass="/,'class="uit-x '):a+' class="uit-x"';
      return '<tr'+a+'>'+cols.map(function(c){
        return uiTd(c,c.cell?c.cell(r,i):esc(r[c.key]==null?'':r[c.key]),c.sort?' data-sort="'+aesc(c.sort(r,i))+'"':'');}).join('')+'</tr>';}).join('')
    :(o.empty?'<tr><td colspan="'+cols.length+'" class="text-zinc-400">'+o.empty+'</td></tr>':'');
  var tot=o.total&&rows.length?'<tfoot><tr>'+cols.map(function(c){return uiTd(c,c.cell?c.cell(o.total,-1):esc(o.total[c.key]==null?'':o.total[c.key]));}).join('')+'</tr></tfoot>':'';
  return '<div class="uit-wrap overflow-x-auto scroll-thin"><table'+(o.id?' id="'+aesc(o.id)+'"':'')+' class="modern uit'+(o.cls?' '+o.cls:'')+'" style="margin:0">'+
    head+'<tbody>'+body+(o.foot||'')+'</tbody>'+tot+'</table>'+
    (cap?'<button type="button" class="uit-more mt-1 text-sm text-teal-700 hover:underline" onclick="_uitAll(this)">Show all '+rows.length+'</button>':'')+'</div>';}

if(typeof module!=='undefined'&&module.exports)module.exports={table:table,uiTd:uiTd,PHONE_ROWS:PHONE_ROWS,UIT_CSS:UIT_CSS};
