// Contact page: the photo by the name (editors upload / replace it).
// Backend: contact_photo.py; the files sit in the private bucket and are served by
// /contact-asset/<cid>/<file> (contact_profile.py). contact_page.js calls _ctcPhoto by name.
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
})();
