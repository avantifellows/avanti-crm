// Fundraisers (#fundraisers, #fundraiser/<id>, #fundraiser/new). Backend: fundraisers.py.
// Each fundraiser is a public page at /give/f/<id> with its own goal, an optional match and live
// raised / matched totals, in rupees (AF India) and dollars (AF USA), never added together.
// Pages proposed on /give/start arrive here as "Waiting for review"; approving puts them live.
// Lives in its own file because Preview.html may only shrink; the server inlines every module.
(function(){
  var i=NAV.findIndex(function(n){return n.key==='events';});
  NAV.splice(i+1,0,{key:'fundraisers',label:'Fundraisers',icon:icon('coin')});
  (window._PAGES=window._PAGES||{}).fundraisers=renderFundraisers;
  window._PAGES.fundraiser=renderFundraiser;

  var ST={pending:['Waiting for review','bg-amber-50 text-amber-800'], live:['Live','bg-teal-50 text-teal-700'],
          closed:['Closed','bg-zinc-100 text-zinc-600'], rejected:['Rejected','bg-rose-50 text-rose-700']};
  function pill(s){var p=ST[s]||[s||'—','bg-zinc-100 text-zinc-600'];
    return '<span class="text-[11px] px-1.5 py-0.5 rounded-full whitespace-nowrap '+p[1]+'">'+esc(p[0])+'</span>';}
  function full(n,cur){n=Math.round(+n||0);return (cur==='INR'?'₹'+n.toLocaleString('en-IN'):'$'+n.toLocaleString('en-US'));}
  function ratio(r){r=+r||0;return r===1?'1:1':r===2?'2:1':r===0.5?'50%':(r+':1');}
  function cell(t,cur,k){var x=(t||{})[cur]||{};return '<td class="text-right tabular-nums">'+(x[k]?money(x[k],cur):'<span class="text-zinc-300">—</span>')+'</td>';}

  function renderFundraisers(){
    _renderListView({
      key:'fr', rpc:'listFundraisers',
      extract:function(d){return (d||{}).rows||[];},
      title:'Fundraisers',
      subtitle:'Public fundraiser pages: each with its own goal, match and raised total (₹ and $ kept apart)',
      headerExtra:(_canEdit()?'<button onclick="go(\'fundraiser-content\',\'india\')" class="px-3 py-2 rounded-lg border border-zinc-200 text-sm hover:bg-zinc-50">Page content</button> <button onclick="go(\'fundraiser\',\'new\')" class="px-3 py-2 rounded-lg bg-teal-700 text-white text-sm hover:bg-teal-800">New fundraiser</button>':''),
      searchPlaceholder:'Search title / organiser…',
      searchText:function(r){return [r.title,r.organiser_name,r.organiser_email,r.match_name].join(' ');},
      tabs:[
        {key:'live', label:'Live', filter:function(r){return r.status==='live';}},
        {key:'pending', label:'Waiting for review', filter:function(r){return r.status==='pending';}},
        {key:'closed', label:'Closed', filter:function(r){return r.status==='closed'||r.status==='rejected';}},
        {key:'all', label:'All', filter:function(){return true;}},
      ],
      defaultSort:{sortKey:'created_at', sortDir:'desc'},
      rowClick:function(r){return "go('fundraiser','"+aesc(r.fundraiser_id)+"')";},
      columns:[
        {key:'title', label:'Fundraiser', cell:function(r){return '<td class="font-medium">'+esc(r.title)+'<div class="text-xs text-zinc-500 font-normal">/give/f/'+esc(r.fundraiser_id)+'</div></td>';}},
        {key:'organiser_name', label:'Organiser', cell:function(r){return '<td class="text-zinc-600">'+esc(r.organiser_name||'—')+'</td>';}},
        {key:'status', label:'Status', cell:function(r){return '<td>'+pill(r.status)+'</td>';}},
        {key:'raised_inr', label:'Raised ₹', thClass:'text-right', sortVal:function(r){return r.totals.INR.raised;}, cell:function(r){return cell(r.totals,'INR','raised');}},
        {key:'matched_inr', label:'Matched ₹', thClass:'text-right', sortVal:function(r){return r.totals.INR.matched;}, cell:function(r){return cell(r.totals,'INR','matched');}},
        {key:'raised_usd', label:'Raised $', thClass:'text-right', sortVal:function(r){return r.totals.USD.raised;}, cell:function(r){return cell(r.totals,'USD','raised');}},
        {key:'matched_usd', label:'Matched $', thClass:'text-right', sortVal:function(r){return r.totals.USD.matched;}, cell:function(r){return cell(r.totals,'USD','matched');}},
        {key:'created_at', label:'Created', cell:function(r){return '<td class="text-zinc-500 text-xs whitespace-nowrap">'+esc(String(r.created_at||'').slice(0,10))+'</td>';}},
      ],
    });
  }

  // ---- detail / create ------------------------------------------------------------------
  // Mirrors fundraisers.RATIOS / INR_PER_USD (tests/test_fundraisers.py checks they match).
  var RATIOS=[[0,'No match'],[0.5,'1:2 (half of each gift)'],[1,'1:1 (each gift doubled)'],[2,'2:1 (each gift tripled)'],[3,'3:1 (each gift ×4)']];
  var INR_PER_USD=88;
  var PHOTO=null;   // a photo picked for a page that doesn't exist yet (sent after Create)
  var F=null;   // the fundraiser being shown ({fundraiser, totals, gifts, url}) or null for a new one
  function inp(name,label,val,attrs){
    return '<label class="block"><span class="block text-xs font-semibold uppercase tracking-wider text-zinc-500 mb-1">'+esc(label)+'</span>'+
      '<input name="'+name+'" value="'+aesc(val==null?'':val)+'" '+(attrs||'')+' class="w-full px-3 py-2 rounded-lg border border-zinc-200 text-sm"></label>';
  }
  function num(v){return (+v||0)===0?'':String(Math.round(+v));}
  function lab(t,hint){return '<span class="block text-xs font-semibold uppercase tracking-wider text-zinc-500 mb-1">'+esc(t)+
    (hint?' <span class="normal-case tracking-normal font-normal text-zinc-400">'+esc(hint)+'</span>':'')+'</span>';}
  function money_(name,label,sym,val,hint,dis){
    return '<label class="block">'+lab(label,hint)+'<div class="flex items-center rounded-lg border border-zinc-200 '+(dis?'bg-zinc-50':'bg-white')+'">'+
      '<span class="pl-3 text-zinc-400 text-sm">'+sym+'</span><input name="'+name+'" type="number" min="0" step="1" inputmode="numeric" value="'+aesc(val)+'"'+
      (dis?' readonly tabindex="-1"':'')+' class="w-full px-2 py-2 rounded-lg text-sm bg-transparent outline-none" placeholder="'+(/no cap/.test(hint||'')?'no cap':'')+'"></div></label>';
  }
  function ratioSel(name,val,dis){
    var v=+val||0, known=RATIOS.some(function(r){return r[0]===v;});
    return '<label class="block">'+lab('Match ratio')+'<select name="'+name+'"'+(dis?' disabled':'')+' class="w-full px-3 py-2 rounded-lg border border-zinc-200 text-sm '+(dis?'bg-zinc-50':'bg-white')+'">'+
      (known?'':'<option value="'+v+'" selected>'+esc(v+':1 (not allowed, pick another)')+'</option>')+
      RATIOS.map(function(r){return '<option value="'+r[0]+'"'+(r[0]===v?' selected':'')+'>'+esc(r[1])+'</option>';}).join('')+'</select></label>';
  }
  function matchBox(f,sfx,sym,lbl,dis,extra){
    return '<div class="rounded-lg border border-zinc-200 p-3 space-y-2"><div class="text-sm font-semibold">'+lbl+'</div>'+(extra||'')+
      money_('goal_'+sfx,'Goal',sym,num(f['goal_'+sfx]),'',dis)+ratioSel('match_ratio_'+sfx,f['match_ratio_'+sfx],dis)+
      '<div class="grid grid-cols-2 gap-2">'+money_('match_cap_'+sfx,'Total match cap',sym,num(f['match_cap_'+sfx]),'blank = no cap',dis)+
      money_('match_per_gift_'+sfx,'Per-gift cap',sym,num(f['match_per_gift_'+sfx]),'blank = no cap',dis)+'</div></div>';
  }
  function totalsCard(t,cur,f){
    var x=t[cur]; if(!x||!(x.goal||x.raised))return '';
    var goal=x.goal||Math.max(x.total,1), rw=Math.min(100,x.raised/goal*100), mw=Math.min(100-rw,x.matched/goal*100);
    return '<div class="card ring-soft p-4"><div class="text-xs font-semibold uppercase tracking-wider text-zinc-500 mb-2">'+(cur==='INR'?'AF India · ₹':'AF USA · $')+'</div>'+
      '<div class="grid grid-cols-3 gap-3 tabular-nums"><div><div class="text-xs text-zinc-500">Raised</div><div class="text-xl font-bold">'+full(x.raised,cur)+'</div></div>'+
      '<div><div class="text-xs text-zinc-500">Matched'+(x.ratio?' ('+ratio(x.ratio)+')':'')+'</div><div class="text-xl font-bold">'+(x.ratio?full(x.matched,cur):'—')+'</div></div>'+
      '<div><div class="text-xs text-zinc-500">Total</div><div class="text-xl font-bold text-teal-700">'+full(x.total,cur)+'</div></div></div>'+
      '<div class="flex h-3 rounded-full bg-zinc-100 overflow-hidden mt-3"><i style="width:'+rw+'%" class="block bg-teal-600"></i><i style="width:'+mw+'%" class="block bg-amber-400"></i></div>'+
      '<div class="flex justify-between text-xs text-zinc-500 mt-1"><span>'+(x.goal?Math.round(x.total/x.goal*100)+'% of '+full(x.goal,cur):'No goal')+'</span><span>'+x.donors+' gift'+(x.donors===1?'':'s')+
      (x.match_left!=null?' · '+full(x.match_left,cur)+' of match left':'')+(x.match_paid?' · '+full(x.match_paid,cur)+' of the match paid':'')+'</span></div></div>';
  }

  function renderFundraiser(id){
    if(id==='new'){F=null;return draw();}
    busy(); run('getFundraiser',[id],function(d){F=d;draw();});
  }

  function draw(){
    var f=F?F.fundraiser:{home:'india',show_supporters:'1',show_pitch:'1',monthly:'1'}, isNew=!F,
      usa=f.home==='usa', photoSrc=isNew?(PHOTO||''):(F.photo||''), ap=!!(F&&F.can_approve), ed=_canEdit()&&(isNew||f.status==='pending'||ap);
    var h='<div class="mb-4"><a onclick="_back(\'fundraisers\')" class="text-sm text-teal-700 hover:underline cursor-pointer">← Fundraisers</a>'+
      '<div class="mt-2 flex flex-wrap items-center justify-between gap-3"><h1 class="text-2xl font-semibold">'+(isNew?'New fundraiser':esc(f.title))+' '+(isNew?'':pill(f.status))+'</h1>';
    if(!isNew){
      // Before approval the public address shows "not open yet", so the team gets a preview link instead.
      h+='<div class="flex flex-wrap gap-2">'+(F.preview_url
        ?'<a href="'+aesc(F.preview_url)+'" target="_blank" rel="noopener" title="How the page will look once approved. Anyone with this link can see it; the Give button stays off until approval." class="px-3 py-2 rounded-lg border border-zinc-200 text-sm hover:bg-zinc-50">Preview page ↗</a>'
        :'<a href="'+aesc(F.url)+'" target="_blank" rel="noopener" class="px-3 py-2 rounded-lg border border-zinc-200 text-sm hover:bg-zinc-50">Open public page ↗</a>');
      if(ap){
        var b=function(st,lbl,cls){return '<button onclick="_frStatus(\''+st+'\')" class="px-3 py-2 rounded-lg text-sm '+cls+'">'+lbl+'</button>';};
        if(f.status==='pending')h+=b('live','Approve and publish','bg-teal-700 text-white hover:bg-teal-800')+b('rejected','Reject','border border-zinc-200 hover:bg-zinc-50');
        if(f.status==='live')h+=b('closed','Close','border border-zinc-200 hover:bg-zinc-50');
        if(f.status==='closed'||f.status==='rejected')h+=b('live','Reopen','border border-zinc-200 hover:bg-zinc-50');
      }
      h+='</div>';
    }
    h+='</div>'+(isNew?'':'<div class="text-sm text-zinc-500 mt-1">'+esc(F.url)+(f.created_by?' · created by '+esc(f.created_by):'')+'</div>'+
      (!ap&&f.status==='pending'?'<div class="text-sm text-amber-700 mt-1">An admin or someone on the fundraising team approves this page before it goes live.</div>':''))+'</div>';
    if(!isNew) h+='<div class="grid md:grid-cols-2 gap-4 mb-6">'+totalsCard(F.totals,usa?'USD':'INR',f)+'</div>';
    h+='<form id="frform" onsubmit="return _frSave(event)" class="card ring-soft p-5 space-y-4 mb-6"><div class="grid md:grid-cols-2 gap-4">'+
      inp('title','Title',f.title,'required maxlength="120"')+inp('ends_on','Last day to give (optional)',f.ends_on,'type="date"'+(isNew||!f.ends_on||f.ends_on>=today()?' min="'+today()+'"':''))+
      inp('organiser_name','Organiser',f.organiser_name,'maxlength="100"')+inp('organiser_email','Organiser email',f.organiser_email,'type="email" maxlength="120"')+
      inp('message_for','Givers\' messages are for (optional)',f.message_for,'maxlength="60" placeholder="The organiser\'s first name if blank, e.g. Asha"')+'</div>'+
      '<label class="block"><span class="block text-xs font-semibold uppercase tracking-wider text-zinc-500 mb-1">Story</span><textarea name="story" rows="5" maxlength="4000" class="w-full px-3 py-2 rounded-lg border border-zinc-200 text-sm">'+esc(f.story||'')+'</textarea></label>'+
      '<div class="grid md:grid-cols-2 gap-4">'+
      '<label class="block">'+lab('Charity','one per fundraiser; can\'t change once it has gifts')+'<select name="home" onchange="_frHome(this.value)" class="w-full px-3 py-2 rounded-lg border border-zinc-200 text-sm">'+
        '<option value="india"'+(!usa?' selected':'')+'>₹ Avanti Fellows (India) · Indian citizens · 80G</option><option value="usa"'+(usa?' selected':'')+'>$ Avanti Fellows USA · everyone · 501(c)(3)</option></select></label>'+
      inp('match_name','Matching donor (shown on the page)',f.match_name,'maxlength="120" placeholder="Needed if there is a match"')+
      inp('match_account_id','Matching donor\'s account (optional)',f.match_account_id,'maxlength="64" placeholder="ACC-… · their own gifts here pay the match"')+'</div>'+
      '<div id="box-inr"'+(usa?' hidden':'')+'>'+matchBox(f,'inr','₹','Goal and match · rupees')+'</div>'+
      '<div id="box-usd"'+(usa?'':' hidden')+'>'+matchBox(f,'usd','$','Goal and match · dollars')+'</div>'+
      '<p class="text-xs text-zinc-500">Matched = the gifts on this page (each counted up to the per-gift cap) × the ratio, up to the total cap. Only gifts made on this page count, and refunds drop out. When the matching donor\'s account is set, their own gifts on the page pay the match: they are not counted as raised, nor matched again.</p>'+
      amountsBox(f,usa)+
      '<div>'+lab('Photo','shown at the top of the page; location data is removed')+'<div class="flex items-center gap-3">'+
        '<img id="fr-photo" class="h-20 w-32 object-cover rounded-lg border border-zinc-200'+(photoSrc?'':' hidden')+'" src="'+aesc(photoSrc)+'" alt="">'+
        (ed?'<input type="file" accept="image/*" onchange="_frPhoto(this)" class="text-sm">'+(photoSrc?'<button type="button" onclick="_frPhoto(null)" class="text-sm text-rose-700 hover:underline">Remove</button>':''):'')+'</div></div>'+
      '<label class="flex items-center gap-2 text-sm"><input type="checkbox" name="show_supporters"'+(f.show_supporters==='1'?' checked':'')+'> List supporters on the page (first name and amount, only for donors who tick the box)</label>'+
      '<label class="flex items-center gap-2 text-sm"><input type="checkbox" name="show_pitch"'+(f.show_pitch!==''?' checked':'')+'> Show the Avanti story below the organiser\'s (edited on <a onclick="go(\'fundraiser-content\',\''+(usa?'usa':'india')+'\')" class="text-teal-700 underline cursor-pointer">Page content</a>)</label>'+
      (ed?'<div><button class="px-4 py-2 rounded-lg bg-teal-700 text-white text-sm hover:bg-teal-800">'+(isNew?'Create (waits for review)':'Save changes')+'</button></div>':'')+'</form>';
    if(!isNew){
      var g=F.gifts||[];
      h+='<h2 class="text-lg font-semibold mb-2">Gifts on this page <span class="text-zinc-400 font-normal">'+g.length+'</span></h2>'+
        (g.length?'<div class="card ring-soft overflow-x-auto"><table class="w-full text-sm"><thead><tr class="text-left text-xs uppercase text-zinc-500"><th class="p-2">Date</th><th class="p-2">Donor</th><th class="p-2 text-right">Amount</th><th class="p-2">Counts</th></tr></thead><tbody>'+
          g.map(function(x){var cur=(x.currency||'').toUpperCase(), bad=(x.tag_type==='Reimbursement'||x.tag_type==='Not a donation'||/pending|failed/.test(x.source||''));
            return '<tr class="border-t border-zinc-100"><td class="p-2 whitespace-nowrap">'+esc(x.date)+'</td><td class="p-2">'+(x.account_id?'<a onclick="go(\'donor\',\''+esc(x.account_id)+'\')" class="text-teal-700 hover:underline cursor-pointer" title="Open this donor\'s account">'+esc(x.donor_name||'—')+'</a>':esc(x.donor_name||'—'))+(x.gift_for?' <span class="text-[11px] text-zinc-500">for '+esc(x.gift_for)+'</span>':'')+(x.show_name==='1'?' <span class="text-[11px] text-zinc-400">listed</span>':'')+'</td><td class="p-2 text-right tabular-nums">'+full(x.amount,cur)+'</td><td class="p-2">'+(bad?'<span class="text-zinc-400">No ('+esc(x.tag_type||x.source)+')</span>':(f.match_account_id&&x.account_id===f.match_account_id&&+f['match_ratio_'+(cur==='USD'?'usd':'inr')]?'<span class="text-amber-700" title="The matching donor\'s own gift: it pays the match">Pays the match</span>':'Yes'))+'</td></tr>';}).join('')+
          '</tbody></table></div>':'<div class="text-sm text-zinc-500">No gifts yet.</div>');
    }
    setView(h);
  }
  window._frHome=function(home){
    document.getElementById('box-inr').hidden=home==='usa'; document.getElementById('box-usd').hidden=home!=='usa';
    var sym=home==='usa'?'$':'₹'; document.querySelectorAll('#fr-amounts .sym').forEach(function(x){x.textContent=sym;});
  };
  // The give form's amount buttons. Blank = the charity's own (Fundraisers › Page content), shown as the placeholder.
  function amountsBox(f,usa){
    var d=(F&&F.default_amounts)||{}, sym=usa?'$':'₹';
    function row(name,label,ph){return '<label class="block">'+lab(label,'comma-separated; blank = the charity\'s')+
      '<div class="flex items-center rounded-lg border border-zinc-200 bg-white"><span class="sym pl-3 text-zinc-400 text-sm">'+sym+'</span>'+
      '<input name="'+name+'" value="'+aesc(f[name]||'')+'" maxlength="80" placeholder="'+aesc(ph||'')+'" class="w-full px-2 py-2 rounded-lg text-sm bg-transparent outline-none"></div></label>';}
    return '<div id="fr-amounts" class="rounded-lg border border-zinc-200 p-3 space-y-2"><div class="text-sm font-semibold">Gift amounts</div>'+
      '<div class="grid md:grid-cols-2 gap-2">'+row('amounts','One-time amounts',d.amounts)+row('amounts_month','Monthly amounts',d.amounts_month)+'</div>'+
      '<label class="flex items-center gap-2 text-sm"><input type="checkbox" name="monthly"'+(f.monthly==='1'?' checked':'')+'> Offer monthly giving (givers pick Once or Monthly; each month\'s gift counts on the page up to its last day)</label>'+
      '<p class="text-xs text-zinc-500">The second amount is picked when the form opens. Givers can always choose Other.</p></div>';
  }
  function today(){return new Date(Date.now()+330*60000).toISOString().slice(0,10);}   // India date, as the server checks

  function vals(){
    var fm=document.getElementById('frform'), v={};
    ['title','ends_on','organiser_name','organiser_email','message_for','story','home','match_name','match_account_id','amounts','amounts_month'].forEach(function(k){v[k]=fm.elements[k].value;});
    v.monthly=fm.elements.monthly.checked?'1':'';
    var c=v.home==='usa'?'usd':'inr';   // only the fundraiser's own currency
    ['goal_','match_ratio_','match_cap_','match_per_gift_'].forEach(function(k){v[k+c]=fm.elements[k+c].value;});
    v.show_supporters=fm.elements.show_supporters.checked?'1':'';
    v.show_pitch=fm.elements.show_pitch.checked?'1':'';
    return v;
  }
  window._frSave=function(e){
    e.preventDefault();
    var id=F?F.fundraiser.fundraiser_id:'';
    run('saveFundraiser',[id,vals()],function(d){
      _toast(id?'Saved':'Created. It waits for review before it goes live');
      var nid=d.fundraiser.fundraiser_id;
      if(id){run('getFundraiser',[nid],function(x){F=x;draw();});}
      else if(PHOTO){var p=PHOTO;PHOTO=null;run('setFundraiserPhoto',[nid,p],function(){go('fundraiser',nid);});}
      else go('fundraiser',nid);
    });
    return false;
  };
  window._frStatus=function(st){
    var id=F.fundraiser.fundraiser_id;
    run('setFundraiserStatus',[id,st],function(d){
      var msg={live:'Live: the page is taking gifts',closed:'Closed: the page no longer takes gifts',rejected:'Rejected'}[st]||'Saved';
      if(d.emailed) msg+='\nThe organiser has been emailed the link.';
      else if(d.email_error) msg+='\nOrganiser not emailed: '+d.email_error+'.';
      _toast(msg);
      run('getFundraiser',[id],function(x){F=x;draw();});
    });
  };

  // Photo: shrunk in the browser (long side 1600px); the server re-encodes and drops EXIF.
  window._frPhoto=function(input){
    var id=F?F.fundraiser.fundraiser_id:'';
    function put(data){
      if(!id){PHOTO=data;draw();return;}
      run('setFundraiserPhoto',[id,data],function(d){F.photo=d.photo;draw();_toast(data?'Photo saved':'Photo removed');});
    }
    if(!input) return put('');
    var file=input.files&&input.files[0]; if(!file) return;
    var img=new Image(), url=URL.createObjectURL(file);
    img.onload=function(){
      var k=Math.min(1,1600/Math.max(img.width,img.height)), c=document.createElement('canvas');
      c.width=Math.round(img.width*k); c.height=Math.round(img.height*k);
      c.getContext('2d').drawImage(img,0,0,c.width,c.height); URL.revokeObjectURL(url);
      put(c.toDataURL('image/jpeg',0.85));
    };
    img.onerror=function(){_toast('That file isn\'t an image the browser can read',true);};
    img.src=url;
  };
})();
