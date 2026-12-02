(function(){'use strict';const root=document.querySelector('[data-packing-editor]');if(!root||root.dataset.packingReady)return;root.dataset.packingReady='1';
 root.querySelector('[role=alert]')?.focus();
 let dirty=root.dataset.preview==='1',submitting=false;
 root.addEventListener('input',()=>{dirty=true;});
 root.addEventListener('click',e=>{if(!e.defaultPrevented&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&!e.altKey&&e.button===0&&e.target.closest('[data-packing-discard]'))dirty=false;});
 root.querySelectorAll('form').forEach(f=>f.addEventListener('submit',e=>{
  if(submitting){e.preventDefault();return;}
  if(window.SESIFORM&&!window.SESIFORM.periksa()){e.preventDefault();return;}
  submitting=true;queueMicrotask(()=>f.querySelectorAll('button[type=submit]').forEach(b=>b.disabled=true));
 }));
 window.addEventListener('beforeunload',e=>{if(dirty&&!submitting){e.preventDefault();e.returnValue='';}});
 window.addEventListener('pageshow',e=>{if(e.persisted){submitting=false;root.querySelectorAll('button[type=submit]').forEach(b=>b.disabled=false);}});
})();
