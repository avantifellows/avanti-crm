// Tables that work on a phone (grant page redesign, PR 1, Dec 2026).
//
// table(cols, rows, opts) draws a table.modern whose cells carry what a phone needs: data-label
// (the column name) on each cell, and a class saying what the cell is:
//   lead  the row's title (a payout's due date, a document's name)
//   mark  a status or flag pill
//   acts  the row's buttons
//   num   a figure, right-aligned on a wide screen
// Under 700px the CSS block in Preview.html (table.uit) turns each row into a card: the lead and
// the mark on top, then one "label · value" line per cell, the actions last, and no sideways scroll.
//
// cols: [{label, key?, kind?: 'lead'|'mark'|'acts'|'num', cls?, cell?: fn(row, i) -> html}]
//   cell returns ready HTML; without it the cell is esc(row[key]).
// opts: {id, cls, empty: 'text when there are no rows', rowAttr: fn(row, i) -> ' attr="…"',
//        foot: extra '<tr>…</tr>' HTML after the rows (build its cells with uiTd)}

function uiTd(c,html,attrs){
  c=c||{};var k=c.kind||'',cls=[k==='num'?'num text-right':k,c.cls||''].join(' ').trim();
  return '<td'+(c.label?' data-label="'+aesc(c.label)+'"':'')+(cls?' class="'+cls+'"':'')+(attrs||'')+'>'+(html==null?'':html)+'</td>';}

function table(cols,rows,o){
  o=o||{};cols=cols||[];rows=rows||[];
  var head='<thead><tr>'+cols.map(function(c){return '<th'+(c.kind==='num'?' class="text-right"':'')+'>'+esc(c.label||'')+'</th>';}).join('')+'</tr></thead>';
  var body=rows.length?rows.map(function(r,i){
      return '<tr'+(o.rowAttr?o.rowAttr(r,i):'')+'>'+cols.map(function(c){
        return uiTd(c,c.cell?c.cell(r,i):esc(r[c.key]==null?'':r[c.key]));}).join('')+'</tr>';}).join('')
    :(o.empty?'<tr><td colspan="'+cols.length+'" class="text-zinc-400">'+o.empty+'</td></tr>':'');
  return '<div class="uit-wrap overflow-x-auto scroll-thin"><table'+(o.id?' id="'+aesc(o.id)+'"':'')+' class="modern uit'+(o.cls?' '+o.cls:'')+'" style="margin:0">'+
    head+'<tbody>'+body+(o.foot||'')+'</tbody></table></div>';}

if(typeof module!=='undefined'&&module.exports)module.exports={table:table,uiTd:uiTd};
