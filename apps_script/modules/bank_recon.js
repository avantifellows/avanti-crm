// Bank Recon. The page is organised around the WORK, not the tables: four cards — No donor yet,
// Don't add up, On its way, Receipts to send — sit at the top of EVERY view and are the main way
// round; each opens its worklist. The three tables are records you look things up in:
//   Bank credits      one row per Chase credit (+ money on its way), the gifts it holds underneath
//   All transactions  one row per gift: tag donors, see which deposit each landed in
//   Receipts          every AF USA gift that needs a receipt / acknowledgement: send, bulk send,
//                     and verify against sent mail that receipts really went out (receipt_queue.py)
// One word per idea on every view (_RECON_WORDS), each with a hover tip in place of the old
// per-view "What the statuses mean" paragraphs, which said the same things three different ways.
// Receipt controls live ONLY in the Receipts view. They used to sit in the last column of both
// wide tables (Transactions 1,845px; inside each expanded deposit), so sending one meant
// scrolling sideways, and in 2026 only 2 of 88 donor gifts were marked sent from the CRM.
// Lives here because Preview.html may only shrink; it still holds the shared pieces this calls
// (_statusSelect, _editTagBtn, _tagPill, _receiptAction, _sendReceipt, _refreshBank, …).

var CUR_RECON_DEPOSIT_STATUS='needs', CUR_RECON_DEPOSIT_Q='', CUR_RECON_HIGHLIGHT='';
var CUR_RECON_LIMIT=50, RECON_PAGE=50;
var CUR_RQ_TAB='ready', CUR_RQ_SINCE=(new Date().getFullYear())+'-01-01';

function _reconSetView(v){CUR_RECON_VIEW=v;CUR_RECON_LIMIT=RECON_PAGE;renderBankRecon();}
// A card or record link: open a view on a given filter (deposit status / receipts tab).
function _reconGo(view,key){
  CUR_RECON_VIEW=view;CUR_RECON_LIMIT=RECON_PAGE;
  if(view==='deposit'){CUR_RECON_DEPOSIT_STATUS=key||'needs';CUR_RECON_DEPOSIT_Q='';}
  if(view==='receipts')CUR_RQ_TAB=key||'ready';
  if(view==='txn'){CUR_RECON_STATUS=key||'All';CUR_RECON_PLAT='All';}
  renderBankRecon();
}
// AF India has no bank feed, so its Bank credits view is always empty: open its gifts instead.
function _reconSetEnt(e){CUR_RECON_ENT=e;CUR_RECON_PLAT='All';CUR_RECON_STATUS='All';CUR_RECON_LIMIT=RECON_PAGE;
  if(e!=='AF USA')CUR_RECON_VIEW='txn';renderBankRecon();}
function _reconSetPlat(p){CUR_RECON_PLAT=p;CUR_RECON_STATUS='All';CUR_RECON_LIMIT=RECON_PAGE;renderBankRecon();}
function _reconSetStatus(s){CUR_RECON_STATUS=s;CUR_RECON_LIMIT=RECON_PAGE;renderBankRecon();}
function _reconSetDepStatus(s){CUR_RECON_DEPOSIT_STATUS=s;CUR_RECON_LIMIT=RECON_PAGE;renderBankDeposits();}
function _reconSetDepSearch(){CUR_RECON_DEPOSIT_Q=document.getElementById('bdSearch').value.trim().toLowerCase();CUR_RECON_LIMIT=RECON_PAGE;renderBankDeposits();}
function _reconMore(){CUR_RECON_LIMIT+=RECON_PAGE;renderBankRecon();}
// Jump from Transactions → Bank deposits: show every deposit, expand + scroll to this one.
function _jumpToDeposit(bdId){
  CUR_RECON_VIEW='deposit';CUR_RECON_DEPOSIT_STATUS='All';CUR_RECON_DEPOSIT_Q='';
  CUR_RECON_HIGHLIGHT=bdId;renderBankRecon();
}
function _recT(i){var b=document.getElementById('rB_'+i),a=document.getElementById('rA_'+i);if(!b)return;
  if(b.hasAttribute('hidden')){b.removeAttribute('hidden');if(a)a.textContent='▾';}else{b.setAttribute('hidden','');if(a)a.textContent='▸';}}

function renderBankRecon(force){
  if(force){window._reconCache=null;window._depCache=null;window._rqCache=null;}  // mutation → drop caches
  if(CUR_RECON_VIEW==='receipts'&&CUR_RECON_ENT!=='AF USA')CUR_RECON_VIEW='deposit';
  if(CUR_RECON_VIEW==='receipts'){renderReceiptQueue(force);return;}
  if(CUR_RECON_VIEW==='deposit'){renderBankDeposits(force);return;}
  // Cache the (heavy) payload per entity so search / tab / status / sort filter client-side.
  if(window._reconCache&&window._reconCache.ent===CUR_RECON_ENT&&!force){_reconDraw(window._reconCache.data);return;}
  busy();run('getBankRecon',[CUR_RECON_ENT],function(d){
    window._reconCache={ent:CUR_RECON_ENT,data:d||{}};
    _reconDraw(d||{});
  });
}

// ---- shared pieces ---------------------------------------------------------------------
function _reconSeg(items,cur,fn){
  return '<div class="flex gap-0.5 bg-white border border-zinc-200 rounded-lg p-0.5">'+items.map(function(v){
    var on=v.k===cur;
    return '<button onclick="'+fn+'(\''+esc(v.k)+'\')" class="px-3 py-1.5 text-sm font-medium rounded-md '+(on?'bg-teal-700 text-white':'text-zinc-600 hover:bg-zinc-100')+'">'+esc(v.l)+'</button>';
  }).join('')+'</div>';
}
// ---- one vocabulary --------------------------------------------------------------------------
// [label, hover tip] for every status on every view. Deposits and transactions share most words;
// 'txn_partial' differs because a half-matched GIFT isn't the same thing as a payout that doesn't
// add up.
var _RECON_WORDS={
  untagged:['No donor yet','No donor tagged yet → + Tag account'],
  needs_platform_entry:['Gifts missing','A platform payout (Benevity, Fidelity…) with no gifts under it yet → import the platform\'s file, or tag it. Fidelity\'s gifts come in by themselves from its emailed grant report, usually within a day.'],
  partial:['Doesn\'t add up','A platform payout whose gifts don\'t add up to the deposit (more than 5% apart)'],
  txn_partial:['Half matched','Donor known but not linked to its bank deposit yet, or the other way round'],
  pending:['On its way','Not in the bank yet: a cheque scanned before it was deposited, or a bank transfer still clearing. Counted, and receipted, once it lands.'],
  reconciled:['Matched','A platform payout whose gifts add up to the deposit'],
  tagged:['Matched','Donor known and, for a platform gift, linked to its bank deposit'],
  direct_credit:['Direct gift','A wire, cheque or Zelle from a named donor: the credit is the gift'],
  non_donation:['Not a gift','A transfer, refund or revenue, listed so every credit is accounted for'],
  money_out:['Money out','A payment out of the bank (payroll, fees, transfers out)'],
  india:['AF India','AF India money: there is no India bank statement to match it against'],
  pre_chase:['Before bank records','Dated before the bank statements we hold, so nothing to match it to'],
  needs_tag:['No donor yet','Credits with no donor: untagged credits, and platform payouts with no gifts under them yet'],
  needs:['Needs you','No donor yet, doesn\'t add up, or on its way']
};
function _statusLabel(s){return (_RECON_WORDS[s]||[s])[0];}
function _statusPillClass(s){
  if(s==='tagged'||s==='reconciled'||s==='direct_credit')return 'pillok';
  if(s==='partial'||s==='txn_partial'||s==='pending')return 'pillwarn';
  if(s==='india'||s==='pre_chase'||s==='non_donation'||s==='money_out')return 'bg-zinc-100 text-zinc-700';
  return 'pillerr';   // untagged / needs_platform_entry
}
function _statusPill(s){
  return '<span class="inline-flex items-center text-xs px-2 py-0.5 rounded-full font-medium whitespace-nowrap '+_statusPillClass(s)+'" title="'+esc((_RECON_WORDS[s]||['',''])[1])+'">'+esc(_statusLabel(s))+'</span>';
}

// ---- shared pieces ---------------------------------------------------------------------
function _reconSeg(items,cur,fn){
  return '<div class="flex gap-0.5 bg-white border border-zinc-200 rounded-lg p-0.5">'+items.map(function(v){
    var on=v.k===cur;
    return '<button onclick="'+fn+'(\''+esc(v.k)+'\')" '+(v.tip?'title="'+esc(v.tip)+'" ':'')+'class="px-3 py-1.5 text-sm font-medium rounded-md '+(on?'bg-teal-700 text-white':'text-zinc-600 hover:bg-zinc-100')+'">'+esc(v.l)+'</button>';
  }).join('')+'</div>';
}
// The same top on every view: title · entity | Pull latest ▾, then the four work cards, then the
// record links. The cards used to live on Bank deposits only, so leaving it lost the to-do list.
function _reconHeader(){
  var usa=CUR_RECON_ENT==='AF USA', admin=!!(window.ME&&ME.can_admin);
  var item=function(fn,label,tip){return '<button onclick="this.closest(\'details\').open=false;'+fn+'()" title="'+esc(tip)+'" class="block w-full text-left px-3 py-2 rounded-md text-sm hover:bg-zinc-100">'+esc(label)+'</button>';};
  var menu=(admin?item('_refreshBank','Bank, Stripe, Razorpay & Chariot','Pull the latest Chase credits, Stripe gifts (incl. bank transfers on their way), Razorpay payments and Chariot DAF gifts, then match them. Also runs every six hours.'):'')+
    (admin&&usa?item('_enrichChecks','Cheque scans','Read the Virtual Office cheque scans and match them to gifts. Also runs twice a day.'):'')+
    (admin?item('_mailSearches','Search email…','Look in mailboxes for receipts, cheques, Fidelity reports and grant documents. Runs only when you press it.'):'')+
    item('_openImportModal','Import a file…','Upload a platform or bank file (Benevity, Fidelity, a Chase statement…)');
  var pull='<details class="relative"><summary class="list-none cursor-pointer px-3 py-2 rounded-lg bg-teal-700 text-white text-sm hover:bg-teal-800">⟳ Pull latest ▾</summary>'+
    '<div class="absolute right-0 mt-1 z-30 w-60 bg-white border border-zinc-200 rounded-lg shadow-lg p-1">'+menu+'</div></details>';
  var h='<div class="mb-4 flex flex-wrap items-center justify-between gap-3">'+
    '<div class="flex flex-wrap items-center gap-3"><h1 class="text-xl font-semibold">Bank Recon</h1>'+
      _reconSeg([{k:'AF USA',l:'AF USA'},{k:'AF India',l:'AF India'}],CUR_RECON_ENT,'_reconSetEnt')+'</div>'+pull+'</div>';
  if(window.ME&&ME.fc_needs_reconsent&&usa)
    h+='<div class="mb-4 rounded-lg bg-red-50 border border-red-200 px-4 py-3 text-sm text-red-700">⚠ The AF USA bank feed has disconnected — new Chase deposits aren\'t syncing automatically. <a href="/admin/stripe-fc" class="underline font-semibold">Reconnect it</a>.</div>';
  return h+_reconCards();
}
// The four jobs. Counts fill in after the view draws (_reconFillCards), from whichever data is
// already cached, so a card never blocks the page.
function _reconCards(){
  var usa=CUR_RECON_ENT==='AF USA';
  var on=function(view,key){return CUR_RECON_VIEW===view&&(view==='receipts'?CUR_RQ_TAB===key:view==='txn'?CUR_RECON_STATUS===key:CUR_RECON_DEPOSIT_STATUS===key);};
  var card=function(id,word,tone,view,key){
    var T={rose:['border-rose-200','text-rose-700','ring-rose-300'],amber:['border-amber-200','text-amber-700','ring-amber-300'],teal:['border-teal-200','text-teal-700','ring-teal-400'],zinc:['border-zinc-200','text-zinc-800','ring-zinc-400']}[tone];
    var w=_RECON_WORDS[word]||[word,''];
    // The records boxes (zinc) carry a second line: the money total (id+'$').
    return '<button onclick="_reconGo(\''+view+'\',\''+key+'\')" title="'+esc(w[1])+'" class="text-left bg-white border '+T[0]+' rounded-xl px-3 py-2 hover:shadow-sm'+(on(view,key)?' ring-2 '+T[2]:'')+'">'+
      '<div id="'+id+'" class="text-xl font-bold '+T[1]+'">…</div><div class="text-sm text-zinc-700 whitespace-nowrap">'+esc(w[0])+'</div>'+
      (tone==='zinc'?'<div id="'+id+'$" class="text-xs text-zinc-500 num whitespace-nowrap"></div>':'')+'</button>';
  };
  _RECON_WORDS.receipts=['Receipts to send','Gifts whose receipt or acknowledgement hasn\'t been emailed yet'];
  _RECON_WORDS.all_credits=['Bank credits','Every credit into the AF USA bank account, with the gifts under each platform payout'];
  _RECON_WORDS.all_txn=['All transactions','Every gift and bank movement for this entity: look one up, change its status, or mark it Not a gift'];
  _RECON_WORDS.rq_sent=['Receipts sent','Receipts emailed in the period picked on the Receipts view (this year unless changed)'];
  return '<div class="mb-4 grid gap-3" style="grid-template-columns:repeat(auto-fit,minmax(125px,1fr))">'+
    // AF India: the only work is gifts with no donor (an 80G receipt in a name we can't place).
    (usa?card('rcN_tag','needs_tag','rose','deposit','needs_tag')+
         card('rcN_partial','partial','amber','deposit','partial')+
         card('rcN_pending','pending','amber','deposit','pending')
        :card('rcN_tag','untagged','rose','txn','untagged'))+
    (usa&&_canEdit()?card('rqCardN','receipts','teal','receipts','ready'):'')+
    // The records: every bank credit, every transaction, and what has gone out (4 Dec
    // 2026: boxes, not links). AF India has no bank feed, so no Bank credits box there.
    (usa?card('rcN_dep','all_credits','zinc','deposit','All'):'')+
    card('rcN_txn','all_txn','zinc','txn','All')+
    (usa&&_canEdit()?card('rqSentN','rq_sent','zinc','receipts','sent'):'')+'</div>';
}
// Fill the card counts: deposit counts from getReconciliation (cached; fetched once in the
// background on the other views), receipts from listReceiptQueue.
var _DEP_NEEDS={untagged:1,needs_platform_entry:1,pending:1,partial:1};
function _reconCountsOf(d){
  var c={tag:0,partial:0,pending:0,all:0,sum:0};
  ((d&&d.rows)||[]).forEach(function(r){
    if(((r.deposit||{}).entity||'AF USA')!==CUR_RECON_ENT)return;
    c.all++;c.sum+=(+(r.deposit||{}).amount||0);   // the Bank credits box: same rows as its All pill
    if(r.status==='untagged'||r.status==='needs_platform_entry')c.tag++;
    else if(r.status==='partial')c.partial++;
    else if(r.status==='pending')c.pending++;
  });
  return c;
}
function _reconFillCards(){
  // getBankRecon fills the All transactions box (and AF India's No donor yet box).
  var putT=function(d){var pl=(d&&d.platforms)||[], n=0, sum=0, cur='';
    pl.forEach(function(p){(p.transactions||[]).forEach(function(t){n++;sum+=(+t.amount||0);cur=cur||t.currency;});});
    var e=document.getElementById('rcN_txn'),m=document.getElementById('rcN_txn$');
    if(e)e.textContent=n;if(m)m.textContent=money(sum,cur||(CUR_RECON_ENT==='AF USA'?'USD':'INR'))+' total';
    var u=document.getElementById('rcN_tag');
    if(u&&CUR_RECON_ENT!=='AF USA')u.textContent=pl.reduce(function(k,p){return k+(p.untagged||0);},0);};
  var c=window._reconCache;
  if(c&&c.ent===CUR_RECON_ENT)putT(c.data);
  else{var ent=CUR_RECON_ENT;run('getBankRecon',[ent],function(d){if(d&&!d.error){window._reconCache={ent:ent,data:d};if(ent===CUR_RECON_ENT)putT(d);}});}
  if(CUR_RECON_ENT!=='AF USA')return;
  var put=function(d){var c=_reconCountsOf(d);
    [['rcN_tag',c.tag],['rcN_partial',c.partial],['rcN_pending',c.pending],['rcN_dep',c.all]].forEach(function(x){var e=document.getElementById(x[0]);if(e)e.textContent=x[1];});
    var m=document.getElementById('rcN_dep$');if(m)m.textContent=money(c.sum,'USD')+' total';};
  if(window._depCache)put(window._depCache);
  else run('getReconciliation',[],function(d){if(d&&!d.error){window._depCache=d;put(d);}});
  _rqCardCount();
}
function _reconMoreBar(shown,total,noun){
  if(total<=shown)return '';
  return '<div class="flex items-center justify-between px-4 py-3 border-t border-zinc-100 text-sm text-zinc-500"><span>Showing '+shown+' of '+total+' '+noun+'</span>'+
    '<button onclick="_reconMore()" class="px-3 py-1.5 rounded-lg border border-zinc-300 bg-white text-sm text-zinc-700 hover:bg-zinc-50">Show more</button></div>';
}
function _reconCard(n,label,tone,onclick){
  var T={rose:['border-rose-200','text-rose-700'],amber:['border-amber-200','text-amber-700'],teal:['border-teal-200','text-teal-700']}[tone];
  return '<button onclick="'+onclick+'" class="text-left bg-white border '+T[0]+' rounded-xl px-3 py-2 hover:shadow-sm">'+
    '<div class="text-2xl font-bold '+T[1]+'">'+n+'</div><div class="text-sm text-zinc-700">'+esc(label)+'</div></button>';
}
function _reconPill(key,label,n,cur,fn){
  var on=key===cur;
  return '<button onclick="'+fn+'(\''+key+'\')" class="px-3 py-1 rounded-full text-xs font-medium border '+(on?'bg-teal-50 text-teal-800 border-teal-600':'bg-white text-zinc-700 border-zinc-200 hover:bg-zinc-50')+'">'+esc(label)+' · '+n+'</button>';
}

// ---- Bank deposits ----------------------------------------------------------------------
function renderBankDeposits(force){
  if(window._depCache&&!force){_depDraw(window._depCache);return;}
  busy();run('getReconciliation',[],function(d){window._depCache=d||{};_depDraw(d||{});});
}
function _depMatch(r,st){
  if(st==='All')return true;
  if(st==='needs')return !!_DEP_NEEDS[r.status];
  if(st==='needs_tag')return r.status==='untagged'||r.status==='needs_platform_entry';
  return r.status===st;
}
function _depDraw(d){
  if(document.activeElement&&document.activeElement.id==='bdSearch')setTimeout(function(){var s=document.getElementById('bdSearch');if(s){s.focus();try{s.setSelectionRange(s.value.length,s.value.length);}catch(e){}}},0);
  d=d||{};
  var allEnt=(d.rows||[]).filter(function(r){return ((r.deposit||{}).entity||'AF USA')===CUR_RECON_ENT;});
  var counts={};allEnt.forEach(function(r){counts[r.status]=(counts[r.status]||0)+1;});
  var nNeeds=allEnt.filter(function(r){return _DEP_NEEDS[r.status];}).length;
  var nTag=(counts.untagged||0)+(counts.needs_platform_entry||0);
  var rows=allEnt.filter(function(r){return _depMatch(r,CUR_RECON_DEPOSIT_STATUS);});
  if(CUR_RECON_DEPOSIT_Q){
    rows=rows.filter(function(r){
      var dep=r.deposit||{};
      var hay=(dep.bank_ref||'')+' '+(dep.donor_name||'')+' '+(dep.account_name||'')+' '+(dep.amount||'');
      (r.children||[]).forEach(function(c){hay+=' '+(c.donor_name||'')+' '+(c.account_name||'')+' '+(c.legal_entity||'');});
      return hay.toLowerCase().indexOf(CUR_RECON_DEPOSIT_Q)>=0;
    });
  }
  var h=_reconHeader();
  var stOpts=[{value:'needs',label:'Needs you · '+nNeeds},{value:'All',label:'All · '+allEnt.length}].concat(
    ['needs_tag','pending','partial','reconciled','direct_credit','non_donation'].map(function(k){
      var n=k==='needs_tag'?nTag:(counts[k]||0);return {value:k,label:_statusLabel(k)+' · '+n};}));
  var bdSearch='<input id="bdSearch" type="text" placeholder="Search donor, bank reference or amount…" value="'+esc(CUR_RECON_DEPOSIT_Q||'')+'" oninput="clearTimeout(window._bdSrcT);window._bdSrcT=setTimeout(_reconSetDepSearch,200)" class="flex-1 min-w-[220px] max-w-md px-3 py-2 rounded-lg border border-zinc-200 text-sm">';
  var bdPop=tbPopover('bd', tbField('Status', tbSelect('depStatusSel',stOpts,CUR_RECON_DEPOSIT_STATUS,"_reconSetDepStatus(document.getElementById('depStatusSel').value)")), '');
  var pills='<span class="flex items-center gap-1 ml-1">'+_reconPill('needs','Needs you',nNeeds,CUR_RECON_DEPOSIT_STATUS,'_reconSetDepStatus')+_reconPill('All','All',allEnt.length,CUR_RECON_DEPOSIT_STATUS,'_reconSetDepStatus')+'</span>';
  var custom=CUR_RECON_DEPOSIT_STATUS!=='needs'&&CUR_RECON_DEPOSIT_STATUS!=='All';
  var bdChips=custom?tbChips([{label:'Status · '+_statusLabel(CUR_RECON_DEPOSIT_STATUS),onClear:"_reconSetDepStatus('needs')"}],''):'';
  h+=tbHeader({search:bdSearch, filters:tbFiltersBtn('bd',custom?1:0)+bdPop, pills:pills, csv:{table:'bdTbl',name:'bank deposits'}, chips:bdChips});
  if(!rows.length){
    h+='<div class="card ring-soft p-10 text-center text-zinc-400">'+
       (CUR_RECON_ENT==='AF India'?'No India bank-statement reconciliation yet — Razorpay India donations come in directly.'
        :(CUR_RECON_DEPOSIT_STATUS==='needs'?'Nothing needs you right now. <button onclick="_reconSetDepStatus(\'All\')" class="text-teal-700 underline">Show all bank credits</button>':'No bank credits for this filter.'))+'</div>';
    setView(h);_reconFillCards();return;
  }
  if(!window._sortState.bd) window._sortState.bd={sortKey:'_date',sortDir:'desc'};
  rows=rows.map(function(r){var dep=r.deposit||{};return Object.assign({_date:dep.date||'',_amt:+(dep.amount||0),_status:r.status||''}, r);});
  rows=_sortArr(rows, window._sortState.bd);
  // A jump from Transactions must land on its row even if it is past the first page.
  if(CUR_RECON_HIGHLIGHT){
    var at=-1;rows.forEach(function(r,i){if((r.deposit||{}).donation_id===CUR_RECON_HIGHLIGHT)at=i;});
    if(at>=CUR_RECON_LIMIT)CUR_RECON_LIMIT=Math.ceil((at+1)/RECON_PAGE)*RECON_PAGE;
  }
  var page=rows.slice(0,CUR_RECON_LIMIT);
  h+='<div class="card ring-soft overflow-x-auto scroll-thin"><table id="bdTbl" class="modern"><thead><tr><th style="width:24px"></th><th data-sk="_date">Date</th><th>Donor</th><th class="text-right" data-sk="_amt">Amount</th><th data-sk="_status">Status</th></tr></thead><tbody>';
  page.forEach(function(r,idx){
    var dep=r.deposit, ref=esc(dep.bank_ref||dep.donor_name||'').replace(/\x27/g,"\\\x27");
    var tagBtn='<button onclick="event.stopPropagation();_openTagModal(\''+dep.donation_id+'\', \''+ref+'\', '+(dep.amount||0)+', \''+esc(String(dep.date||'').slice(0,10))+'\')" class="ml-1 px-2 py-0.5 rounded bg-teal-700 text-white text-xs hover:bg-teal-800">+ Tag account</button>';
    var who='<span class="text-zinc-400">—</span>';
    if(dep.account_id){
      who='<a class="font-medium text-teal-700 hover:underline cursor-pointer" onclick="event.stopPropagation();go(\'donor\',\''+dep.account_id+'\')">'+esc(dep.account_name||dep.account_id)+'</a>'+_editTagBtn(dep.donation_id,(dep.bank_ref||dep.donor_name||''),dep.amount,dep.date,dep.account_id,dep.account_name,dep.tag_type);
    } else if(r.status==='pending'&&dep.bank_pending){
      who='<span class="text-zinc-600" title="Chase shows this credit as pending. It comes into the CRM, ready to tag, on the first pull after it posts.">Pending at Chase · posts in a day or two</span>';
    } else if(r.status==='pending'){
      who=tagBtn;
    } else if(r.status==='untagged'||r.status==='direct_credit'||r.status==='needs_platform_entry'||r.status==='non_donation'){
      who=_statusSelect(dep.donation_id,dep.tag_type,(dep.bank_ref||dep.donor_name||''),dep.amount,dep.date)+tagBtn+(window._donorHintChip?_donorHintChip(dep):'');
    } else if(r.children&&r.children.length){
      var nm=[];r.children.forEach(function(c){var n=c.account_name||c.donor_name||'';if(n&&nm.indexOf(n)<0)nm.push(n);});
      who='<span class="font-medium">'+esc(nm.slice(0,2).join(', ')||'—')+'</span>'+(nm.length>2?' <span class="text-zinc-400">+'+(nm.length-2)+'</span>':'');
    }
    var sub=esc(dep.bank_ref||dep.donor_name||'')+_provBadge(dep.source)+(r.child_count?(' · '+r.child_count+' gift'+(r.child_count>1?'s':'')):'');
    h+='<tr class="click" id="rR_'+idx+'" data-bdid="'+esc(dep.donation_id||'')+'" onclick="_recT('+idx+')">'+
       '<td><span id="rA_'+idx+'" class="text-zinc-400">▸</span></td>'+
       '<td class="num text-zinc-500 whitespace-nowrap">'+esc(String(dep.date||'').slice(0,10))+'</td>'+
       '<td><div>'+who+'</div><div class="text-xs text-zinc-500 mt-0.5">'+sub+'</div></td>'+
       '<td class="text-right num whitespace-nowrap">'+esc(money(dep.amount,dep.currency))+'</td>'+
       '<td>'+_statusPill(r.status)+'</td></tr>';
    h+='<tr id="rB_'+idx+'" hidden><td></td><td colspan="4" style="background:#fafaf7;padding:.6rem .8rem;">'+_depDetail(r)+'</td></tr>';
  });
  h+='</tbody></table>'+_reconMoreBar(page.length,rows.length,'bank credits')+'</div>';
  setView(h);
  _wireSort('bdTbl', renderBankDeposits, window._sortState.bd);
  _reconFillCards();
  if(CUR_RECON_HIGHLIGHT){
    var target=CUR_RECON_HIGHLIGHT;CUR_RECON_HIGHLIGHT='';
    setTimeout(function(){
      var tr=document.querySelector('tr[data-bdid="'+target.replace(/"/g,'')+'"]');
      if(!tr)return;
      _recT(tr.id.replace('rR_',''));
      tr.scrollIntoView({behavior:'smooth',block:'center'});
      tr.classList.add('bg-amber-50');setTimeout(function(){tr.classList.remove('bg-amber-50');},2500);
    },50);
  }
}
// The expanded deposit: how it adds up, then the gifts in it (no receipt controls: Receipts view).
function _depDetail(r){
  var dep=r.deposit, cur=dep.currency;
  var kids=(r.children||[]).slice();
  if(!kids.length&&r.status==='direct_credit'){
    kids.push({date:dep.date,donor_name:dep.donor_name||dep.bank_ref||'',account_id:dep.account_id,
      account_name:dep.account_name||dep.bank_ref||'',legal_entity:dep.legal_entity||'',owner:dep.owner,
      tag_type:dep.tag_type||'Direct',donation_id:dep.donation_id,amount:dep.amount,currency:cur||'USD'});
  }
  var s='';
  if(r.child_count)s+='<div class="flex flex-wrap justify-between gap-2 text-xs text-zinc-500 pb-2"><span>'+r.child_count+' gift'+(r.child_count>1?'s':'')+' · sum '+esc(money(r.child_sum,cur))+'</span><span>Δ '+esc(money(r.delta,cur))+'</span></div>';
  if(!kids.length){
    return s+'<div class="text-sm text-zinc-500 py-1">'+
      (r.status==='needs_platform_entry'?'No gifts under this payout yet. Upload the platform\'s file, or use + Tag account. (Fidelity\'s gifts arrive by themselves from its emailed grant report.)'
       :(r.status==='pending'&&(r.deposit||{}).bank_pending)?'Chase shows this credit as pending: it is reaching the account but hasn\'t posted. The bank feed imports it, ready to tag, on the first pull after it posts.'
       :r.status==='pending'?'Not in the bank yet (a cheque scanned before it was deposited, or a bank transfer still clearing). It becomes a gift once the money lands; no receipt until then.'
       :'No gifts linked.')+'</div>';
  }
  s+='<table class="modern" style="margin:0"><thead><tr><th>Date</th><th>Donor</th><th>Account</th><th>Tag</th><th class="text-right">Amount</th></tr></thead><tbody>';
  kids.forEach(function(c){
    var acc=c.account_id?('<a class="text-teal-700 hover:underline cursor-pointer" onclick="event.stopPropagation();go(\'donor\',\''+c.account_id+'\')">'+esc(c.account_name||c.account_id)+'</a>'):'<span class="text-zinc-400">—</span>';
    var extra=[c.legal_entity,_who(c.owner)].filter(Boolean).join(' · ');
    var hasBreak=(+c.fee_stripe||0)||(+c.fee_platform||0);
    var feeT=(+c.fees||0)?('Fees '+money(c.fees,c.currency)+(hasBreak?(' (Stripe '+money(c.fee_stripe,c.currency)+' + Donorbox '+money(c.fee_platform,c.currency)+')'):'')+(+c.net_amount?(' · net '+money(c.net_amount,c.currency)):'')):'';
    s+='<tr><td class="num text-zinc-500 whitespace-nowrap">'+esc(String(c.date||'').slice(0,10))+'</td>'+
       '<td>'+esc(c.donor_name||'')+_provBadge(c.source)+(c.donation_id?_editTagBtn(c.donation_id,(c.donor_name||c.account_name||''),c.amount,c.date,c.account_id,c.account_name,c.tag_type):'')+'</td>'+
       '<td>'+acc+(extra?'<div class="text-xs text-zinc-500">'+esc(extra)+'</div>':'')+'</td>'+
       '<td>'+_tagPill(c.donation_id,(c.donor_name||c.account_name||''),c.amount,c.date,c.account_id,c.account_name,c.tag_type)+'</td>'+
       '<td class="text-right num whitespace-nowrap"'+(feeT?' title="'+esc(feeT)+'"':'')+'>'+esc(money(c.amount,c.currency))+(feeT?' <span class="text-zinc-400">ⓘ</span>':'')+'</td></tr>';
  });
  s+='</tbody></table>';
  if(r.status==='partial'||(r.status==='reconciled'&&Math.abs(r.delta||0)>0.01)){
    s+='<div class="mt-3 flex items-center gap-2 text-sm"><button onclick="event.stopPropagation();_openAdjustModal(\''+dep.donation_id+'\','+(r.delta||0)+',\''+esc(dep.bank_ref||'').replace(/\x27/g,"\\\x27")+'\')" class="px-3 py-1 rounded-md bg-amber-100 text-amber-900 text-xs hover:bg-amber-200">+ Add fee / adjustment <span class="ml-1 text-amber-700">(Δ '+esc(money(r.delta||0,cur))+')</span></button><span class="text-xs text-zinc-500">e.g. Stripe Sigma fee, payout failure, bank hold</span></div>';
  }
  return s;
}

// ---- Transactions -----------------------------------------------------------------------
function _reconDraw(d){
  if(document.activeElement&&document.activeElement.id==='txnSearch')setTimeout(function(){var s=document.getElementById('txnSearch');if(s){s.focus();try{s.setSelectionRange(s.value.length,s.value.length);}catch(e){}}},0);
  d=d||{};var plats=d.platforms||[];
  var haveAll={};plats.forEach(function(p){haveAll[p.platform]=p;});
  if(CUR_RECON_PLAT!=='All'&&!haveAll[CUR_RECON_PLAT])CUR_RECON_PLAT='All';
  var sumOf=function(k){return plats.reduce(function(a,p){return a+(p[k]||0);},0);};
  var activeP=(CUR_RECON_PLAT==='All')?{count:sumOf('count'),tagged:sumOf('tagged'),partial:sumOf('partial'),untagged:sumOf('untagged'),pending:sumOf('pending'),india:sumOf('india'),pre_chase:sumOf('pre_chase')}:(haveAll[CUR_RECON_PLAT]||{});
  var W=function(k){return _statusLabel(k==='partial'?'txn_partial':k);};
  var stChips=[{key:'All',label:'All',n:activeP.count||0},{key:'untagged',label:W('untagged'),n:activeP.untagged||0},{key:'partial',label:W('partial'),n:activeP.partial||0},
    {key:'pending',label:W('pending'),n:activeP.pending||0},{key:'tagged',label:W('tagged'),n:activeP.tagged||0},{key:'india',label:W('india'),n:activeP.india||0},{key:'pre_chase',label:W('pre_chase'),n:activeP.pre_chase||0}
  ].filter(function(c){return c.key==='All'||c.n>0;});
  var view=[];
  (CUR_RECON_PLAT==='All'?plats:[haveAll[CUR_RECON_PLAT]]).forEach(function(p){if(p)(p.transactions||[]).forEach(function(t){t._platform=p.platform;view.push(t);});});
  if(CUR_RECON_STATUS!=='All')view=view.filter(function(t){return t.status===CUR_RECON_STATUS;});
  if(CUR_RECON_TXN_Q){
    var q=CUR_RECON_TXN_Q;
    view=view.filter(function(t){return ((t.donor_name||'')+' '+(t.account_name||'')+' '+(t.bank_deposit_ref||'')+' '+(t.tag_type||'')+' '+(t.amount||'')+' '+(t.date||'')).toLowerCase().indexOf(q)>=0;});
  }
  if(!window._sortState.txn) window._sortState.txn={sortKey:'date',sortDir:'desc'};
  view=_sortArr(view, window._sortState.txn);
  if(CUR_RECON_TXN_HIGHLIGHT){
    var at=-1;view.forEach(function(t,i){if(t.donation_id===CUR_RECON_TXN_HIGHLIGHT)at=i;});
    if(at>=CUR_RECON_LIMIT)CUR_RECON_LIMIT=Math.ceil((at+1)/RECON_PAGE)*RECON_PAGE;
  }
  var sum=view.reduce(function(a,t){return a+(+t.amount||0);},0), cur=(view[0]||{}).currency||'USD';
  var h=_reconHeader();
  var txnSearch='<input type="text" id="txnSearch" placeholder="Search donor, account, bank reference or amount…" value="'+esc(CUR_RECON_TXN_Q||'')+'" oninput="clearTimeout(window._txnSrcT);window._txnSrcT=setTimeout(function(){CUR_RECON_TXN_Q=document.getElementById(\'txnSearch\').value.trim().toLowerCase();CUR_RECON_LIMIT=RECON_PAGE;renderBankRecon();},200);" class="flex-1 min-w-[220px] max-w-md px-3 py-2 rounded-lg border border-zinc-200 text-sm">';
  // Platform: one dropdown instead of 3 rows of chips.
  var platOpts=[{value:'All',label:'All platforms · '+sumOf('count')}].concat(plats.map(function(p){return {value:p.platform,label:p.platform+' · '+(p.count||0)};}));
  var platSel='<span class="ml-1">'+tbSelect('reconPlatSel',platOpts,CUR_RECON_PLAT,"_reconSetPlat(document.getElementById('reconPlatSel').value)")+'</span>';
  var stOpts=stChips.map(function(c){return {value:c.key,label:c.label+' · '+c.n};});
  var txnPop=tbPopover('txn', tbField('Status', tbSelect('reconStatusSel',stOpts,CUR_RECON_STATUS,"_reconSetStatus(document.getElementById('reconStatusSel').value)")), '');
  var txnChips=(CUR_RECON_STATUS&&CUR_RECON_STATUS!=='All')?tbChips([{label:'Status · '+W(CUR_RECON_STATUS),onClear:"_reconSetStatus('All')"}],''):'';
  var flags=_reconFlagPills(stChips,CUR_RECON_STATUS,'_reconSetStatus',['untagged','partial']);
  h+=tbHeader({search:txnSearch, filters:tbFiltersBtn('txn',(CUR_RECON_STATUS&&CUR_RECON_STATUS!=='All')?1:0)+txnPop, pills:platSel+(flags?'<span class="flex items-center gap-1 ml-1">'+flags+'</span>':''), csv:{table:'txnTbl',name:'bank recon transactions'}, chips:txnChips});
  h+='<div class="mb-2 text-sm text-zinc-600 flex flex-wrap gap-4"><span><b>'+view.length+'</b> transactions</span><span><b>'+esc(money(sum,cur))+'</b> total</span></div>';
  if(!view.length){
    h+='<div class="card ring-soft p-10 text-center text-zinc-400">'+(CUR_RECON_ENT==='AF India'?'No India donations indexed here yet.':'No transactions for this filter.')+'</div>';
    setView(h);_reconFillCards();return;
  }
  var page=view.slice(0,CUR_RECON_LIMIT);
  h+='<div class="card ring-soft overflow-x-auto scroll-thin"><table id="txnTbl" class="modern"><thead><tr>'+
     '<th data-sk="date">Date</th><th style="min-width:200px">Donor</th><th class="text-right" data-sk="amount">Amount</th><th data-sk="status">Status</th><th></th></tr></thead><tbody>';
  page.forEach(function(t){
    var ref=(t.donor_name||t.account_name||'').replace(/\x27/g,"\\\x27");
    var nonDon=(t.tag_type&&!_DONATION_TYPES[t.tag_type]);
    // Money leaving the bank (payroll, fees) is no gift: no donor button, no gift-type dropdown
    // (it read "Untagged" beside a "tagged" pill).
    var out=(+t.amount||0)<0;
    var acc;
    if(out)acc='';
    else if(t.account_id)acc='<a class="text-teal-700 hover:underline cursor-pointer" onclick="go(\'donor\',\''+t.account_id+'\')">'+esc(t.account_name||t.account_id)+'</a>'+_editTagBtn(t.donation_id,(t.donor_name||t.account_name||''),t.amount,t.date,t.account_id,t.account_name,t.tag_type)+
      (_canEdit()&&_DONATION_TYPES[t.tag_type]?' <button onclick="event.stopPropagation();_txnNotGift(\''+esc(t.donation_id)+'\')" title="This money wasn\'t a donation (a reimbursement, a refund, a transfer). Untags it: no receipt, off the donor\'s giving." class="ml-1 px-1.5 py-0.5 rounded border border-zinc-300 text-[11px] text-zinc-600 hover:bg-zinc-50">Not a gift</button>':'');
    else if(nonDon)acc='';
    else acc='<button onclick="_openTagModal(\''+esc(t.donation_id)+'\',\''+esc(ref)+'\','+(+t.amount||0)+',\''+esc(String(t.date||'').slice(0,10))+'\')" class="px-2 py-0.5 rounded bg-teal-700 text-white text-xs hover:bg-teal-800">+ Tag account</button>';
    if(!t.account_id&&t.tag_hint&&window._donorHintChip)acc+=_donorHintChip(t);   // modules/donor_hints.js
    else if(t.tag_suggestion)acc+=' <span class="ml-1 inline-flex items-center text-[10px] px-1.5 py-0.5 rounded font-medium bg-amber-100 text-amber-800" title="From legacy sheet">hint: '+esc(t.tag_suggestion)+'</span>';
    var dep='';
    if(t.bank_deposit_id)dep='<a class="text-teal-700 hover:underline cursor-pointer" onclick="_jumpToDeposit(\''+esc(t.bank_deposit_id)+'\')" title="Open this deposit in Bank credits">'+esc(String(t.bank_deposit_date||'').slice(0,10))+' · '+esc(money(t.bank_deposit_amount,t.currency))+'</a>';
    else if(t.period_end)dep='<span class="text-amber-600">period ending '+esc(String(t.period_end).slice(0,10))+' — not yet linked</span>';
    var prov=t.tagged_at?('source: '+(t.tag_source||'?')+' · by '+(t.tagged_by||'?')+' · at '+(t.tagged_at||'').slice(0,16)+(t.tag_reason?(' · '+t.tag_reason):'')):'';
    h+='<tr data-did="'+esc(t.donation_id||'')+'" title="'+esc(prov)+'">'+
       '<td class="num text-zinc-500 whitespace-nowrap">'+esc(String(t.date||'').slice(0,10))+'</td>'+
       '<td><div class="font-medium">'+esc(t.donor_name||t.account_name||'')+_provBadge(t.source)+'</div><div class="text-xs text-zinc-500 mt-0.5 flex flex-wrap items-center gap-1"><span>'+esc(t._platform)+(_who(t.owner)?' · '+esc(_who(t.owner)):'')+'</span>'+(acc?'<span>·</span>'+acc:'')+'</div></td>'+
       '<td class="text-right num whitespace-nowrap">'+esc(money(t.amount,t.currency))+'</td>'+
       '<td>'+(out?_statusPill('money_out'):_statusSelect(t.donation_id,t.tag_type,(t.donor_name||t.account_name||''),t.amount,t.date)+
         '<div class="mt-1 flex flex-wrap items-center gap-1 text-xs">'+_statusPill(t.status==='partial'?'txn_partial':t.status)+(dep?'<span>'+dep+'</span>':'')+'</div>')+'</td>'+
       '<td class="whitespace-nowrap"><button onclick="event.stopPropagation();_openHistory(\''+esc(t.donation_id||'')+'\')" class="text-zinc-400 hover:text-teal-700" title="Edit history" aria-label="Edit history">⏱</button></td></tr>';
  });
  h+='</tbody></table>'+_reconMoreBar(page.length,view.length,'transactions')+'</div>';
  setView(h);
  _reconFillCards();
  _wireSort('txnTbl', function(){renderBankRecon();}, window._sortState.txn);
  if(CUR_RECON_TXN_HIGHLIGHT){
    var tgt=CUR_RECON_TXN_HIGHLIGHT;CUR_RECON_TXN_HIGHLIGHT='';
    setTimeout(function(){
      var tr=document.querySelector('tr[data-did="'+tgt.replace(/"/g,'')+'"]');
      if(!tr)return;
      tr.scrollIntoView({behavior:'smooth',block:'center'});
      tr.classList.add('bg-amber-50');setTimeout(function(){tr.classList.remove('bg-amber-50');},2500);
    },50);
  }
}

// ---- Receipts ---------------------------------------------------------------------------
// Receipts are generated ahead (receipt_queue.autogenerate, each money run), so a gift not filed yet
// (just tagged) shows under Ready too: Send files it first.
var _RQ_TABS=[
  {k:'ready',l:'Ready to send',tip:'Not emailed yet. PDFs are made automatically every six hours once a gift has a donor and is in the bank; one tagged since then gets its PDF when you send it.'},
  {k:'waiting',l:'On its way',tip:'Not in the bank yet. It moves to Ready to send once the money lands.'},
  {k:'skipped',l:'Skipped',tip:'Not emailed, by choice. The receipt is still made and on record, and on the donor\'s Giving page; it just isn\'t sent, and Verify sends doesn\'t look for it. Unskip puts it back on Ready to send.'},
  {k:'sent',l:'Sent',tip:'Emailed from the CRM, or found in sent mail. Verify sends looks each one up in the CRM\'s sending mailbox: green ✓ = the email is there, amber ⚠ = marked sent but it isn\'t there, grey = not checked yet.'},
  {k:'void',l:'Void',tip:'Receipts that no longer stand: the gift was refunded, or re-tagged as not a gift. The number is kept so the sequence is accounted for, the PDF is renamed VOID, and the account log says whether it had been emailed. The donor is not told automatically.'}];
var _RQ_DOC={tax:'Tax receipt',daf:'DAF acknowledgement',ack:'Acknowledgement',fdn:'Foundation confirmation'};
function _rqSince(){var y=new Date().getFullYear();return [{value:y+'-01-01',label:'This year'},{value:(y-1)+'-01-01',label:'Since last year'},{value:'2011-01-01',label:'All time'}];}
function _rqSetTab(k){CUR_RQ_TAB=k;CUR_RECON_LIMIT=RECON_PAGE;renderReceiptQueue();}
function _rqSetSince(v){CUR_RQ_SINCE=v;window._rqCache=null;CUR_RECON_LIMIT=RECON_PAGE;renderReceiptQueue();}
// The Receipts to send card: ready + not generated (fetched once, then cached).
function _rqCardCount(){
  var el=document.getElementById('rqCardN');if(!el)return;
  var put=function(d){var c=(d&&d.counts)||{};var e=document.getElementById('rqCardN');if(e)e.textContent=(c.ready||0)+(c.not_generated||0);
    var sent=((d&&d.items&&d.items.sent)||[]), s=document.getElementById('rqSentN'), m=document.getElementById('rqSentN$');
    if(s)s.textContent=sent.length;if(m)m.textContent=money(sent.reduce(function(a,x){return a+(+x.amount||0);},0),'USD')+' total';};
  if(window._rqCache){put(window._rqCache);return;}
  run('listReceiptQueue',[CUR_RQ_SINCE],function(d){if(d&&!d.error){window._rqCache=d;put(d);}});
}
function renderReceiptQueue(force){
  if(window._rqCache&&!force){_rqDraw(window._rqCache);return;}
  busy();run('listReceiptQueue',[CUR_RQ_SINCE],function(d){
    if(!d||d.error){setView(_reconHeader()+'<div class="card ring-soft p-10 text-center text-rose-600">'+esc((d&&d.error)||'Could not load receipts')+'</div>');return;}
    window._rqCache=d;_rqDraw(d);
  });
}
function _rqDraw(d){
  var all=d.items||{}, c=Object.assign({},d.counts||{});
  c.ready=(c.ready||0)+(c.not_generated||0);
  var items=CUR_RQ_TAB==='ready'?(all.ready||[]).concat(all.not_generated||[]):(all[CUR_RQ_TAB]||[]);
  // Sort the WHOLE list, then page it — the shared _sortArr/_wireSort pattern Bank credits and
  // Transactions use. The DOM click-sort only reorders the rows on screen, so on a paged table it
  // hid the newest gifts behind Show more. Default: most recent first.
  if(!window._sortState.rq) window._sortState.rq={sortKey:'date',sortDir:'desc'};
  items=_sortArr(items, window._sortState.rq, function(it,k){return k==='donor'?(it.account_name||it.donor_name||''):it[k];});
  var canSend=CUR_RQ_TAB==='ready';
  var h=_reconHeader();
  h+='<div class="mb-3 flex flex-wrap items-center justify-between gap-3">'+
    '<div class="flex flex-wrap items-center gap-2">'+_reconSeg(_RQ_TABS.map(function(t){return {k:t.k,l:t.l+' · '+(c[t.k]||0),tip:t.tip};}),CUR_RQ_TAB,'_rqSetTab')+
      '<span style="width:170px;display:inline-block">'+tbSelect('rqSinceSel',_rqSince(),CUR_RQ_SINCE,"_rqSetSince(document.getElementById('rqSinceSel').value)")+'</span></div>'+
    '<div class="flex flex-wrap items-center gap-2">'+
      '<button id="rqCheckBtn" onclick="_rqCheckEmail()" class="px-3 py-2 rounded-lg border border-zinc-300 bg-white text-sm hover:bg-zinc-50" title="Look for each filed receipt\'s email in the CRM\'s sending mailbox, crm@avantifellowsusa.org. Marks any it finds as sent, and flags any marked sent that it doesn\'t have. Runs only when you press it.">✓ Verify sends</button>'+
      (canSend?'<button onclick="_rqSkipSelected()" title="Don\'t email the ticked receipts. They stay on record and on the donor\'s Giving page; Unskip from the Skipped tab." class="px-3 py-2 rounded-lg border border-zinc-300 bg-white text-sm hover:bg-zinc-50">Skip selected</button>':'')+
      (canSend?'<button id="rqSendBtn" onclick="_rqSendSelected()" title="Emails go from crm@avantifellowsusa.org, to and cc as each row shows (Recipients… to change)" class="px-3 py-2 rounded-lg bg-teal-700 text-white text-sm font-medium hover:bg-teal-800">✉ Send selected</button>':'')+
    '</div></div>';
  h+='<div id="rqReport"></div>';
  if(!items.length){
    h+='<div class="card ring-soft p-10 text-center text-zinc-400">Nothing here for this period.</div>';
    setView(h);_reconFillCards();if(window._rqReport)_rqShowReport(window._rqReport);return;
  }
  var page=items.slice(0,CUR_RECON_LIMIT);
  h+='<div class="card ring-soft overflow-x-auto scroll-thin"><table id="rqTbl" class="modern"><thead><tr>'+
     (canSend?'<th style="width:28px"><input type="checkbox" aria-label="Select all" onclick="_rqAll(this.checked)"></th>':'')+
     '<th data-sk="date">Date</th><th data-sk="donor">Donor</th><th class="text-right" data-sk="amount">Amount</th><th>Document</th><th>Goes to</th><th></th></tr></thead><tbody>';
  page.forEach(function(it,ix){
    var doc=(_RQ_DOC[it.receipt_variant]||it.receipt_variant)+(it.is_wm?' + employee ack':'');
    var via=[it.platform,it.payment_method].filter(Boolean).join(' · ');
    h+='<tr>'+
      (canSend?'<td><input type="checkbox" class="rqSel" value="'+esc(it.donation_id)+'" aria-label="Select '+esc(it.account_name||it.donor_name)+'"></td>':'')+
      '<td class="num text-zinc-500 whitespace-nowrap">'+esc(String(it.date||'').slice(0,10))+'</td>'+
      '<td><a class="font-medium text-teal-700 hover:underline cursor-pointer" onclick="go(\'donor\',\''+esc(it.account_id)+'\')">'+esc(it.account_name||it.donor_name||it.account_id)+'</a>'+(via?'<div class="text-xs text-zinc-500">'+esc(via)+'</div>':'')+'</td>'+
      '<td class="text-right num whitespace-nowrap">'+esc(money(it.amount,it.currency))+'</td>'+
      '<td class="text-sm" style="max-width:120px">'+esc(doc)+'</td>'+
      '<td class="text-sm" style="max-width:220px">'+_rqToCell(it)+'</td>'+
      '<td class="whitespace-nowrap">'+_rqAction(it,ix)+'</td></tr>';
    // ⋯ opens the full controls (Regenerate, the payment line, receipt type, employee ack).
    if(CUR_RQ_TAB!=='waiting'&&CUR_RQ_TAB!=='void')h+='<tr id="rqMore_'+ix+'" hidden><td colspan="'+(canSend?7:6)+'" style="background:#fafaf7">'+_receiptAction(it)+'</td></tr>';
  });
  h+='</tbody></table>'+_reconMoreBar(page.length,items.length,'gifts')+'</div>';
  setView(h);
  _wireSort('rqTbl', function(){_rqDraw(window._rqCache);}, window._sortState.rq);
  _reconFillCards();
  if(window._rqReport)_rqShowReport(window._rqReport);
}
// Sent date, coloured by the sent-mail check (receipt_verified): green = found in a mailbox,
// amber ⚠ = marked sent but not there, grey = not checked yet (Verify sends).
function _rqSentMark(sent,v){
  var d=esc(sent.slice(0,10));
  if(/^found/.test(v))return '<span class="text-xs text-emerald-700 mr-1" title="'+esc(v.replace(/^found/,'Email found'))+'">✓ '+d+'</span>';
  if(/^missing/.test(v))return '<span class="text-xs text-amber-700 mr-1" title="Marked sent '+d+', but the CRM\'s sending mailbox doesn\'t have the email — '+esc(v)+'">⚠ '+d+'</span>';
  return '<span class="text-xs text-zinc-500 mr-1" title="Marked sent '+esc(sent.slice(0,16))+' · not yet checked against sent mail (checked nightly)">✓ '+d+'</span>';
}
// The row's own action: Send (files the PDF first if needed), View when filed, ⋯ for the rest.
function _rqAction(it,ix){
  var id=String(it.donation_id).replace(/\\/g,'\\\\').replace(/'/g,"\\'");
  var b='px-2.5 py-1 rounded text-xs ';
  // Not a gift: the credit was tagged as a donation by mistake (a reimbursement, a refund).
  var notGift=_canEdit()?'<button onclick="_rqNotGift(\''+id+'\')" title="This money wasn\'t a donation (a reimbursement, a refund, a transfer). Untags it: no receipt, off the donor\'s giving." class="'+b+'text-zinc-500 hover:bg-zinc-100">Not a gift</button>':'';
  if(CUR_RQ_TAB==='waiting')return '<span class="inline-flex items-center gap-1"><span class="text-xs text-zinc-500">after the money lands</span>'+notGift+'</span>';
  var filed=/^https?:/.test((it.receipt_link||'').trim()), sent=(it.receipt_sent_at||'').trim();
  var view=filed?'<button onclick="window.open(\''+aesc(it.receipt_link)+'\',\'_blank\')" class="'+b+'bg-zinc-100 text-zinc-700 hover:bg-zinc-200">View</button>':'';
  if(CUR_RQ_TAB==='void')   // receipt_void.py: refunded or re-tagged; nothing to send, the number stays on record
    return '<span class="inline-flex items-center gap-1"><span class="text-xs text-rose-700 mr-1" title="'+esc('Void '+(it.receipt_void||'')+(sent?' · it had been emailed '+sent.slice(0,10):' · never emailed'))+'">Void '+esc(it.receipt_no||'')+'</span>'+view+'</span>';
  if(CUR_RQ_TAB==='skipped')
    return '<span class="inline-flex items-center gap-1"><button onclick="_rqSkip(\''+id+'\',false)" title="'+esc('Skipped '+(it.receipt_skipped||''))+'" class="'+b+'border border-zinc-300 bg-white text-zinc-700 hover:bg-zinc-50">Unskip</button>'+view+notGift+'</span>';
  var main=sent?_rqSentMark(sent,(it.receipt_verified||'').trim())
               :'<button onclick="_rqSendOne(\''+id+'\')" class="'+b+'bg-teal-700 text-white hover:bg-teal-800">✉ Send</button>'+
                '<button onclick="_rqSkip(\''+id+'\',true)" title="Don\'t email this one. The receipt stays on record and on the donor\'s Giving page." class="'+b+'text-zinc-500 hover:bg-zinc-100">Skip</button>';
  var more='<button onclick="var r=document.getElementById(\'rqMore_'+ix+'\');if(r)r.hidden=!r.hidden" class="'+b+'text-zinc-500 hover:bg-zinc-100" aria-label="More receipt controls" title="Regenerate, payment line, receipt type">⋯</button>';
  return '<span class="inline-flex items-center gap-1">'+main+view+notGift+more+'</span>';
}
// Not a gift → setTxnStatus: Reimbursement / Not a donation, with the reason kept on the row
// (tag_reason, and the edit history). The row leaves the receipts queue and the donor's giving; a
// person's tag sticks through re-imports. One modal, two doors: a Receipts-queue row (_rqNotGift)
// and a Transactions row (_txnNotGift, where Giving's donation links land).
// g = {donation_id, amount, currency, date, account_name, receipt_sent_at}; done(type) after save.
function _notGiftModal(g,done){
  var who=g.account_name||g.donor_name||'this donor', sent=(g.receipt_sent_at||'').trim();
  var body='<div class="text-sm text-zinc-600 mb-3"><b>'+esc(money(g.amount,g.currency||'USD'))+'</b> on '+esc(String(g.date||'').slice(0,10))+', tagged to <b>'+esc(who)+'</b>.</div>'+
    (sent?'<div class="text-sm text-amber-700 mb-3">A receipt for this was already emailed on '+esc(sent.slice(0,10))+'. Untagging won\'t recall it; tell the donor if it matters.</div>':'')+
    '<div class="text-xs uppercase tracking-wide text-zinc-400 mb-1">What was it?</div>'+
    '<select id="ngType" class="w-full px-3 py-2 border border-zinc-300 rounded-lg text-sm mb-3">'+
      '<option value="Reimbursement">Reimbursement / refund (money paid back to us)</option>'+
      '<option value="Not a donation">Not a donation (anything else)</option></select>'+
    '<div class="text-xs uppercase tracking-wide text-zinc-400 mb-1">Why (kept on the record)</div>'+
    '<input id="ngWhy" class="w-full px-3 py-2 border border-zinc-300 rounded-lg text-sm mb-1" placeholder="e.g. reimbursement for event costs, not a grant">'+
    '<div class="text-xs text-zinc-500 mb-4">It leaves the receipts list and '+esc(who)+'\'s giving totals. To undo: Bank Recon → All transactions, change the row\'s status.</div>'+
    '<div id="ngErr" class="text-sm text-rose-600 mb-2"></div>'+
    '<div class="flex justify-end gap-2"><button data-cancel class="px-3 py-2 rounded-lg border border-zinc-300 text-sm hover:bg-zinc-50">Cancel</button>'+
    '<button id="ngSave" class="px-3 py-2 rounded-lg bg-teal-700 text-white text-sm font-medium hover:bg-teal-800">Untag</button></div>';
  var ov=_modal('Not a gift',body);
  ov.querySelector('[data-cancel]').onclick=function(){ov.remove();};
  ov.querySelector('#ngSave').onclick=function(){
    var t=ov.querySelector('#ngType').value, why=ov.querySelector('#ngWhy').value, btn=this;
    btn.disabled=true;btn.textContent='Saving…';
    run('setTxnStatus',[g.donation_id,t,why],function(r){
      if(!r||r.error){btn.disabled=false;btn.textContent='Untag';ov.querySelector('#ngErr').textContent=(r&&r.error)||'Could not save';return;}
      ov.remove();_toast('Untagged — marked '+t);done(t,why);
    });
  };
}
function _rqNotGift(id){
  var it=_rqItem(id);if(!it)return;
  _notGiftModal(it,function(){
    // Drop the row from the cached queue and redraw in place; Bank Recon's other caches are stale now.
    var d=window._rqCache;if(d&&d.items){Object.keys(d.items).forEach(function(k){d.items[k]=(d.items[k]||[]).filter(function(x){return x.donation_id!==id;});});
      d.counts={};Object.keys(d.items).forEach(function(k){d.counts[k]=d.items[k].length;});}
    window._reconCache=null;window._depCache=null;_rqRedraw();
  });
}
// From a Transactions row: patch the cached transaction and redraw from the cache (no refetch).
function _txnNotGift(id){
  var t=null,c=window._reconCache;
  if(c&&c.data)(c.data.platforms||[]).forEach(function(p){(p.transactions||[]).forEach(function(x){if(x.donation_id===id)t=x;});});
  if(!t)return;
  _notGiftModal(t,function(type,why){
    Object.assign(t,{tag_type:type,account_id:'',contact_id:'',status:'tagged',tag_source:'manual_ui',tag_reason:why||''});
    window._depCache=null;window._rqCache=null;_reconDraw(c.data);
  });
}
// ---- Goes to: who a receipt is emailed and copied to (receipt_recipient.py) ----
// The cell names the To person, the address, who is copied, and how many contacts the account
// has. "Recipients…" opens a popup that sets it for the whole ACCOUNT: To / Cc / — on each of
// its contacts (stored on the contact, contacts.receipt_role) and the other copies, which start
// at the standard Avanti list (stored on the account, accounts.receipt_cc).
var _RQ_TO_SRC={contacts:'set on the contacts',gift:'from the payment',contact:'automatic'};
function _rqItem(id){var d=window._rqCache,f=null;if(d&&d.items)Object.keys(d.items).forEach(function(k){(d.items[k]||[]).forEach(function(x){if(x.donation_id===id)f=x;});});return f;}
function _rqJs(s){return String(s).replace(/\\/g,'\\\\').replace(/'/g,"\\'");}
function _rqToCell(it){
  var opts=it.options||[], h='';
  if(!it.to)h='<div class="text-rose-600">no email on file</div>';
  else h='<div class="font-medium text-zinc-700 truncate" title="'+esc(it.to)+'">'+esc(it.to_name||it.to)+'</div>'+
         (it.to_name?'<div class="text-xs text-zinc-500 truncate" title="'+esc(it.to)+'">'+esc(it.to)+'</div>':'');
  var cc=(it.cc_contacts||[]).slice();
  if(!it.cc_custom)cc.push('Avanti team');else if(it.account_cc)cc.push('Avanti team (edited)');
  var meta=[];
  if(cc.length)meta.push('<span title="'+esc('cc: '+(it.cc||'nobody'))+'">cc '+esc(cc.join(', '))+'</span>');
  if(it.to&&_RQ_TO_SRC[it.to_source])meta.push(_RQ_TO_SRC[it.to_source]);
  if(opts.length>1&&!it.chosen)meta.push('<span class="text-amber-700">'+opts.length+' contacts on this account</span>');
  if(CUR_RQ_TAB!=='sent'&&CUR_RQ_TAB!=='waiting'&&_canEdit())
    meta.push('<button onclick="_rqRecipients(\''+_rqJs(it.donation_id)+'\')" class="text-teal-700 hover:underline">Recipients…</button>');
  return '<div id="rqTo_'+esc(it.donation_id)+'">'+h+(meta.length?'<div class="text-[11px] text-zinc-400 leading-snug">'+meta.join(' · ')+'</div>':'')+'</div>';
}
function _rqRecipients(id){
  var it=_rqItem(id);if(!it)return;
  var opts=it.options||[], acct=it.account_name||it.donor_name||it.account_id;
  var seg=function(o,ix){
    return ['to','cc',''].map(function(r){
      var lab=r==='to'?'To':r==='cc'?'Cc':'—', on=(o.shown||'')===r;
      return '<label class="inline-flex items-center gap-1 px-2 py-1 rounded border text-xs cursor-pointer '+(on?'bg-teal-700 text-white border-teal-700':'border-zinc-300 text-zinc-600 hover:bg-zinc-50')+'">'+
        '<input type="radio" class="sr-only" name="rqRole_'+ix+'" value="'+r+'"'+(on?' checked':'')+' onchange="_rqSegPaint(this)">'+lab+'</label>';
    }).join('');
  };
  var rows=opts.length?opts.map(function(o,ix){
    return '<tr data-cid="'+esc(o.contact_id)+'"><td class="py-2 pr-3"><div class="font-medium">'+esc(o.name||o.email)+'</div><div class="text-xs text-zinc-500">'+esc(o.email)+'</div></td>'+
      '<td class="py-2 text-right whitespace-nowrap"><span class="inline-flex gap-1">'+seg(o,ix)+'</span></td></tr>';
  }).join(''):'<tr><td class="py-3 text-zinc-500">No contact on this account has an email. Add one on the contact page, then come back.</td></tr>';
  var body='<div class="text-sm text-zinc-600 mb-3">Saved on the contacts and on the account, so it applies to <b>every receipt for '+esc(acct)+'</b>.</div>'+
    '<div class="text-xs uppercase tracking-wide text-zinc-400 mb-1">People on this account</div>'+
    '<table id="rqRoles" class="w-full text-sm mb-1">'+rows+'</table>'+
    '<div class="text-xs text-zinc-500 mb-4">No one on To? It goes to the address the payment came with, or the first contact with an email.</div>'+
    '<div class="flex items-center justify-between mb-1"><div class="text-xs uppercase tracking-wide text-zinc-400">Also copy (cc)</div>'+
      '<button data-reset class="text-xs text-teal-700 hover:underline">Reset to the Avanti team</button></div>'+
    '<textarea id="rqCcBox" rows="6" class="w-full px-3 py-2 border border-zinc-300 rounded-lg text-sm" placeholder="Nobody (empty)">'+esc((it.account_cc||'').split(/\s*,\s*/).filter(Boolean).join(',\n'))+'</textarea>'+
    '<div class="text-xs text-zinc-500 mb-4">One address per line or comma-separated. Starts as the Avanti team; edit it for this account.</div>'+
    '<div id="rqRcptErr" class="text-sm text-rose-600 mb-2"></div>'+
    '<div class="flex justify-end gap-2"><button data-cancel class="px-3 py-2 rounded-lg border border-zinc-300 text-sm hover:bg-zinc-50">Cancel</button>'+
    '<button id="rqRcptSave" class="px-3 py-2 rounded-lg bg-teal-700 text-white text-sm font-medium hover:bg-teal-800">Save</button></div>';
  var ov=_modal('Receipt recipients · '+acct,body);
  ov.querySelector('[data-cancel]').onclick=function(){ov.remove();};
  ov.querySelector('[data-reset]').onclick=function(){
    ov.querySelector('#rqCcBox').value=((window._rqCache||{}).standard_cc||'').split(/\s*,\s*/).filter(Boolean).join(',\n');};
  ov.querySelector('#rqRcptSave').onclick=function(){_rqSaveRecipients(ov,it);};
}
function _rqSegPaint(inp){
  [].forEach.call(document.querySelectorAll('input[name="'+inp.name+'"]'),function(r){
    r.parentElement.className=r.parentElement.className.replace(/bg-teal-700 text-white border-teal-700|border-zinc-300 text-zinc-600 hover:bg-zinc-50/,
      r.checked?'bg-teal-700 text-white border-teal-700':'border-zinc-300 text-zinc-600 hover:bg-zinc-50');
  });
}
function _rqSaveRecipients(ov,it){
  var roles={};
  [].forEach.call(ov.querySelectorAll('#rqRoles tr[data-cid]'),function(tr){
    var c=tr.querySelector('input[type=radio]:checked');roles[tr.getAttribute('data-cid')]=c?c.value:'';
  });
  var cc=ov.querySelector('#rqCcBox').value, btn=ov.querySelector('#rqRcptSave');
  var d=window._rqCache, ids=[];
  if(d&&d.items)Object.keys(d.items).forEach(function(k){(d.items[k]||[]).forEach(function(x){if(x.account_id===it.account_id)ids.push(x.donation_id);});});
  btn.disabled=true;btn.textContent='Saving…';
  run('setReceiptRecipients',[it.account_id,roles,cc,ids],function(r){
    btn.disabled=false;btn.textContent='Save';
    if(!r||r.error){ov.querySelector('#rqRcptErr').textContent=(r&&r.error)||'Could not save';return;}
    // Every receipt for this account changes: patch each row's cell in place (no jump to top).
    Object.keys(r).forEach(function(did){
      var x=_rqItem(did);if(!x)return;Object.assign(x,r[did]);
      var cell=document.getElementById('rqTo_'+did);if(cell)cell.outerHTML=_rqToCell(x);
    });
    ov.remove();
    var n=r[it.donation_id];_toast('Saved'+(n&&n.to?' — goes to '+(n.to_name||n.to):''));
  });
}
function _rqSendOne(id){
  var it=_rqItem(id), who=it&&it.to?((it.to_name?it.to_name+' <'+it.to+'>':it.to)):'the donor';
  if(!confirm('Email this receipt to '+who+' from crm@avantifellowsusa.org?\n\ncc: '+((it&&it.cc)||'nobody')))return;
  _toast('Sending…');
  run('sendReceipt',[id],function(r){
    if(!r||r.error){_toast(r&&r.error?r.error:'Failed',true);return;}
    _toast(r.skipped?'Filed ✓ — email is disabled here (expected off prod).':'Sent to '+r.to);
    _rqSent(id,r);_rqRedraw();
  });
}
// After a Skip / Unskip / Send, move the row between tabs in the cached queue and redraw from
// it, instead of re-fetching the whole queue (house rule: actions update in place). The server
// already said what changed; the next navigation re-fetches anyway.
function _rqMove(id,to,patch){
  var d=window._rqCache;if(!d||!d.items)return;var it=null;
  Object.keys(d.items).forEach(function(k){d.items[k]=(d.items[k]||[]).filter(function(x){if(x.donation_id===id){it=x;return false;}return true;});});
  if(!it)return;Object.assign(it,patch||{});
  to=to||(String(it.receipt_link||'').indexOf('http')===0?'ready':'not_generated');
  (d.items[to]=d.items[to]||[]).push(it);
  d.counts={};Object.keys(d.items).forEach(function(k){d.counts[k]=d.items[k].length;});
}
function _rqSent(id,r){
  if(r.skipped){_rqMove(id,null,{receipt_link:r.receipt_link||'',receipt_no:r.receipt_no||''});return;}   // filed, not emailed (off prod)
  _rqMove(id,'sent',{receipt_link:r.receipt_link||'',receipt_no:r.receipt_no||'',receipt_sent_at:r.sent_at||''});
  var d=window._rqCache;if(d&&d.items&&d.items.sent)d.items.sent.sort(function(a,b){return a.date<b.date?1:-1;});
}
function _rqRedraw(){if(window._rqCache)_rqDraw(window._rqCache);else renderReceiptQueue(true);}
function _rqAll(on){[].forEach.call(document.querySelectorAll('.rqSel'),function(b){b.checked=on;});}
// Send the ticked ones, one at a time (each is an email; sendReceipt files the PDF first if needed).
// Skip = don't email it (and don't look for it in sent mail). The PDF is still made and kept.
function _rqSkip(id,skip){
  var reason='';
  if(skip){reason=prompt('Skip emailing this receipt? It stays on record and on the donor\'s Giving page.\nReason (optional):','');if(reason===null)return;}
  run('skipReceipt',[id,skip,reason||''],function(r){
    if(!r||r.error){_toast((r&&r.error)||'Could not update',true);return;}
    _toast(skip?'Skipped — moved to the Skipped tab':'Back on Ready to send');
    _rqMove(id,skip?'skipped':null,{receipt_skipped:r.receipt_skipped||''});_rqRedraw();
  });
}
function _rqSkipSelected(){
  var ids=[].map.call(document.querySelectorAll('.rqSel:checked'),function(b){return b.value;});
  if(!ids.length){_toast('Tick the gifts to skip first',true);return;}
  var reason=prompt('Skip emailing '+ids.length+' receipt'+(ids.length>1?'s':'')+'? They stay on record and on the donors\' Giving pages.\nReason (optional):','');
  if(reason===null)return;
  var ok=0,fail=[],i=0;
  var next=function(){
    if(i>=ids.length){_toast('Skipped '+ok+' of '+ids.length+(fail.length?(' — failed: '+fail.join('; ')):''),!!fail.length);_rqRedraw();return;}
    var id=ids[i++];
    run('skipReceipt',[id,true,reason||''],function(r){if(!r||r.error)fail.push((r&&r.error)||id);else{ok++;_rqMove(id,'skipped',{receipt_skipped:r.receipt_skipped||''});}next();});
  };
  next();
}
function _rqSendSelected(){
  var ids=[].map.call(document.querySelectorAll('.rqSel:checked'),function(b){return b.value;});
  if(!ids.length){_toast('Tick the gifts to send first',true);return;}
  if(!confirm('Email '+ids.length+' receipt'+(ids.length>1?'s':'')+' from crm@avantifellowsusa.org (cc as set under each row\'s Recipients…)?'))return;
  var ok=0,fail=[],i=0;
  var next=function(){
    if(i>=ids.length){
      _toast('Sent '+ok+' of '+ids.length+(fail.length?(' — failed: '+fail.join('; ')):''),!!fail.length);
      _rqRedraw();return;
    }
    var id=ids[i++];_toast('Sending '+i+' of '+ids.length+'…');
    run('sendReceipt',[id],function(r){
      if(!r||r.error)fail.push((r&&r.error)||id);else{ok++;_rqSent(id,r);}
      next();
    });
  };
  next();
}
// ✓ Verify sends: a background job (one mailbox, the one receipts are sent from); poll until done.
function _rqCheckEmail(){
  var b=document.getElementById('rqCheckBtn');if(b){b.disabled=true;b.textContent='Verifying sends…';}
  run('startReceiptEmailCheck',[CUR_RQ_SINCE],function(r){
    if(!r||r.error){_toast((r&&r.error)||'Could not start the check',true);if(b){b.disabled=false;b.textContent='✓ Verify sends';}return;}
    var misses=0;
    var poll=function(){
      runF('getReceiptEmailCheck',[r.job_id],function(s){
        misses=0;
        if(s&&s.status==='running'){setTimeout(poll,4000);return;}
        if(!s||s.status!=='done'){_toast((s&&s.error)||'The check failed',true);if(b){b.disabled=false;b.textContent='✓ Verify sends';}return;}
        window._rqReport=s;renderReceiptQueue(true);   // the report shows at the top of the redraw
      },function(){   // a failed poll (server busy or restarting): the check keeps running there
        if(++misses<6){setTimeout(poll,8000);return;}
        if(b){b.disabled=false;b.textContent='✓ Verify sends';}
      });
    };
    setTimeout(poll,3000);
  });
}
function _rqShowReport(s){
  var el=document.getElementById('rqReport');if(!el)return;
  var li=function(xs,f){return xs.map(function(x){return '<li>'+f(x)+'</li>';}).join('');};
  var h='<div class="mb-4 card ring-soft p-4 text-sm"><div class="font-medium mb-1">Verify sends · '+(s.checked||0)+' receipts not yet confirmed</div>'+
    '<div class="text-zinc-600">'+(s.newly_found||[]).length+' found in sent mail and now marked sent · '+(s.confirmed||[]).length+' confirmed · '+(s.not_sent||0)+' not sent yet'+
    ((s.unchecked||0)?' · '+s.unchecked+' could not be checked':'')+'</div>';
  if((s.newly_found||[]).length)h+='<div class="mt-2 font-medium">Found and marked sent</div><ul class="list-disc ml-5 text-zinc-600">'+li(s.newly_found,function(x){return esc([x.donor,x.receipt_no,x.date,'from '+x.mailbox+' to '+x.to].filter(Boolean).join(' · '));})+'</ul>';
  if((s.marked_but_not_found||[]).length)h+='<div class="mt-2 font-medium text-rose-700">Marked sent, but not in the CRM\'s sending mailbox</div><ul class="list-disc ml-5 text-zinc-600">'+li(s.marked_but_not_found,function(x){return esc([x.donor,x.receipt_no||x.file,'marked '+String(x.marked_sent).slice(0,10)].filter(Boolean).join(' · '));})+'</ul>';
  if((s.errors||[]).length)h+='<div class="mt-2 text-rose-700">Mailboxes it couldn\'t read: '+esc(s.errors.map(function(e){return e.mailbox;}).join(', '))+'</div>';
  el.innerHTML=h+'</div>';
}
