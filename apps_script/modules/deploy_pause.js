// "Updating the CRM": what an open tab does while a deploy goes out (Dec 2026).
//
// Every deploy (deploy.sh / deploy-staging.sh, from a laptop, a cloud session or the Deploy page)
// raises a flag on the VM before it copies code and clears it when it is done (deploy_pause.py).
// This tab checks GET /api/deploy-state every 15 s, and at once when an RPC comes back 5xx:
//   - flag up, or the server not answering twice running → a full-screen "Updating the CRM"
//     that blocks clicks. Whatever was open (a form half filled in) stays underneath, untouched.
//     The server refuses saves meanwhile, so nothing half-lands.
//   - server back on a NEW boot with the flag down → reload, onto the new version. If an edit is
//     still open, no reload: a bar says the CRM was updated, with Reload, so nothing typed is lost.
//   - flag down on the SAME boot (the deploy stopped before restarting) → the cover goes away.
// On the Deploy page itself the cover is a slim bar, so its log stays readable.
(function(){
  var BOOT=null, MODE='', fails=0, timer=null, since=0, cover=null, bar=null;
  var f0=window.fetch.bind(window);

  function sched(ms){clearTimeout(timer);timer=setTimeout(check,ms);}
  function onDeployPage(){return /^#deploy\b/.test(location.hash);}

  function check(){
    if(document.hidden&&!MODE){sched(15000);return;}
    f0('/api/deploy-state',{cache:'no-store',credentials:'same-origin'}).then(function(r){
      if(r.status===401)return {skip:true};             // signed out: not this module's business
      if(!r.ok)throw new Error('HTTP '+r.status);
      return r.json();
    }).then(function(s){
      fails=0;
      if(s.skip){sched(15000);return;}
      if(BOOT===null)BOOT=s.boot;
      if(s.deploying){pause('deploy');sched(3000);return;}
      if(s.boot!==BOOT){BOOT=s.boot;updated();sched(15000);return;}   // a second update just re-shows the bar
      if(MODE)resume();
      sched(15000);
    }).catch(function(){
      fails++;
      if(fails>=2&&navigator.onLine!==false)pause('down');
      sched(MODE?3000:5000);
    });
  }

  // An RPC that comes back 5xx (502/503 from the restart, 503 "updating" from the pause) or not
  // at all: look now instead of waiting for the next 15 s tick.
  window.fetch=function(u){
    var p=f0.apply(null,arguments);
    if(typeof u==='string'&&u.indexOf('/api/rpc')===0)
      p.then(function(r){if(r.status>=502)sched(0);},function(){sched(0);});
    return p;
  };

  function text(){
    var mins=Math.floor((Date.now()-since)/60000);
    var slow=mins>=6?' This one is taking longer than usual.':'';
    return MODE==='deploy'
      ?['Updating the CRM','A new version is going out. Back in a minute: this page reloads by itself.'+slow]
      :['The CRM is restarting','It should be back in a minute: this page reloads by itself.'+slow];
  }

  function draw(){
    var t=text();
    if(onDeployPage()){
      if(cover){cover.remove();cover=null;}
      if(!bar){bar=document.createElement('div');bar.setAttribute('data-deploy-pause','bar');
        bar.style.cssText='position:fixed;top:0;left:0;right:0;z-index:2147483000;background:#0f766e;color:#fff;font:600 13px/1.4 system-ui,sans-serif;padding:8px 14px;text-align:center';
        document.body.appendChild(bar);}
      bar.textContent=t[0]+' · saves are paused until it is done';
      return;
    }
    if(bar&&bar.getAttribute('data-deploy-pause')==='bar'){bar.remove();bar=null;}
    if(!cover){
      cover=document.createElement('div');cover.setAttribute('data-deploy-pause','cover');
      cover.setAttribute('role','alertdialog');cover.setAttribute('aria-live','assertive');
      cover.style.cssText='position:fixed;inset:0;z-index:2147483000;background:rgba(244,244,245,.92);display:flex;align-items:center;justify-content:center;padding:24px';
      cover.innerHTML='<div style="background:#fff;border-radius:14px;box-shadow:0 10px 30px rgba(0,0,0,.12);max-width:420px;padding:28px 30px;text-align:center;font-family:system-ui,sans-serif;color:#18181b">'
        +'<div style="width:34px;height:34px;margin:0 auto 14px;border:3px solid #ccfbf1;border-top-color:#0f766e;border-radius:50%;animation:dpspin 1s linear infinite"></div>'
        +'<div data-h style="font-size:18px;font-weight:650;margin-bottom:6px"></div>'
        +'<div data-p style="font-size:14px;color:#52525b;line-height:1.5"></div>'
        +'<div style="font-size:12px;color:#a1a1aa;margin-top:12px">Anything you had open is still here. Saves wait until the update is done.</div></div>'
        +'<style>@keyframes dpspin{to{transform:rotate(360deg)}}</style>';
      document.body.appendChild(cover);
    }
    cover.querySelector('[data-h]').textContent=t[0];
    cover.querySelector('[data-p]').textContent=t[1];
  }

  function pause(mode){
    if(!MODE)since=Date.now();
    MODE=mode;draw();
  }

  function resume(){
    MODE='';
    if(cover){cover.remove();cover=null;}
    if(bar){bar.remove();bar=null;}
  }

  // An edit in progress: a text field or box changed from what the page drew, a changed
  // <select>, or the cursor in an editable cell. Search boxes do not count.
  function editing(){
    var a=document.activeElement;
    if(a&&a.isContentEditable)return true;
    var els=document.querySelectorAll('textarea,input,select');
    for(var i=0;i<els.length;i++){
      var el=els[i];
      if(el.closest('[data-deploy-pause]')||el.offsetParent===null)continue;
      if(el.tagName==='SELECT'){
        for(var j=0;j<el.options.length;j++)if(el.options[j].selected!==el.options[j].defaultSelected)return true;
        continue;
      }
      var ty=(el.type||'text').toLowerCase();
      if(el.tagName==='INPUT'&&!/^(text|email|number|tel|url|date|datetime-local|month|time)$/.test(ty))continue;
      if(/search|filter/i.test((el.placeholder||'')+' '+(el.name||'')+' '+(el.id||'')))continue;
      if(el.value!==el.defaultValue)return true;
    }
    return false;
  }

  function updated(){
    if(!editing()){location.reload();return;}
    resume();
    bar=document.createElement('div');bar.setAttribute('data-deploy-pause','updated');
    bar.style.cssText='position:fixed;left:50%;bottom:20px;transform:translateX(-50%);z-index:2147483000;background:#18181b;color:#fff;font:14px/1.4 system-ui,sans-serif;padding:10px 14px;border-radius:10px;box-shadow:0 6px 20px rgba(0,0,0,.2);display:flex;gap:12px;align-items:center';
    bar.innerHTML='<span>The CRM has been updated. Save what you are working on, then reload.</span>'
      +'<button style="background:#0f766e;color:#fff;border:0;border-radius:7px;padding:6px 12px;font-weight:600;cursor:pointer">Reload</button>';
    bar.querySelector('button').onclick=function(){location.reload();};
    document.body.appendChild(bar);
  }

  window.addEventListener('hashchange',function(){if(MODE)draw();});
  document.addEventListener('visibilitychange',function(){if(!document.hidden)sched(0);});
  window.addEventListener('online',function(){sched(0);});
  check();
})();
