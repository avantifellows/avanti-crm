// Renewals on the grant page (December 2026). Backend: grant_renewals.py.
//
// A group in the grant page's Details section: which grant this one renews, which grant renews it,
// and, on a committed grant, the two ways to clear its "Renewal not started" warning: Start
// renewal (creates next year's ask, already linked, and opens it) or Not renewing. The account's
// grants come from getGivingHistory after the page draws, since getGrantFull does not carry them.

// A grant we won can be renewed, including one that has already ended (grant_renewals.RENEWABLE).
var _GR_RENEWABLE={Approved:1,Signed:1,'Grant Complete / Ended':1};

function _grantRenewalCard(p){
  var g=(p&&p.grant)||{};
  setTimeout(function(){_grLoad(g.grant_id,p.account_id);},0);
  return '<div id="gRenew"><div class="text-[11px] uppercase tracking-wider font-semibold text-zinc-400 mb-0.5">Renewal</div>'+
    '<div class="text-sm text-zinc-400">…</div></div>';}

function _grLoad(gid,aid){
  if(!aid)return _grDraw(gid,[]);
  run('getGivingHistory',[[aid]],function(r){var a=r&&r.accounts&&r.accounts[aid];_grDraw(gid,(a&&a.grants)||[]);});}

function _grDraw(gid,grants){
  var box=document.getElementById('gRenew');if(!box)return;
  var me=grants.filter(function(b){return b.grant_id===gid;})[0]||(window._dGrantRaw||{});
  var others=grants.filter(function(b){return b.grant_id!==gid;});
  var by=others.filter(function(b){return b.renews_grant_id===gid;});
  var can=_canEdit(),nm=function(b){return (b.grant_name||b.grant_code||b.grant_id)+(b.end_date?' · ends '+b.end_date.slice(0,7):'');};
  var row=function(label,html){return '<div class="flex items-start justify-between gap-2 py-1"><span class="text-sm text-zinc-600 pt-0.5">'+label+'</span><span class="text-sm text-right">'+html+'</span></div>';};
  var prev=me.renews_grant_id||'',pg=others.filter(function(b){return b.grant_id===prev;})[0];
  var renews=can?'<select class="ed px-1 py-0.5 rounded border border-transparent hover:border-zinc-200 bg-transparent text-sm max-w-[13rem]" onchange="_grSetRenews(\''+esc(gid)+'\',this.value)">'+
      '<option value="">— none</option>'+others.map(function(b){return '<option value="'+esc(b.grant_id)+'"'+(b.grant_id===prev?' selected':'')+'>'+esc(nm(b))+'</option>';}).join('')+'</select>'
    :(pg?'<a class="text-teal-700 hover:underline cursor-pointer" onclick="go(\'grant\',\''+esc(pg.grant_id)+'\')">'+esc(nm(pg))+'</a>':'<span class="text-zinc-400">—</span>');
  var h=row('Renews',renews)+
    (pg&&can?'<div class="text-right -mt-1 mb-1"><a class="text-xs text-teal-700 hover:underline cursor-pointer" onclick="go(\'grant\',\''+esc(pg.grant_id)+'\')">open it ↗</a></div>':'')+
    row('Renewed by',by.length?by.map(function(b){return '<a class="text-teal-700 hover:underline cursor-pointer" onclick="go(\'grant\',\''+esc(b.grant_id)+'\')">'+esc(nm(b))+'</a>';}).join('<br>'):'<span class="text-zinc-400">—</span>');
  if(_isCorpusInterest(me))h+='<div class="text-xs text-zinc-600 mt-2">Interest on a corpus gift: it comes in every year, so there is nothing to renew.</div>';
  else if(me.mirror==='1'){h+='<div class="text-xs text-zinc-600 mt-2">'+_crMirrorChip()+' '+esc(_CR_MIRROR_TIP)+'</div>';}
  else if(_GR_RENEWABLE[me.status]&&!by.length){
    if(me.no_renewal==='1')h+='<div class="text-xs text-zinc-500 mt-2">Marked as not being renewed.'+(can?' <a class="text-teal-700 hover:underline cursor-pointer" onclick="_grNoRenewal(\''+esc(gid)+'\',false)">Undo</a>':'')+'</div>';
    else if(can)h+='<div class="flex items-center gap-2 mt-2"><button onclick="_grStart(\''+esc(gid)+'\')" class="px-3 py-1.5 rounded-lg bg-teal-700 text-white text-sm font-medium hover:bg-teal-800" title="Create next year’s ask for this grant, already linked: it starts the day after this one ends, or at the start of next year if that has passed">Start renewal</button>'+
      '<button onclick="_grNoRenewal(\''+esc(gid)+'\',true)" class="px-3 py-1.5 rounded-lg border border-zinc-300 text-sm text-zinc-700 hover:bg-zinc-50" title="This grant ends for good: stop the Renewal not started warning">Not renewing</button></div>';
  }
  box.innerHTML='<div class="text-[11px] uppercase tracking-wider font-semibold text-zinc-400 mb-0.5">Renewal</div>'+h;}

function _grSetRenews(gid,prev){
  run('setRenews',[gid,prev],function(r){if(!r||!r.ok){_toast('Save failed',true);return;}
    _toast(prev?'Linked':'Link removed');window._shHistFor=null;renderGrant(gid);});}
function _grNoRenewal(gid,on){
  run('setNoRenewal',[gid,on],function(r){if(!r||!r.ok){_toast('Save failed',true);return;}
    _toast(on?'Marked not renewing':'Undone');window._shHistFor=null;renderGrant(gid);});}
function _grStart(gid){
  run('startRenewal',[gid],function(r){if(!r||!r.ok){_toast('Could not start the renewal',true);return;}
    _toast('Renewal created: '+(r.grant_code||''));window._shHistFor=null;go('grant',r.id);});}
