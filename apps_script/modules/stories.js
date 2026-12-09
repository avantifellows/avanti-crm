// Student stories page (#stories). Backend: student_stories.py.
// Lives in its own file because Preview.html is past 8k lines and may only shrink; the server
// inlines every apps_script/modules/*.js into the page (server._index_html). A module registers
// its rail entry in NAV and its renderer in window._PAGES, which route() falls through to.
(function(){
  var i=NAV.findIndex(function(n){return n.key==='comms';});
  NAV.splice(i+1,0,{key:'stories',label:'Student stories',icon:icon('user')});
  (window._PAGES=window._PAGES||{}).stories=renderStories;

  var STATUS={matched:['Matched','bg-teal-50 text-teal-700'], review:['Needs review','bg-amber-50 text-amber-800'],
              unmatched:['Not found','bg-rose-50 text-rose-700'], manual:['Set by hand','bg-zinc-100 text-zinc-700']};
  function pill(st){var s=STATUS[st]||[st||'—','bg-zinc-100 text-zinc-600'];
    return '<span class="text-[11px] px-1.5 py-0.5 rounded-full '+s[1]+'">'+esc(s[0])+'</span>';}
  function day(ts){return String(ts||'').slice(0,10);}
  // Kind of story: a Comms-written story from a Drive doc is the FORMAL one; Discord stories are
  // a staff post the AI read; Tagged is a student someone added to a field post.
  // [label, pill classes, edge colour]. The edge is the coloured bar down the left of a row / card.
  var KIND={drive:['Formal','bg-teal-700 text-white','#0f766e'], discord:['Discord','bg-amber-100 text-amber-800','#f59e0b'],
            tag:['Tagged','bg-indigo-100 text-indigo-700','#6366f1']};
  var KIND_ORDER={drive:0, tag:1, discord:2};   // a student's formal story leads their group
  function kind(r){return (KIND[r.source]||[r.source])[0];}
  function edge(src){return (KIND[src]||[0,0,'#d4d4d8'])[2];}
  function kindPill(r,n){var k=KIND[r.source]||[r.source,'bg-zinc-100 text-zinc-600'];
    return '<span class="text-[11px] px-1.5 py-0.5 rounded-full '+k[1]+'">'+esc(k[0])+(n>1?' ×'+n:'')+'</span>';}

  // One row per STUDENT: their stories grouped by matched student_id, or — not matched yet — by
  // name + centre as written. The row shows the lead story (formal first, else the newest) and a
  // pill per kind; clicking a group opens all its stories together.
  function _norm(x){return String(x||'').toLowerCase().replace(/[^a-z]+/g,' ').trim();}
  function groupKey(r){return r.student_id?'s:'+r.student_id:'n:'+_norm(r.student_name)+'|'+_norm(r.centre);}
  function groupRows(all){
    var by={}, order=[];
    all.forEach(function(r){var k=groupKey(r); if(!by[k]){by[k]=[];order.push(k);} by[k].push(r);});
    return order.map(function(k){
      var st=by[k].slice().sort(function(a,b){return (KIND_ORDER[a.source]-KIND_ORDER[b.source])||String(b.posted_at||'').localeCompare(String(a.posted_at||''));});
      var lead=st[0], counts={};
      st.forEach(function(x){counts[x.source]=(counts[x.source]||0)+1;});
      return {gkey:k, stories:st, lead:lead, story_id:lead.story_id, student_name:lead.student_name, centre:lead.centre,
        outcome:lead.outcome||(st.find(function(x){return x.outcome;})||{}).outcome||'', donor:(st.find(function(x){return x.donor;})||{}).donor||'',
        student_id:lead.student_id, match_status:lead.match_status, match_candidates:lead.match_candidates,
        posted_at:st.map(function(x){return x.posted_at||'';}).sort().pop(), counts:counts,
        kinds:Object.keys(counts).map(function(src){return (KIND[src]||[src])[0];}), sources:Object.keys(counts),
        nphotos:st.reduce(function(a,x){return a+(x.photos||[]).length;},0),
        text:st.map(function(x){return [x.student_name,x.author,x.story_text].join(' ');}).join(' ')};
    });
  }
  // Story text with its links clickable: markdown [label](url) (the Drive docs) and bare URLs
  // (Discord). Everything else is escaped.
  function linkify(t){
    t=String(t||''); var out='',last=0,m,re=/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)|(https?:\/\/[^\s<>()]+)/g;
    while((m=re.exec(t))){
      var url=m[2]||m[3], lab=m[1]||m[3], tail='';
      if(m[3]){var p=url.match(/[.,;:!?]+$/); if(p){tail=p[0];url=url.slice(0,-tail.length);lab=url;}}
      out+=esc(t.slice(last,m.index))+'<a href="'+aesc(url)+'" target="_blank" rel="noopener" class="text-teal-700 underline break-all">'+esc(lab)+'</a>'+esc(tail);
      last=re.lastIndex;
    }
    return out+esc(t.slice(last));
  }
  // Where a photo opens: the full-size original through the CRM (/comms-img, login-gated), or —
  // for an image pasted inside a story doc (id sdocimg-<doc id>-<n>, no original) — that doc.
  function photoHref(u){var fid=String(u||'').split('/').pop();
    if(fid.indexOf('sdocimg-')===0) return 'https://docs.google.com/document/d/'+fid.slice(8,fid.lastIndexOf('-'))+'/edit';
    return '/comms-img/'+encodeURIComponent(fid);}

  function renderStories(){
    _renderListView({
      key:'ss', rpc:'listStudentStories',
      extract:function(d){window._ssAll=(d||{}).rows||[]; return groupRows(window._ssAll);},
      title:'Student stories',
      subtitle:'Stories about named students from #student-stories, field posts and comms docs — tagged to the student database',
      headerExtra:(window.ME&&ME.can_admin)?'<button onclick="_ssSync(this)" class="px-3 py-2 rounded-lg border border-zinc-200 text-sm hover:bg-zinc-50">Sync now</button>':'',
      searchPlaceholder:'Search student / centre / outcome / story…',
      searchText:function(r){return [r.centre,r.outcome,r.donor,r.text].join(' ');},
      tabs:[
        {key:'all', label:'All', filter:function(){return true;}},
        {key:'matched', label:'Matched', filter:function(r){return r.student_id;}},
        {key:'todo', label:'Not matched', filter:function(r){return !r.student_id;}},
      ],
      filters:[
        {id:'status', label:'Match', type:'select', allLabel:'Any match status',
         options:[{value:'',label:'Any match status'}].concat(Object.keys(STATUS).map(function(k){return {value:k,label:STATUS[k][0]};})),
         match:function(r,v){return r.match_status===v;}, chip:function(v){return 'Match · '+(STATUS[v]||[v])[0];}},
        {id:'centre', label:'Centre', type:'multi', optionsFrom:function(l){return distinctOptions(l,'centre');},
         match:function(r,v){return v.indexOf(r.centre||'')>=0;}, chip:function(v){return 'Centre · '+v;}},
        {id:'donor', label:'Donor', type:'multi', optionsFrom:function(l){return distinctOptions(l,'donor');},
         match:function(r,v){return v.indexOf(r.donor||'')>=0;}, chip:function(v){return 'Donor · '+v;}},
        {id:'kind', label:'Kind', type:'multi', optionsFrom:function(){return Object.keys(KIND).map(function(k){return KIND[k][0];});},
         match:function(r,v){return r.kinds.some(function(k){return v.indexOf(k)>=0;});}, chip:function(v){return 'Kind · '+v;}},
        {id:'source', label:'Source', type:'select', allLabel:'Any source',
         options:[{value:'',label:'Any source'},{value:'discord',label:'Discord (AI-read)'},{value:'tag',label:'Tagged by hand'},{value:'drive',label:'Drive doc'}],
         match:function(r,v){return r.sources.indexOf(v)>=0;}, chip:function(v){return 'Source · '+v;}},
      ],
      defaultSort:{sortKey:'posted_at', sortDir:'desc'},
      rowClick:function(r){return r.stories.length>1?"_ssGroup('"+aesc(r.gkey)+"')":"_ssOpen('"+aesc(r.story_id)+"')";},
      columns:[
        {key:'student_name', label:'Student', cell:function(r){
          return '<td class="font-medium" style="border-left:4px solid '+edge(r.lead.source)+'">'+esc(r.student_name)+
            (r.stories.length>1?' <span class="text-[11px] font-normal text-zinc-500">· '+r.stories.length+' stories</span>':'')+
            (r.nphotos?' <span class="text-zinc-400 text-xs">📷 '+r.nphotos+'</span>':'')+'</td>';}},
        {key:'centre', label:'Centre', cell:function(r){return '<td class="text-zinc-600">'+esc(r.centre||'—')+'</td>';}},
        {key:'outcome', label:'Outcome', cell:function(r){return '<td class="text-zinc-600"><span class="block truncate" style="max-width:220px">'+esc(r.outcome||'')+'</span></td>';}},
        {key:'match_status', label:'Student DB', cell:function(r){
          var c=(r.match_candidates||[])[0];
          return '<td>'+pill(r.match_status)+(r.student_id&&c?' <span class="text-xs text-zinc-500">'+esc(c.name)+(c.last_year?' · '+esc(c.last_year):'')+'</span>':'')+
            (r.match_status==='review'?' <span class="text-xs text-zinc-500">'+(r.match_candidates||[]).length+' possible</span>':'')+'</td>';}},
        {key:'donor', label:'Donor', cell:function(r){return '<td class="text-zinc-600">'+esc(r.donor||'')+'</td>';}},
        {key:'posted_at', label:'Date', cell:function(r){return '<td class="text-zinc-500 text-xs whitespace-nowrap">'+esc(day(r.posted_at))+'</td>';}},
        {key:'kinds', label:'Kind', cell:function(r){
          return '<td class="whitespace-nowrap">'+Object.keys(KIND).filter(function(k){return r.counts[k];})
            .map(function(k){return kindPill({source:k},r.counts[k]);}).join(' ')+'</td>';}},
      ],
    });
  }

  window._ssSync=function(btn){btn.disabled=true;btn.textContent='Syncing…';
    run('syncStudentStories',[],function(d){btn.disabled=false;btn.textContent='Sync now';
      var m=(d&&d.match)||{}, dr=(d&&d.drive)||{};
      _toast('Read '+((d.discord||{}).posts_read||0)+' new posts · '+((d.discord||{}).stories||0)+' new stories · '+
        (dr.stories||0)+' from Drive'+((dr.errors||[]).length?' ('+dr.errors.length+' doc(s) unreadable)':'')+
        '\nMatched '+(m.matched||0)+' · review '+(m.review||0)+' · not found '+(m.unmatched||0), (dr.errors||[]).length>0);
      renderStories();});};

  function _find(id){return (window._ssAll||[]).find(function(x){return x.story_id===id;});}
  function _closeModal(){document.querySelectorAll('.fixed.inset-0').forEach(function(o){o.remove();});}
  // Regroup from the patched story cache and redraw — an edit can move a story into (or out of)
  // a student's group. No refetch.
  function _redraw(){window._lv_ss=groupRows(window._ssAll||[]); if(window._lvFilt_ss) window._lvFilt_ss();}
  function _photoStrip(id,r,ed,h){
    return (r.photos||[]).length?'<div class="flex flex-wrap gap-2 mb-3">'+r.photos.map(function(u){   // same as the Field stream: cached 400px thumb, full image on Drive
      var pid=String(u||'').split('/').pop();
      return '<span class="relative inline-block"><a href="'+aesc(photoHref(u))+'" target="_blank" rel="noopener"><img src="'+aesc(u)+'?w=400" loading="lazy" onerror="this.style.display=\'none\'" class="'+h+' rounded-lg object-cover border border-zinc-200 bg-zinc-50"></a>'+
        (ed?'<button onclick="_ssHidePhoto(\''+aesc(id)+'\',\''+aesc(pid)+'\')" title="Not this student — remove from the story" class="absolute top-1 right-1 w-6 h-6 rounded-full bg-black/60 text-white text-sm leading-none hover:bg-rose-600">×</button>':'')+'</span>';}).join('')+'</div>':'';
  }

  // All of one student's stories, formal first, each on a card edged in its kind's colour.
  window._ssGroup=function(gkey){
    var g=(window._lv_ss||[]).find(function(x){return x.gkey===gkey;}); if(!g)return;
    var body='<div class="mb-3">'+pill(g.match_status)+(g.student_id?' <span class="text-xs text-zinc-500">student_id '+esc(g.student_id)+'</span>':'')+
      ' <span class="text-xs text-zinc-500">· '+g.stories.length+' stories</span></div>'+
      g.stories.map(function(r){
        return '<div class="rounded-lg border border-zinc-200 p-3 mb-3" style="border-left:4px solid '+edge(r.source)+'">'+
          '<div class="flex items-center justify-between gap-2 mb-2"><div class="text-xs text-zinc-500">'+kindPill(r)+' '+esc(r.centre||'')+
            (r.outcome?' · '+esc(r.outcome):'')+' · '+esc(r.author||'')+' · '+esc(day(r.posted_at))+'</div>'+
            '<button onclick="_closeModalThenOpen(\''+aesc(r.story_id)+'\')" class="text-xs px-2 py-1 rounded border border-zinc-200 hover:bg-zinc-50 whitespace-nowrap">'+(_canEdit()?'Open / edit':'Open')+'</button></div>'+
          _photoStrip(r.story_id,r,false,'h-20')+
          '<div class="text-sm whitespace-pre-line leading-relaxed">'+linkify(r.story_text)+'</div></div>';}).join('');
    _modal(g.student_name,body);
  };
  window._closeModalThenOpen=function(id){_closeModal();_ssOpen(id);};
  function _pickBtn(id,c,cur){
    return '<button onclick="_ssSet(\''+aesc(id)+'\',\''+aesc(c.student_id)+'\',\''+aesc(c.name)+'\')" class="block w-full text-left px-2 py-1 rounded hover:bg-teal-50 text-sm'+(c.student_id===cur?' bg-teal-50':'')+'">'+
      esc(c.name)+' <span class="text-zinc-500">· '+esc(c.centre||c.school)+' · '+esc(c.last_year||'')+'</span> <span class="text-zinc-400 text-xs">'+esc(c.student_id)+'</span></button>';}
  var INP='px-2 py-1 border border-zinc-200 rounded text-sm';
  // Modal ids are ssm_*, never ss_*: the list view already owns ss_q (its search box) and ss_<filter id>.

  window._ssOpen=function(id){
    var r=_find(id); if(!r)return; var ed=_canEdit();
    var pick=(r.match_candidates||[]).map(function(c){return _pickBtn(id,c,r.student_id);}).join('');
    var head=ed?'<div class="grid grid-cols-3 gap-2 mb-2">'+
        '<input id="ssm_name" class="'+INP+'" value="'+aesc(r.student_name)+'" placeholder="Student name">'+
        '<input id="ssm_centre" class="'+INP+'" value="'+aesc(r.centre||'')+'" placeholder="Centre, e.g. JNV Bundi">'+
        '<input id="ssm_outcome" class="'+INP+'" value="'+aesc(r.outcome||'')+'" placeholder="Outcome"></div>'+
        '<div class="flex items-center gap-2 mb-3"><button onclick="_ssSave(\''+aesc(id)+'\')" class="px-2 py-1 rounded bg-teal-700 text-white text-sm">Save &amp; re-match</button>'+
        (r.source!=='drive'?'<button onclick="_ssRemove(\''+aesc(id)+'\')" class="px-2 py-1 rounded border border-zinc-200 text-sm text-rose-700">Not a student story</button>':'')+
        '<span class="text-xs text-zinc-400">'+(r.edited==='1'?'edited by hand — a re-sync won\'t overwrite it':'')+'</span></div>'
      :'<div class="text-sm text-zinc-500 mb-2">'+esc(r.centre||'')+(r.outcome?' · '+esc(r.outcome):'')+'</div>';
    var body=head+
      '<div class="text-xs text-zinc-500 mb-2">'+kindPill(r)+' '+(r.donor?esc(r.donor)+' · ':'')+esc(r.author||'')+' · '+esc(day(r.posted_at))+'</div>'+
      '<div class="mb-3">'+pill(r.match_status)+(r.student_id?' <span class="text-xs text-zinc-500">student_id '+esc(r.student_id)+'</span>':'')+'</div>'+
      (ed?'<div class="border border-zinc-200 rounded-lg p-2 mb-4"><div class="text-xs font-medium text-zinc-500 mb-1">Which student is this?</div>'+
        (pick||'<div class="text-sm text-zinc-400 px-2">No likely match — search below.</div>')+
        '<div class="flex gap-2 mt-2"><input id="ssm_q" oninput="_ssSearch(\''+aesc(id)+'\')" class="flex-1 '+INP+'" placeholder="Search the student database by name or student_id…">'+
        (r.student_id||r.match_status!=='manual'?'<button onclick="_ssSet(\''+aesc(id)+'\',\'\',\'\')" class="px-2 py-1 rounded border border-zinc-200 text-sm">Not in DB</button>':'')+'</div>'+
        '<div id="ssm_results" class="mt-1"></div></div>':'')+
      _photoStrip(id,r,ed,'h-32')+
      '<div class="text-sm whitespace-pre-line leading-relaxed pl-3" style="border-left:4px solid '+edge(r.source)+'">'+linkify(r.story_text)+'</div>'+
      (r.source_url?'<a href="'+aesc(r.source_url)+'" target="_blank" class="text-sm text-teal-700 hover:underline block mt-3">Open the source doc</a>':'')+
      // A testimonial doc's photos are read once; after Comms fixes a folder or shares a photo, read them again.
      (ed&&r.source==='drive'?'<button id="ssm_reread" onclick="_ssReread(\''+aesc(id)+'\')" title="Forget these photos (removed ones too) and read the photo links in the testimonial doc again" class="mt-2 px-2 py-1 rounded border border-zinc-200 text-sm">↻ Re-read photos from the doc</button>':'');
    _modal(r.student_name,body);
  };

  // Debounced roster search. Results render as the same one-click picks as the candidates.
  function _searchInto(q,centre,box,btn){
    clearTimeout(window._ssQT);
    if(String(q||'').trim().length<2){box.innerHTML='';return;}
    window._ssQT=setTimeout(function(){run('searchStudents',[q,centre||''],function(d){
      var s=(d&&d.students)||[];
      box.innerHTML=s.length?s.map(btn).join(''):'<div class="text-sm text-zinc-400 px-2 py-1">Nobody by that name in the student database.</div>';});},250);
  }
  window._ssSearch=function(id){var r=_find(id);
    _searchInto(document.getElementById('ssm_q').value,r&&r.centre,document.getElementById('ssm_results'),
      function(c){return _pickBtn(id,c,r&&r.student_id);});};

  window._ssSet=function(id,sid,name){
    run('setStoryStudent',[id,String(sid||'').trim(),name],function(){
      var r=_find(id);
      if(r){r.student_id=String(sid||'').trim();r.match_status='manual';r.match_candidates=r.student_id?[{student_id:r.student_id,name:name}]:[];}
      _closeModal();_toast(sid?'Student set':'Marked not in the student database');_redraw();});
  };
  window._ssSave=function(id){
    var v=function(k){return document.getElementById('ssm_'+k).value;};
    run('editStory',[id,v('name'),v('centre'),v('outcome')],function(row){
      var r=_find(id); if(r&&row){['student_name','centre','outcome','student_id','match_status','match_candidates','edited'].forEach(function(k){r[k]=row[k];});}
      _closeModal();_toast('Saved · '+((STATUS[row&&row.match_status]||['?'])[0]));_redraw();_ssOpen(id);});
  };
  window._ssHidePhoto=function(id,pid){
    run('removeStoryPhoto',[id,pid],function(){
      var r=_find(id); if(r) r.photos=(r.photos||[]).filter(function(u){return String(u).split('/').pop()!==pid;});
      _closeModal();_toast('Photo removed');_redraw();_ssOpen(id);});
  };
  window._ssReread=function(id){
    if(!confirm('Read this story\'s photos from its testimonial doc again? Photos you removed come back if the doc still links them.'))return;
    var b=document.getElementById('ssm_reread'); if(b){b.disabled=true;b.textContent='Reading…';}
    run('rereadStoryPhotos',[id],function(d){
      var r=_find(id); if(r) r.photos=(d&&d.photos)||[];
      var p=(d&&d.problems)||[];
      _closeModal();_toast((r?r.photos.length:0)+' photo(s)'+(p.length?' · '+p.length+' not readable — not shared with the CRM?':''));_redraw();_ssOpen(id);});
  };
  window._ssRemove=function(id){
    if(!confirm('Remove this story? It stays gone after the next sync.'))return;
    run('removeStory',[id],function(){
      window._ssAll=(window._ssAll||[]).filter(function(x){return x.story_id!==id;});
      _closeModal();_toast('Removed');_redraw();});
  };

  // ---- Field stream: which students a post is about, and "+ student" to tag one ----
  // Preview.html's post card calls window._postExtras(p) and appends what it returns; the
  // chips are filled in after the card is on the page, from one listPostStudents call.
  window._postExtras=function(p){
    clearTimeout(window._ssFillT); window._ssFillT=setTimeout(_ssFill,0);
    return '<div class="mt-2 flex flex-wrap gap-1 items-center" data-ssp="'+aesc(p.post_id)+'"></div>';
  };
  function _ssFill(force){   // one fetch serves every card; refetched after a minute so a sync shows up
    if(window._ssPosts&&!force&&Date.now()-(window._ssPostsAt||0)<60000){_ssPaint();return;}
    run('listPostStudents',[],function(d){window._ssPosts=d||{};window._ssPostsAt=Date.now();_ssPaint();});
  }
  function _ssPaint(){document.querySelectorAll('[data-ssp]').forEach(function(el){_ssPaintOne(el.getAttribute('data-ssp'));});}
  function _ssPaintOne(pid){
    var el=document.querySelector('[data-ssp="'+CSS.escape(pid)+'"]'); if(!el)return;
    var list=(window._ssPosts||{})[pid]||[], ed=_canEdit();
    var chips=list.map(function(s){var st=STATUS[s.match_status]||['','bg-zinc-100 text-zinc-600'];
      return '<span class="text-[11px] px-1.5 py-0.5 rounded-full '+st[1]+'" title="'+aesc(st[0])+'">🎓 '+esc(s.student_name)+
        (ed?' <button onclick="_ssUntag(\''+aesc(pid)+'\',\''+aesc(s.story_id)+'\')" class="opacity-60 hover:opacity-100" title="Not about this student">×</button>':'')+'</span>';}).join('');
    el.innerHTML=chips+(ed?'<button onclick="_ssTagOpen(\''+aesc(pid)+'\')" class="text-[11px] px-1.5 py-0.5 rounded border border-zinc-200 text-zinc-500 hover:bg-zinc-50">+ student</button>'+
      '<span id="ssp_box_'+aesc(pid)+'"></span>':'');
  }
  window._ssTagOpen=function(pid){
    var box=document.getElementById('ssp_box_'+pid); if(!box)return;
    box.innerHTML='<span class="inline-block align-top w-80"><input id="ssp_q_'+aesc(pid)+'" oninput="_ssTagSearch(\''+aesc(pid)+'\')" class="w-full '+INP+'" placeholder="Student name or student_id…">'+
      '<span id="ssp_res_'+aesc(pid)+'" class="block bg-white border border-zinc-100 rounded mt-1"></span></span>';
    document.getElementById('ssp_q_'+pid).focus();
  };
  window._ssTagSearch=function(pid){
    _searchInto(document.getElementById('ssp_q_'+pid).value,'',document.getElementById('ssp_res_'+pid),function(c){
      return '<button onclick="_ssTag(\''+aesc(pid)+'\',\''+aesc(c.student_id)+'\')" class="block w-full text-left px-2 py-1 hover:bg-teal-50 text-sm">'+
        esc(c.name)+' <span class="text-zinc-500">· '+esc(c.centre||c.school)+' · '+esc(c.last_year)+'</span></button>';});
  };
  window._ssTag=function(pid,sid){run('tagPostStudent',[pid,sid],function(){_ssFill(true);_toast('Student tagged');});};
  window._ssUntag=function(pid,storyId){run('removeStory',[storyId],function(){
    (window._ssPosts||{})[pid]=((window._ssPosts||{})[pid]||[]).filter(function(s){return s.story_id!==storyId;});_ssPaintOne(pid);});};
})();
