// "On this page": the rail beside a detail page's boxes (grant page redesign, PR 4, Dec 2026).
//
// Replaces the chip strip both detail pages had (grant_sections.js, gone since PR 8). A quiet
// list on the left holds every box, grouped under Money, Delivery and Relationship, and stays in
// view as you scroll, lighting up the box you are in. A box with an open flag gets a red dot
// (amber when its worst flag is amber); a box with only switched-off flags gets a hollow grey one.
// Needs attention and Tasks carry their counts. Under 1100px the rail folds into one "Jump to"
// dropdown above the boxes.
//
// Use: draw the body with _pgShell(boxesHtml) after building the boxes with box()
// (box.js registers each one), setView it, then call _pgInit(). _pgJump(key) scrolls to a box.
// go('grant', id, '#box') opens a page at a box: go() leaves the box in window._goBox and
// _pgInit scrolls there once the page has drawn, then holds it at the top while late cards load
// above it (_pgHold). The account page's Needs attention lines open grant boxes this way (PR 8).

(function(){
  var GROUPS=[['top',''],['money','Money'],['delivery','Delivery'],['relationship','Relationship']];

  function css(){
    if(document.getElementById('pgRailCss'))return;
    var s=document.createElement('style');s.id='pgRailCss';
    s.textContent=
      '.pg-wrap{display:flex;gap:32px;align-items:flex-start}'+
      '.pg-rail{flex:0 0 210px;position:sticky;top:var(--pg-hdr,56px);max-height:calc(100vh - var(--pg-hdr,56px) - 16px);overflow-y:auto;font-size:14px;padding-bottom:12px}'+
      '.pg-rail .h{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:#52525b;font-weight:600;margin:14px 10px 4px}'+
      '.pg-rail .h.first{margin-top:0;margin-bottom:8px}'+
      '.pg-rail a{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:6px 10px;border-radius:6px;color:#3f3f46;cursor:pointer;text-decoration:none}'+
      '.pg-rail a:hover{background:#f4f4f5;color:#0f766e}'+
      '.pg-rail a.on{background:#f0fdfa;color:#115e59;font-weight:600}'+
      '.pg-dot{width:8px;height:8px;border-radius:50%;flex:0 0 8px}.pg-dot.red{background:#b91c1c}.pg-dot.amber{background:#d97706}'+
      '.pg-dot.off{border:1.5px solid #a1a1aa;box-sizing:border-box}'+
      '.pg-n{font-size:12px;color:#71717a}.pg-n.red{background:#b91c1c;color:#fff;border-radius:999px;padding:0 7px}'+
      '.pg-main{flex:1 1 640px;min-width:0;max-width:980px}'+
      '.pg-jump{display:none;align-items:center;gap:8px;font-size:14px;margin-bottom:12px}'+
      '.pg-jump select{font:inherit;padding:6px 10px;border:1px solid #d4d4d8;border-radius:8px;background:#fff;max-width:100%;min-width:0;flex:1 1 auto}'+
      '@media (max-width:1100px){.pg-rail{display:none}.pg-jump{display:flex}.pg-wrap{display:block}}'+
      // On a phone the jump list stays under the sticky top bar while the page scrolls; offsets() makes a box
      // it jumps to land below both.
      '@media (max-width:767px){.pg-jump{position:sticky;top:calc(var(--pg-hdr,67px) - 8px);z-index:20;background:#fafaf7;padding:6px 0;margin-bottom:6px}}';
    document.head.appendChild(s);
  }

  function dot(b){
    if(b.open)return '<span class="pg-dot '+(b.red?'red':'amber')+'" title="'+aesc(b.open+' open flag'+(b.open===1?'':'s'))+'"></span>';
    if(b.off)return '<span class="pg-dot off" title="A flag switched off on purpose"></span>';
    return '';}
  function badge(b){
    if(b.key==='attention')return b.count?'<span class="pg-n red">'+esc(String(b.count))+'</span>':'<span class="pg-n">0</span>';
    if(b.count!=null&&b.count!=='')return '<span class="pg-n">'+esc(String(b.count))+'</span>';
    return dot(b);}
  function optText(b){
    var n=b.key==='attention'||(b.count!=null&&b.count!=='')?' · '+b.count:'';
    return b.title+n+(b.open?' ●':(b.off?' ○':''));}

  function rail(boxes){
    var h='<nav class="pg-rail" aria-label="On this page"><div class="h first">On this page</div>';
    GROUPS.forEach(function(g){
      var bs=boxes.filter(function(b){return b.group===g[0];});if(!bs.length)return;
      if(g[1])h+='<div class="h">'+esc(g[1])+'</div>';
      h+=bs.map(function(b){return '<a data-rail="'+aesc(b.key)+'" onclick="_pgJump('+aesc(JSON.stringify(b.key))+')">'+
        '<span>'+esc(b.title)+'</span>'+badge(b)+'</a>';}).join('');
    });
    return h+'</nav>';}

  function jump(boxes){
    return '<label class="pg-jump"><span class="text-zinc-500 shrink-0">Jump to</span><select aria-label="Jump to a box" onchange="if(this.value)_pgJump(this.value);this.selectedIndex=0">'+
      '<option value="">Choose a box…</option>'+
      GROUPS.map(function(g){
        var bs=boxes.filter(function(b){return b.group===g[0];});if(!bs.length)return '';
        var o=bs.map(function(b){return '<option data-rail="'+aesc(b.key)+'" value="'+aesc(b.key)+'">'+esc(optText(b))+'</option>';}).join('');
        return g[1]?'<optgroup label="'+aesc(g[1])+'">'+o+'</optgroup>':o;}).join('')+
      '</select></label>';}

  // The page body: the rail on the left, the Jump to dropdown and the boxes on the right.
  window._pgShell=function(boxesHtml){
    css();var boxes=window._boxList?_boxList():[];
    return '<div class="pg-wrap">'+rail(boxes)+'<div class="pg-main" id="gMain">'+jump(boxes)+boxesHtml+'</div></div>';};

  function offsets(){
    var hdr=document.querySelector('header.sticky'),hh=hdr?hdr.offsetHeight:0,root=document.documentElement.style;
    var j=document.querySelector('.pg-jump'),jh=j&&getComputedStyle(j).position==='sticky'?j.offsetHeight:0;   // phone: stuck under the bar
    root.setProperty('--pg-hdr',(hh+8)+'px');root.setProperty('--pg-top',(hh+jh+12)+'px');}

  window._pgJump=function(key){
    var k=String(key||'').replace(/^#/,''),sec=document.getElementById('gsec-'+k);
    if(!sec||sec.style.display==='none')return false;
    sec.scrollIntoView({behavior:'smooth',block:'start'});mark(k);
    return true;};

  function mark(k){document.querySelectorAll('.pg-rail a[data-rail]').forEach(function(a){a.classList.toggle('on',a.getAttribute('data-rail')===k);});}

  // Light up the box in view: the last box whose top has passed the header line.
  var SPY=null;
  function spy(){
    var secs=[].slice.call(document.querySelectorAll('#gMain > .gbox'));if(!secs.length)return;
    var line=(parseInt(getComputedStyle(document.documentElement).getPropertyValue('--pg-top'),10)||72)+8,cur=secs[0];
    secs.forEach(function(s){if(s.style.display!=='none'&&s.getBoundingClientRect().top<=line)cur=s;});
    mark(cur.getAttribute('data-box'));}

  window._pgInit=function(){
    css();offsets();if(window._boxInit)_boxInit(document.getElementById('gMain'));
    if(!SPY){SPY=function(){if(document.getElementById('gMain'))spy();};
      window.addEventListener('scroll',SPY,{passive:true});window.addEventListener('resize',function(){offsets();SPY();});}
    spy();
    var want=window._goBox;window._goBox='';
    if(want)setTimeout(function(){if(_pgJump(want))hold(want);},0);};

  // Opened at a box (go(..., '#box'), e.g. from the account page's Needs attention): boxes above it
  // can grow after the jump (the disbursement schedule and the AI read load late) and push it down
  // the page. Keep it at the top while the page settles, until the reader scrolls or 4s pass.
  function hold(k){
    var main=document.getElementById('gMain');if(!main||!window.ResizeObserver)return;
    var EV=['wheel','touchstart','keydown','mousedown'],ro;
    var stop=function(){if(ro)ro.disconnect();EV.forEach(function(e){window.removeEventListener(e,stop,true);});};
    ro=new ResizeObserver(function(){var sec=document.getElementById('gsec-'+k);if(sec&&sec.style.display!=='none')sec.scrollIntoView({block:'start'});});
    ro.observe(main);EV.forEach(function(e){window.addEventListener(e,stop,true);});
    setTimeout(stop,4000);}
  window._pgHold=hold;
})();

if(typeof module!=='undefined'&&module.exports)module.exports={_pgShell:window._pgShell,_pgJump:window._pgJump,_pgHold:window._pgHold};
