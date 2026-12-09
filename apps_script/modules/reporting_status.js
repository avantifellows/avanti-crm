// Cancelling a reporting deadline, and editing a grant's reporting cadence (5 Dec 2026).
//
// Cancel. A deadline entered by mistake (twice, on the wrong grant, a report the donor dropped)
// used to have two ways out: mark it done, which inflated the done count, or delete it, which
// left no trace. Cancelled is closed but NOT done (task_states.py): it leaves the open and
// overdue lists and every done count, stays on the grant greyed out, and can be reopened. It
// needs a one-line reason, stored with the row (compliance.status_fields keeps it in proof_note).
//
// Cadence. grants.reporting_frequency is a label ("Quarterly Report, Annual Report"). Changing it does not
// move any dated deadline: those are rows of their own, edited on the grant's Reporting card.

function _rtModal(title, hint, value, placeholder, okLabel, onOk){
  var ov=document.createElement('div');
  ov.className='fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-[80]';
  ov.innerHTML='<div class="bg-white rounded-xl shadow-xl w-full max-w-sm p-5">'+
    '<div data-t class="text-sm font-semibold text-zinc-800 mb-1"></div>'+
    '<div data-h class="text-xs text-zinc-500 mb-3 whitespace-pre-line"></div>'+
    '<input data-v class="w-full px-3 py-2 rounded-lg border border-zinc-200 text-sm">'+
    '<div data-m class="text-xs text-rose-500 mt-1"></div>'+
    '<div class="flex justify-end gap-2 mt-3">'+
      '<button data-no class="px-3 py-2 rounded-lg border border-zinc-200 text-sm hover:bg-zinc-50">Back</button>'+
      '<button data-yes class="px-4 py-2 rounded-lg bg-teal-700 text-white text-sm hover:bg-teal-800"></button></div></div>';
  ov.querySelector('[data-t]').textContent=title;
  ov.querySelector('[data-h]').textContent=hint;
  ov.querySelector('[data-yes]').textContent=okLabel;
  var inp=ov.querySelector('[data-v]'), msg=ov.querySelector('[data-m]');
  inp.value=value||''; inp.placeholder=placeholder||'';
  document.body.appendChild(ov); inp.focus();
  ov.querySelector('[data-no]').onclick=function(){ov.remove();};
  var go=function(){onOk(inp.value.trim(),function(err){msg.textContent=err||'';},function(){ov.remove();});};
  ov.querySelector('[data-yes]').onclick=go;
  inp.onkeydown=function(e){if(e.key==='Enter')go();if(e.key==='Escape')ov.remove();};
}

// after: what to redraw once it is saved (the tracker reloads in place; the grant page keeps place).
function _rtCancel(id, after){
  _rtModal('Cancel this reporting deadline?',
    'It stays on the grant, greyed out, and stops counting as open, overdue or done. You can reopen it.',
    '', 'Why? e.g. entered twice, donor dropped this report', 'Cancel deadline',
    function(why, err, close){
      if(!why){err('Say why — a one-line reason is required.');return;}
      // Not runF: it also toasts every failure, so a refused cancel showed twice. The box shows it.
      google.script.run.withSuccessHandler(function(res){close();_rtToast(res,'cancelled');(after||_routeKeep)();})
        .withFailureHandler(function(e){console.error(e);err((e&&e.message)||'Save failed');})
        .setReportingStatus(id,'cancelled','','',why);
    });
}

// Open deadlines still ahead on this grant (window._rtF holds every row a card has drawn, so filter): the
// ones that keep their old dates when the cadence label changes (5 Dec 2026: label only,
// with a warning; no regenerate).
function _rtFutureOpen(grantId){
  var t=new Date().toISOString().slice(0,10), n=0, F=window._rtF||{};
  Object.keys(F).forEach(function(k){var r=F[k];if(r.grant_id===grantId&&String(r.status||'open').toLowerCase()==='open'&&String(r.deadline||'').slice(0,10)>=t)n++;});
  return n;
}

function _rtCadenceEdit(grantId, cur){
  var n=_rtFutureOpen(grantId);
  _rtModal('Reporting cadence',
    'What the donor asks for, e.g. "Quarterly Report, Annual Report". This is a label: the dated deadlines below do not change.'+
    (n?'\n\n'+n+' open deadline'+(n>1?'s':'')+' ahead still follow the old dates. Edit or cancel them on this card, and add a new recurring series at the new frequency.':''),
    cur, 'e.g. Quarterly Report, Annual Report', 'Save',
    function(v, err, close){
      if(v===(cur||'')){close();return;}
      runF('setInlineField',['grant',grantId,'reporting_frequency',v],function(){
        close();_toast('Cadence saved. '+(n?n+' open deadline'+(n>1?'s':'')+' still follow the old dates.':'No deadlines moved.'));_routeKeep();},
        function(e){err((e&&e.message)||'Save failed');});
    });
}
