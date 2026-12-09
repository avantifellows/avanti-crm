// Grant page navigation: a sticky strip of jump chips, collapsible cards, and a right rail that
// scrolls on its own.
//
// Why: the grant page's middle column runs ~5,000px (line-item budget, projection, reporting
// timeline, MoU summary, the AI read), and the right rail (Stage · Term · Key dates ·
// Classification · People) is taller than a laptop screen, so its bottom cards only came into
// view after scrolling past every middle card. Fundraisers said they could not find things.
//
// How: renderGrant wraps each middle card in _gSec(key, title, html, opts) and calls
// _gSecInit() after setView. Collapsing hides the card and shows a one-line bar in its place;
// it is a per-person choice remembered in this browser (localStorage), keyed by section — so
// "I never want the projection open" holds on every grant. Pure presentation: no data, no RPC.
(function(){
  var KEY='crm.gsec.';            // localStorage prefix: crm.gsec.<section> = '1' open | '0' closed
  var SECS=[];                    // [{key,title,count,closed}] for the current grant page, in order

  function stored(key){try{return localStorage.getItem(KEY+key);}catch(e){return null;}}
  function store(key,open){try{localStorage.setItem(KEY+key,open?'1':'0');}catch(e){}}
  function isClosed(key,def){var v=stored(key);return v==null?!!def:v==='0';}

  // CSS once. The rail rules only apply at lg (two columns); below that the rail stacks.
  function css(){
    if(document.getElementById('gsecCss'))return;
    var s=document.createElement('style');s.id='gsecCss';
    s.textContent=
      '.gsec{scroll-margin-top:var(--gsec-top,120px)}'+
      '.gsec.gsec-closed>.gsec-body{display:none}'+
      '.gsec:not(.gsec-closed)>.gsec-bar{display:none}'+
      '.gsec-t{cursor:pointer;user-select:none}'+
      '.gsec-t::before{content:"\\25BE";display:inline-block;width:1em;color:#a1a1aa;font-size:10px}'+
      '.gsec-t:hover{color:#0f766e}'+
      '#gsecStrip{top:var(--gsec-hdr,56px)}'+
      '#gsecStrip .gchip.gchip-on{background:#0f766e;color:#fff;border-color:#0f766e}'+
      // The rail's height/scroll come from modules/fit_rail.js (data-fit-rail); only its sticky top is here.
      '@media (min-width:1024px){#gRail{top:var(--gsec-top,120px)}}';
    document.head.appendChild(s);
  }

  // One middle card. `html` is the card exactly as before; empty html → no section, no chip.
  // opts: {count: number shown on the chip/bar, closed: default-collapsed, hint: bar text,
  //        hideIfEmpty: the card fills in later (data-loaded) — drop section + chip if it loads empty}
  window._gSec=function(key,title,html,opts){
    if(!html)return '';
    opts=opts||{};
    var closed=isClosed(key,opts.closed);
    SECS.push({key:key,title:title,count:opts.count});
    var cnt=(opts.count!=null&&opts.count!=='')?' <span class="text-zinc-400 font-normal normal-case">· '+esc(String(opts.count))+'</span>':'';
    return '<section id="gsec-'+key+'" data-gsec="'+key+'"'+(opts.hideIfEmpty?' data-gsec-hide-empty':'')+' class="gsec'+(closed?' gsec-closed':'')+'">'+
      '<button type="button" onclick="_gSecToggle(\''+key+'\',true)" class="gsec-bar card ring-soft w-full text-left px-4 py-2.5 mb-3 flex items-center justify-between gap-3 hover:bg-zinc-50">'+
        '<span class="text-xs uppercase tracking-wider font-semibold text-zinc-500"><span class="text-zinc-400 inline-block" style="width:1em;font-size:10px">&#9656;</span>'+esc(title)+cnt+'</span>'+
        '<span class="text-xs text-zinc-400">'+esc(opts.hint||'Show')+'</span></button>'+
      '<div class="gsec-body">'+html+'</div></section>';
  };

  // The strip. renderGrant drops this placeholder in; _gSecInit fills it once every section is known.
  window._gSecStrip=function(){SECS=[];return '<div id="gsecStrip" class="sticky z-20 -mx-1 px-1 py-2 mb-4 bg-zinc-50/95 backdrop-blur"></div>';};

  function chips(){
    var h='<div class="flex items-center gap-1.5 overflow-x-auto scroll-thin whitespace-nowrap">'+
      SECS.map(function(s){
        return '<button type="button" data-gchip="'+s.key+'" onclick="_gSecJump(\''+s.key+'\')" class="gchip shrink-0 px-2.5 py-1 rounded-full border border-zinc-200 bg-white text-xs text-zinc-700 hover:border-teal-600 hover:text-teal-700">'+
          esc(s.title)+(s.count!=null&&s.count!==''?' <span class="opacity-60">'+esc(String(s.count))+'</span>':'')+'</button>';
      }).join('')+
      // Below lg the rail (Stage, Term, Key dates, Classification, People) sits under the cards.
      '<button type="button" onclick="_gSecJumpRail()" class="lg:hidden shrink-0 px-2.5 py-1 rounded-full border border-teal-600 bg-white text-xs text-teal-700">Details &amp; people</button>'+
      '<span class="ml-auto shrink-0 pl-2 text-xs text-zinc-400">'+
        '<a class="cursor-pointer hover:text-teal-700" onclick="_gSecAll(true)">Expand all</a> · '+
        '<a class="cursor-pointer hover:text-teal-700" onclick="_gSecAll(false)">Collapse all</a></span></div>';
    var el=document.getElementById('gsecStrip');if(el)el.innerHTML=h;
  }

  // The header label of an open card doubles as its collapse handle. Cards that redraw
  // themselves later (the AI read, reporting after an add) lose the mark, so re-mark on change.
  function mark(sec){
    var t=sec.querySelector('.gsec-body .uppercase');
    if(t&&!t.classList.contains('gsec-t')){t.classList.add('gsec-t');t.title='Collapse';}
  }
  function markAll(){document.querySelectorAll('.gsec').forEach(mark);emptyCheck();}

  // A late-filling card (the AI read) can't be judged at render time: its placeholder is always
  // empty. Once it reports data-loaded, hide the section and its chip if nothing came back (a
  // read-only viewer of a grant with no AI read); an editor gets the Generate card, so it stays.
  function emptyCheck(){
    document.querySelectorAll('.gsec[data-gsec-hide-empty]').forEach(function(sec){
      var l=sec.querySelector('.gsec-body [data-loaded]');if(!l)return;
      var empty=!l.innerHTML.trim(), key=sec.getAttribute('data-gsec');
      sec.style.display=empty?'none':'';
      var c=document.querySelector('[data-gchip="'+key+'"]');if(c)c.style.display=empty?'none':'';
    });
  }

  // Sticky offsets: the app header, then the strip, then the rail under both.
  function offsets(){
    var hdr=document.querySelector('header.sticky');var strip=document.getElementById('gsecStrip');
    var hh=hdr?hdr.offsetHeight:0, sh=strip?strip.offsetHeight:0, root=document.documentElement.style;
    root.setProperty('--gsec-hdr',hh+'px');
    root.setProperty('--gsec-top',(hh+sh+12)+'px');
  }

  var OBS=null;
  window._gSecInit=function(){
    css();chips();markAll();offsets();
    var main=document.getElementById('gMain');
    if(OBS)OBS.disconnect();
    // attributes: data-loaded is set even when the loaded card is empty (no childList change).
    if(main){OBS=new MutationObserver(markAll);OBS.observe(main,{childList:true,subtree:true,attributes:true,attributeFilter:['data-loaded']});}
    if(window._fitRails)_fitRails();   // the rail always fits the window (modules/fit_rail.js)
    if(main&&!main._gsecClick){
      main._gsecClick=true;
      main.addEventListener('click',function(ev){
        var t=ev.target.closest&&ev.target.closest('.gsec-t');
        if(!t||ev.target.closest('a,button,input,select,textarea,[contenteditable]'))return;
        var sec=t.closest('.gsec');if(sec)_gSecToggle(sec.getAttribute('data-gsec'),false);
      });
    }
  };
  window.addEventListener('resize',function(){if(document.getElementById('gsecStrip'))offsets();});

  window._gSecToggle=function(key,open){
    var sec=document.getElementById('gsec-'+key);if(!sec)return;
    sec.classList.toggle('gsec-closed',!open);store(key,open);if(window._fitRailsNow)_fitRailsNow();
  };
  window._gSecJump=function(key){
    _gSecToggle(key,true);
    var sec=document.getElementById('gsec-'+key);if(!sec)return;
    sec.scrollIntoView({behavior:'smooth',block:'start'});
    var c=document.querySelector('[data-gchip="'+key+'"]');
    if(c){c.classList.add('gchip-on');setTimeout(function(){c.classList.remove('gchip-on');},1200);}
  };
  window._gSecJumpRail=function(){var r=document.getElementById('gRail');if(r)r.scrollIntoView({behavior:'smooth',block:'start'});};
  window._gSecAll=function(open){SECS.forEach(function(s){_gSecToggle(s.key,open);});};
})();
