// The grant page's Activity log box: who did what on this grant, newest first (22 Dec 2026).
//
// getGrantLog (grant_log.py) returns the events ready to read: names, plain words, notes. This
// file draws them. It is a call of its own, made after the page has drawn, so the log never slows
// the page. The latest LATEST show; "Show all N" opens the rest in place. A long note is cut to
// two lines with "more". If the call fails the box says so and offers a retry.
(function(){
  var LATEST=8,EV={},OPEN={};
  var KIND={note:'Note',flag:'Flag',task:'Task',document:'Document',report:'Report',meeting:'Meeting',
    money:'Money',renewal:'Renewal',comms:'Comms',edit:'Edit',grant:'Grant'};

  function css(){
    if(document.getElementById('glogCss'))return;
    var s=document.createElement('style');s.id='glogCss';
    s.textContent=
      '.glog{list-style:none;margin:0;padding:0}'+
      '.glog>li{display:grid;grid-template-columns:92px 72px minmax(0,1fr);gap:2px 12px;padding:9px 0;border-top:1px solid #f4f4f5;font-size:14px;color:#3f3f46}'+
      '.glog>li:first-child{border-top:0;padding-top:0}'+
      '.glog .d,.glog .k{font-size:12px;line-height:20px;color:#71717a;white-space:nowrap}'+
      '.glog .b{min-width:0;overflow-wrap:anywhere}.glog .w{font-size:12px;color:#71717a}'+
      '.glog .q{margin-top:2px;font-size:13px;color:#52525b;white-space:pre-line}'+
      '.glog .q.cut{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}'+
      '.glog ul{margin:2px 0 0;padding-left:16px;list-style:disc;font-size:13px;color:#52525b}'+
      '.glog-a{color:#0f766e;font-size:13px;cursor:pointer;background:none;border:0;padding:0}.glog-a:hover{text-decoration:underline}'+
      '@media (max-width:700px){.glog>li{grid-template-columns:auto minmax(0,1fr)}.glog .b{grid-column:1/-1}}';
    document.head.appendChild(s);
  }

  function quote(label,t){
    if(!t)return '';
    var long=t.length>180||t.split('\n').length>2;
    return '<div class="q'+(long?' cut':'')+'">'+(label?'<span class="w">'+label+' </span>':'')+esc(t)+'</div>'+
      (long?'<button type="button" class="glog-a" onclick="_gLogMore(this)">more</button>':'');
  }

  function row(e){
    var ln=e.lines||[];
    return '<li><span class="d" title="'+aesc(e.ts)+' UTC">'+esc(fmtDate(e.ts))+'</span><span class="k">'+esc(KIND[e.kind]||'')+'</span>'+
      '<div class="b">'+esc(e.text)+(e.link?' <a class="glog-a" href="'+aesc(e.link)+'" target="_blank" rel="noopener">open</a>':'')+
      ' <span class="w">· '+esc(e.who)+(e.agent?', through Claude':'')+'</span>'+
      quote('',e.note)+quote('was:',e.was)+
      (ln.length?'<ul>'+ln.map(function(l){return '<li>'+esc(l)+'</li>';}).join('')+'</ul>':'')+'</div></li>';
  }

  function list(id){
    var p=EV[id]||{},ev=p.events||[],n=ev.length,all=!!OPEN[id];
    if(!n)return '<div class="text-sm text-zinc-500">Nothing logged on this grant yet.</div>';
    return '<ul class="glog">'+(all?ev:ev.slice(0,LATEST)).map(row).join('')+'</ul>'+
      (n>LATEST?'<button type="button" class="glog-a mt-2" aria-expanded="'+all+'" onclick="_gLogToggle('+aesc(JSON.stringify(id))+')">'+
        (all?'Show the latest '+LATEST:'Show all '+n)+'</button>':'')+
      (all&&p.total>n?'<div class="text-xs text-zinc-500 mt-1">The latest '+n+' of '+p.total+'. Older ones are in the Edit log.</div>':'');
  }

  function draw(id,html){var el=document.getElementById('gLog');if(el&&el.getAttribute('data-grant')===id)el.innerHTML=html;}

  window._gLogHtml=function(id){css();
    return '<div id="gLog" data-grant="'+aesc(id)+'"><div class="text-sm text-zinc-500">Loading…</div></div>';};
  window._gLogLoad=function(id){
    runF('getGrantLog',[id],function(p){EV={};EV[id]=p||{};draw(id,list(id));},function(e){
      draw(id,'<div class="text-sm text-rose-700" role="alert">Could not load the activity log: '+esc((e&&e.message)||e||'unknown error')+
        ' <button type="button" class="glog-a" onclick="_gLogLoad('+aesc(JSON.stringify(id))+')">Try again</button></div>');});
  };
  // An in-place edit on the page (a note, the status, an amount) is in the log at once.
  window._gLogSaved=function(id){var el=document.getElementById('gLog');if(el&&el.getAttribute('data-grant')===id)_gLogLoad(id);};
  window._gLogToggle=function(id){OPEN[id]=!OPEN[id];draw(id,list(id));};
  window._gLogMore=function(b){var q=b.previousElementSibling,cut=q.classList.toggle('cut');b.textContent=cut?'more':'less';};
  window._gLogList=function(id,p,open){EV[id]=p;OPEN[id]=!!open;return list(id);};   // for the tests
})();
