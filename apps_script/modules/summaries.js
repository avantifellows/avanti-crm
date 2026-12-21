// AI summaries on the account, contact and grant pages (summaries.py; the internal PLAN-summaries doc, not in this repo).
// The pages call _summaryCard(kind, id) by name while building their HTML; the card draws an
// empty placeholder and fills itself from getSummary once the page is on screen, so
// getDonorFull / getContactFull / getGrantFull are unchanged. Lives here because Preview.html
// may only shrink. The old status brief it used to sit beside retired in Dec 2026.
//
// Every AI section carries the AI badge, the date it was written and its sources. Editors can
// mark an open item resolved, hide it or the concern for 30 days, say "this is wrong" (fed to
// every later run as always true), and Generate now. Actions redraw the card in place.
(function(){
  var _M=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  function d(x){var m=/^(\d{4})-(\d{2})-(\d{2})/.exec(x||'');return m?(+m[3])+' '+_M[+m[2]-1]+' '+m[1]:esc(x||'');}
  function dShort(x){var m=/^(\d{4})-(\d{2})-(\d{2})/.exec(x||'');return m?(+m[3])+' '+_M[+m[2]-1]:esc(x||'');}
  function hid(kind,id){return 'sum-'+kind+'-'+String(id).replace(/[^\w-]/g,'_');}
  function sec(t,body){return body?'<div class="mt-3"><div class="text-[11px] uppercase tracking-wider font-semibold text-zinc-500 mb-1">'+t+'</div>'+body+'</div>':'';}
  // Citations: [n] opens the n sources under the line (getSummarySources, one call per card,
  // cached). CUR is the record being drawn; render() sets it, as src() runs inside it.
  var CUR=['',''], SRC={};
  function src(c){c=c||[];if(!c.length)return '';
    return ' <button type="button" data-c="'+aesc(JSON.stringify(c))+'" onclick="_sumSrc(this,'+q(CUR[0])+','+q(CUR[1])+')" title="Show the '+c.length+' source'+(c.length>1?'s':'')+' behind this line" class="text-[10px] text-teal-700 hover:underline align-super">['+c.length+']</button>';}
  var SRC_LABEL={email:'Email',discord:'Discord',note:'CRM note',gift:'Gift',doc:'Documents',profile:'Profile',web:'Web'};
  function srcRow(s){
    var head=[s.date?dShort(s.date):'',SRC_LABEL[s.type]||'',s.where&&s.where!==SRC_LABEL[s.type]&&!/^thread:/.test(s.where)?(s.type==='discord'?'#':'')+s.where:'',s.who].filter(Boolean).map(esc).join(' · ');
    return '<div class="text-xs"><div class="text-zinc-500">'+head+(s.link?' <a href="'+aesc(s.link)+'" target="_blank" rel="noopener" class="text-teal-700 hover:underline ml-1">Open in Gmail ↗</a>':'')+'</div>'+
      (s.text?'<div class="text-zinc-700 whitespace-pre-line cursor-pointer" title="Click to show all" onclick="this.style.webkitLineClamp=this.style.webkitLineClamp?\'\':\'4\'" style="display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical;overflow:hidden">'+esc(s.text)+'</div>':'')+'</div>';
  }
  window._sumSrc=function(el,kind,id){
    var box=el.closest('li,div'), open=box&&box.querySelector(':scope > .sum-src');
    if(open){open.remove();return;}
    var ids=JSON.parse(el.getAttribute('data-c')||'[]'), k=kind+'|'+id;
    function show(all){var p=document.createElement('div');p.className='sum-src mt-1.5 mb-1 pl-3 border-l-2 border-teal-200 space-y-2 font-normal normal-case tracking-normal';
      p.innerHTML=ids.map(function(i){return srcRow(all[i]||{text:i});}).join('');box.appendChild(p);}
    if(SRC[k]){show(SRC[k]);return;}
    el.disabled=true;
    runF('getSummarySources',[kind,id],function(r){el.disabled=false;SRC[k]=r||{};show(SRC[k]);},function(){el.disabled=false;});
  };
  function inDays(n){var t=new Date(Date.now()+n*864e5);return t.toISOString().slice(0,10);}
  // Card-header actions: real buttons, not grey text (the owner could not find "Generate now", 24 Nov).
  function hbtn(label,tip,js){return '<button title="'+aesc(tip)+'" onclick="'+js+'" class="text-xs px-2 py-1 rounded-md border border-zinc-200 bg-white text-zinc-600 hover:border-teal-600 hover:text-teal-700 ml-1.5">'+label+'</button>';}
  var BLURB={account:'No AI summary yet. One click reads this funder\u2019s notes, grants, gifts, documents and the last 90 days of messages, and writes where things stand, the open items and next moves.',
             contact:'No AI briefing yet. One click reads this person\u2019s profile, notes, events and recent email, and writes who they are, their connection to Avanti and what to raise.',
             grant:'No AI compliance read yet. One click checks the funder\u2019s recent messages for compliance asks, delivery concerns and slipping reports.'};
  function btn(label,tip,js){return '<button title="'+aesc(tip)+'" onclick="'+js+'" class="text-[11px] text-zinc-400 hover:text-teal-700 ml-2">'+label+'</button>';}
  function q(s){return "'"+String(s).replace(/\\/g,'\\\\').replace(/'/g,"\\'")+"'";}
  var TITLE={account:'Where things stand',contact:'Briefing',grant:'Compliance read'};
  var TIP={account:'AI summary of this relationship from notes, grants, gifts, documents and the last 90 days of channel and email. Each line cites its sources. A person’s “resolved” or correction always wins.',
           contact:'AI briefing on this person from their profile, notes, events, roles and recent email. A correction you give is kept for every later run.',
           grant:'AI checklist of compliance asks, delivery concerns and slipping reports seen in the funder’s channel. Reporting dates and checks below are from the CRM, not AI.'};

  window._summaryCard=function(kind,id){
    setTimeout(function(){window._sumLoad(kind,id);},0);
    return '<div id="'+hid(kind,id)+'"></div>';
  };
  // Team page (admins): the nightly switch and how the runs are going (getSummariesNightly).
  var KIND_N={account:'accounts',contact:'contacts',grant:'grant reads'};
  function nightly(r){
    var ago=function(t){return t?esc(String(t).replace('T',' ').slice(0,16))+' UTC':'—';};
    var day=r.last_24h||{}, w=r.written||{}, lr=r.last_run;
    var tried=Object.keys(day).map(function(k){return (day[k].tried||0)+' '+(KIND_N[k]||k)+(day[k].failed?' <span class="text-rose-700">('+day[k].failed+' failed)</span>':'');}).join(' · ')||'none';
    var have=Object.keys(w).map(function(k){return w[k]+' '+(KIND_N[k]||k);}).join(' · ')||'none yet';
    return '<div class="card ring-soft p-4 mb-5"><div class="flex items-start justify-between gap-4"><div>'+
      '<div class="text-sm font-semibold">AI summaries: nightly refresh <span class="ml-1 text-[11px] px-1.5 py-0.5 rounded '+(r.on?'bg-emerald-50 text-emerald-700':'bg-zinc-100 text-zinc-500')+'">'+(r.on?'ON':'OFF')+'</span></div>'+
      '<div class="text-xs text-zinc-500 mt-1">'+(r.on?'Each night up to '+r.cap+' summaries that are due are rewritten, and a note or grant edit is picked up within ~10 minutes.':'No AI summaries are written except by a person clicking Generate. Summaries already written stay on the pages.')+
      (r.by?' Last switched by '+esc(r.by)+', '+ago(r.at)+'.':'')+'</div>'+
      '<div class="text-xs text-zinc-600 mt-2">Last 24 h: '+tried+'</div>'+
      '<div class="text-xs text-zinc-600">Written so far: '+have+'</div>'+
      '<div class="text-xs text-zinc-600">Last nightly step: '+(lr?esc(lr.status||'')+' · '+ago(lr.started_at)+(lr.summary?' · '+esc(String(lr.summary).slice(0,160)):'')+(lr.error?' <span class="text-rose-700">'+esc(String(lr.error).slice(0,160))+'</span>':''):'not run yet')+'</div>'+
      '</div><button onclick="_sumNightlySet('+(!r.on)+',this)" class="shrink-0 px-3 py-2 rounded-lg border text-sm '+(r.on?'border-rose-200 text-rose-700 hover:bg-rose-50':'border-teal-600 text-teal-700 hover:bg-teal-50')+'">'+(r.on?'Turn off':'Turn on')+'</button></div></div>';
  }
  var CAP=150;
  function nightlyDraw(r){r=r||{};CAP=r.cap||CAP;var e=document.getElementById('sumNightly');if(e)e.innerHTML=nightly(r);}
  window._sumNightlyCard=function(){
    setTimeout(function(){runF('getSummariesNightly',[],nightlyDraw,function(){});},0);
    return '<div id="sumNightly"></div>';
  };
  window._sumNightlySet=function(on,btn){
    if(!confirm(on?'Turn the nightly AI summaries on? It writes up to '+CAP+' summaries a night with Gemini.':'Turn the nightly AI summaries off? Stored summaries stay; nothing new is written until it is back on.'))return;
    btn.disabled=true;
    runF('setSummariesNightly',[on],nightlyDraw,function(){btn.disabled=false;});
  };
  window._sumLoad=function(kind,id){runF('getSummary',[kind,id],function(r){draw(kind,id,r);},function(){});};
  // data-loaded: the grant page hides an AI-read section that loaded with nothing in it
  // (box.js, hideIfEmpty) — before this, an empty placeholder and an empty result look alike.
  function draw(kind,id,r){var e=document.getElementById(hid(kind,id));if(e){e.innerHTML=render(kind,id,r||{});e.setAttribute('data-loaded','1');}}

  function render(kind,id,r){
    var b=r.body, ed=_canEdit(), K=q(kind), I=q(id);
    CUR=[kind,id];delete SRC[kind+'|'+id];
    if(!b){
      if(!ed)return '';
      return '<div class="card ring-soft p-4 mb-4 border border-dashed border-teal-300 bg-teal-50/40 flex flex-wrap items-center justify-between gap-3">'+
        '<div class="min-w-0 flex-1" style="min-width:220px"><div class="text-xs uppercase tracking-wider font-semibold text-teal-800">New: '+TITLE[kind]+aiBadge(TIP[kind])+'</div>'+
        '<div class="text-xs text-zinc-600 mt-1 leading-relaxed">'+BLURB[kind]+' About a minute.</div>'+
        (r.last_error?'<div class="text-xs text-rose-600 mt-1" title="'+aesc(r.last_error)+'">The last attempt failed; try again.</div>':'')+'</div>'+
        '<button data-label="✨ Generate summary" onclick="_sumGen('+K+','+I+',this)" class="shrink-0 px-3 py-2 rounded-lg bg-teal-700 text-white text-sm font-medium hover:bg-teal-800 disabled:opacity-60">✨ Generate summary</button></div>';
    }
    var h='<div class="card ring-soft p-5 mb-4 border-l-4 border-teal-600"><div class="flex flex-wrap items-start justify-between gap-2 mb-2"><div class="text-xs uppercase tracking-wider font-semibold text-zinc-500 flex-1" style="min-width:12rem">'+TITLE[kind]+aiBadge(TIP[kind])+
      ' <span class="font-normal normal-case text-zinc-400">· written '+d(r.generated_at)+'</span>'+
      (r.stale||r.dirty?' <span class="font-normal normal-case text-amber-700" title="Notes, messages or records have changed since this was written; it is rewritten '+(r.nightly?'shortly':'when the nightly run is switched on')+'">· inputs changed since</span>':'')+
      (ed&&r.last_error?' <span class="font-normal normal-case text-rose-600" title="'+aesc(r.last_error)+'">· last refresh failed</span>':'')+
      '</div>'+(ed?'<div class="shrink-0 whitespace-nowrap -ml-1.5">'+hbtn('✎ This is wrong','Tell the summary what is wrong; kept for every later run','_sumFix('+K+','+I+')')+'<button data-label="↻ Regenerate" title="Rewrite it now (one AI call, about a minute)" onclick="_sumGen('+K+','+I+',this)" class="text-xs px-2 py-1 rounded-md border border-zinc-200 bg-white text-zinc-600 hover:border-teal-600 hover:text-teal-700 ml-1.5 disabled:opacity-60">↻ Regenerate</button></div>':'')+'</div>';
    if(kind==='account')h+=account(b,ed,K,I);
    else if(kind==='contact')h+=contact(b);
    else h+=grant(b);
    var cs=r.corrections||[];
    if(cs.length)h+='<details class="mt-3"><summary class="text-xs text-zinc-400 hover:text-zinc-600 cursor-pointer select-none">Corrections given · '+cs.length+'</summary><ul class="list-disc pl-5 mt-1 text-xs text-zinc-600">'+
      cs.map(function(c){return '<li>'+esc(c.text)+' <span class="text-zinc-400">('+esc(c.by||'')+', '+dShort(c.at)+')</span></li>';}).join('')+'</ul></details>';
    h+='<div id="'+hid(kind,id)+'-fix" class="hidden mt-3"><textarea rows="2" class="w-full text-sm border border-zinc-200 rounded-lg p-2" placeholder="What is wrong, as a fact the next run must keep (e.g. &quot;The FY28 renewal was approved on 20 Nov&quot;)"></textarea>'+
      '<div class="flex justify-end gap-2 mt-1"><button onclick="_sumFix('+K+','+I+')" class="text-xs px-2 py-1 rounded border border-zinc-200">Cancel</button><button onclick="_sumFixSave('+K+','+I+')" class="text-xs px-3 py-1 rounded bg-teal-700 text-white">Save correction</button></div></div>';
    return h+'</div>';
  }

  var KIND={funder_unhappy:'Funder unhappy',money_at_risk:'Money at risk',delivery_short:'Delivery short',
            promise_overdue:'Promise overdue',tranche_blocked:'Next tranche blocked'};
  function account(b,ed,K,I){
    var h='', c=b.concern||{};
    if(c.level&&c.level!=='none'&&!c.dismissed_until){
      var red=c.level==='red';
      h+='<div class="mb-3 p-2.5 rounded-lg '+(red?'bg-rose-50 border border-rose-200':'bg-amber-50 border border-amber-200')+'"><div class="text-sm font-medium '+(red?'text-rose-800':'text-amber-800')+'">'+(red?'● ':'◐ ')+esc(c.headline||c.level)+src(c.evidence)+
        (ed?btn('Not a concern…','Say why it is not a concern; it hides for 30 days and the note is kept','_sumConcernOff('+K+','+I+')'):'')+'</div>'+
        (c.why?'<div class="text-xs '+(red?'text-rose-700':'text-amber-700')+' mt-0.5">'+
          (KIND[c.kind]?'<span class="font-medium">'+KIND[c.kind]+(c.about?' · '+esc(c.about==='gifts'?'their giving':c.about):'')+'.</span> ':'')+
          esc(c.why)+'</div>':'')+'</div>';
    }else if(c.dismissed_until&&c.dismissed){   // "Not a concern", with who said so and why (flag_suppressions row)
      var x=c.dismissed;
      h+='<div class="mb-3 text-xs text-zinc-500">AI concern: not a concern until '+dShort(c.dismissed_until)+(x.note?'. “'+esc(x.note)+'”':'')+
        ' · '+esc([x.by_name||x.by||'',dShort(x.at)].filter(Boolean).join(', '))+(ed&&x.id?' · <a class="text-teal-700 hover:underline cursor-pointer" onclick="_flagUndo('+aesc(JSON.stringify(x.id))+')">Undo</a>':'')+'</div>';
    }
    var s=b.standing||{};
    if(s.text)h+='<div class="text-sm leading-relaxed text-zinc-800">'+esc(s.text)+src(s.cite)+'</div>';
    var items=(b.open_items||[]).concat(b.open_more||[]).map(function(i,n){
      var f=i.flag||{}, mark=KIND[f.kind]?'<span class="'+(f.level==='red'?'text-rose-700':'text-amber-700')+'" title="'+KIND[f.kind]+(f.about?' · '+esc(f.about):'')+'">'+(f.level==='red'?'● ':'◐ ')+'</span>':'';
      return '<li class="mb-1.5'+(n>=10?' text-zinc-500':'')+'"><div class="text-sm text-zinc-800">'+mark+esc(i.text)+src(i.cite)+
        (ed?btn('✓ resolved','Mark resolved; the AI will not reopen it','_sumAct('+K+','+I+',\'resolve\','+q(i.id)+')')+btn('hide 30 days','Hide this item for 30 days','_sumAct('+K+','+I+',\'dismiss\','+q(i.id)+',\''+inDays(30)+'\')'):'')+'</div>'+
        '<div class="text-[11px] '+(i.confirm||i.stale?'text-amber-700':'text-zinc-400')+'">since '+dShort(i.since)+
        (i.confirm?' · ⚠ not mentioned since '+dShort(i.last_seen)+' — confirm or close':i.stale?' · no mention since '+dShort(i.last_seen):(i.last_seen&&i.last_seen!==i.since?' · last mentioned '+dShort(i.last_seen):''))+'</div></li>';}).join('');
    h+=sec('Open items',items?'<ul class="list-none pl-0">'+items+'</ul>':'');
    h+=sec('Next moves',(b.next_moves||[]).length?'<ol class="list-decimal pl-5 text-sm text-zinc-800 space-y-0.5">'+b.next_moves.map(function(m){return '<li>'+esc(m)+'</li>';}).join('')+'</ol>':'');
    h+=sec('Coming up',(b.key_dates||[]).map(function(k){return '<span class="inline-block text-xs px-2 py-0.5 mr-1 mb-1 rounded-full bg-teal-50 text-teal-800">'+dShort(k.date)+' · '+esc(k.what)+'</span>';}).join(''));
    h+=sec('Sensitivities',list(b.sensitivities));
    h+=sec('How we know them',list(b.provenance));
    var ab=b.about||{};
    if(ab.text)h+='<details class="mt-3"><summary class="text-xs text-zinc-400 hover:text-zinc-600 cursor-pointer select-none">About this funder</summary><div class="text-sm text-zinc-700 mt-1 leading-relaxed">'+esc(ab.text)+src(ab.cite)+'</div></details>';
    var res=b.resolved||[], hid_=b.dismissed||[];
    if(res.length)h+='<details class="mt-3"><summary class="text-xs text-zinc-400 hover:text-zinc-600 cursor-pointer select-none">Recently resolved · '+res.length+'</summary><ul class="list-none pl-0 mt-1">'+
      res.map(function(r){var mine=/^marked resolved by /.test(r.how||'');return '<li class="mb-1 text-xs text-zinc-500"><span class="line-through">'+esc(r.text)+'</span> → '+esc(r.how)+' <span class="text-zinc-400">('+dShort(r.resolved_on)+')</span>'+
        (ed&&mine?btn('reopen','Undo: put it back on the open list','_sumAct('+K+','+I+',\'reopen\','+q(r.id)+')'):'')+'</li>';}).join('')+'</ul></details>';
    if(hid_.length)h+='<details class="mt-2"><summary class="text-xs text-zinc-400 hover:text-zinc-600 cursor-pointer select-none">Hidden for now · '+hid_.length+'</summary><ul class="list-none pl-0 mt-1">'+
      hid_.map(function(i){return '<li class="mb-1 text-xs text-zinc-500">'+esc(i.text)+(ed?btn('show','Put it back on the open list','_sumAct('+K+','+I+',\'reopen\','+q(i.id)+')'):'')+'</li>';}).join('')+'</ul></details>';
    return h;
  }
  function list(xs){xs=xs||[];return xs.length?'<ul class="list-disc pl-5 text-sm text-zinc-700 space-y-0.5">'+xs.map(function(x){return '<li>'+esc(x.text)+src(x.cite)+'</li>';}).join('')+'</ul>':'';}
  function contact(b){
    var w=b.who||{}, c=b.connection||{};
    return (w.text?'<div class="text-sm leading-relaxed text-zinc-800">'+esc(w.text)+src(w.cite)+'</div>':'')+
      sec('Connection to Avanti',c.text?'<div class="text-sm text-zinc-700">'+esc(c.text)+src(c.cite)+'</div>':'')+
      sec('Talking points',list(b.talking_points));
  }
  function grant(b){
    var xs=b.compliance_read||[];
    if(!xs.length)return '<div class="text-sm text-zinc-500">Nothing outstanding seen in the funder’s channel in the last 90 days.</div>';
    return '<ul class="list-none pl-0">'+xs.map(function(x){return '<li class="mb-1.5 text-sm text-zinc-800">☐ '+esc(x.text)+src(x.cite)+
      '<span class="text-[11px] text-zinc-400 ml-1">'+(x.date?dShort(x.date):'')+(x.scope==='account'?' · whole account':'')+'</span></li>';}).join('')+'</ul>';
  }

  window._sumAct=function(kind,id,action,item,until,text){
    run('setSummaryOverride',[kind,id,action,item||'',until||'',text||''],function(r){draw(kind,id,r);_toast('Saved — the summary keeps this from now on');});
  };
  // "Not a concern…": a note is required (concern_tasks.dismissConcern stores it as a flag_suppressions row).
  window._sumConcernOff=function(kind,id){
    var ov=_modal('Not a concern',
      '<div class="space-y-3 text-sm"><label class="block"><span class="text-xs text-zinc-500">Why it is not a concern <span class="text-rose-600">(required, shown to everyone)</span></span>'+
      '<textarea data-note rows="3" maxlength="2000" class="mt-1 w-full px-3 py-2 rounded-lg border border-zinc-300 focus:border-teal-500 outline-none" placeholder="For example: spoke to them on Monday, the tranche is on its way"></textarea></label>'+
      '<label class="block"><span class="text-xs text-zinc-500">Hide it until</span><br><input data-until type="date" value="'+inDays(30)+'" class="mt-1 px-3 py-2 rounded-lg border border-zinc-300"></label>'+
      '<div data-err class="text-rose-700" role="alert" hidden></div>'+
      '<div class="flex justify-end gap-2"><button data-no class="px-3 py-2 rounded-lg border border-zinc-200">Cancel</button><button data-ok class="px-4 py-2 rounded-lg bg-teal-700 text-white font-medium">Save</button></div></div>');
    var q=function(s){return ov.querySelector(s);},err=q('[data-err]'),note=q('[data-note]');
    var showErr=function(m){err.textContent=m;err.hidden=!m;};
    q('[data-no]').onclick=function(){ov.remove();};
    q('[data-ok]').onclick=function(){
      var t=note.value.trim();
      if(!t){showErr('A note is required: say why this is not a concern, so everyone can see it.');note.focus();return;}
      var b=q('[data-ok]');b.disabled=true;showErr('');
      runF('dismissConcern',[id,t,q('[data-until]').value||''],function(r){ov.remove();_toast('Saved: not a concern',false,true);
        if(window._routeKeep)_routeKeep();else draw(kind,id,r.summary);},
        function(e){b.disabled=false;showErr((e&&e.message)||String(e||'Could not save'));});
    };
    setTimeout(function(){note.focus();},0);
  };
  window._sumFix=function(kind,id){var e=document.getElementById(hid(kind,id)+'-fix');if(e){e.classList.toggle('hidden');var t=e.querySelector('textarea');if(t&&!e.classList.contains('hidden'))t.focus();}};
  window._sumFixSave=function(kind,id){var e=document.getElementById(hid(kind,id)+'-fix');var t=e&&e.querySelector('textarea');var v=t?t.value.trim():'';
    if(!v){_toast('Write what is wrong first',true);return;}window._sumAct(kind,id,'correct','','',v);};
  window._sumGen=function(kind,id,el){if(el){el.disabled=true;el.textContent='Generating… (about a minute)';}
    runF('generateSummary',[kind,id],function(r){draw(kind,id,r);},function(){if(el){el.disabled=false;el.textContent=el.getAttribute('data-label')||'Generate summary';}});};
})();
