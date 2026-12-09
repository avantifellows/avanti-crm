// Team page: "Claude permissions" — what each tier may do through the Avanti connector
// (agent_permissions.py). Admins only; each tick saves at once and is logged.
//   _claudePermsPanel()   draws the grid at the foot of the Team page
// Lives here because Preview.html may only shrink.
(function(){
  var cell=function(g,t){
    var on=!!g.allowed[t.key], def=!!g.default[t.key];
    return '<td class="text-center"><input type="checkbox" class="cursor-pointer" '+(on?'checked ':'')+
      'data-grp="'+aesc(g.key)+'" data-tier="'+aesc(t.key)+'" onchange="_claudePermToggle(this)" '+
      'title="'+aesc(g.label+' for '+t.label+(on===def?' (default)':' (changed from the default)'))+'">'+
      (on!==def?'<span class="block text-[10px] text-amber-600">changed</span>':'')+'</td>';
  };
  var locked=function(l,tiers){
    return '<tr class="bg-zinc-50/60"><td><div class="font-medium">'+esc(l.label)+' <span class="text-[10px] text-zinc-400">locked</span></div>'+
      '<div class="text-xs text-zinc-500">'+esc(l.blurb)+'</div></td>'+
      tiers.map(function(){return '<td class="text-center text-zinc-400">'+(l.allowed?'✓':'—')+'</td>';}).join('')+'</tr>';
  };
  window._claudePermsPanel=function(){
    var body=document.getElementById('teamBody'); if(!body||!(window.ME&&ME.can_admin))return;
    run('getAgentPermissions',[],function(r){
      if(!r||!r.tiers)return;
      var tiers=r.tiers;
      var head='<th>What Claude may do</th>'+tiers.map(function(t){
        return '<th class="text-center"><div>'+esc(t.label)+'</div><div class="text-[10px] font-normal text-zinc-400 normal-case">'+
          (t.members.length?esc(t.members.join(', ')):'nobody yet')+'</div></th>';
      }).join('');
      var rows=locked(r.locked[0],tiers)+r.groups.map(function(g){
        return '<tr><td><div class="font-medium">'+esc(g.label)+'</div><div class="text-xs text-zinc-500">'+esc(g.blurb)+'</div>'+
          '<details class="text-[11px] text-zinc-400"><summary class="cursor-pointer">'+g.methods.length+' actions</summary>'+
          esc(g.methods.join(', '))+'</details></td>'+tiers.map(function(t){return cell(g,t);}).join('')+'</tr>';
      }).join('')+locked(r.locked[1],tiers);
      var h='<div id="claudePermsPanel" class="card ring-soft overflow-hidden mt-5"><div class="px-4 py-3">'+
        '<div class="text-sm font-semibold">Claude permissions</div>'+
        '<div class="text-xs text-zinc-500 mt-1">What a Claude chat may do in the CRM for each kind of person, through the Avanti connector. '+
        '<b>Editors (FR)</b> and <b>Admins</b> need <b>Can edit from Claude</b> on their row; <b>Finance</b> is the finance role. '+
        'Every change Claude makes is logged under the person it acted for. A tick never goes past the website: '+
        'whatever the website keeps to admins stays with admins. Each tick saves at once and is logged.</div></div>'+
        '<div class="overflow-x-auto scroll-thin"><table class="modern"><thead><tr>'+head+'</tr></thead><tbody>'+rows+'</tbody></table></div></div>';
      var old=document.getElementById('claudePermsPanel');
      if(old)old.outerHTML=h; else body.insertAdjacentHTML('beforeend',h);
    });
  };
  window._claudePermToggle=function(el){
    var on=el.checked; el.disabled=true;
    runF('setAgentPermission',[el.getAttribute('data-grp'),el.getAttribute('data-tier'),on],function(res){
      _toast('Saved: '+((res&&res.allowed)?'on':'off')); _claudePermsPanel();   // redraw the panel only
    },function(){el.disabled=false; el.checked=!on;});
  };
})();
