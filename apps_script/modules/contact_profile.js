// Contact page: the goes-by name (inline-editable), the photo (editors upload / replace it), profile summary, talking point, education, recent roles
// and profile PDF.
// Backend: contact_profile.py (files in the private bucket, served by /contact-asset/<cid>/<file>;
// the four fields live on the contact row). Lives here because Preview.html may only shrink:
// renderContactDetail calls _ctcPhoto / _profileRows by name.
(function(){
  // The photo by the name. Editors click it (or the empty circle) to upload or replace it:
  // setContactPhoto (contact_photo.py) writes only the photo, and the circle is redrawn in place.
  function img(url){return '<img src="'+esc(url)+'" alt="" class="w-14 h-14 rounded-full object-cover border border-zinc-200" loading="lazy">';}
  window._ctcPhoto=function(c){
    if(!c)return '';
    if(!_canEdit())return c.photo?img(c.photo):'';
    var face=c.photo?img(c.photo):'<span class="w-14 h-14 rounded-full border border-dashed border-zinc-300 text-zinc-400 text-xs flex items-center justify-center hover:border-teal-600 hover:text-teal-700">+ photo</span>';
    return '<label id="ctcPhoto" class="relative cursor-pointer inline-flex" title="'+(c.photo?'Replace photo':'Add a photo')+' (JPEG, PNG or WebP, 8 MB at most)">'+face+
      '<input type="file" accept="image/jpeg,image/png,image/webp" class="hidden" onchange="_ctcPhotoPick(this,'+aesc(JSON.stringify(c.contact_id))+')"></label>';
  };
  window._ctcPhotoPick=function(inp,cid){
    var f=inp.files&&inp.files[0];inp.value='';
    if(!f)return;
    if(!/^image\/(jpeg|png|webp)$/.test(f.type)){_toast('A photo must be a JPEG, PNG or WebP',true);return;}
    if(f.size>8*1024*1024){_toast('That photo is too large (8 MB at most)',true);return;}
    var box=document.getElementById('ctcPhoto');if(box)box.style.opacity='.4';
    var r=new FileReader();
    r.onload=function(){
      runF('setContactPhoto',[cid,r.result,f.type],function(res){
        var b=document.getElementById('ctcPhoto');
        if(b){b.style.opacity='';b.title='Replace photo (JPEG, PNG or WebP, 8 MB at most)';
          var old=b.querySelector('img,span');if(old)old.outerHTML=img(res.photo);}
        _toast('Photo saved');
      },function(){var b=document.getElementById('ctcPhoto');if(b)b.style.opacity='';});
    };
    r.readAsDataURL(f);
  };
  function lines(t){
    var xs=String(t||'').split('\n').map(function(x){return x.trim();}).filter(Boolean);
    return xs.length?xs.map(function(x){return '<div>'+esc(x)+'</div>';}).join(''):'<span class="text-zinc-400">—</span>';
  }
  // row(label, html) is the contact page's own cell builder, passed in so the cells match.
  window._profileRows=function(c,row){
    if(!c)return '';
    var pdf=c.profile_pdf?'<a href="'+esc(c.profile_pdf)+'" target="_blank" rel="noopener" class="text-teal-700 hover:underline">Open PDF ↗</a>'
                         :'<span class="text-zinc-400">—</span>';
    // The summary and talking point read as prose, so they take the full width of the grid.
    var wide=function(k,v){return '<div class="col-span-2 md:col-span-4">'+row(k,v)+'</div>';};
    // Goes by: the name a message greets them by ("Sam" for Samantha). Blank = first name.
    // The hint sits in the label, not the cell: the inline editor seeds itself from the cell's text.
    return row('Goes by <span class="normal-case font-normal text-zinc-400">(blank = first name)</span>',
               _inlineText('contact',c.contact_id,'goes_by',c.goes_by||''))+
      (c.profile_summary?wide('Profile summary','<div class="max-w-3xl">'+esc(c.profile_summary)+'</div>'):'')+
      (c.talking_point?wide('Open with','<div class="max-w-3xl">'+esc(c.talking_point)+'</div>'):'')+
      row('Education',lines(c.education))+row('Recent roles',lines(c.work_history))+row('LinkedIn profile',pdf);
  };
})();
