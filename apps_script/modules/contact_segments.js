// Contacts list: the Segment column and filter, the six-way split the newsletter's Mailchimp
// lists use. Backend: contact_segments.py (listContacts returns segment, segment_entities,
// segment_why). Lives here because Preview.html may only shrink: _renderContactsList names
// _segFilter and _segColumn in its filters / columns.
(function(){
  // Order = the six lists, then Staff/Group (Avanti people + shared mailboxes). It is also the sort order.
  var GREEN='bg-emerald-50 text-emerald-700', BLUE='bg-sky-50 text-sky-700';
  var SEGS=[['Existing India Donors',GREEN],['Existing US Donors',GREEN],
    ['Existing India Prospects',BLUE],['Existing US Prospects',BLUE],
    ['Collaborators','bg-violet-50 text-violet-700'],['Untagged','bg-zinc-100 text-zinc-500'],
    ['Staff/Group','bg-zinc-50 text-zinc-400']];
  var NAMES=SEGS.map(function(s){return s[0];});
  function badge(c){
    var i=NAMES.indexOf(c.segment||'');
    if(i<0)return '<span class="text-zinc-300">—</span>';
    var both=(c.segment_entities||[]).length>1;   // gave to both entities; the reason names them
    return '<span class="text-xs px-2 py-0.5 rounded-full whitespace-nowrap '+SEGS[i][1]+'" title="'+aesc(c.segment_why||'')+'">'+
      esc(c.segment)+(both?' <span class="opacity-60">+</span>':'')+'</span>';
  }
  window._segFilter={id:'seg', label:'Segment', type:'multi',
    optionsFrom:function(){return NAMES.slice();},
    match:function(c,vals){return vals.indexOf(c.segment||'')>=0;},
    chip:function(v){return 'Segment · '+v;}};
  window._segColumn={key:'segment', label:'Segment',
    cell:function(c){return '<td>'+badge(c)+'</td>';},
    sortVal:function(c){var i=NAMES.indexOf(c.segment||'');return i<0?99:i;}};
})();
