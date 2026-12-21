// Prospecting holds two kinds of account: ones we have reached out to (Outreach made) and
// qualified leads nobody has contacted yet. The old Cultivation tile counted both as "chases" (64
// on AF India, 51 of them leads only), which made the team's real load look four times its size
// (FR call, 21 Dec 2026). With the six stages (giving_stages.py) both sit in Prospecting, and its
// tile and sheet keep them apart.
//
// An account is a LEAD when every one of its Prospecting asks is still "Qualified lead"; one ask
// past that and we have reached out.

function _cultIsLeadStatus(s){return /^\s*qualified lead\s*$/i.test(s||'');}

// The tile: {worked, leads} accounts among Prospecting grants (any rows with account_id or
// account, and status).
function _cultSplit(grants){
  var lead={};
  (grants||[]).forEach(function(g){var k=g.account_id||g.account||g.grant_id||'?';
    lead[k]=(lead[k]===undefined?true:lead[k])&&_cultIsLeadStatus(g.status);});
  var o={worked:0,leads:0};
  Object.keys(lead).forEach(function(k){o[lead[k]?'leads':'worked']++;});
  return o;}

// The sheet: account rows (_shAccounts), reached out first and leads after, each group in the
// order it came in (largest ask first).
function _cultIsLeadAcct(A){
  return !!(A&&A.gs&&A.gs.length)&&A.gs.every(function(r){return _cultIsLeadStatus(r.g&&r.g.status);});}
function _cultOrder(accts){
  var w=[],l=[];(accts||[]).forEach(function(A){(_cultIsLeadAcct(A)?l:w).push(A);});
  return {accts:w.concat(l),nWorked:w.length,nLeads:l.length};}

// The heading row above each group, when the lane has both. i = the account's place in the order.
function _cultHead(cs,i,nCol){
  if(!cs||!cs.nWorked||!cs.nLeads)return '';
  if(i===0)return '<tr class="gcultgrp"><td colspan="'+nCol+'" title="At least one ask past Qualified lead: we have reached out">Reached out · '+cs.nWorked+'</td></tr>';
  if(i===cs.nWorked)return '<tr class="gcultgrp"><td colspan="'+nCol+'" title="Every ask still at Qualified lead: nobody has reached out yet">Qualified leads, no outreach yet · '+cs.nLeads+'</td></tr>';
  return '';}
