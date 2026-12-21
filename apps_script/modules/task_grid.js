// Tasks page: the Overdue tab and Grid mode (docs/help/tasks-overdue-grid.md).
//
// Overdue. getTodos stamps every row with `overdue` and `days_late` (task_overdue.py, the one
// definition: an open manual task or reporting row whose deadline is before today, India time).
// The Overdue tab leads the strip and the page opens on it when you have anything overdue. On
// Everyone's tasks it is grouped by owner, the owner with the oldest item first, each header
// reading "Asha Example · 2 overdue · oldest 12 days". Every tab shows a rose "12d late" pill.
//
// Grid. A List | Grid switch, remembered per person. Grid shows only the rows a person can type
// into (manual tasks and reporting rows) as cells that save in place (setInlineField, kinds
// `task` and `reporting` in task_grid.py), with the list engine's spreadsheet keys and paste
// (cfg.grid, modules/list_grid.js). A reporting row's status goes through the proof dialog, and
// Done / Cancelled on a task removes the row, as ✓ Done does.
(function(){
  var KEY='crm.tasks.grid';
  window._ndGridOn=function(){try{return localStorage.getItem(KEY)==='1';}catch(_){return false;}};
  window._ndSetMode=function(grid){
    try{localStorage.setItem(KEY,grid?'1':'0');}catch(_){}
    renderNeedsPage();
  };
  window._ndModeSeg=function(){
    var on=_ndGridOn();
    var b=function(sel,label,val){return '<button onclick="_ndSetMode('+val+')" aria-pressed="'+(sel?'true':'false')+
      '" title="'+(val?'Type into cells like a spreadsheet: your tasks and reporting rows':'The full task list')+
      '" class="px-3 py-1.5 rounded-lg text-sm font-medium '+(sel?'bg-teal-700 text-white':'text-zinc-700 hover:bg-zinc-100')+'">'+label+'</button>';};
    // p-[3px] around py-1.5 pills = 38px, the height of the bordered header buttons beside it.
    return '<div class="inline-flex gap-1 bg-zinc-100 rounded-lg p-[3px]">'+b(!on,'List',false)+b(on,'Grid',true)+'</div>';
  };

  // "12d late", on any row whose date has passed (an AI suggestion included — only `overdue`
  // puts a row on the Overdue tab).
  window._ndLate=function(r){var d=+r.days_late||0;
    return d>0?' <span class="inline-block ml-1 text-[11px] font-semibold px-1.5 py-0.5 rounded-full bg-rose-50 text-rose-700 whitespace-nowrap">'+d+'d late</span>':'';};

  // Owner → {n, max} over the overdue rows, for the group headers (first owner of a shared row).
  // Comma-split only: an owner can be a full name ("Ravi Sample"), see task_overdue.owners.
  function firstOwner(r){return String(r.owner||'').split(',').map(function(s){return s.trim();}).filter(Boolean)[0]||'';}
  window._ndOverdueGroup=function(r){
    var o=firstOwner(r),s=(window._ndOwnerStats||{})[o]||{n:0,max:0};
    return {key:'ov:'+o, order:-s.max,
            label:(_who(o)||'No owner')+' · '+s.n+' overdue · oldest '+s.max+' day'+(s.max===1?'':'s')};
  };

  // Runs in the engine's extract(), before it picks a tab. `arg` is the route's (#needs/overdue,
  // the Monday email's link: Overdue tab, Grid mode).
  window._ndPrep=function(items,arg){
    if(arg==='overdue'){try{localStorage.setItem(KEY,'1');}catch(_){}(window._lvTab=window._lvTab||{}).nd='overdue';}
    if(_ndGridOn()){
      items=items.filter(function(r){return r.store==='tasks'||r.store==='reporting';});
      // Grid cells read the field they save to; setInlineField patches the cache by that name.
      items.forEach(function(r){r.title=r.text;r.assignee=r.owner;r.notes=r.evidence||'';});
    }
    var st={};
    items.forEach(function(r){if(!r.overdue)return;var o=firstOwner(r),s=st[o]||(st[o]={n:0,max:0});
      s.n++;s.max=Math.max(s.max,+r.days_late||0);});
    window._ndOwnerStats=st;
    window._lvTab=window._lvTab||{};
    if(!window._lvTab.nd)window._lvTab.nd=items.some(function(r){return r.overdue&&_ownerIsMe(r);})?'overdue':'focus';
    items.forEach(function(r,i){r._uid=i;});
    return items;
  };

  // Status: Done / Cancelled close the row (it leaves the list, as ✓ Done does); a reporting row's
  // Done needs proof, so it opens the proof dialog.
  window._ndStatus=function(store,id,val,el){
    var ev={currentTarget:el};
    if(store==='reporting'){if(val==='Done')_taskDone('reporting',id,ev);return;}
    if(val==='Done'){_taskDone('tasks',id,ev);return;}
    run('setTaskStatus',[id,val],function(){
      _lvPatchCache('task',id,'status',val);_toast('status updated');
      if(val==='Cancelled'){var row=el.closest('tr');_lvDrop(row,function(r){return String(r.task_id)===String(id)&&r.store==='tasks';});}
    });
  };
  // The task_status list from the Lists page (webBootstrap → ME.lists), so Cancelled appears once
  // it is in the list; the three base values if the list hasn't loaded.
  function statusOpts(){var l=(window.ME&&ME.lists&&ME.lists.task_status)||[];
    var o=l.map(function(x){return x.value;}).filter(Boolean);return o.length?o:['Open','Doing','Done'];}
  function statusCell(r){
    if(!_canEdit())return '<td>'+esc(r.store==='reporting'?'Open':(r.status||''))+'</td>';
    var cur=r.store==='reporting'?'Open':(r.status||'Open'),opts=r.store==='reporting'?['Open','Done']:statusOpts();
    if(opts.indexOf(cur)<0)opts=[cur].concat(opts);
    return '<td onclick="event.stopPropagation()"><select onchange="_ndStatus(\''+r.store+'\',\''+aesc(r.task_id)+'\',this.value,this)" '+
      'title="'+(r.store==='reporting'?'Done asks for proof of submission':'Done or Cancelled removes the row')+'" '+
      'class="ed px-2 py-1 rounded-md border border-transparent hover:border-zinc-200 bg-transparent text-sm cursor-pointer">'+
      opts.map(function(o){return '<option'+(o===cur?' selected':'')+'>'+esc(o)+'</option>';}).join('')+'</select></td>';
  }
  function kind(r){return r.store==='reporting'?'reporting':'task';}

  window._ndGridCols=function(){return [
    {key:'what', label:'Task', cell:function(r){
      return r.store==='reporting'
        ? '<td class="text-zinc-700">'+esc(r.text||'')+' <span class="text-[10px] px-1.5 py-0.5 rounded-full bg-amber-50 text-amber-800">Report</span></td>'
        : '<td onclick="event.stopPropagation()">'+_inlineText('task',r.task_id,'title',r.title||'','— task')+'</td>';},
     sortVal:function(r){return r.title||r.text||'';}},
    {key:'account', label:'Account', cell:function(r){return '<td class="text-zinc-600">'+esc(r.account_name||'')+'</td>';}},
    {key:'owner', label:'Owner', cell:function(r){
      return r.store==='reporting'
        ? '<td class="text-zinc-600">'+esc(_who(r.owner))+'</td>'
        : '<td onclick="event.stopPropagation()">'+_inlineSelKV('task',r.task_id,'assignee',r.assignee||'',(window.ME&&ME.all_people)||[],true)+'</td>';},
     sortVal:function(r){return _who(r.owner);}},
    {key:'due', label:'Due', cell:function(r){
      return '<td onclick="event.stopPropagation()" class="whitespace-nowrap">'+_inlineDateCell(kind(r),r.task_id,'deadline',r.deadline||'')+_ndLate(r)+'</td>';},
     sortVal:function(r){return r.deadline||'9999';}},
    {key:'status', label:'Status', cell:statusCell, nosort:true},
    {key:'notes', label:'Notes', cell:function(r){
      return '<td onclick="event.stopPropagation()">'+_inlineText(kind(r),r.task_id,'notes',r.notes||'','— note')+'</td>';}},
  ];};

  // The "+ add a task" box above the grid: type a title, Enter. Yours, open, no due date yet.
  window._ndNewTaskBox=function(){
    if(!_canEdit())return '';
    return '<div class="card ring-soft mb-3 px-3 py-2 flex items-center gap-2">'+
      '<span class="text-sm text-teal-700 font-medium">＋</span>'+
      '<input id="ndNewTask" onkeydown="if(event.key===\'Enter\')_ndNewTask(this)" placeholder="Type a new task and press Enter (it is yours, with no due date: set one in the grid)" '+
      'class="flex-1 px-2 py-1.5 text-sm border-0 focus:ring-0 bg-transparent"></div>';
  };
  window._ndNewTask=function(inp){
    var t=(inp.value||'').trim();if(!t)return;inp.disabled=true;
    run('saveRecord',[{table:'Tasks',values:{title:t,assignee:(window.ME&&ME.initials)||'',status:'Open',
        deadline:'',account:'',grant:'',contact:'',notes:''}}],function(res){
      inp.disabled=false;if(!res||!res.id){_toast('Could not add the task',true);return;}
      inp.value='';_toast('Task added');renderNeedsPage();
    },function(){inp.disabled=false;});
  };
})();
