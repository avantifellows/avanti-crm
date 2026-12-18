// Giving sheet (Dec 2026): the Giving page's one compact table. It replaced the organisations
// table (one row per account), the "Organisations that gave — no grant record" panel and the
// collapsed Individuals section, which people kept missing (the AF USA lead, 4 Dec 2026).
//
//   - One row per GRANT, because a grant's stage, likelihood, FC / NFC, decision date and
//     yearly amounts live on the grant and are changed here, in place.
//   - Plus one row per donor whose money is gifts, not a grant: an organisation that gave with
//     no grant record, or an individual. A donor whose money IS a grant appears by that grant
//     only; their gifts are payment against it (the rule getPipeline's ind_grant applies).
//   - Three year columns on every stage: the viewed year, the one before and the one after.
//     The ROWS are still the viewed year's (giving_export.in_view); the side years are context.
//   - Rows are grouped by lane (Committed / Pipeline / Cultivation), each with per-year totals.
//
// _dashView (giving_view.js) builds the lists and calls _givingSheet; edits save through
// setInlineField, patch the cached payload and redraw from it, so a grant moved to another
// stage moves to its lane at once, without a reload.
//
// Read like a sheet, edit like a sheet (18 Dec 2026): a cell shows its value as text, and a
// click opens ONE editor in its place. The first version drew a live dropdown or date box in
// every cell, about 480 of them on All stages, which buried the money under chevrons and made
// a stray arrow key a stage change. A stage change offers Undo. The ▸ drawer is the grant's
// own: its issues with their reasons, every year of its money, and one line about the account
// (the account-level drawer re-listed the sibling grants already on the sheet).

var _SH_LANE_LABEL={committed:'Committed',pipeline:'Pipeline',cultivation:'Cultivation'};

// Sheet density: 13 px type, 28 px rows, the viewed year shaded. Its own <style> because
// Preview.html may only shrink.
if(typeof document!=='undefined'&&document.head)document.head.insertAdjacentHTML('beforeend','<style>'+
  'table.gsheet{font-size:13px}table.gsheet th,table.gsheet td{padding:3px 5px;white-space:nowrap;vertical-align:middle}'+
  'table.gsheet .gcur{background:#f6f6f2}table.gsheet tr.glane td{background:#fafaf7;font-size:11px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:#71717a;padding-top:8px}'+
  'table.gsheet .gname{max-width:9.5rem;overflow:hidden;text-overflow:ellipsis}table.gsheet .gcode{max-width:6.5rem;overflow:hidden;text-overflow:ellipsis;font-family:ui-monospace,monospace;font-size:12px}'+
  'table.gsheet .gpoc{max-width:5rem;overflow:hidden;text-overflow:ellipsis}'+
  'table.gsheet .gneeds{min-width:3.2rem!important}'+
  // An editable value: plain text until the row is hovered, then a dotted underline.
  'table.gsheet .she{cursor:pointer;border-bottom:1px dotted transparent}table.gsheet tr:hover .she{border-bottom-color:#a1a1aa}'+
  'table.gsheet .she:focus{outline:2px solid #5eead4;outline-offset:1px;border-radius:3px}table.gsheet .shph{color:transparent}table.gsheet tr:hover .shph{color:#a1a1aa}'+
  'table.gsheet .shc{font-size:13px;padding:1px 3px;border:1px solid #d4d4d8;border-radius:4px;background:#fff;max-width:11rem}table.gsheet input.shc[type=date]{width:8rem;font-size:12px}'+
  '.shdr .shyr{border:1px solid #e4e4e7;border-radius:6px;padding:3px 8px;min-width:4.6rem}.shdr .shyr.cur{background:#f4f4f0}'+
  '</style>');

// Which lane a grant sits in. The one rule: _dashView's filters and the "moved to …" note both
// read it, so the sheet cannot disagree with itself after an edit. An ended grant counts as
// Committed only while it carries money in the viewed year; Rejected and the like drop off.
function _shLane(g){
  var s=g.status||'',b=_gfBucket(s),ended=/^(grant complete \/ ended|closed)$/i.test(s);  // 'closed' = pre-rename spelling
  if((b==='committed'||ended)&&(!ended||(g.amount||0)>0))return 'committed';
  return (b==='pipeline'||b==='cultivation')?b:'';}

// The two-digit years of the three columns (the server's _gyear for the viewed year, ±1).
function _shYears(ent,back){var y=_dshYearNum(ent,back);return [y-1,y,y+1];}

// The grant-status, likelihood and FC / NFC options, from the admin Lists like the grant page.
function _shOpts(name,fb){var l=(window.ME&&ME.lists&&ME.lists[name])||[];
  return l.length?l:fb.map(function(x){return {value:x,label:x};});}

function _shGrantRow(g,lane){
  var b=g.yr_budgeted||[0,g.budgeted||0,0],c=g.yr_carry||[0,g.carry_forward||0,0];
  return {k:'grant',lane:lane,g:g,id:g.grant_id||'',aid:g.account_id||'',acct:g.account||'',
          type:g.grant_type||'',poc:g.fr_poc||'',v:[b[0]+c[0],b[1]+c[1],b[2]+c[2]],b:b,c:c};}

// Rows for one lane: grants grouped by account (biggest account first), then gift-only donors.
function _shLaneRows(lane,grants,gifts,people){
  var out=[];
  _grpByAcct((grants||[]).slice().sort(function(a,b){return (b.amount||0)-(a.amount||0);})).forEach(function(grp){
    grp.grants.map(function(g){return _shGrantRow(g,lane);})
      .sort(function(a,b){return b.v[1]-a.v[1];}).forEach(function(r){out.push(r);});});
  var byCur=function(a,b){return b.v[1]-a.v[1];},tail=[];
  (gifts||[]).forEach(function(i){tail.push({k:'gift',lane:lane,i:i,aid:i.account_id,acct:i.account_name||'',
    type:i.grant_type||'',poc:i.fr_poc||'',v:[i.prev_fy||0,i.cur_fy||0,0],
    stage:'Gave · no grant',tip:(i.cur_fy_count||0)+' gift'+(i.cur_fy_count===1?'':'s')+' this year · last '+(i.last_date||'—')});});
  // A donor who holds a grant in this lane shows by that grant (above), not a second time here:
  // their gifts are payment against it, and the grant supersedes their target ask.
  var hasGrant={};(grants||[]).forEach(function(g){if(g.account_id)hasGrant[g.account_id]=1;});
  (people||[]).forEach(function(i){
    if(hasGrant[i.account_id])return;
    tail.push({k:'person',lane:lane,i:i,aid:i.account_id,acct:i.account_name||'',type:'Individual',poc:i.fr_poc||'',
      v:[i.prev_fy||0,lane==='committed'?(i.cur_fy||0):(i.target_amount||0),0],
      stage:lane==='committed'?'Gave':'Renewal ask',
      tip:lane==='committed'?('Last gift '+(i.last_date||'—')+(i.location?' · '+i.location:'')):
        ('Target ask'+(i.target_date?' due '+i.target_date:'')+' · last gift '+(i.last_date||'never'))});});
  return out.concat(tail.sort(byCur));}

// Hover detail for a grant's dot: its flags (worst first), the health sentence and Utilised.
function _shFlagCell(g,n,aid,showNeeds){
  var items=_rowFlags([g],false);
  var tip=items.map(function(e){return _flagText(e.f)+(e.codes.length>1?' ×'+e.codes.length:'');}).join('\n');
  if(g.why)tip+=(tip?'\n\n':'')+g.why;
  if(g.utilised_pct!==''&&g.utilised_pct!=null)tip+=(tip?'\n\n':'')+'Utilised '+g.utilised_pct+'% as of '+(g.utilised_as_of||'—');
  return '<div class="flex items-center gap-1.5"'+(tip?' title="'+esc(tip)+'"':'')+'>'+
    (g.health?_healthDot(g.health):'')+(items.length>1?'<span class="text-[11px] text-zinc-400">'+items.length+'</span>':'')+
    (showNeeds?_needsSlot(aid,n):'')+'</div>';}

// Stage reads as a pill coloured by lane, so All stages shows a grant's lane at a glance. The
// colours are the account stage chips' (_stageChip).
var _SH_CHIP={committed:'bg-emerald-100 text-emerald-800',pipeline:'bg-teal-100 text-teal-800',cultivation:'bg-sky-100 text-sky-800'};
function _shChip(g){return '<span class="inline-flex text-xs px-2 py-0.5 rounded-full font-medium '+(_SH_CHIP[_shLane(g)]||'bg-zinc-100 text-zinc-600')+'">'+esc(g.status||'—')+'</span>';}
function _shDate(d){if(!d)return '';var t=new Date(String(d).slice(0,10)+'T00:00:00');
  return isNaN(t)?String(d):t.toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'2-digit'});}
// One editable value. html = what it shows; an empty value shows a faint — on row hover only.
function _shEd(id,field,html,title){
  return '<span class="she'+(html?'':' shph')+'" tabindex="0" data-id="'+esc(id)+'" data-f="'+field+'"'+(title?' title="'+esc(title)+'"':'')+
    ' onclick="_shOpen(this,event)" onkeydown="if(event.key===\'Enter\')_shOpen(this,event)">'+(html||'—')+'</span>';}

function _shAmt(r,i,yy,cur,edit){
  var v=r.v[i],shown=v?esc(money(v,cur)):'';
  var cls=v?(r.lane==='committed'?'font-medium text-zinc-900':'text-teal-700'):'';
  var tip=r.c&&r.c[i]?money(r.b[i],cur)+' budgeted + '+money(r.c[i],cur)+' carry forward':'';
  if(!edit||r.k!=='grant'||!r.id)return v?'<span class="'+cls+'"'+(tip?' title="'+esc(tip)+'"':'')+'>'+shown+'</span>':'<span class="text-zinc-300">—</span>';
  return '<span class="'+cls+'">'+_shEd(r.id,'fy'+yy+'_amount',shown,(tip?tip+'\n':'')+'Click to edit the budgeted amount for '+_yLabel(window.CUR_ENT,yy))+'</span>';}

// The sheet. ctx = {ent, cur, back, lanes:[{lane, rows}], counts, sel, top}
function _givingSheet(ctx){
  var yrs=_shYears(ctx.ent,ctx.back),labs=[ctx.back+1,ctx.back,ctx.back-1].map(function(b){return _fyLabel(ctx.ent,b);});
  var edit=_canEdit(),cur=ctx.cur,sel=ctx.sel,counts=ctx.counts||{};
  var GS=_shOpts('grant_status',['Qualified lead','Outreach made','In conversation','Concept note','Renewal due','Sent','Final stages of approval','Approved','Signed','Grant Complete / Ended','Rejected','Deprioritized','On hold']);
  var LK=_shOpts('likelihood',['High','Medium','Low']),FC=_shOpts('fc_nfc',['FC','NFC']);
  window._SH_OPTS={status:GS,likelihood:LK,fc_nfc:FC};window._shCur=cur;
  // Likelihood and Decision belong to open asks: a Committed-only sheet leaves them off.
  var asks=ctx.lanes.some(function(L){return L.lane!=='committed';});
  var cols=['Account','Grant','Type','FC','POC','Stage',labs[0],labs[1],labs[2]].concat(asks?['Likely','Decision']:[]).concat(['']);
  var TIP={'Likely':'Likelihood the ask lands: High / Medium / Low','FC':'Which FCRA account the money lands in. Set per grant.',
           'Decision':'When the donor decides, for open asks'};
  TIP[labs[1]]='The viewed year. Committed rows show funds available (budgeted + carry forward); Pipeline and Cultivation rows show the ask, in teal.';
  TIP[labs[0]]=TIP[labs[2]]='For context: the same grants’ money the year before and after.';
  var nCol=cols.length+1+(sel?1:0),h='';
  h+='<div class="card ring-soft mb-4 overflow-hidden"><div class="overflow-x-auto scroll-thin"><table class="modern no-sort gsheet"><thead><tr>'+
    (sel?'<th style="width:26px;"></th>':'')+'<th style="width:16px;"></th>'+
    cols.map(function(c,i){var num=i>=6&&i<=8;return '<th class="'+(num?'text-right':'')+(i===7?' gcur':'')+'"'+(TIP[c]?' title="'+esc(TIP[c])+'"':'')+'>'+esc(c)+'</th>';}).join('')+
    '</tr></thead><tbody>';
  var any=false;
  ctx.lanes.forEach(function(L){
    var rows=L.rows;if(!rows.length&&ctx.lanes.length>1)return;any=any||rows.length>0;
    var tot=[0,1,2].map(function(i){return rows.reduce(function(s,r){return s+(r.v[i]||0);},0);});
    h+='<tr class="glane"><td colspan="'+((sel?1:0)+7)+'">'+esc(_SH_LANE_LABEL[L.lane]||L.lane)+' · '+rows.length+'</td>'+
      tot.map(function(v,i){return '<td class="text-right num'+(i===1?' gcur':'')+'">'+(v?esc(money(v,cur)):'')+'</td>';}).join('')+'<td colspan="'+(asks?3:1)+'"></td></tr>';
    var last='';
    rows.forEach(function(r,idx){
      var rid='sh_'+L.lane+'_'+idx,g=r.g||{},first=r.aid!==last||!r.aid;last=r.aid;
      var link=r.aid?'<a class="text-teal-700 hover:underline cursor-pointer" onclick="event.stopPropagation();go(\'donor\',\''+esc(r.aid)+'\')">'+esc(r.acct)+'</a>':esc(r.acct);
      var acct='<td class="gname" title="'+esc(r.acct)+'">'+(first?link:'<span class="text-zinc-300">〃</span>')+'</td>';
      var grant='<td class="gcode">'+(r.k==='grant'?'<a class="hover:underline cursor-pointer text-zinc-600" title="'+esc(g.grant_name||'')+' — open the grant" onclick="event.stopPropagation();go(\'grant\',\''+esc(r.id)+'\')">'+esc(g.grant_code||g.grant_name||'grant')+'</a>':'')+'</td>';
      var ed=edit&&r.k==='grant'&&r.id,open=r.k==='grant'&&r.lane!=='committed';
      var cell=function(field,html){return ed?_shEd(r.id,field,html):html;};
      var stage=r.k==='grant'?cell('status',_shChip(g)):'<span class="text-zinc-500" title="'+esc(r.tip||'')+'">'+esc(r.stage)+'</span>';
      var lk=open?cell('likelihood',esc(g.likelihood||'')):'';
      var fc=r.k==='grant'?cell('fc_nfc',esc(g.fc_nfc||'')):'';
      var dd=open?cell('decision_date',esc(_shDate(g.decision_date))):'';
      var flag=r.k==='grant'?_shFlagCell(g,counts[r.aid]||0,r.aid,first):(first&&r.aid?_needsSlot(r.aid,counts[r.aid]||0):'');
      // A grant row opens its own drawer; a gift-only row opens the donor's giving history.
      h+='<tr class="click" onclick="'+(r.k==='grant'&&r.id?'_shDrawer(\''+rid+'\',\''+esc(r.aid||'')+'\',\''+esc(r.id)+'\',event)':'_dshExpand(\''+rid+'\',\''+esc(r.aid||'')+'\',event)')+'">'+
        (sel?'<td onclick="event.stopPropagation()">'+(r.k==='grant'&&r.id?'<input type="checkbox" title="Select grant" onchange="_gtoggleMany(\''+esc(r.id)+'\',this.checked)">':'')+'</td>':'')+
        '<td><span id="ar_'+rid+'" class="text-zinc-300">▸</span></td>'+acct+grant+
        '<td class="text-zinc-500">'+esc(r.type||'')+'</td><td>'+fc+'</td>'+
        '<td class="text-zinc-500 gpoc" title="'+esc(_who(r.poc))+'">'+esc(_who(r.poc))+'</td>'+
        '<td>'+stage+'</td>'+
        yrs.map(function(yy,i){return '<td class="text-right num'+(i===1?' gcur':'')+'">'+_shAmt(r,i,yy,cur,edit)+'</td>';}).join('')+
        (asks?'<td>'+lk+'</td><td>'+dd+'</td>':'')+'<td>'+flag+'</td></tr>';
      h+='<tr id="br_'+rid+'" hidden><td></td><td colspan="'+(nCol-1)+'" id="bc_'+rid+'" style="background:#fafaf7;padding:.6rem .8rem;white-space:normal"></td></tr>';});
  });
  if(!any)h+='<tr><td colspan="'+nCol+'" class="text-center py-10 text-zinc-400 text-sm">Nothing here yet.</td></tr>';
  h+='</tbody></table></div></div>';
  return h;}

// ── Editing ──
function _shGrant(id){var d=window._dashData,p=d&&d.pipeline,out=null;
  Object.keys(p||{}).forEach(function(e){(p[e].grants||[]).forEach(function(g){if(g.grant_id===id)out=g;});});return out;}
// Redraw from the cached payload, holding the scroll position.
function _shRedraw(){var y=window.scrollY;_dashView(window._dashData);window.scrollTo(0,y);}
// A stage change is the one edit that moves a row out of sight, so it offers Undo for 6 s.
function _shUndoToast(msg,undo){
  var t=document.createElement('div');
  t.className='fixed bottom-5 left-1/2 -translate-x-1/2 z-[80] px-4 py-2 rounded-lg shadow-lg text-sm bg-emerald-700 text-white flex items-center gap-3';
  t.innerHTML='<span></span><button class="px-2 py-0.5 rounded border border-white/60 font-medium hover:bg-white/10">Undo</button>';
  t.firstChild.textContent='✓ '+msg;
  var gone=function(){if(t.parentNode)t.remove();};
  t.lastChild.onclick=function(){gone();undo();};
  document.body.appendChild(t);setTimeout(gone,6000);}
function _shSave(id,field,val,el,after,noUndo){
  if(el)el.disabled=true;
  var g0=_shGrant(id),prev=g0?(g0[field]||''):'';
  runF('setInlineField',['grant',id,field,val],function(res){
    if(el)el.disabled=false;
    if(!res||!res.ok){_toast('Save failed',true);_shRedraw();return;}
    var g=_shGrant(id);if(!g){_toast(field.replace(/_/g,' ')+' saved');return;}
    var from=_shLane(g);g[field]=val;if(after)after(g);
    var to=_shLane(g),name=g.grant_code||g.grant_name||'Grant';
    if(field==='status'){
      var msg=name+' → '+val+(from===to?'':(to?' · moved to '+_SH_LANE_LABEL[to]:' · left the open stages'));
      if(noUndo)_toast(msg,false,true);else _shUndoToast(msg,function(){_shSave(id,'status',prev,null,null,true);});
      _shRedraw();}
    else{_shRedraw();_toast(field.replace(/_/g,' ')+' saved',false,true);}},
    function(){if(el)el.disabled=false;_shRedraw();});}
// Click (or Enter) on a value: swap in ONE editor. A choice saves; Esc or leaving the editor
// unchanged puts the text back.
function _shOpen(el,ev){
  if(ev){ev.stopPropagation();ev.preventDefault&&ev.preventDefault();}
  var id=el.getAttribute('data-id'),f=el.getAttribute('data-f'),g=_shGrant(id);if(!g)return;
  var m=/^fy(\d+)_amount$/.exec(f);if(m)return _shAmtEdit(el,id,+m[1]);
  var cur=g[f]||'',ctl,done=false,back=function(){if(!done){done=true;if(ctl.parentNode)ctl.replaceWith(el);}};
  if(f==='decision_date'){ctl=document.createElement('input');ctl.type='date';ctl.value=String(cur).slice(0,10);}
  else{
    ctl=document.createElement('select');
    var opts=(window._SH_OPTS||{})[f]||[],h='';
    if(f==='status'){
      // Grouped by the lane each stage lands in, so where a row will move is plain before it moves.
      var G={committed:[],pipeline:[],cultivation:[],'':[]};
      opts.forEach(function(o){G[_shLane({status:o.value,amount:1})].push(o);});
      [['committed','Committed'],['pipeline','Pipeline'],['cultivation','Cultivation'],['','Off the sheet']].forEach(function(L){
        if(G[L[0]].length)h+='<optgroup label="'+L[1]+'">'+G[L[0]].map(function(o){
          return '<option value="'+esc(o.value)+'"'+(o.value===cur?' selected':'')+'>'+esc(o.label)+'</option>';}).join('')+'</optgroup>';});
    }else h='<option value=""'+(cur?'':' selected')+'>—</option>'+opts.map(function(o){
      return '<option value="'+esc(o.value)+'"'+(o.value===cur?' selected':'')+'>'+esc(o.label)+'</option>';}).join('');
    if(cur&&!opts.some(function(o){return o.value===cur;}))h+='<option value="'+esc(cur)+'" selected>'+esc(cur)+'</option>';
    ctl.innerHTML=h;}
  ctl.className='shc';
  ctl.onclick=function(e){e.stopPropagation();};
  ctl.onchange=function(){if(done)return;var v=ctl.value;if(v===String(cur).slice(0,f==='decision_date'?10:undefined)){back();return;}done=true;_shSave(id,f,v,ctl);};
  ctl.onkeydown=function(e){if(e.key==='Escape'){e.stopPropagation();back();}};
  ctl.onblur=function(){setTimeout(back,150);};
  el.replaceWith(ctl);ctl.focus();
  try{if(ctl.showPicker)ctl.showPicker();}catch(e){}}
// A year cell: edits the BUDGETED half (fyNN_amount). The cell shows budgeted + carry, so a
// grant with a carry forward shows more than the number being typed; the hover says so.
function _shAmtEdit(span,id,yy){
  var g=_shGrant(id);if(!g)return;
  var i=yy-_shYears(window.CUR_ENT||'AF India',window.CUR_DSH_BACK||0)[0],b=(g.yr_budgeted||[])[i]||0;
  var inp=document.createElement('input');inp.type='number';inp.step='any';inp.value=b||'';inp.className='shc text-right';inp.style.width='7rem';
  var done=false;
  var finish=function(save){if(done)return;done=true;var v=inp.value.trim();
    if(!save||String(+v||0)===String(b)){inp.replaceWith(span);return;}
    _shSave(id,'fy'+yy+'_amount',v,inp,function(g){var n=+v||0;g['fy'+yy+'_amount']=v;
      g.yr_budgeted=(g.yr_budgeted||[0,0,0]).slice();g.yr_budgeted[i]=n;
      if(i===1){g.budgeted=n;g.amount=n+((g.yr_carry||[])[1]||0);}});};
  inp.onclick=function(e){e.stopPropagation();};
  inp.onkeydown=function(e){if(e.key==='Enter')finish(true);if(e.key==='Escape')finish(false);};
  inp.onblur=function(){finish(true);};
  span.replaceWith(inp);inp.focus();inp.select();}

// ── The grant's drawer (▸) ──
// Only what the row cannot show, about this one grant: the full name, each issue once with its
// reason, every year of its money, the dates that matter, and ONE line about the account (it
// names the sibling grants rather than listing them again: they are rows on the sheet already).
// The full grant row comes from getDonations(aid), cached in _dshCache, the account drawer's
// own load, so no new server call.
var _SH_SEV_DOT={red:'bg-rose-500',amber:'bg-amber-500',info:'bg-zinc-300'};
function _shDrawer(rid,aid,gid,ev){
  if(ev&&ev.stopPropagation)ev.stopPropagation();
  var b=document.getElementById('br_'+rid),a=document.getElementById('ar_'+rid),c=document.getElementById('bc_'+rid);
  if(!b)return;
  if(!b.hasAttribute('hidden')){b.setAttribute('hidden','');if(a)a.textContent='▸';return;}
  b.removeAttribute('hidden');if(a)a.textContent='▾';
  window._dshCache=window._dshCache||{};
  var draw=function(p){c.innerHTML=_shDrawerHtml(_shGrant(gid)||{},p||{},aid);};
  if(!aid||window._dshCache[aid]){draw(window._dshCache[aid]);return;}
  c.innerHTML='<div class="text-zinc-400 text-sm py-1">loading…</div>';
  run('getDonations',[aid],function(p){window._dshCache[aid]=p;draw(p);});}

function _shDrawerHtml(g,p,aid){
  var ent=window.CUR_ENT||'AF India',full=((p.grants||[]).filter(function(x){return x.grant_id===g.grant_id;})[0])||g;
  var cur=g.currency||full.currency||window._shCur,y=_shYears(ent,window.CUR_DSH_BACK||0);
  var h='<div class="shdr text-sm">';
  h+='<div class="flex items-baseline justify-between gap-3 mb-2"><div class="font-medium text-zinc-900">'+esc(full.grant_name||g.grant_code||'Grant')+
    (full.period?' <span class="text-zinc-400 font-normal">· '+esc(full.period)+'</span>':'')+'</div>'+
    (g.grant_id?'<a class="text-teal-700 hover:underline cursor-pointer whitespace-nowrap" onclick="event.stopPropagation();go(\'grant\',\''+esc(g.grant_id)+'\')">Open grant →</a>':'')+'</div>';
  h+='<div class="grid gap-5" style="grid-template-columns:minmax(0,1.5fr) minmax(0,1fr)"><div>';
  // Issues: each flag once, with its detail. Not the health sentence (g.why) as well: it is the
  // same flags reworded (compliance.why), and showing both is how the account drawer said every
  // issue twice. A donor concern is an AI read of the channel, and is labelled so.
  var items=_rowFlags([g],true);
  h+='<div class="text-[11px] uppercase tracking-wider font-semibold text-zinc-500 mb-1">Issues'+(items.length?' · '+items.length:'')+'</div>';
  if(!items.length)h+='<div class="text-zinc-400 mb-3">'+(g.health?'Nothing outstanding':'Nothing committed, so nothing is owed yet')+'</div>';
  else h+='<div class="mb-3">'+items.map(function(e){var f=e.f,ai=f.family==='concern';
      return '<div class="flex items-start gap-2 mb-1"><span class="inline-block w-2 h-2 rounded-full mt-1.5 shrink-0 '+(_SH_SEV_DOT[f.severity]||'bg-zinc-300')+'"></span>'+
        '<div><span class="'+(_SEV_TXT[f.severity]||'text-zinc-700')+'">'+esc(_flagText(f))+'</span>'+
        (f.detail?'<span class="text-zinc-500"> — '+(ai?'<span class="text-[10px] uppercase tracking-wide text-zinc-400 mr-1">From the channel (AI read)</span>':'')+esc(String(f.detail).split(' — an AI read')[0])+'</span>':'')+'</div></div>';}).join('')+'</div>';
  // Every year with money, plus the sheet's three: budgeted + carry, the viewed year shaded.
  var yrs={};Object.keys(full).forEach(function(key){var m=/^fy(\d+)_amount$/.exec(key);if(m&&(gnum(full[key])||gnum(full['fy'+m[1]+'_carry'])))yrs[+m[1]]=1;});
  y.forEach(function(n){yrs[n]=1;});
  h+='<div class="text-[11px] uppercase tracking-wider font-semibold text-zinc-500 mb-1">Every year</div><div class="flex flex-wrap gap-1">'+
    Object.keys(yrs).map(Number).sort(function(a,b){return a-b;}).map(function(n){
      var bd=gnum(full['fy'+n+'_amount']),cf=gnum(full['fy'+n+'_carry']),isCur=n===y[1];
      var used=isCur&&g.utilised_pct!==''&&g.utilised_pct!=null?' · '+g.utilised_pct+'% used':'';
      return '<div class="shyr'+(isCur?' cur':'')+'"'+(cf?' title="'+esc(money(bd,cur)+' budgeted + '+money(cf,cur)+' carry forward')+'"':'')+'>'+
        '<div class="text-[11px] text-zinc-500">'+esc(_yLabel(ent,n))+used+'</div><div class="num">'+(bd+cf?esc(money(bd+cf,cur)):'—')+'</div></div>';}).join('')+'</div>';
  h+='</div><div>';
  // At a glance: the dates and people the row leaves off.
  var kv=[['Stage',esc(g.status||'—')]];
  if(_shLane(g)!=='committed')kv.push(['Decision',g.decision_date?esc(_shDate(g.decision_date)):'—'],['Likelihood',esc(g.likelihood||'—')]);
  if(full.mou_status)kv.push(['MoU',esc(full.mou_status)]);
  if(g.utilised_pct!==''&&g.utilised_pct!=null)kv.push(['Utilised',esc(g.utilised_pct+'% as of '+(g.utilised_as_of||'—'))]);
  kv.push(['POC',esc(_who(g.fr_poc)||'—')]);
  var n=((window._dashData||{}).counts||{})[aid]||0;
  if(n)kv.push(['Open needs','<a class="text-teal-700 hover:underline cursor-pointer" onclick="event.stopPropagation();go(\'donor\',\''+esc(aid)+'\')">'+esc(_needsText(n))+' →</a>']);
  h+='<div class="text-[11px] uppercase tracking-wider font-semibold text-zinc-500 mb-1">At a glance</div>'+
    '<div class="grid gap-x-3 gap-y-0.5" style="grid-template-columns:6.5rem minmax(0,1fr)">'+
    kv.map(function(r){return '<span class="text-zinc-500">'+r[0]+'</span><span class="text-zinc-800">'+r[1]+'</span>';}).join('')+'</div>';
  h+='</div></div>';
  // One line about the account: lifetime, the other grants by code, ended ones as a count.
  var mine=(p.grants||[]).filter(function(x){return (x.entity||'AF India')===ent&&x.grant_id!==g.grant_id;});
  var onSheet=((((window._dashData||{}).pipeline||{})[ent]||{}).grants||[]).filter(function(x){return x.account_id===aid&&x.grant_id!==g.grant_id&&_shLane(x);})
    .map(function(x){return x.grant_code||x.grant_name||'grant';});
  var ended=mine.filter(function(x){return /^(grant complete \/ ended|closed)$/i.test(x.status||'');}).length;
  var life=(p.totals_by_currency||[]).map(function(t){return money(t.amount,t.currency);}).join(' · ');
  var bits=[esc(g.account||'')];
  if(life)bits.push('lifetime '+esc(life));
  if(onSheet.length)bits.push(onSheet.length+' other grant'+(onSheet.length===1?'':'s')+' on this sheet ('+esc(onSheet.join(', '))+')');
  if(ended)bits.push(ended+' ended');
  h+='<div class="mt-3 pt-2 border-t border-zinc-200 text-zinc-500">'+bits.join(' · ')+
    (aid?' · <a class="text-teal-700 hover:underline cursor-pointer" onclick="event.stopPropagation();go(\'donor\',\''+esc(aid)+'\')">Open account →</a>':'')+'</div>';
  return h+'</div>';}
