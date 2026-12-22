// Tie a gift to the grant it pays, from the account page's Donations table (December 2026).
//
// The grant page's "Link a gift" sat only on a payout row, and most grants have no payouts
// entered, so a gift on such an account could not be tied to its grant anywhere the team looks.
// donation_grants.setDonationGrant does the linking (one write path) and checks the entity and
// the account; this offers only the grants it would accept.

// This account's grants the gift could pay: its own entity's, the ones whose term holds the
// gift's date first.
function _glGrants(r,grants){
  var d=String(r.date||'').slice(0,10);
  var fits=function(g){var s=String(g.start_date||'').slice(0,10),e=String(g.end_date||'').slice(0,10);return !!(s||e)&&(!s||d>=s)&&(!e||d<=e);};
  return (grants||[]).filter(function(g){return !_arch(g.archived)&&(g.entity||'AF India')===(r.entity||'');})
    .map(function(g){return {g:g,fits:fits(g)};}).sort(function(a,b){return (b.fits?1:0)-(a.fits?1:0);});}

// The Grant column shows only on an account that has a grant, or a gift tied to one.
function _glHasCol(donations,grants){
  return (grants||[]).some(function(g){return !_arch(g.archived);})||(donations||[]).some(function(d){return !!d.grant_id;});}

function _glCell(r,grants){
  var name=function(g){return g.grant_code||g.grant_name||g.grant_id;};
  var h='<span class="text-zinc-300">—</span>',did=aesc(r.donation_id);
  // A corpus gift is kept apart from every grant (corpus.py), so it is never offered.
  var can=_canEdit()&&r.tag_type!=='Corpus'&&_glGrants(r,grants).length;
  if(r.grant_id){
    var g=(grants||[]).filter(function(x){return x.grant_id===r.grant_id;})[0]||{grant_id:r.grant_id};
    h='<a class="text-teal-700 hover:underline cursor-pointer" title="'+aesc(g.grant_name||'')+'" onclick="go(\'grant\',\''+aesc(g.grant_id)+'\')">'+esc(name(g))+'</a>'+
      (_canEdit()?' <a class="text-xs text-zinc-500 hover:text-teal-700 cursor-pointer" onclick="_glMenu(this,\''+did+'\')">change</a>':'');
  }else if(can)h='<a class="text-teal-700 hover:underline cursor-pointer" onclick="_glMenu(this,\''+did+'\')">Link to a grant ▾</a>';
  // The row itself opens the bank transaction.
  return '<td class="whitespace-nowrap text-sm" onclick="event.stopPropagation()">'+h+'</td>';}

function _glMenu(a,did){
  var p=window._dP||{},r=((p.donations||{}).rows||[]).filter(function(x){return x.donation_id===did;})[0];if(!r)return;
  var opts=_glGrants(r,p.grants).filter(function(x){return x.g.grant_id!==r.grant_id;});
  _gmPop(a,'<div class="px-4 pt-3 pb-1 font-semibold">Which grant does this gift pay?</div>'+
    '<div class="px-4 pb-2 text-xs text-zinc-500">'+esc(fmtDate(r.date))+' · '+esc(money(r.amount,r.currency))+'. It then counts as received on that grant, and no longer as the account\u2019s own giving.</div>'+
    '<div class="max-h-72 overflow-y-auto">'+opts.map(function(x){var g=x.g;
      return _gmOpt('_glSet(\''+aesc(did)+'\',\''+aesc(g.grant_id)+'\')',esc(g.grant_name||g.grant_id)+(x.fits?' <span class="text-xs text-emerald-700">covers this date</span>':''),
        esc([g.grant_code,g.status].filter(Boolean).join(' · ')));}).join('')+
      (r.grant_id?_gmOpt('_glSet(\''+aesc(did)+'\',\'\')','No grant','Take the link off: it counts as the account\u2019s own giving again'):'')+'</div>');}

function _glSet(did,gid){
  run('setDonationGrant',[did,gid],function(r){if(!r||!r.ok){_toast('Could not change the gift\u2019s grant',true);return;}
    _gmPopClose();_toast(gid?'Gift linked to the grant':'Link removed',false,true);_routeKeep();});}

if(typeof module!=='undefined'&&module.exports)module.exports={_glGrants:_glGrants,_glCell:_glCell};
