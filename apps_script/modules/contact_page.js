// The contact page: everything about a person, edited where it is shown (Dec 2026).
//
// It used to show the details as text and keep the editing in a form behind an Edit button. Now each
// field of that form is a box on the page, in three cards: Role and ownership, How to reach them,
// Background. A box saves when you leave it (Enter in a one-line box, Esc puts the old value back).
// The form (openForm('Contacts')) is only for ADDING a contact.
//
// Saves go through contact_edit.setContactField, one field at a time, which does what belongs with
// the field: mail filed again after an account or address change, tasks carried on a rename, both
// sides of a partner link. It answers {needs_confirm, message} when it wants a yes first (an address
// that is already on someone else, a new institution or partner). Phone numbers are apart: admins only,
// read and written through contact_phones.py, never part of the contact the page loads.
//
// A save that changes other parts of the page (account, email, name …) refetches it, but only once
// nothing on the page is being typed: a refetch must never eat the next box's text (editing()).
//
// Moved here from Preview.html, which may only shrink. Preview's render() calls renderContactDetail.
(function(){
  var P=null, CID='', HASH='', BUSY=0, STALE=false, MORE={}, CHOICES=null;
  var LABEL={account:'Account',job_title:'Role',priority:'Priority',owner:'Owner',board_poc:'Board POC',institution:'Institution',
    primary_email:'Email',other_emails:'Other emails',phone:'Phone',linkedin:'LinkedIn',geoname_id:'Location',location_note:'Location note',
    introduced_by:'Introduced by',partner_id:'Partner',collaborator:'Collaborator',profile_summary:'Profile summary',work_history:'Work history',
    education:'Education',notes:'Notes',goes_by:'Goes by',talking_point:'Talking point',travels_to:'Travels to',avanti_alum:'Avanti alum',
    ea_to_contact_id:'EA to',full_name:'Name'};
  var HINT={goes_by:'blank = first name',phone:'admins only',collaborator:'works with us, not a prospect'};
  var EXTRA=['goes_by','talking_point','travels_to','avanti_alum','ea_to_contact_id'];   // behind "Show more fields" while blank
  // Saves that change something else on the page, so it is fetched again.
  var REFETCH={full_name:1,account:1,primary_email:1,other_emails:1,institution:1,partner_id:1};

  function css(){
    if(document.getElementById('ctCss'))return;
    var s=document.createElement('style');s.id='ctCss';
    s.textContent=
      '.ct-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px 18px}.ct-wide{grid-column:1/-1}'+
      '.ct-l{display:flex;flex-wrap:wrap;align-items:center;gap:2px 8px;font-size:13px;color:#52525b;margin-bottom:4px}.ct-l .h{color:#71717a}'+
      '.ct-l a,.ct-ro a,.ct-meta a{color:#0f766e;cursor:pointer}.ct-l a:hover,.ct-ro a:hover,.ct-meta a:hover,.ct-box a:hover{text-decoration:underline}'+
      '.ct-in,.ct-box{box-sizing:border-box;width:100%;min-height:40px;border:1px solid #c4c4cc;border-radius:8px;background:#fff;color:#141413;font-size:15px;padding:7px 10px}'+
      'textarea.ct-in{resize:vertical;line-height:1.4;display:block}.ct-in::placeholder{color:#71717a}.ct-in:disabled{opacity:.6}'+
      '.ct-in:focus,.ct-btn:focus-visible,.ct-box:focus-within,#ctName:focus-visible,.ct-more:focus-visible{outline:2px solid #0d9488;outline-offset:1px}'+
      '.ct-box{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px}.ct-box a{color:#0f766e;cursor:pointer;overflow-wrap:anywhere}'+
      '.ct-box input{flex:1 1 3rem;min-width:0;border:0;outline:0;background:none;font-size:15px;min-height:24px}'+
      '.ct-box .x,.ct-box .chg{color:#52525b;font-size:13px;min-height:24px;min-width:24px}.ct-box .x:hover{color:#be123c}.ct-box .chg{margin-left:auto}.ct-box .chg:hover{color:#0f766e}'+
      '.ct-chip{display:inline-flex;align-items:center;gap:2px;background:#f4f4f5;border-radius:6px;padding:0 2px 0 8px}'+
      '.ct-ro{font-size:15px;color:#141413;overflow-wrap:anywhere;white-space:pre-line;min-height:24px}.ct-ro .md{white-space:normal}.ct-none{color:#71717a}'+
      '.ct-bad{border-color:#e11d48!important}.ct-err{color:#be123c;font-size:13px;margin-top:4px}'+
      '.ct-btn{font-size:14px;font-weight:500;padding:8px 14px;min-height:44px;border-radius:8px;border:1px solid #d4d4d8;background:#fff;color:#3f3f46}.ct-btn:hover{background:#fafafa}'+
      '.ct-btn.go{border-color:#0d9488;color:#0f766e}.ct-more{color:#0f766e;font-size:14px;font-weight:500;min-height:32px;text-align:left}'+
      '#ctName{cursor:text;border-radius:6px;border:1px solid transparent;padding:0 4px;margin-left:-4px}#ctName:hover{border-color:#d4d4d8}'+
      '.ct-menu{position:absolute;z-index:90;left:0;right:0;margin-top:4px;max-height:14rem;overflow-y:auto;background:#fff;border:1px solid #e4e4e7;border-radius:8px;box-shadow:0 8px 20px rgba(0,0,0,.12);font-size:15px}'+
      '.ct-menu div{padding:9px 12px;cursor:pointer}.ct-menu div:hover{background:#fafafa}'+
      '@media (max-width:900px){.ct-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}'+
      // One column on a phone; 16px text, or iOS zooms the page into every box.
      '@media (max-width:600px){.ct-grid{grid-template-columns:minmax(0,1fr)}.ct-in,.ct-box{min-height:44px;font-size:16px}.ct-box input{font-size:16px}.ct-box .x,.ct-box .chg{min-width:32px;min-height:32px}}';
    document.head.appendChild(s);
  }
  function $(id){return document.getElementById(id);}
  function s(v){return v==null?'':String(v);}
  function none(){return '<span class="ct-none">not set</span>';}
  function link(kind,id,name){return '<a data-go="'+aesc(kind+'/'+id)+'">'+esc(name)+'</a>';}
  function ext(url,t){return '<a href="'+aesc(url)+'" target="_blank" rel="noopener">'+t+' ↗</a>';}
  function web(u){return /^https?:\/\//i.test(s(u));}   // a stored value becomes a link only when it is one

  // --- one field: label, control, room for "not saved" -------------------------------------------
  function field(f,control,wide){
    return '<div class="'+(wide?'ct-wide':'')+'" data-field="'+f+'"><div class="ct-l"><label for="ct-'+f+'">'+esc(LABEL[f])+'</label>'+
      (HINT[f]?'<span class="h">('+esc(HINT[f])+')</span>':'')+'<span id="ctx-'+f+'">'+beside(f)+'</span></div>'+control+'<div class="ct-err" role="alert" hidden></div></div>';
  }
  // Links beside a label: a box can be typed in or clicked through, not both.
  function beside(f){
    var c=P.contact||{};
    if(f==='linkedin')return [_canEdit()&&web(c.linkedin)?ext(c.linkedin,'Open'):'',c.profile_pdf?ext(c.profile_pdf,'Profile PDF'):''].filter(Boolean).join(' · ');
    if(f==='institution'&&_canEdit()&&(p_inst()||{}).id)return link('institution',p_inst().id,'Open');
    return '';
  }
  function p_inst(){return P.institution||{};}
  function attrs(f,v){return ' id="ct-'+f+'" data-f="'+f+'" data-was="'+aesc(v)+'"';}
  function text(f,v,more){
    v=s(v);if(!_canEdit())return field(f,ro(v));
    return field(f,'<input class="ct-in"'+attrs(f,v)+' value="'+aesc(v)+'" placeholder="not set" autocomplete="off"'+(more||'')+'>');
  }
  function area(f,v,wide){
    v=s(v);if(!_canEdit())return field(f,f==='notes'&&v?'<div class="ct-ro"><div class="md text-sm">'+md(v)+'</div></div>':ro(v),wide);
    var per=wide?120:38,rows=v.split('\n').reduce(function(n,l){return n+Math.max(1,Math.ceil(l.length/per));},0);
    return field(f,'<textarea class="ct-in"'+attrs(f,v)+' rows="'+Math.min(10,Math.max(2,rows))+'" placeholder="not set">'+esc(v)+'</textarea>',wide);
  }
  // opts: [{value,label}]. A stored value the list no longer has stays selectable, resolved to a name.
  function select(f,v,opts,blank){
    v=s(v);var hit=opts.filter(function(o){return o.value===v;})[0];
    if(!_canEdit())return field(f,ro(hit?hit.label:(v?_who(v)||v:(blank||''))));
    var h='<option value="">'+esc(blank||'not set')+'</option>'+opts.map(function(o){return '<option value="'+aesc(o.value)+'"'+(o.value===v?' selected':'')+'>'+esc(o.label)+'</option>';}).join('');
    if(v&&!hit)h+='<option value="'+aesc(v)+'" selected>'+esc(_who(v)||v)+'</option>';
    return field(f,'<select class="ct-in"'+attrs(f,v)+'>'+h+'</select>');
  }
  function yes(f){var v=s(P.contact[f])==='1'?'1':'';return select(f,v,[{value:'1',label:'Yes'}],'No');}
  function ro(v){return '<div class="ct-ro">'+(v?esc(v):none())+'</div>';}
  function priorities(){
    var N={H:'High',M:'Medium',L:'Low'},l=(window.ME&&ME.lists&&ME.lists.priority)||[];
    return (l.length?l:[{value:'H'},{value:'M'},{value:'L'}]).map(function(o){return {value:o.value,label:(o.label&&o.label!==o.value)?o.label:(N[o.value]||o.value)};});
  }

  // --- the fields that are not a plain box ---------------------------------------------------------
  // Account: one contact can sit on several, so each is a chip that opens it, then a box to add one.
  function accountBox(){
    var xs=P.accounts||[],can=_canEdit();
    var h=xs.map(function(a,i){
      var n=a.id?link('donor',a.id,a.name):'<span'+(a.fresh?'':' class="ct-none" title="no matching account"')+'>'+esc(a.name)+'</span>';
      return can?'<span class="ct-chip">'+n+'<button type="button" class="x" data-act="acct-off" data-i="'+i+'" aria-label="Take off '+aesc(a.name)+'">×</button></span>':n;
    }).join(can?'':', ');
    if(!can)return '<div class="ct-ro">'+(h||none())+'</div>';
    return '<div class="ct-box">'+h+'<input id="ct-account" aria-label="Add an account" data-was="" data-acct list="ctAccts" autocomplete="off" placeholder="'+(xs.length?'add…':'not set')+'"></div>';
  }
  function geo(){
    var c=P.contact||{},v=s(c.location);
    if(!c.geoname_id&&v===s(c.location_note))v='';   // with no place picked, the payload repeats the note here
    if(!_canEdit())return field('geoname_id',ro(v));
    return field('geoname_id','<div style="position:relative"><input class="ct-in" id="ct-geoname_id" data-geo data-was="'+aesc(v)+'" value="'+aesc(v)+'" placeholder="not set" autocomplete="off"><div class="ct-menu" hidden></div></div>');
  }
  function partner(){
    var c=P.contact||{};
    var h=c.partner_id?link('contact',c.partner_id,c.partner||c.partner_id):(c.partner?esc(c.partner)+' <span class="ct-none">(not linked)</span>':none());
    if(!_canEdit())return field('partner_id','<div class="ct-ro">'+h+'</div>');
    return field('partner_id','<div class="ct-box">'+h+'<button type="button" class="chg" id="ct-partner_id" data-act="partner">'+(c.partner_id||c.partner?'Change':'Set')+'</button></div>');
  }
  function eaTo(){
    var h=window._eaToHtml?_eaToHtml(P):'';
    return field('ea_to_contact_id','<div class="'+(_canEdit()?'ct-box':'ct-ro')+'">'+h+'</div>');
  }
  function phone(){
    if(!(window.ME&&ME.can_admin))return '';
    return field('phone','<input class="ct-in" id="ct-phone" data-phone data-was="" placeholder="loading…" autocomplete="off" inputmode="tel" disabled>');
  }

  // --- the page --------------------------------------------------------------------------------------
  function card(title,right,body){
    return '<div class="card ring-soft p-5 mb-4"><div class="flex flex-wrap items-center justify-between gap-2 mb-4"><h2 class="font-semibold" style="font-size:15px">'+title+'</h2>'+(right||'')+'</div>'+body+'</div>';
  }
  function meta(){
    var c=P.contact||{},out=[],xs=P.accounts||[],i=p_inst();
    if(xs.length)out.push('<span>'+xs.map(function(a){return a.id?link('donor',a.id,a.name):'<span'+(a.fresh?'':' class="text-zinc-400" title="no matching account"')+'>'+esc(a.name)+'</span>';}).join(', ')+'</span>');
    if(c.job_title)out.push('<span>'+esc(c.job_title)+'</span>');
    if(i.name)out.push('<span>'+link('institution',i.id,i.name)+' <span class="text-zinc-500">(institution)</span></span>');
    else if(c.organisation)out.push('<span>'+esc(c.organisation)+'</span>');
    return out.join(' <span>·</span> ');
  }
  function nameSpan(v){
    return _canEdit()?'<span id="ctName" tabindex="0" title="Click to edit the name" data-act="name">'+esc(v)+'</span>':esc(v);
  }
  function header(){
    var c=P.contact||{},can=_canEdit(),st=P.account_derived_stage||'';
    // A donor / live-pipeline / lapsed account is never "marked for outreach" (the funnel overrides
    // it, or it makes a duplicate account): it gets "Open an ask", on the account page.
    var donorish=['Committed','Pipeline','Cultivation','Renewals','Lapsed','Corpus donor'].indexOf(st)>=0;
    var b=donorish?'<button type="button" class="ct-btn go" data-go="'+aesc('donor/'+(P.account_id_primary||''))+'" title="Already '+(st==='Pipeline'||st==='Cultivation'?'being asked':(st==='Lapsed'?'a lapsed donor':'a donor'))+': their stage is on the account page">Open their account →</button>'
      :(can?'<button type="button" class="ct-btn go" data-act="outreach">Mark for outreach</button>':'');
    // At a company, with no account of their own yet: company_people.js moves them to one.
    var xs=P.accounts||[],own=xs.some(function(a){return a.type==='Individual';});
    if(can&&!own&&!_arch(c.archived)&&(xs.length||p_inst().id))b+='<button type="button" class="ct-btn" data-act="own" title="For someone who might give their own money: they get their own account, linked to the company">Make individual account</button>';
    if(can)b+='<button type="button" class="ct-btn" data-act="merge">Merge…</button>'+
      '<button type="button" class="ct-btn" data-act="archive">'+(_arch(c.archived)?'Unarchive':'Archive')+'</button>';
    return '<div class="mb-6"><a onclick="_back(\'contacts\')" class="text-sm text-teal-700 hover:underline cursor-pointer">← Back</a>'+
      '<div class="mt-2 flex flex-wrap items-start justify-between gap-4"><div class="flex items-start gap-4 min-w-0" style="flex:1 1 18rem">'+(window._ctcPhoto?_ctcPhoto(c):'')+
      '<div class="min-w-0">'+(window._pageKind?_pageKind('contact'):'')+'<div class="flex items-center gap-3 flex-wrap" data-field="full_name"><h1 class="text-2xl md:text-3xl font-semibold" style="overflow-wrap:anywhere">'+nameSpan(c.full_name||'')+'</h1>'+_archBadge(c.archived)+'<div class="ct-err" role="alert" hidden></div></div>'+
      '<div id="ctMeta" class="mt-1 flex flex-wrap items-center gap-2 text-sm text-zinc-500 ct-meta">'+meta()+'</div></div></div>'+
      '<div class="flex flex-wrap gap-2">'+b+'</div></div></div>';
  }
  function cards(){
    var c=P.contact||{},can=_canEdit(),people=(window.ME&&ME.all_people)||[];
    var eng=_engBadge(c.engagement,c.engagement_tier,true);
    var h=card('Role and ownership',eng?'<span class="text-sm text-zinc-500 flex items-center gap-2">Engagement '+eng+'</span>':'','<div class="ct-grid">'+
      field('account','<div id="ctAcct">'+accountBox()+'</div>')+text('job_title',c.job_title)+select('priority',c.priority,priorities())+
      select('owner',c.owner,people)+select('board_poc',c.board_poc,_boardOpts(c.board_poc))+text('institution',p_inst().name,' list="ctInsts"')+'</div>');
    var eas=window._eaOfHtml?_eaOfHtml(P):'';
    h+=card('How to reach them',c.last_contact_on?'<span class="text-sm text-zinc-500">Last contact '+esc(c.last_contact_on)+'</span>':'','<div class="ct-grid">'+
      text('primary_email',c.primary_email,' type="text" inputmode="email"')+text('other_emails',c.other_emails,' inputmode="email"')+phone()+
      (can?text('linkedin',c.linkedin,' inputmode="url"'):field('linkedin','<div class="ct-ro">'+(web(c.linkedin)?ext(c.linkedin,esc(c.linkedin.replace(/^https?:\/\/(www\.)?/i,'').replace(/\/$/,''))):(c.linkedin?esc(c.linkedin):none()))+'</div>'))+
      geo()+text('location_note',c.location_note)+
      (eas?'<div><div class="ct-l">Their EA</div><div class="ct-ro ct-meta">'+eas+'</div></div>':'')+'</div>');
    // The rare fields: one with a value is always shown, a blank one waits behind the button.
    var draw={goes_by:function(){return text('goes_by',c.goes_by);},talking_point:function(){return text('talking_point',c.talking_point);},
      travels_to:function(){return text('travels_to',c.travels_to);},avanti_alum:function(){return yes('avanti_alum');},ea_to_contact_id:eaTo};
    var full=EXTRA.filter(function(f){return f==='avanti_alum'?s(c[f])==='1':s(c[f]).trim();}),blank=can?EXTRA.filter(function(f){return full.indexOf(f)<0;}):[];
    var names=blank.map(function(f){return f==='ea_to_contact_id'||f==='avanti_alum'?LABEL[f]:LABEL[f].toLowerCase();}).join(', ');
    h+=card('Background','','<div class="ct-grid">'+text('introduced_by',c.introduced_by)+partner()+yes('collaborator')+
      area('profile_summary',c.profile_summary,true)+area('work_history',c.work_history)+area('education',c.education)+area('notes',c.notes)+
      full.map(function(f){return draw[f]();}).join('')+'</div>'+
      (blank.length?'<div id="ctMore" class="ct-grid" style="margin-top:14px"'+(MORE[CID]?'':' hidden')+'>'+blank.map(function(f){return draw[f]();}).join('')+'</div>'+
        '<button type="button" class="ct-more mt-3" data-act="more" data-names="'+aesc(names)+'" data-n="'+blank.length+'">'+moreLabel(blank.length,names)+'</button>':''));
    return h;
  }
  function moreLabel(n,names){
    if(MORE[CID])return 'Show fewer fields';
    return 'Show '+n+' more field'+(n===1?'':'s')+': '+esc(names);
  }
  function money_(){
    var dn=(P.donations&&P.donations.rows)||[],grants=(P.donations&&P.donations.grants)||[],h='';
    if(grants.length){
      var fys=[21,22,23,24,25,26,27,28,29,30,31,32].filter(function(y){return grants.some(function(g){return gnum(g['fy'+y+'_amount'])>0;});});
      h+='<div class="card ring-soft mb-4 overflow-hidden"><div class="px-5 py-4 border-b border-zinc-100"><div class="font-semibold">Grants <span class="text-zinc-400 font-normal">· '+grants.length+'</span></div></div><div class="overflow-x-auto scroll-thin"><table class="modern"><thead><tr><th>Grant</th><th>Status</th><th>Entity</th>'+
        fys.map(function(y){return '<th class="text-right">'+_yLabelBoth(y)+'</th>';}).join('')+'</tr></thead><tbody>';
      grants.forEach(function(g){var cur=g.currency||'';h+='<tr><td class="font-medium">'+esc(g.grant_name||'')+'</td><td>'+statusPill(g.status,g.grant_type)+'</td><td class="text-zinc-500">'+esc(g.entity||'')+'</td>'+
        fys.map(function(y){var n=gnum(g['fy'+y+'_amount']);return '<td class="text-right num">'+(n?esc(money(n,cur)):'—')+'</td>';}).join('')+'</tr>';});
      h+='</tbody></table></div></div>';
    }
    if(dn.length){
      var life=((P.donations&&P.donations.totals_by_currency)||[]).map(function(t){return t.display;}).join(' · ');
      h+='<div class="card ring-soft mb-4 overflow-hidden"><div class="px-5 py-4 flex items-center justify-between border-b border-zinc-100"><div class="font-semibold">Donations <span class="text-zinc-400 font-normal">· '+(P.donations.total_rows||dn.length)+'</span></div><div class="text-sm text-zinc-500">'+esc(life)+'</div></div><div class="overflow-x-auto scroll-thin"><table class="modern"><thead><tr><th>Date</th><th>Platform</th><th>Legal entity</th><th>Tag</th><th class="text-right">Amount</th></tr></thead><tbody>';
      dn.forEach(function(r){var tgt=_donTarget(r);h+=(tgt?'<tr class="click" title="Jump to bank transaction" onclick="'+tgt+'">':'<tr>')+'<td class="num text-zinc-500">'+esc(String(r.date||'').slice(0,10))+'</td><td>'+_giftPlatform(r)+'</td><td class="text-zinc-500">'+esc(r.legal_entity||'')+'</td><td>'+_giftTag(r)+'</td><td class="text-right num font-medium" data-sort="'+_sortAmt(r.amount,r.currency)+'">'+esc(money(r.amount,r.currency))+'</td></tr>';});
      h+='</tbody></table></div></div>';
    }
    return h;
  }
  function draw(p){
    P=p;css();STALE=false;
    var c=P.contact||{};
    var h='<div id="ctPage">'+header()+(window._cdupLine?_cdupLine(P):'')+cards()+   // _cdupLine: possible twins (contact_dupes.js)
      _mlCard(CID,P.lists||[])+_engBreakdown(c.engagement,c.engagement_tier,c.engagement_detail)+_summaryCard('contact',CID);
    if(P.account_summary||P.account_next_steps)h+='<div class="card ring-soft p-5 mb-4">'+
      (P.account_summary?'<div class="text-xs uppercase tracking-wider font-semibold text-zinc-500 mb-2">Profile</div><div class="md text-sm leading-relaxed mb-4">'+md(P.account_summary)+'</div>':'')+
      (P.account_next_steps?'<div class="text-xs uppercase tracking-wider font-semibold text-teal-700 mb-2">Next steps</div><div class="md text-sm leading-relaxed mb-1 text-zinc-800">'+md(P.account_next_steps)+'</div>':'')+'</div>';
    h+=_notesCard('Contact_Profile','contact_id',CID,P.notes)+_tasksCard(P.todos,P.account_name)+
      _feedCard(_contactFeed(P))+_eventsCard(P.events)+money_()+   // Activity: their own email + the account's timeline (contact_activity.js)
      '<datalist id="ctAccts"></datalist><datalist id="ctInsts"></datalist></div>';
    setView(h);if(window._pageTitle)_pageTitle('contact',c.full_name);fillChoices();wire($('ctPage'));
    _ensureMailCatalog(function(){_mlRefresh(CID);});   // the "add to list" picker, once the catalog is loaded
    loadPhone();
  }
  window.renderContactDetail=function(cid){
    busy();
    var seq=window._routeSeq;
    run('getContactFull',[cid],function(p){
      if(seq!==window._routeSeq)return;   // they have already moved to another page
      CID=cid;HASH=location.hash;BUSY=0;draw(p);
    });
  };

  // --- saving ---------------------------------------------------------------------------------------
  function editing(){   // is anything here typed and not saved, or being typed in?
    var a=document.activeElement,r=$('ctPage');if(!r)return false;
    if(a&&r.contains(a)&&/^(INPUT|TEXTAREA)$/.test(a.tagName))return true;
    var note=$('note_'+CID);if(note&&note.value.trim())return true;
    return [].some.call(r.querySelectorAll('[data-was]'),function(e){return e.value!==e.dataset.was;});
  }
  function refetch(){
    if(!STALE||BUSY||editing()||location.hash!==HASH)return;
    var seq=window._routeSeq,y=window.scrollY;STALE=false;
    run('getContactFull',[CID],function(p){
      if(seq!==window._routeSeq)return;
      if(BUSY||editing()){STALE=true;return;}
      draw(p);window.scrollTo(0,y);
    });
  }
  function problem(el,msg){
    var box=el&&el.closest('[data-field]'),e=box&&box.querySelector('.ct-err');if(!e)return;
    e.hidden=!msg;e.textContent=msg||'';el.classList.toggle('ct-bad',!!msg);
  }
  function saved(f,r){
    var m=LABEL[f]+' saved';
    if(f==='full_name'&&r.tasks_carried)m+='. '+r.tasks_carried+' task'+(r.tasks_carried===1?' now names':'s now name')+' them.';
    else if(r.emails>0)m+='. '+r.emails+' email'+(r.emails===1?'':'s')+' filed under the account.';
    else if(r.emails<0)m+='. Their emails will be filed tonight.';
    else if(r.created)m+='. '+r.created+' was created.';
    _toast(m);
  }
  // method/args differ only for the phone. done(r) puts the stored value on screen.
  function send(method,args,f,el,done,again){
    var typed=el?el.value:'',page=P;BUSY++;if(el)el.disabled=true;problem(el,'');
    // Leaving the page saves the box you were in, so the answer can arrive on another contact's page:
    // then it must touch nothing here (P is that other contact), only say what happened.
    var left=function(){return P!==page||location.hash!==HASH;};
    var end=function(){if(P===page)BUSY=Math.max(0,BUSY-1);if(el)el.disabled=false;};
    runF(method,args,function(r){
      end();
      if(left()){if(r&&r.ok)saved(f,r);else _toast(LABEL[f]+' was not saved. '+((r&&r.message)||''),true);return;}
      if(r&&r.needs_confirm){
        if(el)el.value=el.dataset.was;   // back to what is stored, unless they say yes
        _confirm(r.message,function(){if(el)el.value=typed;again();});
        return;
      }
      if(!r||!r.ok){problem(el,'Not saved. Try again, or press Esc to undo.');return;}
      done(r);saved(f,r);if(REFETCH[f])STALE=true;setTimeout(refetch,0);
    },function(e){
      end();if(!el||left())return;
      if(el.tagName==='SELECT'){el.value=el.dataset.was;return;}
      // The words stay in the box: a refused or failed save must not lose what was typed.
      problem(el,'Not saved: '+((e&&e.message)||'something went wrong')+(/[.!?]$/.test((e&&e.message)||'')?'':'.')+' Esc puts the old value back.');
    });
  }
  function put(f,value,el,confirmed,done){
    send('setContactField',[CID,f,value,!!confirmed],f,el,function(r){
      var c=P.contact;
      if(f!=='institution'&&f!=='account')c[f]=r.value;
      if(done)done(r);
      else if(el){el.dataset.was=f==='institution'?value.trim():r.value;el.value=el.dataset.was;}
      var x=$('ctx-'+f);if(x&&f==='linkedin')x.innerHTML=beside(f);
      if(f==='job_title')$('ctMeta').innerHTML=meta();
      if(f==='institution'&&r.created&&CHOICES)CHOICES.institutions.push(r.created);
    },function(){put(f,value,el,true,done);});
  }
  function putAccounts(names,el){
    var had=P.accounts||[];
    put('account',names.join(', '),el,false,function(r){
      P.accounts=s(r.value).split(',').map(function(n){return n.trim();}).filter(Boolean).map(function(n){
        return had.filter(function(a){return a.name===n;})[0]||{name:n,id:'',fresh:true};});
      $('ctAcct').innerHTML=accountBox();$('ctMeta').innerHTML=meta();
    });
  }
  function commit(el){
    if(el.value===el.dataset.was){problem(el,'');return;}
    if(el.tagName!=='SELECT'&&el.value.trim()===el.dataset.was.trim()){el.value=el.dataset.was;problem(el,'');return;}
    if(el.hasAttribute('data-geo')){if(!el.value.trim())pick(el,'','');return;}   // a typed place counts only once picked
    if(el.hasAttribute('data-acct')){putAccounts((P.accounts||[]).map(function(a){return a.name;}).concat(el.value.trim()),el);return;}
    if(el.hasAttribute('data-phone')){savePhone(el);return;}
    if(el.dataset.f==='full_name'){put('full_name',el.value,el,false,function(r){el.dataset.was=el.value=r.value;endName(el);if(window._pageTitle)_pageTitle('contact',r.value);});return;}
    put(el.dataset.f,el.value,el);
  }

  // The name is a heading until it is clicked.
  function startName(span){
    var i=document.createElement('input');i.className='ct-in';i.style.cssText='font:inherit;padding:2px 8px;max-width:100%';
    i.size=Math.min(40,Math.max(12,span.textContent.length+2));i.id='ct-full_name';i.dataset.f='full_name';i.setAttribute('aria-label','Name');
    i.value=i.dataset.was=(P.contact||{}).full_name||'';span.replaceWith(i);i.focus();i.select();
  }
  function endName(i){if(!i.isConnected)return;problem(i,'');var t=document.createElement('template');t.innerHTML=nameSpan(i.dataset.was);i.replaceWith(t.content.firstChild);}

  // Location: search the gazetteer as you type, and pick.
  var geoT=null,geoN=0;
  function geoMenu(el){return el.parentNode.querySelector('.ct-menu');}
  function geoSearch(el){
    var q=el.value.trim(),m=geoMenu(el),n=++geoN;clearTimeout(geoT);
    if(q.length<2){m.hidden=true;return;}
    geoT=setTimeout(function(){run('searchLocations',[q],function(d){
      if(n!==geoN||document.activeElement!==el)return;
      var rs=(d&&d.results)||[];m.innerHTML=rs.map(function(o){return '<div data-v="'+aesc(o.value)+'">'+esc(o.label)+'</div>';}).join('')||'<div class="ct-none" style="cursor:default">No such place. Use Location note.</div>';m.hidden=false;
    });},200);
  }
  function pick(el,id,label){geoMenu(el).hidden=true;el.value=label;put('geoname_id',id,el,false,function(r){el.dataset.was=el.value=P.contact.location=r.shown||'';});}

  // Phone: its own table and RPCs, admins only.
  function calls(v){return s(v).split(',').map(function(n){n=n.trim();return n?'<a href="tel:'+aesc(n.replace(/[^+0-9]/g,''))+'">Call'+(v.indexOf(',')>0?' '+esc(n):'')+'</a>':'';}).filter(Boolean).join(' · ');}
  function phoneShow(el,v){el.value=el.dataset.was=v;el.placeholder='not set';el.disabled=false;var x=$('ctx-phone');if(x)x.innerHTML=calls(v);}
  function loadPhone(){
    if(!(window.ME&&ME.can_admin))return;
    var cid=CID;run('getContactPhone',[cid],function(r){var el=$('ct-phone');if(el&&cid===CID)phoneShow(el,(r&&r.phone)||'');});
  }
  function savePhone(el){
    var bad=el.value.split(/[,;\/]/).map(function(x){return x.trim();}).filter(function(x){var d=x.replace(/\D/g,'').length;return x&&(d<7||d>15);});
    if(bad.length){problem(el,'Not saved: a phone number has 7 to 15 digits. Separate several with commas. Esc puts the old value back.');return;}
    send('setContactPhone',[CID,el.value],'phone',el,function(r){phoneShow(el,(r&&r.phone)||'');});
  }

  // The names Account and Institution suggest: fetched once, when either box is first opened.
  function fillChoices(){
    if(!CHOICES)return;
    var o=function(xs){return xs.map(function(n){return '<option value="'+aesc(n)+'">';}).join('');};
    if($('ctAccts'))$('ctAccts').innerHTML=o(CHOICES.accounts);
    if($('ctInsts'))$('ctInsts').innerHTML=o(CHOICES.institutions);
  }
  var asking=false;
  function choices(){if(CHOICES||asking)return;asking=true;runF('getContactChoices',[],function(r){asking=false;CHOICES=r;fillChoices();},function(){asking=false;});}

  var ACT={
    name:function(b){startName(b);},
    outreach:function(){var c=P.contact;_contactToProspect(c.contact_id,c.full_name||'',c.organisation||'');},
    own:function(){_ownAccount(CID);},
    merge:function(){mergeContactInto(CID,P.contact.full_name||'');},
    archive:function(){
      var on=!_arch(P.contact.archived),n=P.contact.full_name||'this contact';
      _confirm(on?'Archive '+n+'? The contact leaves the normal lists. Nothing is deleted, and you can unarchive it from this page.'
                 :'Unarchive '+n+'? The contact returns to the normal lists.',function(){
        run('setArchived',['Contacts',CID,on],function(r){
          if(!r||!r.ok){_toast('That did not save. Try again.',true);return;}
          _toast(on?'Archived':'Unarchived');_routeKeep();});
      });
    },
    partner:function(){
      var c=P.contact;
      _cpDialog({title:'Partner',hint:'Search their partner: name / company / email…',exclude:CID,create:true,unlink:!!(c.partner_id||c.partner),
        pick:function(v){put('partner_id',v,null,false,function(){});}});
    },
    'acct-off':function(b){
      var xs=P.accounts||[],i=+b.dataset.i,n=(xs[i]||{}).name;if(!n)return;
      _confirm('Take '+((P.contact||{}).full_name||'this contact')+' off '+n+'?',function(){
        putAccounts((P.accounts||[]).map(function(a){return a.name;}).filter(function(x){return x!==n;}),null);});
    },
    more:function(b){MORE[CID]=!MORE[CID];$('ctMore').hidden=!MORE[CID];b.innerHTML=moreLabel(+b.dataset.n,b.dataset.names);}
  };
  function wire(root){
    root.addEventListener('click',function(e){
      var g=e.target.closest('[data-go]'),a=e.target.closest('[data-act]');
      if(g){var k=g.dataset.go.indexOf('/');go(g.dataset.go.slice(0,k),g.dataset.go.slice(k+1));}
      else if(a)ACT[a.dataset.act](a);
    });
    root.addEventListener('change',function(e){if(e.target.hasAttribute('data-was'))commit(e.target);});
    root.addEventListener('input',function(e){
      var t=e.target;
      if(t.hasAttribute('data-geo'))geoSearch(t);
      // A name picked from the browser's own suggestion list is a choice made: save it now.
      else if(t.hasAttribute('list')&&t.hasAttribute('data-was')&&(!e.inputType||e.inputType==='insertReplacementText'))t.blur();
    });
    root.addEventListener('focusin',function(e){if(e.target.hasAttribute&&e.target.hasAttribute('list')&&e.target.hasAttribute('data-was'))choices();});
    root.addEventListener('focusout',function(e){
      var t=e.target;
      setTimeout(function(){
        if(t.hasAttribute('data-geo')&&!t.disabled){geoMenu(t).hidden=true;if(t.value.trim()&&t.value!==t.dataset.was)t.value=t.dataset.was;}
        if(t.dataset.f==='full_name'&&!t.disabled&&t.value===t.dataset.was)endName(t);
        refetch();
      },0);
    });
    root.addEventListener('keydown',function(e){
      var t=e.target;
      if(t.id==='ctName'&&(e.key==='Enter'||e.key===' ')){e.preventDefault();startName(t);return;}
      if(!t.hasAttribute('data-was'))return;
      if(e.key==='Escape'){t.value=t.dataset.was;problem(t,'');t.blur();}
      else if(e.key==='Enter'&&(t.tagName==='INPUT'||e.metaKey||e.ctrlKey)){
        e.preventDefault();
        var first=t.hasAttribute('data-geo')&&!geoMenu(t).hidden&&geoMenu(t).querySelector('[data-v]');
        if(first)pick(t,first.dataset.v,first.textContent);else t.blur();
      }
    });
    root.addEventListener('pointerdown',function(e){
      var o=e.target.closest('.ct-menu [data-v]');if(!o)return;
      e.preventDefault();var el=o.closest('.ct-menu').previousElementSibling;pick(el,o.dataset.v,o.textContent);
    });
  }
})();
