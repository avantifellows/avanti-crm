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

var _SH_LANE_LABEL={committed:'Committed',pipeline:'Pipeline',cultivation:'Cultivation'};

// Sheet density: 13 px type, 28 px rows, the viewed year shaded. Its own <style> because
// Preview.html may only shrink.
if(typeof document!=='undefined'&&document.head)document.head.insertAdjacentHTML('beforeend','<style>'+
  'table.gsheet{font-size:13px}table.gsheet th,table.gsheet td{padding:3px 5px;white-space:nowrap;vertical-align:middle}'+
  'table.gsheet .gcur{background:#f6f6f2}table.gsheet tr.glane td{background:#fafaf7;font-size:11px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:#71717a;padding-top:8px}'+
  'table.gsheet .gname{max-width:9.5rem;overflow:hidden;text-overflow:ellipsis}table.gsheet .gcode{max-width:6.5rem;overflow:hidden;text-overflow:ellipsis;font-family:ui-monospace,monospace;font-size:12px}'+
  'table.gsheet .gpoc{max-width:5rem;overflow:hidden;text-overflow:ellipsis}'+
  'table.gsheet .shc{font-size:13px;padding:1px 3px;border:1px solid transparent;border-radius:4px;background:transparent;max-width:8rem}table.gsheet input.shc[type=date]{width:6.7rem;font-size:12px}table.gsheet .gneeds{min-width:3.2rem!important}table.gsheet select.shs{max-width:4.4rem}table.gsheet input.shempty:not(:focus):not(:hover){color:transparent}'+
  'table.gsheet .shc:hover,table.gsheet .shc:focus{border-color:#d4d4d8}table.gsheet .shamt{cursor:text;border-bottom:1px dashed #d4d4d8}'+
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

function _shSel(id,field,val,opts,blank,small){
  var o=(blank?'<option value=""'+(val?'':' selected')+'>—</option>':'')+opts.map(function(x){
    return '<option value="'+esc(x.value)+'"'+(x.value===val?' selected':'')+'>'+esc(x.label)+'</option>';}).join('');
  if(val&&!opts.some(function(x){return x.value===val;}))o+='<option value="'+esc(val)+'" selected>'+esc(val)+'</option>';
  return '<select onclick="event.stopPropagation()" onchange="_shSave(\''+esc(id)+'\',\''+field+'\',this.value,this)" class="shc'+(small?' shs':'')+'">'+o+'</select>';}

function _shAmt(r,i,yy,cur,edit){
  var v=r.v[i],shown=v?esc(money(v,cur)):'<span class="text-zinc-300">—</span>';
  var cls=v?(r.lane==='committed'?'font-medium text-zinc-900':'text-teal-700'):'';
  var tip=r.c&&r.c[i]?money(r.b[i],cur)+' budgeted + '+money(r.c[i],cur)+' carry forward':'';
  if(!edit||r.k!=='grant'||!r.id)return '<span class="'+cls+'"'+(tip?' title="'+esc(tip)+'"':'')+'>'+shown+'</span>';
  return '<span class="shamt '+cls+'" tabindex="0" title="'+esc((tip?tip+'\n':'')+'Click to edit the budgeted amount for '+_yLabel(window.CUR_ENT,yy))+'"'+
    ' onclick="event.stopPropagation();_shAmtEdit(this,\''+esc(r.id)+'\','+yy+','+i+')">'+shown+'</span>';}

// The sheet. ctx = {ent, cur, back, lanes:[{lane, rows}], counts, sel, top}
function _givingSheet(ctx){
  var yrs=_shYears(ctx.ent,ctx.back),labs=[ctx.back+1,ctx.back,ctx.back-1].map(function(b){return _fyLabel(ctx.ent,b);});
  var edit=_canEdit(),cur=ctx.cur,sel=ctx.sel,counts=ctx.counts||{};
  var GS=_shOpts('grant_status',['Qualified lead','Outreach made','In conversation','Concept note','Renewal due','Sent','Final stages of approval','Approved','Signed','Grant Complete / Ended','Rejected','Deprioritized','On hold']);
  var LK=_shOpts('likelihood',['High','Medium','Low']),FC=_shOpts('fc_nfc',['FC','NFC']);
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
      var stage=r.k==='grant'?(edit&&r.id?_shSel(r.id,'status',g.status||'',GS,false):esc(g.status||'')):'<span class="text-zinc-500" title="'+esc(r.tip||'')+'">'+esc(r.stage)+'</span>';
      var open=r.k==='grant'&&r.lane!=='committed';
      var lk=open?(edit&&r.id?_shSel(r.id,'likelihood',g.likelihood||'',LK,true,true):esc(g.likelihood||'')):'';
      var fc=r.k==='grant'?(edit&&r.id?_shSel(r.id,'fc_nfc',g.fc_nfc||'',FC,true,true):esc(g.fc_nfc||'')):'';
      var dd=open?(edit&&r.id?'<input type="date" class="shc'+(g.decision_date?'':' shempty')+'" value="'+esc(g.decision_date||'')+'" onclick="event.stopPropagation()" onchange="_shSave(\''+esc(r.id)+'\',\'decision_date\',this.value,this)">':esc(g.decision_date||'')):'';
      var flag=r.k==='grant'?_shFlagCell(g,counts[r.aid]||0,r.aid,first):(first&&r.aid?_needsSlot(r.aid,counts[r.aid]||0):'');
      h+='<tr class="click" onclick="_dshExpand(\''+rid+'\',\''+esc(r.aid||'')+'\',event)">'+
        (sel?'<td onclick="event.stopPropagation()">'+(r.k==='grant'&&r.id?'<input type="checkbox" title="Select grant" onchange="_gtoggleMany(\''+esc(r.id)+'\',this.checked)">':'')+'</td>':'')+
        '<td><span id="ar_'+rid+'" class="text-zinc-300">▸</span></td>'+acct+grant+
        '<td class="text-zinc-500">'+esc(r.type||'')+'</td><td>'+fc+'</td>'+
        '<td class="text-zinc-500 gpoc" title="'+esc(_who(r.poc))+'">'+esc(_who(r.poc))+'</td>'+
        '<td>'+stage+'</td>'+
        yrs.map(function(yy,i){return '<td class="text-right num'+(i===1?' gcur':'')+'">'+_shAmt(r,i,yy,cur,edit)+'</td>';}).join('')+
        (asks?'<td>'+lk+'</td><td>'+dd+'</td>':'')+'<td>'+flag+'</td></tr>';
      h+='<tr id="br_'+rid+'" hidden><td></td><td colspan="'+(nCol-1)+'" id="bc_'+rid+'" style="background:#fafaf7;padding:.5rem .8rem;"></td></tr>';});
  });
  if(!any)h+='<tr><td colspan="'+nCol+'" class="text-center py-10 text-zinc-400 text-sm">Nothing here yet.</td></tr>';
  h+='</tbody></table></div></div>';
  return h;}

// ── Editing ──
function _shGrant(id){var d=window._dashData,p=d&&d.pipeline,out=null;
  Object.keys(p||{}).forEach(function(e){(p[e].grants||[]).forEach(function(g){if(g.grant_id===id)out=g;});});return out;}
// Redraw from the cached payload, holding the scroll position.
function _shRedraw(){var y=window.scrollY;_dashView(window._dashData);window.scrollTo(0,y);}
function _shSave(id,field,val,el,after){
  if(el)el.disabled=true;
  runF('setInlineField',['grant',id,field,val],function(res){
    if(el)el.disabled=false;
    if(!res||!res.ok){_toast('Save failed',true);_shRedraw();return;}
    var g=_shGrant(id);if(!g){_toast(field.replace(/_/g,' ')+' saved');return;}
    var from=_shLane(g);g[field]=val;if(after)after(g);
    var to=_shLane(g),name=g.grant_code||g.grant_name||'Grant';
    if(field==='status'){
      _toast(name+' → '+val+(from===to?'':(to?' · moved to '+_SH_LANE_LABEL[to]:' · left the open stages')),false,true);
      _shRedraw();}
    else if(after)_shRedraw();
    else _toast(field.replace(/_/g,' ')+' saved');},
    function(){if(el)el.disabled=false;_shRedraw();});}
// A year cell: edits the BUDGETED half (fyNN_amount). The cell shows budgeted + carry, so a
// grant with a carry forward shows more than the number being typed; the hover says so.
function _shAmtEdit(span,id,yy,i){
  var g=_shGrant(id);if(!g)return;var b=(g.yr_budgeted||[])[i]||0;
  var inp=document.createElement('input');inp.type='number';inp.step='any';inp.value=b||'';inp.className='shc text-right';inp.style.width='7rem';
  var done=false;
  var finish=function(save){if(done)return;done=true;var v=inp.value.trim();
    if(!save||String(+v||0)===String(b)){_shRedraw();return;}
    _shSave(id,'fy'+yy+'_amount',v,inp,function(g){var n=+v||0;g['fy'+yy+'_amount']=v;
      g.yr_budgeted=(g.yr_budgeted||[0,0,0]).slice();g.yr_budgeted[i]=n;
      if(i===1){g.budgeted=n;g.amount=n+((g.yr_carry||[])[1]||0);}});};
  inp.onclick=function(e){e.stopPropagation();};
  inp.onkeydown=function(e){if(e.key==='Enter')finish(true);if(e.key==='Escape')finish(false);};
  inp.onblur=function(){finish(true);};
  span.replaceWith(inp);inp.focus();inp.select();}
