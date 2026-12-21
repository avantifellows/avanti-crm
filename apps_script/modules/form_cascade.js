// The Tasks form's cascade: pick an account and the Grant and Contact pickers list only that
// account's grants and contacts (no account picked: everything).
//
// The old cascade (Preview.html renderForm) was written for <select> dropdowns and read
// sel.options.length. The pickers became search boxes (_acField: a hidden input holds the
// value), so it threw "Cannot read properties of undefined (reading 'length')" on every Add or
// Edit Task. The error surfaced as a red toast and the narrowing never worked (FR call, 21 Dec 2026).
//
// cfg.grantAccounts / cfg.contactAccounts (form_cascade.py) map each picker value to every
// account it belongs to, comma-separated: grant names repeat across accounts and a contact can
// sit on several.

// The options of `all` that belong to `acct`. An option is a plain value or {value, label}.
function _cascadeOpts(all,map,acct){
  if(!acct)return all||[];
  return (all||[]).filter(function(o){
    var v=(o&&typeof o==='object')?String(o.value):String(o);
    return String((map||{})[v]||'').split(',').map(function(s){return s.trim();}).indexOf(acct)>=0;});
}

// Wire the cascade into the form just drawn. On open the lists are narrowed but a value already
// set is kept, even one that belongs to another account (editing a task must never drop its
// link); changing the account clears a grant or contact that no longer fits it.
function _formCascade(cfg){
  var form=document.getElementById('mform');if(!form||!cfg||!cfg.grantAccounts)return;
  var acc=form.querySelector('[data-name="account"]');if(!acc)return;
  var picker=function(n){var h=form.querySelector('[data-name="'+n+'"]');var w=h&&h.parentElement;return w&&w._acSet?w:null;};
  var base=function(n){var f=(cfg.fields||[]).filter(function(x){return x.name===n;})[0];return (f&&f.options)||[];};
  var gr=picker('grant'),ct=picker('contact'),gAll=base('grant'),cAll=base('contact');
  function apply(clear){
    if(gr)gr._acSet(_cascadeOpts(gAll,cfg.grantAccounts,acc.value),clear);
    if(ct)ct._acSet(_cascadeOpts(cAll,cfg.contactAccounts,acc.value),clear);}
  acc.addEventListener('change',function(){apply(true);});
  apply(false);
}
