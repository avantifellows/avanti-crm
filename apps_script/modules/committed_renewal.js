// The Committed sheet's Renewal column: for grants that end in the viewed year, whether next
// year's renewal is under way. Before, an unrenewed grant only showed as a faint row in the NEXT
// year's Pipeline, so looking at FY27's committed money told you nothing about FY28 (FR call,
// 21 Dec 2026). The state is grant_renewals.renewal_state on the server (getGivingHistory →
// grants[id].renewal), the same one the Renewal not started flag reads.
var _CR_TXT={not_started:'Renewal required',started:'Renewal grant created',not_renewing:'No renewal needed',mirror:'AF USA mirror'};
// The Committed sheet's word for started: short, and the link to the renewal grant (Akshay, 22 Dec 2026).
var _CR_STARTED='Renewal started';
// An individual reads Due to renew, grant or no grant; Renewal required is for organisations.
function _crNotStarted(person){return person?'Due to renew':_CR_TXT.not_started;}
var _CR_CLS={not_started:'text-amber-700',started:'text-teal-700',not_renewing:'text-zinc-400',mirror:'text-indigo-700'};
// grant_renewals.MIRROR: AF India's grant on the AF USA account, renewed on the AF USA side.
var _CR_MIRROR_TIP='AF USA mirror: this grant books money raised in the US on AF India’s side. Its donors renew on the AF USA view, so it is left out of Renewals and Lapsed and raises no Renewal not started flag.';

// A renewal falls due 180 days before the grant ends (grant_renewals.RENEW_WINDOW_DAYS; a test keeps
// the two equal). _crLater: that day (YYYY-MM-DD) while it is still ahead, else ''.
var _CR_DAYS=180;
function _crLater(b){
  var m=b.state==='not_started'&&/^(\d{4})-(\d\d)-(\d\d)/.exec(b.end_date||'');if(!m)return '';
  var due=new Date(Date.UTC(+m[1],m[2]-1,+m[3]-_CR_DAYS)).toISOString().slice(0,10),n=new Date();
  return due>new Date(Date.UTC(n.getFullYear(),n.getMonth(),n.getDate())).toISOString().slice(0,10)?due:'';}
function _crWord(b,person){var d=_crLater(b);return d?'Due from '+_shDate(d):b.state==='not_started'?_crNotStarted(person):_CR_TXT[b.state]||'';}

// The renewal of one grant row, if it ends in the viewed year (yy, two digits).
function _crOf(GX,id,yy){var r=GX&&GX[id]&&GX[id].renewal;return r&&+r.end_year===+yy?r:null;}

function _crCell(r,person){
  if(!r)return '';
  var tip=r.state==='started'?_crNextTip(r):
    (r.state==='not_renewing'?'Marked No renewal needed':r.state==='mirror'?_CR_MIRROR_TIP:'Ends this year and no renewal is linked. Open the grant to create or link the renewal grant, or mark it No renewal needed.');
  var txt=r.state==='started'?_CR_STARTED+' ↗':_crWord(r,person);
  var h='<span class="text-xs '+(_crLater(r)?'text-zinc-500':_CR_CLS[r.state])+'" title="'+esc(tip)+'">'+esc(txt)+'</span>';
  return r.renewal_id?'<a class="hover:underline" href="#grant/'+encodeURIComponent(r.renewal_id)+'" onclick="event.stopPropagation()">'+h+'</a>':h;}

// An account row sums its grants: the most urgent state shows, with how many grants end this year.
function _crAcct(rs,person){
  var ord=['not_started','started','not_renewing','mirror'];
  rs=rs.filter(Boolean);if(!rs.length)return '';
  rs.sort(function(a,b){return ord.indexOf(a.state)-ord.indexOf(b.state);});
  if(rs.length===1)return _crCell(rs[0],person);
  var n=rs.filter(function(r){return r.state==='not_started'&&!_crLater(r);}).length,later=!n&&rs.filter(_crLater)[0];
  if(later)return _crCell(later,person);
  return '<span class="text-xs '+_CR_CLS[rs[0].state]+'" title="'+rs.length+' grants end this year">'+
    (n?n+' of '+rs.length+' '+_crNotStarted(person).toLowerCase():esc(rs[0].state==='started'?_CR_STARTED:_CR_TXT[rs[0].state])+' ('+rs.length+')')+'</span>';}

// The column, for _shCols's Committed lane. c: the sheet context (c.yrs[1] = the viewed year);
// GX: the loaded history's grants; X false while it loads.
function _crCol(c,GX,X,wait){
  var yy=c.yrs[1];
  return {h:'Renewal',tip:'For grants ending in '+c.labs[1]+': Renewal required (Due to renew for a person), Renewal started (click to open the renewal grant) or No renewal needed.',
    // Sorted by the most urgent state: Renewal required, Renewal grant created, No renewal needed; blank when none ends.
    s:function(A){if(!X)return '';var ord=['not_started','started','not_renewing','mirror'],best='';
      (A.gs||[]).forEach(function(r){var x=_crOf(GX,r.id,yy),i=x?ord.indexOf(x.state)+1:0;if(i&&(best===''||i<best))best=i;});return best;},
    a:function(A){if(!X)return wait;return _crAcct((A.gs||[]).map(function(r){return _crOf(GX,r.id,yy);}),(A.gs||[]).some(function(r){return r.ind;}));},
    g:function(R){return R.k==='grant'?_crCell(_crOf(GX,R.id,yy),R.ind):'';}};}

// The marker on a mirror grant, wherever it is named (the Giving sheet, the grant page).
function _crMirrorChip(){return '<span class="inline-block text-[10px] font-medium px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 align-middle whitespace-nowrap" title="'+esc(_CR_MIRROR_TIP)+'">AF USA mirror</span>';}

// ── The Renewal field (Akshay, 22 Dec 2026) ──
// Renewal required, Renewal grant created (with a link to it) or No renewal needed. It is a field of
// its own beside the grant's status, on Giving's Renewals sheet and the grant page;
// grant_renewals.setRenewalStatus is the write. b: {grant_id, state, renewal_id, renewal_name,
// renewal_status}.
function _crNextTip(b){return 'Renewed by '+(b.renewal_name||'the next grant')+(b.renewal_status?', which is at: '+b.renewal_status:'');}
// The renewing grant, as a real link: it opens in place, and can be copied or opened in a new tab.
function _crNext(b){return b.renewal_id?'<a class="text-xs text-teal-700 hover:underline" href="#grant/'+encodeURIComponent(b.renewal_id)+
  '" onclick="event.stopPropagation()" title="'+esc(_crNextTip(b))+'">'+esc(b.renewal_name||b.renewal_id)+' ↗</a>':'';}
function _crPill(b,person){
  var c=b.state==='started'?'bg-teal-100 text-teal-800':b.state==='not_renewing'?'bg-zinc-100 text-zinc-600':
    person||_crLater(b)?'bg-zinc-100 text-zinc-600':'bg-rose-100 text-rose-700';
  return '<span class="inline-flex text-xs px-2 py-0.5 rounded-full font-medium '+c+'">'+esc(_crWord(b,person))+'</span>';}
// One grant's field: the pill (click to change it) and, once there is one, the link to the renewal
// grant with the stage it has reached.
function _crField(b,person,edit){
  var p=_crPill(b,person);
  if(edit)p='<span class="she" tabindex="0" data-ren="'+esc(b.grant_id)+'" data-acc="'+esc(b.account_id||'')+'" title="Click to create or link the renewal grant, or mark it No renewal needed, which takes it off this list." onclick="_crOpen(this,event)" onkeydown="if(event.key===\'Enter\')_crOpen(this,event)">'+p+'</span>';
  return p+(b.state==='started'?'<div class="mt-0.5">'+_crNext(b)+(b.renewal_status?'<span class="text-xs text-zinc-500"> · '+esc(b.renewal_status)+'</span>':'')+'</div>':'');}
// Several grants on one account row: how many still need a renewal, and how many have one started.
function _crCount(bs,person){
  var s=bs.filter(function(b){return b.state==='started';}).length,n=bs.length-s;
  return [n?n+' '+_crNotStarted(person).toLowerCase():'',s?s+' started':''].filter(Boolean).join(' · ');}
// Is this grant's renewal settled, so it leaves the Renewals list (giving_stages.py)? No renewal
// needed, or a renewal grant that is already won.
function _crSettled(b){return b.state==='not_renewing'||(b.state==='started'&&(_gfBucket(b.renewal_status)==='committed'||/^\s*grant complete \/ ended\s*$/i.test(b.renewal_status||'')));}
// The choices, as <option>s. grants: the account's (getGivingHistory). One can be linked as the
// renewal when it is the same entity's, renews nothing yet, is not closed, and does not end first.
function _crOptions(b,grants){
  var me=grants.filter(function(g){return g.grant_id===b.grant_id;})[0]||b,end=b.end_date||me.end_date||'';
  var can=grants.filter(function(g){return g.grant_id!==b.grant_id&&g.grant_id!==b.renewal_id&&!g.renews_grant_id&&g.grant_id!==me.renews_grant_id&&
    (g.entity||'')===(me.entity||b.entity||'')&&!/^\s*(grant complete \/ ended|closed|rejected|deprioritized)\s*$/i.test(g.status||'')&&(!g.end_date||g.end_date>=end);});
  var o=function(v,t,on){return '<option value="'+esc(v)+'"'+(on?' selected':'')+'>'+esc(t)+'</option>';};
  return o('req',b.state==='not_started'?_crWord(b):'Renewal required',b.state==='not_started')+
    (b.state==='started'?o('keep','Renewal grant created: '+(b.renewal_name||b.renewal_id),true):o('new','Create the renewal grant',false))+
    can.map(function(g){return o('id:'+g.grant_id,'Link: '+(g.grant_name||g.grant_code||g.grant_id)+(g.end_date?' (ends '+g.end_date.slice(0,7)+')':''),false);}).join('')+
    o('no','No renewal needed',b.state==='not_renewing');}
// Save a choice. done(r) gets the field's new value; fail() runs when it did not save.
function _crSave(gid,v,done,fail){
  if(v==='keep')return fail();
  runF('setRenewalStatus',[gid,v==='no'?'not_needed':v==='req'?'required':'created',v.indexOf('id:')===0?v.slice(3):''],function(r){
    if(!r||!r.ok){_toast('Save failed',true);return fail();}
    window._shHistFor=null;done(r);},fail);}
function _crSaid(r){return r.state==='started'?'Renewal grant created: '+r.renewal_name:_CR_TXT[r.state];}
// On the Renewals sheet: swap the pill for the choices. A started renewal stays on the list, with the
// link, until that grant is won; a settled one (_crSettled) goes, and the toast says so. Undo puts
// the field back, except after creating a grant, which undoing here would leave behind unlinked.
function _crOpen(el,ev){
  if(ev){ev.stopPropagation();if(ev.preventDefault)ev.preventDefault();}
  var gid=el.getAttribute('data-ren'),x=_shAccX(el.getAttribute('data-acc'))||{},E=null,b=null,P=(window._dashData&&_dashData.pipeline)||{};
  Object.keys(P).forEach(function(e){(P[e].renewals||[]).forEach(function(r){if(r.grant_id===gid){b=r;E=P[e];}});});
  if(!b)return;
  var s=document.createElement('select'),done=false,back=function(){if(!done){done=true;if(s.parentNode)s.replaceWith(el);}};
  s.className='shc';s.innerHTML=_crOptions(b,x.grants||[]);
  s.onclick=function(e){e.stopPropagation();};
  s.onkeydown=function(e){if(e.key==='Escape')back();};s.onblur=back;
  s.onchange=function(){if(done)return;done=true;s.disabled=true;var v=s.value;_crSave(gid,v,function(r){
    var was=E.renewals,old={state:b.state,renewal_id:b.renewal_id,renewal_name:b.renewal_name,renewal_status:b.renewal_status};
    var put=function(x){['state','renewal_id','renewal_name','renewal_status'].forEach(function(k){b[k]=x[k]||'';});};
    put(r);if(_crSettled(b))E.renewals=was.filter(function(o){return o!==b;});
    _shRedraw();
    var msg=(b.grant_name||'Grant')+' · '+_crSaid(r)+(_crSettled(b)?' · off the Renewals list':'');
    if(v==='new')_toast(msg,false,true);
    else _shUndoToast(msg,function(){_crSave(gid,old.state==='started'?'id:'+old.renewal_id:'req',function(){put(old);E.renewals=was;_shRedraw();_toast('Undone',false,true);},_shRedraw);});},_shRedraw);};
  el.replaceWith(s);s.focus();}
