// Bank Recon: "Likely: <donor>" on an untagged AF USA credit, and "Same person? <donor>" on a gift
// held because its name fits a donor but its email is not one of theirs (donor_match.py). The second
// has no ✕ or ↗: its evidence is the two addresses, shown in the Tag dialog.
//
// donor_hints.py reads the accountant's weekly donation report and the Virtual Office cheque
// scans, and stores its best guess in donations.tag_hint (JSON). This draws it on
// the row (Transactions and Bank deposits). Clicking the name opens the usual Tag dialog with
// the suggested account already picked and the evidence written into the reason; a person
// still checks it and presses Tag (mapDonation). ↗ opens the evidence itself: the report
// email or the cheque scan. Nothing is tagged without that click.
//
// ✕ on the chip, and Settings & cleanup → Never-a-donor names, edit the team's list of names
// that are never a donor (a DAF sponsor or community foundation, a bank): stored in app_config
// by getDonorHintNever / setDonorHintNever. Saving drops the chips that rest on a listed name.
(function(){
  var HINTS={};
  window._donorHintChip=function(t){
    if(!t||t.account_id||!t.tag_hint)return '';
    var h;try{h=JSON.parse(t.tag_hint);}catch(e){return '';}
    if(!h||!(h.account_id||h.name))return '';
    HINTS[t.donation_id]={h:h,ref:t.bank_ref||t.donor_name||t.account_name||'',amount:+t.amount||0,
                          date:String(t.date||'').slice(0,10),currency:t.currency||'USD'};
    if(h.source==='email_differs')return ' <button data-hint="'+aesc(t.donation_id)+'" onclick="event.stopPropagation();_tagFromHint(\''+aesc(t.donation_id)+'\')" title="'+
      aesc('Given from '+h.gift_email+'. We have '+(h.known_email||'another address')+' for '+(h.account_name||h.name)+'. Click to choose.')+
      '" class="ml-1 inline-flex items-center text-[10px] px-1.5 py-0.5 rounded font-medium bg-amber-100 text-amber-800 hover:underline">Same person? '+esc(h.account_name||h.name)+'</button>';
    var nm=h.account_name||h.name;
    var others=(h.others||[]).length?' · another source says: '+h.others.join(', '):'';
    var tip=(h.label||'')+(h.how?' · matched on '+h.how:'')+others+' · click to tag, ↗ to see the evidence';
    var did=aesc(t.donation_id);
    return ' <span data-hint="'+did+'" class="ml-1 inline-flex items-center gap-1 text-[10px] px-1.5 py-0.5 rounded font-medium '+
      (others?'bg-amber-100 text-amber-800':'bg-sky-100 text-sky-800')+'" title="'+aesc(tip)+'">'+
      '<button onclick="event.stopPropagation();_tagFromHint(\''+did+'\')" class="hover:underline">Likely: '+
      esc(nm)+(h.account_id?'':' (no account yet)')+(others?' ⚠':'')+'</button>'+
      (h.link?'<a href="'+aesc(h.link)+'" target="_blank" rel="noopener" onclick="event.stopPropagation()" class="hover:underline" aria-label="Open the evidence">↗</a>':'')+
      (_canEdit()?'<button onclick="event.stopPropagation();_hintNeverEditor(\''+did+'\')" class="opacity-60 hover:opacity-100" title="Wrong because this name is a sponsor, bank or platform? Never suggest it again" aria-label="Never suggest this name">✕</button>':'')+
      '</span>';
  };
  window._tagFromHint=function(did){
    var x=HINTS[did];if(!x)return;
    var h=x.h;
    _openTagModal(did,x.ref,x.amount,x.date,'','','',x.currency);
    if(h.source==='email_differs')document.getElementById('tagAcctWrap').insertAdjacentHTML('beforebegin',
      '<div class="mb-3 p-3 rounded-lg bg-amber-50 border border-amber-200 text-sm text-amber-900">This gift came from <b>'+esc(h.gift_email)+'</b>. '+
      'We have '+(h.known_email?'<b>'+esc(h.known_email)+'</b>':'another address')+' for <b>'+esc(h.account_name||h.name)+'</b>.'+
      '<div class="mt-1">Same person: press <b>Tag</b>. Someone else: type a name that tells them apart, like “'+esc(h.name)+' (Pune)”, and choose <b>Create</b>.</div></div>');
    var s=document.getElementById('tagSearch');
    if(s){s.value=h.account_name||h.name;_tagSearchChanged();}
    if(h.account_id){
      _tagPick(h.account_id,h.account_name||h.name);
      var ty=document.getElementById('tagType');
      if(ty&&h.account_type&&h.account_type!=='Individual'){ty.value='Institution';_tagTypeChanged();}
    }
    var r=document.getElementById('tagReason');
    if(r)r.value=h.source==='email_differs'?'Checked by hand: gave from '+h.gift_email:'Suggested from '+(h.label||h.source||'a donor hint');
  };

  // ---- the never-a-donor list
  function plain(s){return (String(s||'').toLowerCase().match(/[a-z0-9]+/g)||[]).join(' ');}
  function listed(name,names){
    var p=' '+plain(name)+' ';
    return names.some(function(n){var q=plain(n);return q&&p.indexOf(' '+q+' ')>=0;});
  }
  // did (optional): the chip whose ✕ opened this; its name is offered in the add box.
  window._hintNeverEditor=function(did){
    var x=did&&HINTS[did], pre=x?(x.h.name||x.h.account_name||''):'';
    run('getDonorHintNever',[],function(r){
      var names=(r&&r.names)||[];
      var ov=_modal('Never-a-donor names',
        '<div class="text-sm text-zinc-600 mb-3">Bank Recon never suggests these as the donor of a credit. Add a donor-advised-fund sponsor, community foundation, bank or payroll provider when a <b>Likely</b> suggestion names it instead of the person. A name matches when its words appear in the report or cheque name. Receipts are not affected.</div>'+
        '<div id="hnList" class="divide-y divide-zinc-100 border border-zinc-200 rounded-lg mb-3 max-h-72 overflow-y-auto"></div>'+
        '<div class="flex gap-2"><input id="hnAdd" class="flex-1 px-3 py-2 rounded-lg border border-zinc-200 text-sm" placeholder="Name to add"></div>'+
        '<div class="flex justify-end gap-2 mt-4"><button data-cancel class="px-3 py-1.5 text-sm rounded-lg border border-zinc-200 hover:bg-zinc-50">Cancel</button>'+
        '<button id="hnSave" class="px-3 py-1.5 text-sm rounded-lg bg-teal-700 text-white hover:bg-teal-800">Save</button></div>');
      var inp=ov.querySelector('#hnAdd');inp.value=pre;
      function draw(){
        ov.querySelector('#hnList').innerHTML=names.length?names.map(function(n,i){
          return '<div class="flex items-center justify-between px-3 py-1.5 text-sm"><span>'+esc(n)+'</span>'+
            '<button data-rm="'+i+'" class="text-zinc-400 hover:text-rose-600">Remove</button></div>';
        }).join(''):'<div class="px-3 py-3 text-sm text-zinc-400">No names yet.</div>';
        [].forEach.call(ov.querySelectorAll('[data-rm]'),function(b){
          b.onclick=function(){names.splice(+b.getAttribute('data-rm'),1);draw();};
        });
      }
      draw();
      ov.querySelector('[data-cancel]').onclick=function(){ov.remove();};
      inp.onkeydown=function(e){if(e.key==='Enter')ov.querySelector('#hnSave').click();};
      ov.querySelector('#hnSave').onclick=function(){
        var add=inp.value.trim(), all=names.slice();
        if(add)all.push(add);
        run('setDonorHintNever',[all],function(res){
          ov.remove();
          var saved=(res&&res.names)||[];
          Object.keys(HINTS).forEach(function(id){
            var h=HINTS[id].h;
            if(listed(h.name,saved)||listed(h.account_name,saved)){
              [].forEach.call(document.querySelectorAll('[data-hint="'+id+'"]'),function(el){el.remove();});
              delete HINTS[id];
            }
          });
          _toast('Saved '+saved.length+' never-a-donor name'+(saved.length===1?'':'s')+
                 ((res&&res.cleared)?' · removed '+res.cleared+' suggestion'+(res.cleared===1?'':'s'):''));
        });
      };
      setTimeout(function(){inp.focus();},40);
    });
  };

  // Settings & cleanup card (same wrap as modules/deploy.js), editors only.
  var _settings=window.renderSettings;
  if(_settings) window.renderSettings=function(){
    _settings.apply(this,arguments);
    if(!_canEdit()) return;
    var g=document.querySelector('#view .grid'); if(!g) return;
    g.insertAdjacentHTML('beforeend','<a onclick="_hintNeverEditor()" class="card ring-soft p-5 cursor-pointer hover:border-teal-200 hover:bg-teal-50/30 transition-colors">'+
      '<div class="font-semibold text-zinc-900">Never-a-donor names</div>'+
      '<div class="text-sm text-zinc-500 mt-1">Names Bank Recon never suggests as a donor: DAF sponsors, banks, platforms.</div></a>');
  };
})();
