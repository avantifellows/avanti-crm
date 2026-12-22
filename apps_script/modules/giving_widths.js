// Column widths and wrapping on the Giving sheet (Dec 2026): the ONE place that says how wide a
// column is, on every stage and for both entities. giving_sheet.js says which columns a stage has
// and what they hold; _shSized gives each its width class here, by its header.
//
// The rule: a column with a sentence in it has a set width and wraps; every other column is as
// narrow as its content. Before this the sentences had only a maximum, so on a sheet wider than
// the screen (all of them) the browser took the space from the one column allowed to wrap, Next
// move, and gave it to Status, which was not.
//
//   cmove   Next move, the line people act on: the widest
//   cstat   Status: the pill, then its flags in up to three lines; the hover lists every flag
//   cstep   Next step: the task in up to two lines, its due date always under it
//   csum    Donor summary    ctxt  Introduced by, Funder interests    (up to three lines, then hover)
//   cwho    a person         cwhy  Priority reason
//   cstage  a stage pill: as wide as its text, up to a limit, then it wraps
//   cnum    money and counts: never broken; a renewal's state in a year column wraps
//   cfit    dates and short values: one line, as wide as they need
var _SH_WIDTH={'Next move':'cmove','Status':'cstat','Next step':'cstep','Donor summary':'csum',
  'Introduced by':'ctxt','Funder interests':'ctxt','Priority reason':'cwhy',
  'Next step owner':'cwho','FR POC':'cwho','Board POC':'cwho','Decision maker':'cwho',
  'Stage':'cstage','Grant stage':'cstage','Renewal stage':'cstage',
  'Type':'cfit','FC':'cfit','Priority':'cfit','In stage since':'cfit','Decision date':'cfit','Expected closure':'cfit',
  'Last interaction':'cfit','Ends':'cfit','Last gave':'cfit','':'cfit'};
// A figure (num) needs no entry: the year columns are named after their year.
function _shSized(cols){cols.forEach(function(k){k.cls=k.num?'cnum':(_SH_WIDTH[k.h]||'cfit');});return cols;}

if(typeof document!=='undefined'&&document.head)document.head.insertAdjacentHTML('beforeend','<style>'+(function(){
  var T='table.gsheet ',css='';
  // Set widths: min and max together, or the browser takes the space back (see above).
  var W={'td.gname':'13rem','.cmove':'22rem','.cstat':'13rem','.cstep':'15rem','.csum':'17rem','.ctxt':'13rem','.cwhy':'8rem','.cwho':'8rem'};
  Object.keys(W).forEach(function(k){css+=T+k+'{min-width:'+W[k]+';max-width:'+W[k]+'}';});
  var clamp=function(n){return '{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:'+n+';overflow:hidden}';};
  return '@media (min-width:769px){'+css+T+'.cnum{min-width:5.75rem}}'+
    T+'th.cnum{text-align:right}'+     // over its figures
    // Wrap between words; a single word wider than its column is the only thing ever broken.
    T+'th{white-space:normal;vertical-align:bottom;line-height:1.25}'+
    ['td.gname','td.cmove','td.cstat','td.cstep','td.csum','td.ctxt','td.cwhy','td.cwho'].map(function(k){return T+k;}).join(',')+
      '{white-space:normal;overflow-wrap:break-word;line-height:1.3}'+
    // Account: a second line starts under the name, not under the ▸.
    T+'tr.gacct td.gname{padding-left:22px;text-indent:-12px}'+T+'td.gname>*{text-indent:0}'+
    T+'tr.gacct .gsub{padding-left:0}'+T+'.gsub'+clamp(2)+
    // A grant under its account: its name, then its dates on a line of their own.
    T+'.gterm{display:block;margin-left:0;white-space:nowrap}'+
    // Stage: the pill wraps inside its own limit, so a short stage keeps the column narrow.
    T+'td.cstage .rounded-full{width:max-content;max-width:9rem;white-space:normal;line-height:1.25;border-radius:.7rem;vertical-align:middle}'+
    // Status: the pill on its own line, the flags under it, "+N" always in sight.
    T+'.gstat{display:grid;grid-template-columns:minmax(0,max-content) auto;justify-content:start;column-gap:.3rem;row-gap:.15rem}'+
    T+'.gstat>:first-child{grid-column:1/-1;justify-self:start}'+T+'.gstat>:nth-child(2)'+clamp(3)+T+'.gstat>:nth-child(3){align-self:end}'+
    // Next move: the text hangs beside its dot.
    T+'.gmove{display:block;padding-left:14px;text-indent:-14px}'+T+'.gmove>*{text-indent:0}'+
    // Next step: the due date stays in sight under a long task.
    T+'td.cstep .she{display:inline-block;max-width:100%;vertical-align:middle}'+T+'td.cstep span[title]:not(.she)'+clamp(2)+
    T+'td.csum span[title]:not(.she),'+T+'td.ctxt span[title]:not(.she)'+clamp(3)+T+'td.ctxt .she{display:inline-block;max-width:100%;vertical-align:middle}'+
    T+'td.cnum .text-xs{display:inline-block;width:max-content;max-width:8rem;white-space:normal;line-height:1.3}'+
    // An open editor stays inside a column of set width.
    ['cstep','ctxt','cwhy','cwho'].map(function(k){return T+'td.'+k+' .shc';}).join(',')+'{max-width:100%}'+
    // The stage and renewal choosers list whole grant names; without a limit the column takes the longest.
    T+'td.cstage .shc{max-width:11rem}';
})()+'</style>');
