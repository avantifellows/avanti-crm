// Moving a grant to another account, and changing a won grant's code: the two edits on the grant
// page that ask first (Dec 2026, "edit in place", PR 3). The Edit grant button and its form held
// them before; every other field edits in place (grant_details.js).
//
// The server decides (grant_move.py). getGrantMove / getGrantCodeChange say what would happen and
// write nothing; this draws their words, and moveGrant / changeGrantCode write only what was shown
// (`if_unchanged`, `old_code`). A refusal lists every reason, with no button to go on.
// Errors show inside the dialog, so not through run(): its toast sits behind the dialog's cover.

// The Account row at the top of Details. Moving is for editors, on a live grant.
function _gAccountRow(p){
  var g=p.grant||{},name=p.account_name||g.account||'';
  var link=p.account_id?'<a class="text-teal-700 hover:underline cursor-pointer" onclick="go(\'donor\',\''+esc(p.account_id)+'\')">'+esc(name)+'</a>':esc(name||'—');
  return '<div class="mb-4 flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm" data-account-row><span class="text-zinc-600">Account</span>'+
    '<span class="font-medium text-zinc-900">'+link+'</span>'+
    (_canEdit()&&!_arch(g.archived)?'<a data-move-grant onclick="_gMoveOpen(\''+esc(g.grant_id||'')+'\')" class="text-xs text-teal-700 hover:underline cursor-pointer">Move to another account</a>':'')+'</div>';
}
// "Change code", beside a won grant's code.
function _gCodeLink(g){
  if(!_canEdit()||_arch(g.archived))return '';
  return ' <a data-change-code onclick="_gCodeOpen(\''+esc(g.grant_id||'')+'\')" class="ml-1 text-xs text-teal-700 hover:underline cursor-pointer whitespace-nowrap">'+(g.grant_code?'Change code':'Set code')+'</a>';
}

function _gAsk(method,args,ok,fail){
  google.script.run.withSuccessHandler(ok).withFailureHandler(function(e){console.error(e);fail((e&&e.message)||String(e||'Something went wrong'));})[method].apply(null,args);
}
var _GM_NO='px-3 py-2 rounded-lg border border-zinc-200 text-sm hover:bg-zinc-50',
    _GM_GO='px-4 py-2 rounded-lg bg-teal-700 text-white text-sm hover:bg-teal-800 disabled:opacity-50';
function _gmErr(m){return '<div data-err class="mt-3 px-3 py-2 rounded-lg bg-rose-50 border border-rose-200 text-sm text-rose-800">'+esc(m)+'</div>';}
function _gmList(title,items){
  return items&&items.length?'<div class="mt-4"><div class="text-xs font-semibold uppercase tracking-wider text-zinc-500 mb-1">'+esc(title)+'</div>'+
    '<ul class="list-disc pl-5 space-y-0.5 text-sm text-zinc-700">'+items.map(function(x){return '<li>'+esc(x)+'</li>';}).join('')+'</ul></div>':'';
}

// ── Move ──
function _gMoveOpen(gid){
  var ov=_modal('Move to another account','<div data-body></div>'),body=ov.querySelector('[data-body]');
  function pick(q0){
    body.innerHTML='<label class="block text-sm text-zinc-600 mb-1" for="gmq">Which account should this grant be on?</label>'+
      '<input id="gmq" autocomplete="off" placeholder="Search accounts…" class="w-full px-3 py-2 rounded-lg border border-zinc-200 text-sm">'+
      '<div data-list class="mt-2 max-h-72 overflow-y-auto"></div>';
    var inp=body.querySelector('#gmq'),list=body.querySelector('[data-list]'),t,seq=0;
    function find(){
      var n=++seq,q=inp.value.trim();
      if(!q){list.innerHTML='';return;}
      _gAsk('searchAccounts',[q],function(d){
        if(n!==seq)return;                                   // an older search came back late
        var here=((window._GP||{}).account_id)||'';
        var rows=((d&&d.accounts)||[]).filter(function(a){return !a.archived&&a.account_id!==here;});
        list.innerHTML=rows.map(function(a){return '<button type="button" data-acc="'+aesc(a.account_id)+'" class="w-full text-left px-3 py-2 rounded-lg hover:bg-zinc-50 flex items-center justify-between gap-2 text-sm"><span class="font-medium">'+esc(a.account_name)+'</span><span class="text-xs text-zinc-500">'+esc(a.type||'')+'</span></button>';}).join('')||
          '<div class="px-3 py-3 text-sm text-zinc-500">No other account matches “'+esc(q)+'”.</div>';
        [].forEach.call(list.querySelectorAll('[data-acc]'),function(b){b.onclick=function(){check(b.getAttribute('data-acc'),q);};});
      },function(m){if(n===seq)list.innerHTML=_gmErr(m);});
    }
    inp.oninput=function(){clearTimeout(t);t=setTimeout(find,200);};
    inp.value=q0||'';inp.focus();if(q0)find();
  }
  function check(acc,q){
    body.innerHTML='<div class="py-6 text-sm text-zinc-500">Checking what would move…</div>';
    _gAsk('getGrantMove',[gid,acc],function(m){
      body.innerHTML=_gMoveHtml(m);
      body.querySelector('[data-back]').onclick=function(){pick(q);};
      body.querySelector('[data-no]').onclick=function(){ov.remove();};
      var go_=body.querySelector('[data-yes]');
      if(go_)go_.onclick=function(){
        go_.disabled=true;go_.textContent='Moving…';
        _gAsk('moveGrant',[gid,acc,m.if_unchanged],function(r){
          ov.remove();_toast('Moved to '+r.account+(r.carried?', with '+r.carried:''),false,true);_routeKeep();
        },function(e){                                       // read it again: what was shown is out of date
          go_.disabled=false;go_.textContent='Move grant';
          var old=body.querySelector('[data-err]');if(old)old.remove();
          body.querySelector('[data-foot]').insertAdjacentHTML('beforebegin',_gmErr(e));});
      };
    },function(e){body.innerHTML=_gmErr(e)+'<div class="mt-4"><button data-back class="'+_GM_NO+'">Pick another account</button></div>';
      body.querySelector('[data-back]').onclick=function(){pick(q);};});
  }
  pick('');
}
// The confirmation: getGrantMove's answer in full.
function _gMoveHtml(m){
  var g=m.grant||{},stop=(m.blocks||[]).length;
  return '<div class="text-sm text-zinc-800">'+(stop?'':'Move ')+'<b>'+esc(g.name)+'</b>'+(g.code?' ('+esc(g.code)+')':'')+
      (stop?' cannot move from ':' from ')+'<b>'+esc((m.from||{}).name||'no account')+'</b> to <b>'+esc((m.to||{}).name)+'</b>'+(stop?' yet.':'?')+'</div>'+
    (stop?'<div class="mt-3 px-3 py-2 rounded-lg bg-rose-50 border border-rose-200" data-blocks><ul class="list-disc pl-5 space-y-1 text-sm text-rose-800">'+m.blocks.map(function(x){return '<li>'+esc(x)+'</li>';}).join('')+'</ul></div>':
      _gmList('Moves with it',(m.moves||[]).length?m.moves:['Nothing else hangs off this grant'])+_gmList('Stays as it is',m.stays)+_gmList('Changes by itself',m.after))+
    '<div data-foot class="mt-5 flex flex-wrap items-center justify-between gap-2"><button data-back class="text-sm text-teal-700 hover:underline">← Pick another account</button>'+
      '<div class="flex gap-2"><button data-no class="'+_GM_NO+'">'+(stop?'Close':'Cancel')+'</button>'+(stop?'':'<button data-yes class="'+_GM_GO+'">Move grant</button>')+'</div></div>';
}

// ── Change code ──
function _gCodeOpen(gid){
  var g=(window._GP&&_GP.grant)||{},ov=_modal(g.grant_code?'Change grant code':'Set grant code','<div data-body></div>'),body=ov.querySelector('[data-body]');
  function ask(v0,err){
    body.innerHTML='<div class="text-sm text-zinc-700">The Budget app joins on this code: it is how this grant finds its actuals, projections and line items. Change it here only when the Budget app changes too, or the code was wrong.</div>'+
      '<label class="block mt-4 text-sm text-zinc-600 mb-1" for="gmc">New code'+(g.grant_code?' (now '+esc(g.grant_code)+')':'')+'</label>'+
      '<input id="gmc" autocomplete="off" placeholder="e.g. EXF-ORG" class="w-full px-3 py-2 rounded-lg border border-zinc-200 text-sm">'+(err?_gmErr(err):'')+
      '<div class="mt-5 flex justify-end gap-2"><button data-no class="'+_GM_NO+'">Cancel</button><button data-next class="'+_GM_GO+'">Next</button></div>';
    var inp=body.querySelector('#gmc'),next=body.querySelector('[data-next]');
    body.querySelector('[data-no]').onclick=function(){ov.remove();};
    next.onclick=function(){next.disabled=true;var v=inp.value.trim();
      _gAsk('getGrantCodeChange',[gid,v],function(m){sure(m);},function(e){ask(v,e);});};
    inp.onkeydown=function(e){if(e.key==='Enter')next.click();};
    inp.value=v0||'';inp.focus();
  }
  function sure(m){
    body.innerHTML=_gCodeHtml(m);
    body.querySelector('[data-back]').onclick=function(){ask(m.new);};
    body.querySelector('[data-no]').onclick=function(){ov.remove();};
    var go_=body.querySelector('[data-yes]');
    go_.onclick=function(){go_.disabled=true;go_.textContent='Saving…';
      _gAsk('changeGrantCode',[gid,m.new,m.old],function(r){ov.remove();_toast('Grant code is now '+r.grant_code,false,true);_routeKeep();},function(e){ask(m.new,e);});};
  }
  ask('');
}
function _gCodeHtml(m){
  return '<div class="text-sm text-zinc-800">Change the code of <b>'+esc((m.grant||{}).name)+'</b> from <b>'+esc(m.old||'blank')+'</b> to <b>'+esc(m.new)+'</b>?</div>'+
    '<div class="mt-3 px-3 py-2 rounded-lg bg-amber-50 border border-amber-200 text-sm text-amber-900" data-notes><div>The Budget app joins on this code.</div>'+
    (m.notes||[]).map(function(x){return '<div class="mt-1">'+esc(x)+'</div>';}).join('')+'</div>'+
    '<div class="mt-5 flex flex-wrap items-center justify-between gap-2"><button data-back class="text-sm text-teal-700 hover:underline">← Type another code</button>'+
      '<div class="flex gap-2"><button data-no class="'+_GM_NO+'">Cancel</button><button data-yes class="'+_GM_GO+'">Change code</button></div></div>';
}

if(typeof module!=='undefined'&&module.exports)module.exports={_gAccountRow:_gAccountRow,_gCodeLink:_gCodeLink,_gMoveHtml:_gMoveHtml,_gCodeHtml:_gCodeHtml};
