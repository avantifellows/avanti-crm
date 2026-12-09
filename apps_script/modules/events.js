// Event page (#event/<id>): counts, the guest list, and a status menu per guest.
// Backend: getEventFull (server.py) to read, event_attendance_rpc.setEventAttendance to write,
// event_profiles.getEventGuestProfiles for each guest's giving, owner and profile blurb (loaded
// after the list draws; editors only, so a viewer just sees the list without those columns).
// Lives here because Preview.html is past 8k lines and may only shrink; the server inlines every
// apps_script/modules/*.js into the page. route() calls renderEventDetail by name, so defining it
// here replaces the old counts-only page.
(function(){
  var ST=[['invited','Invited'],['rsvped',"RSVP'd"],['attended','Attended'],['declined','Declined']];
  var RANK={attended:0,rsvped:1,declined:2,invited:3};
  var P=null, EID='', X={};

  // getEventFull lists one row per attendance row, and an older load can leave a person on an
  // event twice (an `invited` row and an `attended` row). Show each person once, at their
  // furthest status; the next save collapses the duplicates server-side.
  function guests(){
    var best={};
    (P.attendees||[]).forEach(function(a){
      var k=a.contact_id||('name:'+a.name), r=RANK[(a.status||'').toLowerCase()];
      if(r==null)r=9;
      if(!best[k]||r<best[k]._r)best[k]=Object.assign({},a,{_r:r});
    });
    return Object.keys(best).map(function(k){return best[k];})
      .sort(function(x,y){return x._r-y._r||String(x.name).localeCompare(String(y.name));});
  }

  function sel(g){
    var cur=(g.status||'').toLowerCase();
    var o=ST.map(function(s){return '<option value="'+s[0]+'"'+(s[0]===cur?' selected':'')+'>'+s[1]+'</option>';}).join('');
    return '<select aria-label="Status for '+esc(g.name)+'" data-cid="'+esc(g.contact_id)+'" onchange="_evSet(this)" '+
      'class="text-sm border border-zinc-200 rounded-md px-2 py-1 bg-white hover:border-teal-400">'+o+
      '<option value="">Remove from event</option></select>';
  }

  function draw(){
    var e=P.event||{}, gs=guests(), nm=e.name||'';
    var n=function(st){return gs.filter(function(g){return (g.status||'').toLowerCase()===st;}).length;};
    var h='<div class="mb-4"><a onclick="_back(\'events\')" class="text-sm text-teal-700 hover:underline cursor-pointer">← Back</a>'+
      '<div class="mt-2 flex flex-wrap items-center justify-between gap-3"><h1 class="text-2xl font-semibold">'+esc(nm)+'</h1>'+
      // The printable guest book (event_profiles.py): opens in a tab and brings up Save as PDF.
      '<a href="/event-profiles/'+encodeURIComponent(e.event_id||'')+'?print=1" target="_blank" rel="noopener" '+
      'class="px-3 py-1.5 rounded-lg border border-teal-300 text-teal-800 text-sm hover:bg-teal-50">Download attendee profiles</a></div>'+
      '<div class="mt-1 text-sm text-zinc-500">'+esc(e.location||'')+' · '+esc(e.entity||'')+' · '+esc(e.year||'')+'</div></div>';
    // Each count opens the Contacts view filtered to this event + that status.
    var card=function(status,label,k){var dis=!k;
      var args=(JSON.stringify(nm)+','+JSON.stringify(status||'')).replace(/'/g,'&#39;');
      return '<button '+(dis?'disabled ':'onclick=\'_openEventInContacts('+args+')\' ')+'class="flex-1 min-w-[130px] text-left px-4 py-3 rounded-xl border '+
        (dis?'border-zinc-100 text-zinc-300 cursor-default':'border-zinc-200 hover:border-teal-300 hover:bg-teal-50/40 cursor-pointer')+
        '"><div class="text-2xl font-semibold">'+k+'</div><div class="text-sm '+(dis?'':'text-zinc-600')+'">'+label+(dis?'':' <span class="text-teal-700">→</span>')+'</div></button>';};
    h+='<div class="flex flex-wrap gap-3 mb-6">'+card('','All guests',gs.length)+card('attended','Attended',n('attended'))+
      card('rsvped',"RSVP'd",n('rsvped'))+card('declined','Declined',n('declined'))+card('invited','Invited',n('invited'))+'</div>';
    h+='<div class="flex flex-wrap items-end justify-between gap-3 mb-2"><h2 class="text-lg font-semibold">Guests</h2>'+
      '<div class="relative w-full sm:w-80"><label for="evAdd" class="sr-only">Add a guest</label>'+
      '<input id="evAdd" autocomplete="off" placeholder="Add a guest — search contacts" oninput="_evSearch(this.value)" '+
      'class="w-full text-sm border border-zinc-200 rounded-lg px-3 py-2 focus:outline-none focus:border-teal-500">'+
      '<div id="evAddList" class="absolute z-20 left-0 right-0 mt-1 bg-white border border-zinc-200 rounded-lg shadow-lg max-h-72 overflow-y-auto" hidden></div></div></div>';
    if(!gs.length){
      h+='<div class="text-sm text-zinc-500 border border-dashed border-zinc-200 rounded-xl p-6 text-center">No guests yet. Search above to add the first one.</div>';
    } else {
      h+='<div class="overflow-x-auto border border-zinc-200 rounded-xl"><table class="w-full text-sm"><thead class="bg-zinc-50 text-zinc-500 text-left">'+
        '<tr><th class="px-3 py-2 font-medium">Name</th><th class="px-3 py-2 font-medium">Organisation</th>'+
        '<th class="px-3 py-2 font-medium text-right">Giving (lifetime)</th><th class="px-3 py-2 font-medium">Owner</th><th class="px-3 py-2 font-medium">Status</th></tr></thead><tbody>'+
        gs.map(function(g){
          var x=X[g.contact_id]||{};
          var link=g.contact_id?'<a class="text-teal-800 hover:underline cursor-pointer" onclick="go(\'contact\',\''+esc(g.contact_id)+'\')">'+esc(g.name)+'</a>':esc(g.name);
          var pic=x.photo?'<img src="'+esc(x.photo)+'" alt="" loading="lazy" class="w-8 h-8 rounded-full object-cover border border-zinc-200 shrink-0">':'';
          var pill=function(t,c){return ' <span class="ml-1 text-[11px] font-semibold px-1.5 py-0.5 rounded-full '+c+'">'+esc(t)+'</span>';};
          var chip=(x.college?pill(x.college,'bg-amber-50 text-amber-800'):'')+(x.alum?pill('Avanti alum','bg-amber-50 text-amber-800'):'')+
            (x.collaborator?pill('Collaborator','bg-zinc-100 text-zinc-700'):'');
          // Who they came with: the partner's name under the role, so couples read together.
          var partner=x.partner?'<div class="text-xs text-zinc-500">Partner: '+esc(x.partner)+'</div>':'';
          // The profile blurb, two lines; the full text is on hover and on the contact page.
          var blurb=x.summary?'<div class="mt-1 text-xs text-zinc-600 max-w-xl" title="'+aesc(x.summary)+'" style="display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden">'+esc(x.summary)+'</div>':'';
          var talk=x.talk?'<div class="mt-0.5 text-xs text-teal-800 max-w-xl"><b>Open with:</b> '+esc(x.talk)+'</div>':'';
          return '<tr class="border-t border-zinc-100 align-top"><td class="px-3 py-2"><div class="flex gap-2">'+pic+'<div class="min-w-0">'+link+chip+(g.role?'<div class="text-xs text-zinc-500">'+esc(g.role)+'</div>':'')+partner+blurb+talk+'</div></div>'+
            '</td><td class="px-3 py-2 text-zinc-600">'+esc(g.org||g.account||'')+'</td>'+
            '<td class="px-3 py-2 text-right whitespace-nowrap tabular-nums">'+(x.giving?esc(String(x.giving)):'<span class="text-zinc-300">—</span>')+'</td>'+
            '<td class="px-3 py-2 text-zinc-600 whitespace-nowrap">'+(x.owner?esc(x.owner):'<span class="text-zinc-300">—</span>')+'</td>'+
            '<td class="px-3 py-2">'+(g.contact_id?sel(g):'<span class="text-zinc-400">no contact</span>')+'</td></tr>';
        }).join('')+'</tbody></table></div>';
    }
    h+='<div class="mt-3 text-sm text-zinc-500">Changing a status saves straight away and is logged. A count above opens the <b>Contacts</b> view for that group, with search, filters and CSV export.</div>';
    setView(h);
  }

  window.renderEventDetail=function(eid){busy();X={};run('getEventFull',[eid],function(p){P=p;EID=eid;draw();
    // Second, slower call (it reads every contact's giving); redraw in place when it lands.
    google.script.run.withSuccessHandler(function(r){if(EID!==eid)return;X=r||{};var y=window.scrollY||0;draw();window.scrollTo(0,y);})
      .withFailureHandler(function(){}).getEventGuestProfiles(eid);});};

  // Save one guest's status, then redraw from the cached payload (no reload, scroll kept).
  window._evSet=function(el,cid,status,name,org){
    if(el&&el.dataset){cid=el.dataset.cid;status=el.value;el.disabled=true;}
    runF('setEventAttendance',[EID,cid,status],function(r){
      var prev=(P.attendees||[]).filter(function(a){return a.contact_id===cid;})[0]||{};
      P.attendees=(P.attendees||[]).filter(function(a){return a.contact_id!==cid;});
      if(r.status)P.attendees.push({contact_id:cid,name:r.name||name||prev.name||'',org:org||prev.org||'',role:prev.role||'',account:prev.account||'',status:r.status});
      var y=window.scrollY||0;draw();window.scrollTo(0,y);
      _toast(r.status?(r.name+': '+(ST.filter(function(s){return s[0]===r.status;})[0]||['',''])[1]):(r.name+' removed from the event'));
    },function(){var y=window.scrollY||0;draw();window.scrollTo(0,y);});
  };

  var timer=null;
  window._evSearch=function(q){
    clearTimeout(timer);
    var box=document.getElementById('evAddList');
    q=String(q||'').trim();
    if(q.length<2){box.hidden=true;return;}
    timer=setTimeout(function(){run('searchContacts',[q],function(r){
      var on={};(P.attendees||[]).forEach(function(a){on[a.contact_id]=1;});
      var cs=((r&&r.contacts)||[]).filter(function(c){return !_arch(c.archived);}).slice(0,12);
      box.innerHTML=cs.length?cs.map(function(c){
        var already=on[c.contact_id];
        return '<button '+(already?'disabled ':'')+'class="block w-full text-left px-3 py-2 text-sm '+(already?'text-zinc-400 cursor-default':'hover:bg-teal-50')+'" '+
          (already?'':'onclick=\'_evAddPick('+JSON.stringify(c.contact_id).replace(/'/g,'&#39;')+','+JSON.stringify(c.full_name).replace(/'/g,'&#39;')+','+JSON.stringify(c.organisation||'').replace(/'/g,'&#39;')+')\'')+'>'+
          esc(c.full_name)+(c.organisation?' <span class="text-zinc-500">· '+esc(c.organisation)+'</span>':'')+(already?' <span class="text-xs">(already on the list)</span>':'')+'</button>';
      }).join(''):'<div class="px-3 py-2 text-sm text-zinc-500">No contact matches. Add them on the Contacts page first.</div>';
      box.hidden=false;
    });},250);
  };
  window._evAddPick=function(cid,name,org){
    var box=document.getElementById('evAddList'), inp=document.getElementById('evAdd');
    if(box)box.hidden=true; if(inp)inp.value='';
    _evSet(null,cid,'invited',name,org);
  };
})();
