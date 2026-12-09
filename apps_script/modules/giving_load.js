// Giving page loader. Search / tab / location toggles re-render from the cached payload so
// they're instant; only a navigation or a data mutation (force=true) re-fetches.
// The open-needs counts cost ~1-2 s server-side (getNeedsCounts walks the whole task list), so
// the page draws first, with the last known counts, and the fresh counts land after. They are
// PATCHED into their fixed-width slots (_dshPatchNeeds in giving_view.js), not re-rendered:
// a full redraw grew the page ~460 px a second after load, scrolled to the top and closed
// any open ▸ drawer or filter pill (Nov 2026 review, P15). Only the "Has open needs" filter
// depends on the counts for WHICH rows show, so only then is the view redrawn.
function renderDash(force){
  if(window._dashData&&!force){_dashView(window._dashData);return;}
  busy();runPF('getDashboard',[window.CUR_DSH_BACK||0,false],function(d){d=d||{};d.counts=window._dashCounts||{};window._dashData=d;_dashView(d);
    runPF('getNeedsCounts',[],function(c){c=c||{};var same=JSON.stringify(c)===JSON.stringify(window._dashCounts||{});window._dashCounts=c;
      if(window._dashData!==d)return;d.counts=c;
      if(same||(location.hash.replace(/^#/,'')||'dash').split('/')[0]!=='dash')return;
      if(CUR_NEEDS&&!Object.keys(window._gsel||{}).length){_dashView(d);return;}
      _dshPatchNeeds(c);});});
}
