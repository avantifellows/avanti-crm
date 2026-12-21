// The one number rule (grant page redesign, PR 1, Dec 2026). Every amount, percentage and date
// the CRM draws goes through here; money() in Preview.html is a one-line wrapper over fmtMoney, so
// its callers follow the rule without changing. The same rule in Python is formatting.fmt_money,
// and one table of cases (tests/fmt_money_cases.py) runs against both.
//
// Rupees (the board 3 rule):
//   ₹1 Cr and up        two decimals      ₹4.27Cr
//   ₹1 L up to ₹1 Cr     one decimal       ₹42.7L   (₹99.97L rounds to ₹1.00Cr, never ₹100.0L)
//   under ₹1 L          in full, Indian   ₹45,000  (never ₹45K: K is not used for rupees)
//   approximate         ≈ and one decimal ≈₹4.3Cr  (a converted figure, say)
// opts.unit 'Cr' or 'L' forces one unit for every amount of ₹1 L and up, so a page does not mix
// Cr and L: pageUnit(amounts) picks it from the page's largest rupee amount.
// Dollars keep the CRM's M/K rule: $1.25M, $280K, $1.3K, $950.
// Rounding is half up, done the same way in Python, so the two can never disagree on a tie.

// 4500000 -> "45,00,000"
function _fmtIN(n){var s=String(Math.floor(Math.abs(n)+0.5)),last=s.slice(-3),rest=s.slice(0,-3);
  return rest?rest.replace(/\B(?=(\d{2})+(?!\d))/g,',')+','+last:last;}
// x rounded half up to d decimals, as text: _fmtFix(1.25,1) -> "1.3".
function _fmtFix(x,d){var p=Math.pow(10,d);return (Math.floor(x*p+0.5)/p).toFixed(d);}

function fmtMoney(n,cur,o){
  o=o||{};n=+n;if(!isFinite(n)||!n)return '—';
  var C=String(cur||'').toUpperCase(),ap=(o.approx?'≈':'')+(n<0?'−':'');   // −₹4.2L, not ₹-4.2L
  n=Math.abs(n);
  if(C==='INR'){
    if(n<1e5)return ap+'₹'+_fmtIN(n);
    var u=o.unit==='Cr'||o.unit==='L'?o.unit:(n>=1e7||+_fmtFix(n/1e5,1)>=100?'Cr':'L');
    return ap+'₹'+(u==='Cr'?_fmtFix(n/1e7,o.approx?1:2)+'Cr':_fmtFix(n/1e5,1)+'L');
  }
  if(C==='USD'){
    if(n>=1e6)return ap+'$'+_fmtFix(n/1e6,o.approx?1:2)+'M';
    if(n>=1e4)return ap+'$'+_fmtFix(n/1e3,0)+'K';
    if(n>=1e3)return ap+'$'+_fmtFix(n/1e3,1)+'K';
    return ap+'$'+_fmtFix(n,0);
  }
  // Unknown or blank currency: the plain number, grouped.
  return ap+(cur||'')+' '+(+_fmtFix(n,0)).toLocaleString('en-US');
}

// 'Cr' when the page's largest rupee amount is ₹1 Cr or more, else 'L'. Pass it as opts.unit.
function pageUnit(amounts){var m=0;(amounts||[]).forEach(function(a){a=Math.abs(+a||0);if(a>m)m=a;});return m>=1e7?'Cr':'L';}

// A percentage (112, not 1.12) as HTML: whole number, red and bold over 100. null -> a faint dash.
function fmtPct(p){if(p==null||p===''||!isFinite(+p))return '<span class="text-zinc-300">—</span>';
  var r=Math.floor(+p+0.5);return '<span class="num'+(r>100?' text-red-700 font-semibold':'')+'">'+r+'%</span>';}

// "2026-12-21" (or a Date) -> "21 Dec 2026"; blank -> "—". Read as a calendar date, never through
// the time zone, so an IST evening is not drawn as the day before.
var _FMT_MON=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
function fmtDate(d){
  if(d instanceof Date)return isNaN(d)?'—':d.getDate()+' '+_FMT_MON[d.getMonth()]+' '+d.getFullYear();
  var m=/^(\d{4})-(\d{2})-(\d{2})/.exec(String(d||''));
  return m?(+m[3])+' '+_FMT_MON[+m[2]-1]+' '+m[1]:(d?String(d):'—');}

if(typeof module!=='undefined'&&module.exports)module.exports={fmtMoney:fmtMoney,pageUnit:pageUnit,fmtPct:fmtPct,fmtDate:fmtDate};
