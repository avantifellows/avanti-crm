// Giving sheet cells (Dec 2026 mock-up): the Status column, and the received line under a
// committed year.
//
// Status. Red / amber / green is the worst `health` of the account's committed grants
// (compliance.health, worked out on the server, so the grant page and this column agree). The
// flags behind it follow in the same cell: every open flag ranked amber or worse (rank >= 2),
// red first, each once (an account-wide flag sits on every grant of the account). Two show; the
// rest are in the hover with their detail.
var _GS_RANK={red:3,amber:2,ok:1};
var _GS_CHIP={red:'bg-rose-100 text-rose-800',amber:'bg-amber-100 text-amber-800',ok:'bg-emerald-100 text-emerald-800'};
var _GS_WORD={red:'Red',amber:'Amber',ok:'Green'};
function _gsHealth(gs){var w='';(gs||[]).forEach(function(g){var h=g&&g.health;
  if(_GS_RANK[h]&&(!w||_GS_RANK[h]>_GS_RANK[w]))w=h;});return w;}
function _gsFlags(gs){var seen={},out=[];
  (gs||[]).forEach(function(g){((g&&g.flags)||[]).forEach(function(f){
    if(!f||(f.rank||0)<2||seen[f.label])return;seen[f.label]=1;out.push({f:f,g:g});});});
  return out.sort(function(a,b){return (b.f.rank||0)-(a.f.rank||0);});}
function _gsName(f){return (f.family==='concern'?'Donor: ':'')+f.label;}
function _gsCell(gs){var h=_gsHealth(gs);if(!h)return '';
  var fl=_gsFlags(gs),many=(gs||[]).length>1;
  var tip=fl.length?fl.map(function(e){return (e.f.severity==='red'?'\u25cf ':'\u25cb ')+_gsName(e.f)+
    (many?' ('+_issGrantName(e.g)+')':'')+(e.f.detail?' \u2014 '+e.f.detail:'');}).join('\n'):'No open flags';
  var show=fl.slice(0,2).map(function(e){return '<span class="'+(e.f.severity==='red'?'text-rose-700':'text-amber-700')+'">'+esc(_gsName(e.f))+'</span>';})
    .join('<span class="text-zinc-300"> \u00b7 </span>');
  return '<span class="gstat" title="'+esc(tip)+'"><span class="inline-flex text-xs px-2 py-0.5 rounded-full font-medium '+_GS_CHIP[h]+'">'+_GS_WORD[h]+'</span>'+
    (show?' <span class="text-xs">'+show+'</span>':'')+(fl.length>2?' <span class="text-xs text-zinc-400">+'+(fl.length-2)+'</span>':'')+'</span>';}
// Sorts worst first: red before amber before green, then by how many flags.
function _gsSort(gs){var h=_gsHealth(gs);return h?_GS_RANK[h]*100+_gsFlags(gs).length:'';}

// Received under a committed amount: "₹X received · N%" and a bar. rcv is null when nothing
// is known (no gift recorded for the account, none linked to the grant): then nothing shows,
// not a misleading 0%.
function _gsRecv(v,rcv,cur,tip){if(rcv==null)return '';
  var p=v>0?Math.round(100*rcv/v):0,w=Math.max(0,Math.min(100,p));
  return '<div class="text-[11px] text-zinc-400 whitespace-nowrap" title="'+esc(tip||'')+'">'+esc(money(rcv,cur))+' received'+(v>0?' \u00b7 '+p+'%':'')+
    (v>0?'<div class="h-1 rounded bg-zinc-100 mt-0.5"><div class="h-1 rounded '+(p>=100?'bg-emerald-500':'bg-teal-500')+'" style="width:'+w+'%"></div></div>':'')+'</div>';}
// A grant's received in year yy: its linked gifts (giving_stages.received_by_grant), else null.
function _gsGrantRcv(g,yy){var r=g&&g.rcv;if(!r||!Object.keys(r).length)return null;return +r[String(yy)]||0;}
// An account's received in year yy: the gifts recorded from it (giving_history), else the sum of
// its grants' linked gifts, else null.
function _gsAcctRcv(A,ent,yy){var g=A.x&&A.x.given&&A.x.given[ent];if(g)return +(g.by_fy||{})[String(yy)]||0;
  var any=false,t=0;(A.gs||[]).forEach(function(r){var v=_gsGrantRcv(r.g,yy);if(v!=null){any=true;t+=v;}});return any?t:null;}
