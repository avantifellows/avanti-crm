// What the account page says an account has given: the header's "Given …" and the Giving
// card's first two figures (account_page.js _drawDonor).
//
// It used to treat every AF India account's approved and signed grants as given ("granted =
// given"), on the grounds that Indian receipts weren't tracked. They are now (account_gifts),
// and a prospect with nothing committed read "Given — (granted = given)", which the FR team
// found confusing (call, 21 Dec 2026). The rule is now the Giving sheet's "Giving till date":
//   1. gifts received (account_gifts, by currency): "Given ₹X", with the last gift beside it;
//   2. none recorded but approved / signed grants: "Granted ₹X", said plainly to be what the
//      grants commit, with the latest year's committed amount;
//   3. neither: "Not given yet".
//
// o = {gifts: [display strings, one per currency], lastGift, lastGiftDate, committed, lastYear,
//      lastYearSub}, every string already escaped and formatted by the caller.
function _aGiven(o){
  o=o||{};
  if(o.gifts&&o.gifts.length)return {kind:'given',label:'Given',big:o.gifts[0],sub:o.gifts.slice(1).join(' · '),
    cardLabel:'Given till date',lastLabel:'Last gift',lastBig:o.lastGift||'—',lastSub:o.lastGiftDate||''};
  if(o.committed)return {kind:'granted',label:'Granted',big:o.committed,sub:'no gifts recorded yet',
    cardLabel:'Committed by its grants',lastLabel:'Last year committed',lastBig:o.lastYear||'—',lastSub:o.lastYearSub||'',
    note:'No gifts are recorded for this account yet, so this is what its approved and signed grants commit.'};
  return {kind:'none',label:'Not given yet',big:'',sub:'',cardLabel:'Given till date',lastLabel:'Last gift',lastBig:'—',lastSub:''};
}
