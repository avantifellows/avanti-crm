// Refresh the current page after an action without losing your place.
//
// Card actions (a reporting row's "mark done", reopen, delete, a meeting's held/missed, saving
// the reporting or meeting form) re-render the whole page with route(), and setView() scrolls to
// the top — so marking five reports done meant scrolling back down to the Reporting card five
// times (FR team, 30 Nov 2026). _routeKeep() is route() that puts the page back where it was.
//
// How: a capture-phase click listener remembers the last thing clicked inside #view (a modal's
// own clicks are outside it, so the card button that opened a form is still the one
// remembered). _routeKeep() records that element's enclosing section/card id and its offset on
// screen, plus scrollY as a fallback; setView() calls _keepPlace(), which restores it. The
// position is re-applied briefly while late content (async cards, the Tailwind CDN's styles)
// settles, and given up the moment the person scrolls.
(function(){
  var LAST=null, K=null;
  document.addEventListener('click',function(e){
    var v=document.getElementById('view');
    if(v&&v.contains(e.target))LAST=e.target;
  },true);

  window._routeKeep=function(){
    var a=LAST&&document.contains(LAST)&&LAST.closest?LAST.closest('[id^="gsec-"]'):null;
    K={hash:location.hash, at:Date.now(), y:window.scrollY,
       id:a?a.id:'', off:a?a.getBoundingClientRect().top:0};
    route();
  };

  // Called by setView. true = position restored (setView then skips its scroll-to-top).
  window._keepPlace=function(){
    var k=K;K=null;
    if(!k||k.hash!==location.hash||Date.now()-k.at>15000)return false;
    var set=null;
    function place(){
      if(set!==null&&Math.abs(window.scrollY-set)>2)return;   // the person scrolled: stop
      var a=k.id&&document.getElementById(k.id);
      var y=a?a.getBoundingClientRect().top+window.scrollY-k.off:k.y;
      window.scrollTo(0,Math.max(0,y));set=window.scrollY;
    }
    place();
    requestAnimationFrame(place);setTimeout(place,250);setTimeout(place,700);
    return true;
  };
})();
