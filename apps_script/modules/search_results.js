// The top search bar's results list (_uRender), drawn by _uSearch in Preview.html. Moved out of
// Preview.html on 22 Dec 2026. Each account, grant and contact carries its type label
// (_kindChip, modules/page_kind.js): a grant is often named after its account, and the small group
// headings scroll away. On a phone the second line is the code, account or organisation.
// Records-only (Accounts / Grants / Contacts), grouped under headers. Doc pages are NOT here —
// they live in Learn's own search, so the top bar stays a fast "jump to a record" tool.
function _uRender(box,groups,q){
  var items=[], html='';
  groups.forEach(function(grp){
    if(!grp.items.length)return;
    var chip=grp.kind&&window._kindChip?_kindChip(grp.kind):'';   // modules/page_kind.js
    html+='<div class="px-3 pt-2 pb-1 text-[10px] uppercase tracking-wider text-zinc-400 font-semibold">'+esc(grp.label)+'</div>';
    grp.items.forEach(function(it){var i=items.length;items.push(it);
      var tag=it.archived?'<span class="shrink-0 text-[10px] uppercase tracking-wider font-semibold px-1.5 py-0.5 rounded bg-amber-100 text-amber-800" title="Archived — hidden from the normal lists">Archived</span>':'';
      html+='<a data-i="'+i+'" onmousedown="event.preventDefault();'+it.go+';_uReset();" class="flex flex-col md:flex-row md:items-center md:justify-between gap-x-3 gap-y-0.5 px-4 py-2 cursor-pointer hover:bg-zinc-50 text-sm"><span class="flex items-center gap-2 min-w-0 max-w-full"><span class="truncate '+(it.archived?'text-zinc-500':'text-zinc-800')+'">'+esc(it.label)+'</span>'+chip+'</span><span class="flex items-center gap-2 min-w-0 md:shrink-0 max-w-full md:max-w-[45%]">'+tag+(it.sub?'<span class="text-xs text-zinc-400 truncate">'+esc(it.sub)+'</span>':'')+'</span></a>';});
  });
  window._uItems=items;window._uSel=-1;
  box.innerHTML=items.length?html:'<div class="px-4 py-3 text-sm text-zinc-400">No pages, accounts, grants, or contacts match “'+esc(q)+'”.</div>';
  box.classList.remove('hidden');}
