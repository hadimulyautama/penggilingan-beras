"""Render only the public Retur isi block from pinned sources and fixed DTO.
No app import, database, login, response capture, or stored rendered page.
"""
import hashlib,importlib.metadata,json
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace as NS
from urllib.parse import urlencode,urlsplit,urlunsplit,parse_qsl
from jinja2 import Environment,FileSystemLoader,StrictUndefined,nodes
PIN='76d53828f767f75b1094eff1ef45568c9d664e85'
class URL:
 def __init__(self,value='http://app.test:9000/barang-keluar/1/retur?tab_detail=barang'):self.value=value
 def remove_query_params(self,names):
  u=urlsplit(self.value);return URL(urlunsplit(u._replace(query=urlencode([(k,v) for k,v in parse_qsl(u.query) if k not in names]))))
 def include_query_params(self,**kw):
  u=urlsplit(self.value);q=dict(parse_qsl(u.query));q.update(kw);return URL(urlunsplit(u._replace(query=urlencode(q))))
 def __str__(self):return self.value

def context():
 row=dict(id=1,nama='Bekatul (curah)',pemilik='Milik pabrik',satuan='kg',barang_kemasan=False,bentuk='kemasan',berat_aktual='0',kg_dikirim=D('50000.00'),kg_sebelumnya=D('0'),kg_tertunda=D('0'),sisa_kg=D('50000.00'),dikirim=D('50000.00'),sebelumnya=D('0'),tertunda=D('0'),sisa=D('50000.00'),catatan='',pilih_kemasan=False,hitung_karung=False,karung_dikirim=None,sisa_karung=100000,jumlah_karung=0,kemasan_id=None,jumlah=0)
 return dict(request=NS(url=URL(),query_params={'tab_detail':'barang'}),rincian=None,asal=NS(id=1,kode='OUT-20261221-01',no_polisi=None),baris=[row],pelanggan_asal='QA Shipping Customer 0',CSRF='synthetic-redacted-0',intent_id='synthetic-redacted-2',terkunci=False,lokal_boleh=True,aktual_aktif=True,tickets=[],tiket_detail=None,isian=None,pesan=None,gagal=None,kemasan_gabah=[],logs=[],aktor={},nama_item={},pengaju=None,manual_siap=False,VERSI='source-only-fixture')
def render(root,manifest):
 assert importlib.metadata.version('Jinja2')=='3.1.6'
 for row in manifest['sources']:
  p=root/row['path'];assert p.is_file() and not p.is_symlink() and hashlib.sha256(p.read_bytes()).hexdigest()==row['sha256'],'SOURCE_PIN'
 env=Environment(loader=FileSystemLoader([root/'app/web/templates',root/'hmu_tampilan/templates']),undefined=StrictUndefined,autoescape=True)
 def unsupported(*_):raise AssertionError('OUTSIDE_SYNTHETIC_SCOPE')
 env.filters['jam']=unsupported
 source=(root/'app/web/templates/retur_asal.html').read_text();parsed=env.parse(source)
 block=next(n for n in parsed.body if isinstance(n,nodes.Block) and n.name=='isi')
 imports=[n for n in parsed.body if isinstance(n,(nodes.Import,nodes.FromImport))]
 # Pure presentation extraction; preserves original form source and included macros.
 template=env.from_string(nodes.Template(imports+block.body))
 return template.render(**context())
def form_fragment(html):
 start=html.index('<form id="form-pengajuan-retur"');end=html.index('</form>',start)+len('</form>');return html[start:end]
if __name__=='__main__':
 import argparse
 parser=argparse.ArgumentParser();parser.add_argument('--source',type=Path,required=True);parser.add_argument('--manifest',type=Path,required=True);args=parser.parse_args()
 html=render(args.source,json.loads(args.manifest.read_text()));form=form_fragment(html)
 print(json.dumps({'rendered_from_public_source':True,'form_sha256':hashlib.sha256(form.encode()).hexdigest(),'form_bytes':len(form.encode()),'stored_html':False}))
