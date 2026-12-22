// The Committed sheet's Renewal column: for grants that end in the viewed year, whether next
// year's renewal is under way. Before, an unrenewed grant only showed as a faint row in the NEXT
// year's Pipeline, so looking at FY27's committed money told you nothing about FY28 (FR call,
// 21 Dec 2026). The state is grant_renewals.renewal_state on the server (getGivingHistory →
// grants[id].renewal), the same one the Renewal not started flag reads.
var _CR_TXT={not_started:'Not started',started:'Started',not_renewing:'Not renewing',mirror:'AF USA mirror'};
// An individual reads Due to renew, grant or no grant; Not started is for organisations.
function _crNotStarted(person){return person?'Due to renew':_CR_TXT.not_started;}
var _CR_CLS={not_started:'text-amber-700',started:'text-teal-700',not_renewing:'text-zinc-400',mirror:'text-indigo-700'};
// grant_renewals.MIRROR: AF India's grant on the AF USA account, renewed on the AF USA side.
var _CR_MIRROR_TIP='AF USA mirror: this grant books money raised in the US on AF India’s side. Its donors renew on the AF USA view, so it is left out of Renewals and Lapsed and raises no Renewal not started flag.';

// The renewal of one grant row, if it ends in the viewed year (yy, two digits).
function _crOf(GX,id,yy){var r=GX&&GX[id]&&GX[id].renewal;return r&&+r.end_year===+yy?r:null;}

function _crCell(r,person){
  if(!r)return '';
  var tip=r.state==='started'?'Renewal linked'+(r.renewal_status?': '+r.renewal_status:''):
    (r.state==='not_renewing'?'Marked Not renewing':r.state==='mirror'?_CR_MIRROR_TIP:'Ends this year and no renewal is linked. Open the grant to start the renewal, link one, or mark it Not renewing.');
  var txt=(r.state==='not_started'?_crNotStarted(person):_CR_TXT[r.state])+(r.state==='started'&&r.renewal_status?' · '+r.renewal_status:'');
  var h='<span class="text-xs '+_CR_CLS[r.state]+'" title="'+esc(tip)+'">'+esc(txt)+'</span>';
  return r.renewal_id?'<a class="cursor-pointer hover:underline" onclick="event.stopPropagation();go(\'grant\',\''+esc(r.renewal_id)+'\')">'+h+'</a>':h;}

// An account row sums its grants: the most urgent state shows, with how many grants end this year.
function _crAcct(rs,person){
  var ord=['not_started','started','not_renewing','mirror'];
  rs=rs.filter(Boolean);if(!rs.length)return '';
  rs.sort(function(a,b){return ord.indexOf(a.state)-ord.indexOf(b.state);});
  if(rs.length===1)return _crCell(rs[0],person);
  var n=rs.filter(function(r){return r.state==='not_started';}).length;
  return '<span class="text-xs '+_CR_CLS[rs[0].state]+'" title="'+rs.length+' grants end this year">'+
    (n?n+' of '+rs.length+' '+_crNotStarted(person).toLowerCase():esc(_CR_TXT[rs[0].state])+' ('+rs.length+')')+'</span>';}

// The column, for _shCols's Committed lane. c: the sheet context (c.yrs[1] = the viewed year);
// GX: the loaded history's grants; X false while it loads.
function _crCol(c,GX,X,wait){
  var yy=c.yrs[1];
  return {h:'Renewal',tip:'For grants ending in '+c.labs[1]+': is next year\u2019s renewal under way? Not started (Due to renew for a person) / Started (and its stage) / Not renewing.',
    // Sorted by the most urgent state: Not started, Started, Not renewing; blank when none ends.
    s:function(A){if(!X)return '';var ord=['not_started','started','not_renewing','mirror'],best='';
      (A.gs||[]).forEach(function(r){var x=_crOf(GX,r.id,yy),i=x?ord.indexOf(x.state)+1:0;if(i&&(best===''||i<best))best=i;});return best;},
    a:function(A){if(!X)return wait;return _crAcct((A.gs||[]).map(function(r){return _crOf(GX,r.id,yy);}),(A.gs||[]).some(function(r){return r.ind;}));},
    g:function(R){return R.k==='grant'?_crCell(_crOf(GX,R.id,yy),R.ind):'';}};}

// The marker on a mirror grant, wherever it is named (the Giving sheet, the grant page).
function _crMirrorChip(){return '<span class="inline-block text-[10px] font-medium px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 align-middle whitespace-nowrap" title="'+esc(_CR_MIRROR_TIP)+'">AF USA mirror</span>';}
