"""Additive internal OpenAPI contract derived from the exact mapped columns."""
from pathlib import Path
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from app.web.qc_rust import MODELS
from sqlalchemy import Numeric,Integer,Boolean,DateTime,Date,Uuid
root=Path(__file__).resolve().parents[2];path=root/'contracts/openapi/pembaca-v1.json';doc=json.loads(path.read_text());schemas=doc['components'].setdefault('schemas',{})
def obj(props):return dict(type='object',additionalProperties=False,required=list(props),properties=props)
def array(item):return dict(type='array',items=item)
for models in MODELS.values():
 for cls in models[:3]:
  if cls is None:continue
  props={}
  for c in cls.__table__.columns:
   t=c.type
   s=({'type':'string','pattern':r'^-?[0-9]+(?:\.[0-9]+)?$','description':'PostgreSQL NUMERIC as exact decimal text; no f64 roundtrip'} if isinstance(t,Numeric) else {'type':'integer'} if isinstance(t,Integer) else {'type':'boolean'} if isinstance(t,Boolean) else {'type':'string','format':'date-time'} if isinstance(t,DateTime) else {'type':'string','format':'date'} if isinstance(t,Date) else {'type':'string'})
   props[c.name]={'anyOf':[s,{'type':'null'}]} if c.nullable else s
  schemas['QC'+cls.__name__]=obj(props)
nullable={'type':['string','null']};integer={'type':'integer','minimum':1}
identity=obj(dict(id=integer,ref={'type':'string'},stamp={'type':'string','format':'date-time'},event_id=integer,first_stamp=nullable,first_event={'type':['integer','null']}))
triple={'type':'array','prefixItems':[integer,nullable,nullable],'items':False,'minItems':3,'maxItems':3}
variants=[]
for kind,(parent,qc,sample,_) in MODELS.items():
 row=obj(dict(id=integer,ref={'type':'string'},status={'type':'string'},n=integer,waiting={'type':'integer','minimum':0},stamp={'type':'string','format':'date-time'})) if kind=='beras-hasil-sosoh' else obj(dict(parent={'$ref':'#/components/schemas/QC'+parent.__name__},qc={'$ref':'#/components/schemas/QC'+qc.__name__},sample={'$ref':'#/components/schemas/QC'+sample.__name__} if sample else {'type':'null'},supplier=nullable,author=nullable))
 variants.append(obj(dict(contract={'const':1},jenis={'const':kind},page=integer,size={'enum':[10,20,50,100]},total={'type':'integer','minimum':0},identities={**array(identity),'maxItems':100},rows=array(row),owners=array(triple),direct=array(triple),lots=array(triple))))
schemas['QCList']={'oneOf':variants}
schemas['QCReadParameters']=obj(dict(jenis={'enum':list(MODELS)},page=integer,size={'enum':[10,20,50,100]},cari={'type':'string','maxLength':120},all={'type':'boolean'},warehouses={**array(integer),'maxItems':1024,'uniqueItems':True},source={'type':'string','pattern':'^[a-f0-9]{64}$'}))
doc['paths']['/api/v1/qc']={'get':dict(summary='Private internal QC list; all rounds for selected parents in one read-only repeatable-read snapshot',description='Native authorizes feature and derives allowed warehouses from canonical cakupan_fasilitas. Mirrored cancelled purchases follow app.models.cermin; both source hashes bind this contract. x-reader-params is base64url JSON QCReadParameters, SHA256-bound to the existing short-lived actor/company/room proof. Not a public API. Full native fallback on any unavailable/unsupported response.',security=[{'proof':[],'signature':[]}],parameters=[dict(name='x-reader-params',**{'in':'header'},required=True,schema={'type':'string','maxLength':16384})],responses={'200':dict(description='Raw rows; QC assessment and UI remain Native',content={'application/json':{'schema':{'$ref':'#/components/schemas/QCList'}}}),'403':dict(description='Missing/expired/foreign/tampered proof'),'503':dict(description='Whole Native fallback required')})}
doc['info']['version']='1.3.0';path.write_text(json.dumps(doc,indent=2,ensure_ascii=False)+'\n')
