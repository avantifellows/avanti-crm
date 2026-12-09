// Fundraisers on the account pages and the Accounts list (9 Dec 2026). Backend:
// fundraiser_links.py — getDonorFull returns p.fundraisers {gave, organised, matched,
// by_donation, came_via, count}; listDonors rows carry `fundraisers` (page titles).
// Nothing is stored: every link is read from fundraiser_gifts, so refunds and new gifts show
// up by themselves. Lives here because Preview.html may only shrink; renderDonor calls
// _frTabBtn / _frTabBody / _frCameVia by name, and account_gifts.js's _giftTag calls _frGiftChip.
(function(){
  var ST={pending:['Waiting for review','bg-amber-50 text-amber-800'], live:['Live','bg-teal-50 text-teal-700'],
          closed:['Closed','bg-zinc-100 text-zinc-600']};
  function pill(s){var p=ST[s]||[s||'—','bg-zinc-100 text-zinc-600'];
    return '<span class="text-[11px] px-1.5 py-0.5 rounded-full whitespace-nowrap '+p[1]+'">'+esc(p[0])+'</span>';}
  function F(p){return (p&&p.fundraisers)||{};}
  function open(id){return "go('fundraiser','"+aesc(id)+"')";}
  function amt(t,cur,k){var x=(t||{})[cur]||{};return x[k]?esc(money(x[k],cur)):'<span class="text-zinc-300">—</span>';}
  function card(title,sub,inner){
    return '<div class="card ring-soft mb-4 overflow-hidden"><div class="px-5 py-4 border-b border-zinc-100"><div class="font-semibold">'+title+'</div>'+
      (sub?'<div class="text-xs text-zinc-400 mt-0.5">'+sub+'</div>':'')+'</div>'+inner+'</div>';
  }

  // Tab button: only on accounts tied to a fundraiser, so most accounts don't get an empty tab.
  window._frTabBtn=function(tb,p){var n=F(p).count||0;return n?tb('fundraisers','Fundraisers',n):'';};

  // Header chip: the account's first gift was on a fundraiser page.
  window._frCameVia=function(p){
    var v=F(p).came_via;if(!v)return '';
    return '<span onclick="'+open(v.fundraiser_id)+'" class="cursor-pointer text-xs px-2 py-0.5 rounded-full bg-fuchsia-50 text-fuchsia-800 border border-fuchsia-100 hover:border-fuchsia-300 whitespace-nowrap" title="Their first gift'+(v.date?' ('+esc(v.date)+')':'')+' was on this fundraiser page. Open the fundraiser">🎈 Came in via '+esc(v.title)+'</span>';
  };

  // Gift rows (Asks & Giving and the other giving tables): "via <page>" after the tag.
  window._frGiftChip=function(r){
    var m=((F(window._dP).by_donation)||{})[r&&r.donation_id];if(!m)return '';
    return ' <span onclick="event.stopPropagation();'+open(m.fundraiser_id)+'" class="cursor-pointer inline-flex text-xs px-2 py-0.5 rounded-full bg-fuchsia-50 text-fuchsia-800 hover:underline" title="Given on this fundraiser page. Open the fundraiser">via '+esc(m.title)+'</span>';
  };

  window._frTabBody=function(p){
    var f=F(p),h='';
    if(!(f.count||0))return '<div class="card ring-soft p-8 text-center text-sm text-zinc-400 mb-4">Not tied to any fundraiser.</div>';
    if(f.came_via)h+='<div class="card ring-soft p-4 mb-4 bg-fuchsia-50/40 border border-fuchsia-100 text-sm">🎈 Came in through <a onclick="'+open(f.came_via.fundraiser_id)+'" class="text-teal-700 hover:underline cursor-pointer font-medium">'+esc(f.came_via.title)+'</a>: their first gift'+(f.came_via.date?' ('+esc(f.came_via.date)+')':'')+' was on that page.</div>';
    var g=f.gave||[];
    if(g.length){
      h+=card('Gave through <span class="text-zinc-400 font-normal">· '+g.length+'</span>','Gifts this account made on a fundraiser page. Already in its giving on Asks &amp; Giving.',
        '<div class="overflow-x-auto scroll-thin"><table class="modern"><thead><tr><th>Date</th><th>Fundraiser</th><th class="text-right">Amount</th><th>Counts</th></tr></thead><tbody>'+
        g.map(function(x){return '<tr class="click" title="Open the fundraiser" onclick="'+open(x.fundraiser_id)+'"><td class="num text-zinc-500 whitespace-nowrap">'+esc(x.date)+'</td>'+
          '<td class="font-medium">'+esc(x.title)+(x.monthly?' <span class="text-[11px] text-zinc-400">monthly</span>':'')+'</td>'+
          '<td class="text-right num">'+esc(money(x.amount,x.currency))+'</td>'+
          '<td>'+(x.counts?'Yes':'<span class="text-zinc-400" title="Refunded, still clearing, or after the page ended">No</span>')+'</td></tr>';}).join('')+
        '</tbody></table></div>');
    }
    function pages(xs,title,sub,cols){
      if(!xs.length)return '';
      return card(title+' <span class="text-zinc-400 font-normal">· '+xs.length+'</span>',sub,
        '<div class="overflow-x-auto scroll-thin"><table class="modern"><thead><tr><th>Fundraiser</th><th>Status</th>'+cols.map(function(c){return '<th class="text-right">'+c[0]+'</th>';}).join('')+'<th>Ends</th></tr></thead><tbody>'+
        xs.map(function(x){return '<tr class="click" title="Open the fundraiser" onclick="'+open(x.fundraiser_id)+'"><td class="font-medium">'+esc(x.title)+'</td><td>'+pill(x.status)+'</td>'+
          cols.map(function(c){return '<td class="text-right num">'+c[1](x.totals)+'</td>';}).join('')+
          '<td class="num text-zinc-500 whitespace-nowrap">'+esc(x.ends_on||'—')+'</td></tr>';}).join('')+
        '</tbody></table></div>');
    }
    function donors(t){var n=((t.INR||{}).donors||0)+((t.USD||{}).donors||0);return n?String(n):'<span class="text-zinc-300">—</span>';}
    h+=pages(f.organised||[],'Organised','Pages run by one of this account\'s contacts. Raised = other people\'s gifts: soft credit, counted in the givers\' accounts, not in this one\'s giving.',
      [['Raised ₹',function(t){return amt(t,'INR','raised');}],['Raised $',function(t){return amt(t,'USD','raised');}],['Donors',donors]]);
    h+=pages(f.matched||[],'Matched','Pages this account matches. Matched = what the page\'s terms come to on its gifts so far, not money received.',
      [['Matched ₹',function(t){return amt(t,'INR','matched');}],['Matched $',function(t){return amt(t,'USD','matched');}]]);
    return h;
  };

  // Accounts list: a "Came via fundraiser" filter. renderDonors builds its config inline in
  // Preview.html, so the filter is added here by wrapping the list engine for that one list.
  var FILTER={id:'frvia', label:'Came via fundraiser', type:'select', allLabel:'Any',
    optionsFrom:function(l){var s={};l.forEach(function(d){(d.fundraisers||[]).forEach(function(t){s[t]=1;});});return Object.keys(s).sort();},
    match:function(d,v){return (d.fundraisers||[]).indexOf(v)>=0;}, chip:function(v){return 'Via · '+v;}};
  var orig=window._renderListView;
  if(typeof orig==='function'){
    window._renderListView=function(cfg){
      if(cfg&&cfg.key==='dnr'&&cfg.filters&&!cfg.filters.some(function(x){return x&&x.id==='frvia';})){
        var i=cfg.filters.findIndex(function(x){return x&&x.id==='vehicle';});
        cfg.filters.splice(i<0?cfg.filters.length:i+1,0,FILTER);
      }
      return orig.apply(this,arguments);
    };
  }
})();
