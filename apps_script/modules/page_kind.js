// What kind of record is this? The Grant / Account / Contact label above the name on the three
// detail pages, the same label on each top-search result (search_results.js), and the browser tab's
// title: "Scholarships (Grant)". Asked for by Akshay, 22 Dec 2026: "something that makes it very
// clear that we are on a grant page - and not confuse it for an account page"; many grants share
// part of their name with their account.
//
//   _pageKind(kind, extra)  the line above the h1: the label, then `extra` HTML ("in <account>").
//                           Callers guard it: (window._pageKind?_pageKind('grant'):'').
//   _kindChip(kind)         the label alone.
//   _pageTitle(kind, name)  the tab title; call it AFTER setView. Any other page gets the app's own.
//
// kind: [label, colour, the route it is shown on]. White text on each is at least 7:1. Inline
// colours, so they need no compiled Tailwind class.
var _KINDS={grant:['Grant','#5b2a6e','grant'],account:['Account','#115e59','donor'],contact:['Contact','#1e3a5f','contact']};
function _kindChip(kind){var k=_KINDS[kind];if(!k)return '';
  return '<span data-kind="'+kind+'" class="shrink-0 inline-block rounded font-semibold" style="background:'+k[1]+';color:#fff;font-size:13px;line-height:1.4;padding:2px 10px">'+k[0]+'</span>';}
function _pageKind(kind,extra){var c=_kindChip(kind);if(!c)return '';
  return '<div data-page-kind class="mb-2 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-sm text-zinc-600">'+c+(extra?'<span class="min-w-0">'+extra+'</span>':'')+'</div>';}

var _APP_TITLE=document.title,_titleHash=null,_titleObs=null;
function _pageTitle(kind,name){
  var k=_KINDS[kind];
  // A slow answer can arrive after the reader has moved on: it must not name the page they are on now.
  if(!k||location.hash.replace(/^#/,'').split('/')[0]!==k[2])return;
  var set=function(n){n=String(n||'').trim();document.title=n&&n!=='—'?n+' ('+k[0]+')':k[0];};
  _titleHash=location.hash;set(name);
  // A name edited in place in the h1 (_inlineText) does not redraw the page: follow it. While the
  // input is open there is no such element, so the title waits for the save (or the undo).
  if(_titleObs){_titleObs.disconnect();_titleObs=null;}
  var h1=document.querySelector('#view h1');
  if(h1&&h1.querySelector('[data-cell]')&&window.MutationObserver){
    _titleObs=new MutationObserver(function(){var el=h1.querySelector('[data-cell]');if(el&&location.hash===_titleHash)set(el.textContent);});
    _titleObs.observe(h1,{childList:true,subtree:true,characterData:true});}
}
// Leaving a record puts the app's title back at once. Compared by hash, not reset blindly: a page
// drawn from cache may already have set its own title before this listener runs.
window.addEventListener('hashchange',function(){if(_titleHash!==null&&location.hash!==_titleHash){
  _titleHash=null;if(_titleObs){_titleObs.disconnect();_titleObs=null;}document.title=_APP_TITLE;}});
