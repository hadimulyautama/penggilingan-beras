(function(){'use strict';const root=document.querySelector('[data-packing-editor]');if(!root)return;
 let dirty=root.dataset.preview==='1',submitting=false;
 root.addEventListener('input',()=>{dirty=true;});
 root.addEventListener('click',e=>{if(e.target.closest('[data-packing-discard]'))dirty=false;});
 root.querySelectorAll('form').forEach(f=>f.addEventListener('submit',e=>{
  if(submitting){e.preventDefault();return;}
  if(window.SESIFORM&&!window.SESIFORM.periksa()){e.preventDefault();return;}
  submitting=true;queueMicrotask(()=>f.querySelectorAll('button[type=submit]').forEach(b=>b.disabled=true));
 }));
 window.addEventListener('beforeunload',e=>{if(dirty&&!submitting){e.preventDefault();e.returnValue='';}});
 window.addEventListener('pageshow',()=>{submitting=false;root.querySelectorAll('button[type=submit]').forEach(b=>b.disabled=false);});
})();
