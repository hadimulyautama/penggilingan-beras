from pathlib import Path
import sys,re,json,hashlib
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'rust_acuan'))
from common import *
KINDS=('gabah-basah','gabah-kering','pk-hasil-giling','pk-luar','beras-hasil-sosoh')
def canonical(html):
 # Compare the complete document (including private/inert data), replacing
 # only signed, per-response nonces using existing attribute names.
 from bs4 import BeautifulSoup
 doc=BeautifulSoup(html,'html.parser')
 for el in doc.find_all(True):
  for key in list(el.attrs):
   if key in ('nonce','data-nonce','data-token','data-sesi','data-cap','data-penanda'):
    el[key]='<volatile>'
 return str(doc)
async def get(c,kind,**params):
 return await c.get('/riwayat-qc/'+kind,params={'batas':20,**params})
