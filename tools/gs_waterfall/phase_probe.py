"""Test-process-only phase observation. No application/HTTP server is started here.
Instrument only a pre-attested exact product and owned synthetic fixture process.
No request headers, query strings, IDs, SQL, body content or error messages retained.
"""
import contextvars,functools,inspect,re,time
from contextlib import contextmanager
_ACTIVE=contextvars.ContextVar('gs_phase_probe',default=None)
_ROUTE=re.compile(r'^/riwayat-(giling|sosoh)/[1-9][0-9]*$')
_LABEL=re.compile(r'^[a-z][a-z_]{0,39}$')
def _now():return time.perf_counter_ns()/1_000_000
class Trace:
 def __init__(self,kind):
  self.kind=kind;self.origin=_now();self.phases=[];self.stack=[];self.response_start=None;self.last_body_send_entry=None;self.response_end=None;self.status=None;self.body_bytes=0;self.error=False
 @contextmanager
 def phase(self,label):
  if not _LABEL.fullmatch(label):raise ValueError('PHASE_LABEL')
  record={'phase':label,'parent':self.stack[-1] if self.stack else None,'start_ms':_now()-self.origin,'inclusive_ms':None,'failed':False};self.phases.append(record);self.stack.append(label)
  try:yield
  except BaseException:record['failed']=True;raise
  finally:record['inclusive_ms']=_now()-self.origin-record['start_ms'];self.stack.pop()
 def public(self):
  return {'kind':self.kind,'status':self.status,'response_start_send_entry_ms':self.response_start,'last_body_send_entry_ms':self.last_body_send_entry,'last_body_send_return_ms':self.response_end,'body_bytes':self.body_bytes,'failed':self.error,'phases':self.phases,'scope':'one synthetic request; inclusive/nested times; no sums claimed exclusive; instrumentation overhead present; ASGI send boundary, not socket transfer or browser clock'}
def timed(label,original):
 if not _LABEL.fullmatch(label):raise ValueError('PHASE_LABEL')
 if inspect.iscoroutinefunction(original):
  @functools.wraps(original)
  async def wrapper(*args,**kwargs):
   trace=_ACTIVE.get()
   if trace is None:return await original(*args,**kwargs)
   with trace.phase(label):return await original(*args,**kwargs)
 else:
  @functools.wraps(original)
  def wrapper(*args,**kwargs):
   trace=_ACTIVE.get()
   if trace is None:return original(*args,**kwargs)
   with trace.phase(label):return original(*args,**kwargs)
 return wrapper
@contextmanager
def bindings(items):
 """Temporary instrumentation; never replace source or silently clobber others."""
 installed=[]
 try:
  for module,name,label in items:
   original=getattr(module,name);wrapper=timed(label,original);setattr(module,name,wrapper);installed.append((module,name,original,wrapper))
  yield
 finally:
  conflict=False
  for module,name,original,wrapper in reversed(installed):
   if getattr(module,name) is wrapper:setattr(module,name,original)
   else:conflict=True
  if conflict:raise RuntimeError('PHASE_RESTORE_CONFLICT')
class Observe:
 def __init__(self,app,sink):self.app,self.sink=app,sink;self.recording_errors=[]
 async def __call__(self,scope,receive,send):
  match=_ROUTE.fullmatch(scope.get('path','')) if scope.get('type')=='http' and scope.get('method')=='GET' else None
  if match is None:return await self.app(scope,receive,send)
  trace=Trace(match[1]);token=_ACTIVE.set(trace)
  async def observed(message):
   if message['type']=='http.response.start':trace.status=message['status'];trace.response_start=_now()-trace.origin
   if message['type']=='http.response.body':
    trace.body_bytes+=len(message.get('body',b''))
    if not message.get('more_body',False):trace.last_body_send_entry=_now()-trace.origin
   await send(message)  # Same message object, order and count; never buffer/alter HTML.
   if message['type']=='http.response.body' and not message.get('more_body',False):trace.response_end=_now()-trace.origin
  try:await self.app(scope,receive,observed)
  except BaseException:trace.error=True;raise
  finally:
   _ACTIVE.reset(token)
   try:self.sink(trace.public())
   except Exception:self.recording_errors.append('PHASE_SINK_FAILED')  # Caller must STOP incomplete evidence; preserve app exception/return.
