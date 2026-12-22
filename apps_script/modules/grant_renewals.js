// Renewals on the grant page (December 2026). Backend: grant_renewals.py.
//
// The page header's Renewal line (_grHead) and a group in the Details section: which grant this one renews, which grant renews it,
// and, on a grant we won, its Renewal field: Renewal required, Renewal grant created (made here or linked)
// or No renewal needed. The last two clear the "Renewal not started" warning. The account's
// grants come from getGivingHistory after the page draws, since getGrantFull does not carry them.

// A grant we won can be renewed, including one that has already ended (grant_renewals.RENEWABLE).
var _GR_RENEWABLE={Approved:1,Signed:1,'Grant Complete / Ended':1};

// ── The header's Renewal line (Akshay, 22 Dec 2026: on a phone the card in Details is screens down) ──
// On a grant we won, its Renewal field: the status (tap to change it), the renewal grant as a link and
// the stage that grant has reached. On a grant that renews another, a link to it. Both can show.
// p.renewal: grant_renewals.for_page, sent with the page, so the line is there at once.
function _grHead(p){
  var r=p.renewal||{},b=r.field,o=r.renews,out=[];
  var link=function(id,name){return '<a class="text-teal-700 font-medium hover:underline" href="#grant/'+encodeURIComponent(id)+'">'+esc(name||id)+' ↗</a>';};
  var stage=function(s){return s?'<span>'+esc(s)+'</span>':'';},dot=' <span>·</span> ';
  if(b&&b.state!=='mirror'){
    var pill=_crPill(b,false);
    if(_canEdit())pill='<button type="button" class="hover:opacity-80" title="Change it: create the renewal grant, link one, or mark it No renewal needed" onclick="_grHeadEdit(this)">'+pill+'</button>';
    out.push((/renew/i.test(_crWord(b,false))?'':'<span>Renewal</span> ')+pill+(b.state==='started'?dot+link(b.renewal_id,b.renewal_name)+(b.renewal_status?dot+stage(b.renewal_status):''):''));}
  if(o)out.push('<span>Renews</span> '+link(o.grant_id,o.name)+(o.status?dot+stage(o.status):''));
  return out.map(function(h){return '<div class="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-zinc-500" data-renewal-line>'+h+'</div>';}).join('');}

// Tap the status: the same choices as in Details, in place. The account's grants (the ones that can
// be linked) are fetched first; Escape or leaving the list puts the status back.
function _grHeadEdit(el){
  var p=window._GP||{},b=(p.renewal||{}).field;if(!b||el.disabled)return;
  el.disabled=true;
  runF('getGivingHistory',[[p.account_id]],function(r){
    var a=r&&r.accounts&&r.accounts[p.account_id],s=document.createElement('select'),done=false;
    el.disabled=false;if(!el.isConnected)return;      // the reader has moved on
    s.className='px-1 py-0.5 rounded border border-zinc-300 bg-white text-sm max-w-full';
    s.setAttribute('aria-label','Renewal');s.innerHTML=_crOptions(b,(a&&a.grants)||[]);
    var back=function(){if(!done){done=true;s.replaceWith(el);}};
    s.onkeydown=function(e){if(e.key==='Escape')back();};s.onblur=back;
    s.onchange=function(){if(done)return;done=true;s.disabled=true;_grSetStatus(b.grant_id,s.value);};
    el.replaceWith(s);s.focus();
  },function(){el.disabled=false;});}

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
  var won=_GR_RENEWABLE[me.status]&&!_isCorpusInterest(me)&&me.mirror!=='1';
  var h=row('Renews',renews)+
    (pg&&can?'<div class="text-right -mt-1 mb-1"><a class="text-xs text-teal-700 hover:underline cursor-pointer" onclick="go(\'grant\',\''+esc(pg.grant_id)+'\')">open it ↗</a></div>':'')+
    (won?'':row('Renewed by',by.length?by.map(function(b){return '<a class="text-teal-700 hover:underline cursor-pointer" onclick="go(\'grant\',\''+esc(b.grant_id)+'\')">'+esc(nm(b))+'</a>';}).join('<br>'):'<span class="text-zinc-400">—</span>'));
  if(_isCorpusInterest(me))h+='<div class="text-xs text-zinc-600 mt-2">Interest on a corpus gift: it comes in every year, so there is nothing to renew.</div>';
  else if(me.mirror==='1'){h+='<div class="text-xs text-zinc-600 mt-2">'+_crMirrorChip()+' '+esc(_CR_MIRROR_TIP)+'</div>';}
  else if(_GR_RENEWABLE[me.status]){
    // The Renewal field, the same one as on Giving's Renewals sheet (committed_renewal.js).
    var b={grant_id:gid,entity:me.entity,end_date:me.end_date||'',state:me.no_renewal==='1'?'not_renewing':by.length?'started':'not_started',
      renewal_id:by.length?by[0].grant_id:'',renewal_name:by.length?(by[0].grant_name||by[0].grant_code||''):'',renewal_status:by.length?by[0].status:''};
    h=row('Renewal',can?'<select class="ed px-1 py-0.5 rounded border border-zinc-200 bg-white text-sm max-w-[13rem]" title="Does this grant need a renewal? Create the renewal grant, link one, or mark it No renewal needed" onchange="_grSetStatus(\''+esc(gid)+'\',this.value)">'+_crOptions(b,grants)+'</select>':_crPill(b,false))+
      (b.state==='started'?'<div class="text-right -mt-1 mb-1">'+_crNext(b)+'</div>':'')+h;}
  box.innerHTML='<div class="text-[11px] uppercase tracking-wider font-semibold text-zinc-400 mb-0.5">Renewal</div>'+h;}

function _grSetRenews(gid,prev){
  run('setRenews',[gid,prev],function(r){if(!r||!r.ok){_toast('Save failed',true);return;}
    _toast(prev?'Linked':'Link removed');window._shHistFor=null;renderGrant(gid);});}
function _grSetStatus(gid,v){
  _crSave(gid,v,function(){renderGrant(gid);},function(){renderGrant(gid);});}
