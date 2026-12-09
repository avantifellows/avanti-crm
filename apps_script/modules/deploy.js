// Deploy page (#deploy, admins only). Backend: deploy_button.py; the VM job: vm/deploy_from_vm.sh.
// Ships the latest merged `main` to staging or prod with the usual deploy scripts, run on the VM.
// Reached from Settings & cleanup and ⌘K. Lives in its own file because Preview.html may only
// shrink; the server inlines every module.
(function(){
  // Only the listed deployers may deploy (org config `deployers`, enforced on the server); hide it from others.
  function mayDeploy(){return !!(window.ME&&ME.can_deploy);}
  NAV.push({key:'deploy', label:'Deploy', icon:icon('gear'), admin:true, hideInRail:true});
  (window._PAGES=window._PAGES||{}).deploy=renderDeploy;

  // Add a Deploy card to Settings & cleanup for admins (that page is drawn in Preview.html).
  var _settings=window.renderSettings;
  if(_settings) window.renderSettings=function(){
    _settings.apply(this,arguments);
    if(!mayDeploy()) return;
    var g=document.querySelector('#view .grid'); if(!g) return;
    g.insertAdjacentHTML('beforeend','<a onclick="go(\'deploy\')" class="card ring-soft p-5 cursor-pointer hover:border-teal-200 hover:bg-teal-50/30 transition-colors">'+
      '<div class="font-semibold text-zinc-900">Deploy</div><div class="text-sm text-zinc-500 mt-1">Ship the latest merged code to staging or the live CRM.</div></a>');
  };

  var S=null, timer=null, confirmFor='';
  // A prod deploy restarts this server for ~3 minutes, so a failed status call while one runs is
  // expected: keep polling quietly instead of showing the usual RPC error.
  // A request in flight when the old server stops can also never be answered at all, and the RPC
  // shim's fetch has no timeout: the page then waited forever on it and stopped polling (10 Dec
  // 2026). So each call here gives up after CALL_TIMEOUT_MS and goes to its failure handler, which
  // for a poll means "try again"; a late answer after that is ignored.
  var CALL_TIMEOUT_MS=25000;
  function call(method,args,ok,bad){
    var fail=bad||function(e){_toast(String(e&&e.message||e),true);}, done=false;
    var guard=setTimeout(function(){if(done)return;done=true;fail({message:'No answer from the CRM in '+(CALL_TIMEOUT_MS/1000)+'s'});},CALL_TIMEOUT_MS);
    function once(fn){return function(x){if(done)return;done=true;clearTimeout(guard);fn(x);};}
    google.script.run.withSuccessHandler(once(ok)).withFailureHandler(once(fail))[method].apply(null,args||[]);
  }
  function poll(){
    clearTimeout(timer);
    if(location.hash.indexOf('#deploy')!==0) return;
    call('getDeployStatus',[],function(d){S=d;draw();if(running())timer=setTimeout(poll,4000);},
      function(){var p=document.getElementById('dp-note'); if(p)p.textContent='The CRM is restarting (normal during a prod deploy) — checking again…'; timer=setTimeout(poll,5000);});
  }
  function running(){return S&&Object.keys(S.targets).some(function(k){return S.targets[k].running;});}

  function renderDeploy(){
    if(!mayDeploy()){setView('<div class="card ring-soft p-10 text-center text-zinc-400 text-sm">Only the listed deployers can deploy.</div>');return;}
    busy(); confirmFor='';
    call('getDeployStatus',[],function(d){S=d;draw();if(running())timer=setTimeout(poll,4000);},
      function(e){setView('<div class="card ring-soft p-8 text-sm text-zinc-600">'+esc(String(e&&e.message||e))+'</div>');});
  }

  function result(t){
    if(t.running) return '<span class="text-[11px] px-1.5 py-0.5 rounded-full bg-amber-50 text-amber-800">Deploying…</span>';
    if(!t.ended&&!t.started) return '<span class="text-[11px] px-1.5 py-0.5 rounded-full bg-zinc-100 text-zinc-600">Not run from here yet</span>';
    return t.result==='success'?'<span class="text-[11px] px-1.5 py-0.5 rounded-full bg-teal-50 text-teal-700">Last deploy succeeded</span>'
      :'<span class="text-[11px] px-1.5 py-0.5 rounded-full bg-rose-50 text-rose-700">Last deploy failed</span>';
  }
  function card(k,label,blurb){
    var t=S.targets[k]||{}, dep=t.deployed||{}, main=(S.main||{}).sha||'';
    var behind=main&&dep.sha&&main!==dep.sha;
    var btn;
    if(t.running) btn='<button disabled class="px-3 py-2 rounded-lg bg-zinc-200 text-zinc-500 text-sm">Deploying…</button>';
    else if(confirmFor===k) btn='<span class="text-sm text-zinc-700 mr-2">Ship main'+(main?' ('+esc(main)+')':'')+' to '+label+'?</span>'+
      '<button onclick="_dpGo(\''+k+'\')" class="px-3 py-2 rounded-lg '+(k==='prod'?'bg-rose-600 hover:bg-rose-700':'bg-teal-700 hover:bg-teal-800')+' text-white text-sm">Yes, deploy</button> '+
      '<button onclick="_dpAsk(\'\')" class="px-3 py-2 rounded-lg border border-zinc-200 text-sm hover:bg-zinc-50">Cancel</button>';
    else btn='<button onclick="_dpAsk(\''+k+'\')"'+(S.ready?'':' disabled')+' class="px-3 py-2 rounded-lg '+(S.ready?(k==='prod'?'bg-zinc-900 text-white hover:bg-zinc-700':'bg-teal-700 text-white hover:bg-teal-800'):'bg-zinc-200 text-zinc-500')+' text-sm">Deploy main to '+label+'</button>';
    return '<div class="card ring-soft p-5 space-y-3"><div class="flex flex-wrap items-center justify-between gap-2"><div><div class="font-semibold">'+label+' '+result(t)+'</div>'+
      '<div class="text-sm text-zinc-500">'+blurb+'</div></div><div class="flex items-center flex-wrap gap-1">'+btn+'</div></div>'+
      '<div class="text-sm text-zinc-700">Live from a button deploy: '+(dep.sha?'<b>'+esc(dep.sha)+'</b> '+esc(dep.subject)+' <span class="text-zinc-400">· '+esc(dep.at)+'</span>':'<span class="text-zinc-400">— (laptop deploys are not tracked here)</span>')+
      (behind?' <span class="text-amber-700">· main has newer commits</span>':'')+'</div>'+
      (t.log?'<details'+(t.running||t.result!=='success'?' open':'')+'><summary class="text-sm text-teal-700 cursor-pointer">Log of the last run</summary>'+
        '<pre class="mt-2 text-xs bg-zinc-950 text-zinc-100 rounded-lg p-3 overflow-x-auto max-h-96 whitespace-pre-wrap">'+esc(t.log)+'</pre></details>':'')+'</div>';
  }
  function draw(){
    var h='<div class="mb-4"><h2 class="text-xl font-semibold">Deploy</h2><div class="text-sm text-zinc-500">Ships the latest <b>merged</b> code on GitHub (main'+
      ((S.main||{}).sha?' · '+esc(S.main.sha):'')+') using the usual deploy scripts, run on the server. Try staging first, then prod. '+
      'A prod deploy restarts the CRM for about three minutes, and rolls itself back if the new code does not start.</div>'+
      '<div id="dp-note" class="text-sm text-amber-700 mt-1"></div></div>';
    if(S.not_prod){setView(h+'<div class="card ring-soft p-4 text-sm text-zinc-600">Deploys start from the live CRM only (crm.avantifellows.org). This copy is staging or local.</div>');return;}
    if(!S.ready) h+='<div class="card ring-soft p-4 mb-4 text-sm text-amber-800 bg-amber-50">The Deploy button isn\'t set up on the server yet. Someone with VM access runs <code>vm/deploy_button_setup.sh</code> once (see "Deploy button" in the internal runbook).</div>';
    h+='<div class="space-y-4">'+card('staging','Staging','The test copy on :8081, with a fresh copy of the live data.')+card('prod','Prod','The live CRM, crm.avantifellows.org.')+'</div>';
    setView(h);
  }
  window._dpAsk=function(k){confirmFor=k;draw();};
  window._dpGo=function(k){
    confirmFor='';
    call('startDeploy',[k],function(d){S=d;draw();_toast(d.already_running?'A deploy to '+k+' is already running':'Deploy to '+k+' started');timer=setTimeout(poll,3000);},
      // No answer may still mean it started: show the error, then let the status poll tell.
      function(e){_toast(String(e&&e.message||e),true);timer=setTimeout(poll,3000);});
  };
})();
