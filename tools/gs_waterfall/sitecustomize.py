"""Owned QA import hook only; never copied into the product image."""
import contextvars,hashlib,importlib.abc,importlib.machinery,json,os,re,sys
from pathlib import Path
if os.environ.get('GS_DIAG_MODE')=='1':
 owner=os.environ.get('GS_DIAG_OWNER','');assert re.fullmatch('gs-[0-9a-f]{16}',owner),'DIAG_HOOK_OWNER'
 assert Path('/proof/OWNER').read_text()==owner,'DIAG_HOOK_OWNER_FILE'
 spec=json.loads(Path('/diag/spec.json').read_text());ordinal=contextvars.ContextVar('gs_http_ordinal',default=0)
 for name,h in spec['instrumented_sources'].items():assert hashlib.sha256((Path('/app')/name).read_bytes()).hexdigest()==h,'DIAG_HOOK_SOURCE'
 import phase_probe
 TARGETS={'app.web.kerangka_langsung':{'lengkapi_dokumen':'enrichment','susun_registry':'registry'},'app.web.nav':{'lencana':'badges'},'app.web.tampilan':{'render':'native_template'},'app.web.layar_riwayat':{'render_laci':'native_laci'},'app.web.layar_sosoh':{'render_laci':'native_laci'}}
 MANAGERS=[];PATCHED=set()
 def patch_module(fullname,module):
  rows=[]
  for name,label in TARGETS.get(fullname,{}).items():
   key=(fullname,name)
   if key not in PATCHED:rows.append((module,name,label));PATCHED.add(key)
  if rows:
   manager=phase_probe.bindings(rows);manager.__enter__();MANAGERS.append(manager)
 def install(module):
  # Do not import a lazy application module to instrument it. Future imports
  # are patched by Finder after the application's own loader completes.
  for name in TARGETS:
   if name in sys.modules:patch_module(name,sys.modules[name])
  count=[0];written=[0]
  def sink(row):
   written[0]+=1;assert written[0]<=4,'DIAG_TRACE_LIMIT'
   row.update(worker_request_ordinal=ordinal.get(),worker_first_http_request=ordinal.get()==1,owner=owner)
   raw=json.dumps(row).encode();assert len(raw)<=65536,'DIAG_TRACE_SIZE'
   path=Path('/proof')/('trace-'+str(os.getpid())+'-'+str(written[0])+'.json')
   fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
   with os.fdopen(fd,'wb') as f:
    own=Path('/proof').stat();os.fchown(f.fileno(),own.st_uid,own.st_gid);f.write(raw)
  observed=phase_probe.Observe(module.app,sink)
  class Wrapped:
   def __getattr__(self,name):return getattr(observed.app,name)
   async def __call__(self,scope,receive,send):
    if scope.get('type')=='http':
     count[0]+=1;token=ordinal.set(count[0])
     try:return await observed(scope,receive,send)
     finally:ordinal.reset(token)
    if scope.get('type')=='lifespan':
     try:return await observed(scope,receive,send)
     finally:
      while MANAGERS:MANAGERS.pop().__exit__(None,None,None)
      PATCHED.clear()
    return await observed(scope,receive,send)
  module.app=Wrapped()
 class Finder(importlib.abc.MetaPathFinder):
  def find_spec(self,fullname,path=None,target=None):
   if fullname!='app.main' and fullname not in TARGETS:return None
   result=importlib.machinery.PathFinder.find_spec(fullname,path)
   if result is None or result.loader is None:raise RuntimeError('DIAG_MODULE_SOURCE')
   original=result.loader
   class Loader:
    def create_module(self,s):return original.create_module(s) if hasattr(original,'create_module') else None
    def exec_module(self,module):
     phase_probe.timed('module_import',original.exec_module)(module)
     if fullname=='app.main':install(module)
     else:patch_module(fullname,module)
   result.loader=Loader();return result
 sys.meta_path.insert(0,Finder())
