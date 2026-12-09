// Detail-page rails that always fit the window (grant page, account page).
//
// A detail page's right rail is sticky, but it is often taller than the window (grant: Stage ·
// Term · Key dates · Classification · People ≈ 1,040px; account: Who to talk to · Details ·
// Engagement · Institution ≈ 1,000px). A sticky element taller than the window can never show
// its bottom until its column ends, and on a short tab or with cards collapsed the page cannot
// scroll that far — so the last card was unreachable.
//
// Mark the rail with data-fit-rail and call _fitRails() after setView. At lg (two columns) the
// rail gets its own scroll and a max-height of "window height − where the rail starts on
// screen", so its bottom is always on screen: before it sticks (it starts half-way down), once
// it sticks, and on a page too short to scroll. Recomputed on scroll, resize and any layout
// size change — the Tailwind CDN applies the two-column grid a moment AFTER setView, so the
// first measurement alone saw the rail stacked under the cards and capped it to a sliver.
(function(){
  var LG=window.matchMedia?window.matchMedia('(min-width:1024px)'):null;

  function css(){
    if(document.getElementById('fitRailCss'))return;
    var s=document.createElement('style');s.id='fitRailCss';
    s.textContent='@media (min-width:1024px){[data-fit-rail]{overflow-y:auto;overscroll-behavior:contain;padding-right:4px}}';
    document.head.appendChild(s);
  }

  // The app header is sticky too; rails stick below it (var --rail-hdr).
  function hdr(){
    var h=document.querySelector('header.sticky');
    document.documentElement.style.setProperty('--rail-hdr',(h?h.offsetHeight:0)+'px');
  }

  function fit(){
    document.querySelectorAll('[data-fit-rail]').forEach(function(r){
      if(LG&&!LG.matches){r.style.maxHeight='';return;}
      var top=Math.max(r.getBoundingClientRect().top,0);
      r.style.maxHeight=Math.max(window.innerHeight-top-12,160)+'px';
    });
  }

  var queued=false;
  function soon(){
    if(queued||!document.querySelector('[data-fit-rail]'))return;
    queued=true;requestAnimationFrame(function(){queued=false;hdr();fit();});
  }
  window.addEventListener('scroll',soon,{passive:true});
  window.addEventListener('resize',soon);

  var RO=null;
  window._fitRails=function(){
    css();hdr();
    if(RO)RO.disconnect();
    if(window.ResizeObserver){
      RO=new ResizeObserver(soon);
      // The rail, and its grid (the main column changing width/height moves the rail).
      document.querySelectorAll('[data-fit-rail]').forEach(function(r){
        RO.observe(r);if(r.parentElement)RO.observe(r.parentElement);
      });
    }
    fit();
    setTimeout(soon,300);   // where ResizeObserver is missing
  };
  window._fitRailsNow=fit;
})();
