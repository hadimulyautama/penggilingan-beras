import unittest
from app.web.fasilitas_view import asal_draf,draf_terbatas
class DraftProjection(unittest.TestCase):
 def test_line_is_not_dryer(self):
  f={'objek':'lini','id':'721','dryer_id':'731','nama':'Line draft','_operasi_alat':'not-owned','_csrf':'not-view'}
  self.assertEqual(draf_terbatas(f,asal_draf('lini','721')),{'objek':'lini','id':'721','dryer_id':'731','nama':'Line draft'})
  self.assertEqual(draf_terbatas(f,asal_draf('dryer-edit','731')),{})
 def test_dryer_not_line(self):
  f={'dryer_id':'731','nama':'Dryer draft','warehouse_id':'999','objek':''}
  self.assertEqual(draf_terbatas(f,asal_draf('dryer-edit','731')),{'dryer_id':'731','nama':'Dryer draft'})
  self.assertEqual(draf_terbatas(f,asal_draf('lini','721')),{})
 def test_create_scope(self):
  f={'nama':'Dryer new','warehouse_id':'711','kapasitas_kg':'249.50','id':'721','versi':'9'}
  self.assertEqual(draf_terbatas(f,asal_draf('dryer-tambah')),{'nama':'Dryer new','warehouse_id':'711','kapasitas_kg':'249.50'})
 def test_missing_or_wrong_id(self):
  self.assertEqual(draf_terbatas({'objek':'lini','id':'721','nama':'draft'},None),{})
  self.assertEqual(draf_terbatas({'objek':'lini','id':'721','nama':'draft'},asal_draf('lini','722')), {})
 def test_bad_source(self):
  for kind,ident in [('unknown',None),('lini','bad'),('jenis','-1'),('dryer-edit',None),('dryer-tambah','731')]:self.assertIsNone(asal_draf(kind,ident))
 def test_bad_operation_not_reused(self):
  self.assertEqual(draf_terbatas({'nama':'Dryer','_operasi_alat':'bad'},asal_draf('dryer-tambah')),{'nama':'Dryer'})
if __name__=='__main__':unittest.main()
