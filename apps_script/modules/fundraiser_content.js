// Fundraisers › Page content (#fundraiser-content/<india|usa>). Backend: fundraiser_page.py.
// The Avanti story under every fundraiser page, one per charity: each heading, paragraph, number,
// source line and link, three photos and the deck PDF. A field nobody changed follows the default;
// "Use default" puts an edited one back; blank hides that piece (a blank heading, its section).
// Admins and the fundraising team edit; everyone else sees it read-only.
(function(){
  (window._PAGES=window._PAGES||{})['fundraiser-content']=render;
  var P=null, HOME='india';

  function render(home){
    HOME=home==='usa'?'usa':'india'; busy();
    run('getFundraiserPitch',[HOME],function(d){P=d;draw();});
  }
  function lab(t,edited){return '<span class="flex items-center justify-between text-xs font-semibold uppercase tracking-wider text-zinc-500 mb-1"><span>'+esc(t)+
    (edited?' <span class="normal-case tracking-normal font-normal text-amber-700">edited</span>':'')+'</span></span>';}
  function field(x){
    var ro=P.can_edit?'':' readonly', reset=(P.can_edit&&x.edited)?'<button type="button" onclick="_fcReset(\''+x.key+'\')" class="text-xs text-teal-700 hover:underline">Use default</button>':'';
    var input=x.kind==='textarea'
      ?'<textarea name="'+x.key+'" rows="2"'+ro+' class="w-full px-3 py-2 rounded-lg border border-zinc-200 text-sm">'+esc(x.value)+'</textarea>'
      :'<input name="'+x.key+'" value="'+aesc(x.value)+'"'+(x.kind==='url'?' type="url" placeholder="https://"':'')+ro+' class="w-full px-3 py-2 rounded-lg border border-zinc-200 text-sm">';
    return '<label class="block">'+lab(x.label,x.edited)+input+'</label>'+(reset?'<div class="-mt-2 text-right">'+reset+'</div>':'');
  }
  // Group fields by the part of the page they belong to (the label before " · ").
  function groups(){
    var out=[], by={};
    P.fields.forEach(function(x){var g=x.label.indexOf(' · ')>0?x.label.split(' · ')[0]:'Top';
      if(!by[g]){by[g]=[];out.push(g);} by[g].push(x);});
    return out.map(function(g){return {name:g, fields:by[g]};});
  }
  function photo(p){
    return '<div class="space-y-2"><div class="text-xs font-semibold uppercase tracking-wider text-zinc-500">'+esc(p.label)+
      (p.edited?' <span class="normal-case tracking-normal font-normal text-amber-700">edited</span>':'')+'</div>'+
      (p.src?'<img src="'+aesc(p.src)+'" class="w-full h-32 object-cover rounded-lg border border-zinc-200" alt="">':'<div class="h-32 rounded-lg bg-zinc-100"></div>')+
      (P.can_edit?'<div class="flex items-center gap-2"><input type="file" accept="image/*" onchange="_fcPhoto(\''+p.slot+'\',this)" class="text-xs w-full">'+
        (p.edited?'<button type="button" onclick="_fcPhoto(\''+p.slot+'\',null)" class="text-xs text-teal-700 hover:underline whitespace-nowrap">Use default</button>':'')+'</div>':'')+'</div>';
  }
  function draw(){
    var tab=function(k,t){return '<button onclick="go(\'fundraiser-content\',\''+k+'\')" class="px-4 py-2 rounded-lg text-sm font-medium '+(HOME===k?'bg-teal-700 text-white':'text-zinc-700 hover:bg-zinc-100')+'">'+t+'</button>';};
    var dk=P.deck;
    var h='<div class="mb-4"><a onclick="go(\'fundraisers\')" class="text-sm text-teal-700 hover:underline cursor-pointer">← Fundraisers</a>'+
      '<h1 class="text-2xl font-semibold mt-2">Page content</h1>'+
      '<div class="text-sm text-zinc-500">The Avanti story shown under every fundraiser page. Leave a field as it is to keep the default; clear it to hide that piece (a cleared heading hides its whole section). Changes show on every live page straight away.</div></div>'+
      '<div class="inline-flex gap-1 bg-zinc-100 rounded-lg p-0.5 mb-4">'+tab('india','₹ India pages')+tab('usa','$ US pages')+'</div>'+
      '<div class="card ring-soft p-5 mb-4"><h2 class="text-lg font-semibold mb-3">Photos</h2><div class="grid md:grid-cols-3 gap-4">'+P.photos.map(photo).join('')+'</div></div>'+
      '<div class="card ring-soft p-5 mb-4"><h2 class="text-lg font-semibold mb-1">Deck PDF</h2>'+
        '<div class="text-sm text-zinc-600 mb-2">'+(dk.exists?'In place ('+Math.round(dk.bytes/1024/1024*10)/10+' MB). <a href="'+aesc(dk.url)+'" target="_blank" rel="noopener" class="text-teal-700 underline">Open ↗</a>':'None yet: the "Download our deck" link stays hidden until one is uploaded.')+
        ' Keep it under about 6 MB so it opens quickly on a phone.</div>'+
        (P.can_edit?'<input type="file" accept="application/pdf" onchange="_fcDeck(this)" class="text-sm">':'')+'</div>'+
      '<form id="fcform" onsubmit="return _fcSave(event)" class="space-y-4">'+
      groups().map(function(g){return '<div class="card ring-soft p-5 space-y-3"><h2 class="text-lg font-semibold">'+esc(g.name)+'</h2>'+g.fields.map(field).join('')+'</div>';}).join('')+
      (P.can_edit?'<div class="sticky bottom-0 bg-white/90 py-3"><button class="px-4 py-2 rounded-lg bg-teal-700 text-white text-sm hover:bg-teal-800">Save changes</button></div>'
                 :'<div class="text-sm text-zinc-500">Only admins and the fundraising team can edit this.</div>')+'</form>';
    setView(h);
  }
  function changed(){
    var fm=document.getElementById('fcform'), out={};
    P.fields.forEach(function(x){var v=fm.elements[x.key].value; if(v!==x.value) out[x.key]=v;});
    return out;
  }
  window._fcSave=function(e){
    e.preventDefault(); var v=changed();
    if(!Object.keys(v).length){_toast('Nothing changed');return false;}
    run('saveFundraiserPitch',[HOME,v],function(d){P=d;draw();_toast('Saved: live pages show it now');});
    return false;
  };
  window._fcReset=function(key){
    var x=P.fields.filter(function(f){return f.key===key;})[0]; if(!x) return;
    var o={}; o[key]=x['default'];
    run('saveFundraiserPitch',[HOME,o],function(d){P=d;draw();_toast('Back to the default');});
  };
  function shrink(file,cb){   // photos are shrunk in the browser; the server re-encodes and drops EXIF
    var img=new Image(), url=URL.createObjectURL(file);
    img.onload=function(){var k=Math.min(1,1600/Math.max(img.width,img.height)), c=document.createElement('canvas');
      c.width=Math.round(img.width*k); c.height=Math.round(img.height*k); c.getContext('2d').drawImage(img,0,0,c.width,c.height);
      URL.revokeObjectURL(url); cb(c.toDataURL('image/jpeg',0.85));};
    img.onerror=function(){_toast('That file isn\'t an image the browser can read',true);};
    img.src=url;
  }
  window._fcPhoto=function(slot,input){
    if(!input){run('setFundraiserPitchPhoto',[HOME,slot,''],function(d){P=d;draw();_toast('Back to the default photo');});return;}
    var f=input.files&&input.files[0]; if(!f) return;
    shrink(f,function(data){run('setFundraiserPitchPhoto',[HOME,slot,data],function(d){P=d;draw();_toast('Photo saved');});});
  };
  window._fcDeck=function(input){
    var f=input.files&&input.files[0]; if(!f) return;
    if(f.size>25*1024*1024){_toast('That PDF is over 25 MB; export a smaller one',true);return;}
    var r=new FileReader();
    r.onload=function(){_toast('Uploading…');run('setFundraiserDeck',[HOME,r.result],function(d){P=d;draw();_toast('Deck uploaded');});};
    r.readAsDataURL(f);
  };
})();
