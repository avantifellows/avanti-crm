// Contact page Activity card: the contact's OWN email history, merged with its account's timeline.
//
// getContactFull returns two lists. `p.feed` is the account timeline (email + Discord + notes,
// account_events), which only has email once the nightly matcher has filed it under an account.
// `p.activity` is the contact's own email, matched by the contact's address (the `activity`
// table, entity_type "contact"), and it does not depend on the account link at all.
//
// The card used to draw only `p.feed`. So a contact with no account, or one linked or merged
// today (the account timeline catches up overnight), showed "No recent emails" while its own
// mail sat in `p.activity` unread: a contact on 21 Dec 2026 had ten emails there and an empty card.
//
// Each email shows once. The same message reaches us from every mailbox that holds it (the
// sender's sent copy and a colleague's inbox copy), and an email filed on the account is also in
// the contact's list, so items are de-duplicated on minute + subject.

var _CA_LIMIT = 15;   // the card's length; the account timeline alone is capped the same

function _caUnescape(s){   // Gmail snippets come HTML-escaped (&#39;); the card escapes once itself
  return String(s == null ? '' : s)
    .replace(/&#39;|&#x27;/g, "'").replace(/&quot;/g, '"')
    .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
}

function _caMinute(ts){ return String(ts || '').replace('T', ' ').slice(0, 16); }

function _caSubjectKey(s){
  return _caUnescape(s).toLowerCase().replace(/^((re|fwd?|fw)\s*:\s*)+/g, '').replace(/\s+/g, ' ').trim();
}

// An account-timeline email item's subject: account_events stores "subject — snippet".
function _caFeedSubject(it){ return String(it.content || '').split(' — ')[0]; }

function _contactActivityItem(a){
  var subj = _caUnescape(a.subject), snip = _caUnescape(a.snippet);
  return {ts: a.ts || '', source: 'email', channel: '', author: a.who || '',
          content: subj && snip ? subj + ' — ' + snip : (subj || snip), link: ''};
}

function _contactFeed(p, limit){
  p = p || {};
  limit = limit || _CA_LIMIT;
  var seen = {}, out = [];
  function key(ts, subj){ return _caMinute(ts) + '|' + _caSubjectKey(subj); }
  (p.feed || []).forEach(function(it){
    if (it.source === 'email') {
      var k = key(it.ts, _caFeedSubject(it));
      if (seen[k]) return;   // the account timeline can hold a message from two mailboxes too
      seen[k] = 1;
    }
    out.push(it);
  });
  (p.activity || []).forEach(function(a){
    if ((a.source || 'email') !== 'email') return;
    var k = key(a.ts, a.subject);
    if (seen[k]) return;
    seen[k] = 1;
    out.push(_contactActivityItem(a));
  });
  out.sort(function(x, y){ var a = _caMinute(x.ts), b = _caMinute(y.ts); return a < b ? 1 : a > b ? -1 : 0; });
  return out.slice(0, limit);
}
