// The Renewal box on the account page, for a donor who gives without a grant (December 2026).
// Backend: donor_renewal.py (`p.renewal` on getDonorFull: one row per entity they gave to in the
// last three years, never for an organisation) and giving_stages.setDonorNoRenewal. It took over from the ask cards: nobody
// keeps an ask per person any more. The CRM expects their last gift again; type an amount
// to expect something else, or mark them Not renewing. A donor with a live grant has no box, since
// the grant page's own Renewal box says where that stands.

var _DR_STATE={Committed:['Gave this year','bg-emerald-100 text-emerald-800'],Renewals:['Due to renew','bg-amber-100 text-amber-800'],
  Lapsed:['Lapsed','bg-zinc-100 text-zinc-600']};

function _drMonth(d){return ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][+d.slice(5,7)-1]+' '+d.slice(0,4);}

function _donorRenewalCard(aid,rn){
  var rows=(rn&&rn.rows)||[];if(!rows.length)return '';
  var no=rn.no_renewal==='1',can=_canEdit();
  var h=rows.map(function(r){
    var st=r.recurring?['Gives regularly','bg-teal-100 text-teal-800']:(no&&r.state==='Lapsed'?['Not renewing','bg-zinc-100 text-zinc-600']:_DR_STATE[r.state]||['','']);
    var amt=r.expected?money(r.expected,r.currency):'—';
    var val=can&&!no?'<span role="button" class="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg border border-zinc-300 bg-white hover:border-teal-600 cursor-pointer" tabindex="0" title="Click to change what we expect. Clear it to go back to their last gift." onclick="_drEdit(this,\''+esc(aid)+'\',\''+esc(r.entity)+'\',\''+esc(r.expected)+'\')" onkeydown="if(event.key===\'Enter\')this.click()">'+esc(amt)+'<span class="text-xs font-medium text-teal-700">Edit</span></span>':esc(amt);
    return '<div class="flex items-start justify-between gap-4 py-2 border-b border-zinc-100 last:border-0"><div><div class="text-sm font-medium">'+esc(r.entity)+
      ' <span class="ml-1 inline-flex text-xs px-2 py-0.5 rounded-full font-medium '+st[1]+'">'+esc(st[0])+'</span></div>'+
      '<div class="text-xs text-zinc-500 mt-0.5">Last gave '+esc(money(r.last_amount,r.currency))+' on '+esc(r.last_date)+'</div></div>'+
      // Lapsed: nothing is expected of them, so say nothing rather than "— expected".
      (no||!r.expected?'':'<div class="text-right"><div class="text-sm font-semibold num">'+val+'</div><div class="text-xs text-zinc-500 mt-1">expected for '+esc(_yLabel(r.entity,r.year))+' · '+(r.set?'set by hand':r.recurring?'as last year':'same as last gift')+
        (r.recurring?'':' · around '+_drMonth(r.around))+'</div></div>')+'</div>';}).join('');
  var foot=no?'<div class="text-xs text-zinc-500 mt-2">Marked as not renewing: off Renewals, and no reminders.'+(can?' <a class="text-teal-700 hover:underline cursor-pointer" onclick="_drNoRenewal(\''+esc(aid)+'\',false)">Undo</a>':'')+'</div>':
    (can?'<div class="mt-2"><button onclick="_drNoRenewal(\''+esc(aid)+'\',true)" class="px-3 py-1.5 rounded-lg border border-zinc-300 text-sm text-zinc-700 hover:bg-zinc-50" title="Do not ask them to renew: they leave Renewals and raise no reminder">Not renewing</button></div>':'');
  return '<div class="card ring-soft p-5 mb-4" id="dRenew"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500 mb-1">Renewal</div>'+h+foot+'</div>';}

function _drEdit(el,aid,ent,cur){
  var i=document.createElement('input'),done=false;i.type='text';i.inputMode='decimal';i.value=cur;i.className='shc text-right';i.style.width='8rem';
  i.placeholder='amount';
  var back=function(){if(!done){done=true;i.replaceWith(el);}};
  var save=function(){if(done)return;var v=i.value.trim();if(v===cur){back();return;}done=true;i.disabled=true;
    runF('setDonorRenewal',[aid,ent,v],function(r){if(!r||!r.ok){done=false;i.disabled=false;_toast((r&&r.error)||'Save failed',true);return;}
      _toast(v?'Expected renewal saved':'Back to the default');window._shHistFor=null;_routeKeep();},
      function(){done=false;i.disabled=false;_toast('Save failed',true);});};
  i.onkeydown=function(e){if(e.key==='Enter')save();else if(e.key==='Escape')back();};i.onblur=save;
  el.replaceWith(i);i.focus();i.select();}

function _drNoRenewal(aid,on){
  run('setDonorNoRenewal',[aid,on],function(r){if(!r||!r.ok){_toast('Save failed',true);return;}
    _toast(on?'Marked not renewing':'Undone');window._shHistFor=null;_routeKeep();});}
