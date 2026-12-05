"""Paritas ringan SQL sumber; bukan pengganti PostgreSQL/RBAC native."""
import ast
import sqlite3
from pathlib import Path

import pytest

# Sumber kanonis sebelum partisi; urutan fallback tidak boleh bergeser.
LOKASI_NATIVE = "coalesce(warehouse_id,(SELECT warehouse_id FROM dryers WHERE id=purchase_batches.dryer_id),(SELECT d.warehouse_id FROM dryers d JOIN drying_lots dl ON dl.dryer_id=d.id JOIN drying_lot_batches lb ON lb.drying_lot_id=dl.id WHERE lb.purchase_batch_id=purchase_batches.id LIMIT 1),(SELECT id FROM warehouses WHERE kode_fungsi='g1'))"
SUMBER_NATIVE = 'SELECT timbangan_transaksi_id AS tid,jasa_id,' + LOKASI_NATIVE + ' AS warehouse_id FROM purchase_batches WHERE timbangan_transaksi_id IS NOT NULL AND dibatalkan_pada IS NULL'


def builder():
    # Fungsi pembentuk SQL murni: tak mengimpor aplikasi, .env atau koneksi.
    path = Path(__file__).parents[1] / 'app/services/barang_masuk_daftar.py'
    tree = ast.parse(path.read_text())
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'sumber_diterima')
    scope = {}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), scope)
    return scope['sumber_diterima']


@pytest.fixture
def kecil():
    db = sqlite3.connect(':memory:')
    db.executescript('''
      CREATE TABLE warehouses(id INTEGER PRIMARY KEY,kode_fungsi TEXT);
      CREATE TABLE dryers(id INTEGER PRIMARY KEY,warehouse_id INTEGER);
      CREATE TABLE purchase_batches(id INTEGER PRIMARY KEY,timbangan_transaksi_id INTEGER,
          jasa_id INTEGER,warehouse_id INTEGER,dryer_id INTEGER,dibatalkan_pada TEXT);
      CREATE TABLE drying_lots(id INTEGER PRIMARY KEY,dryer_id INTEGER);
      CREATE TABLE drying_lot_batches(purchase_batch_id INTEGER,drying_lot_id INTEGER);
      INSERT INTO warehouses VALUES (1,'g1'),(2,'g2'),(3,'lain');
      INSERT INTO dryers VALUES (10,1),(20,2),(30,3);
      INSERT INTO drying_lots VALUES (100,10),(200,20),(300,30);
      INSERT INTO purchase_batches VALUES
        (1,101,NULL,1,20,NULL),
        (2,102,7,2,10,NULL),
        (3,103,NULL,NULL,10,NULL),
        (4,104,7,NULL,20,NULL),
        (5,105,NULL,NULL,NULL,NULL),
        (6,106,7,NULL,NULL,NULL),
        (7,107,NULL,NULL,NULL,NULL),
        (8,108,7,3,10,NULL),
        (9,NULL,NULL,1,NULL,NULL),
        (10,110,NULL,1,NULL,'cancelled'),
        (11,111,7,NULL,10,NULL),
        (12,112,NULL,NULL,NULL,'cancelled');
      INSERT INTO drying_lot_batches VALUES (5,100),(6,200),(11,300);
    ''')
    try:
        yield db
    finally:
        db.close()


@pytest.mark.parametrize('lokasi', [None, 1, 2, 3, 999])
def test_partition_preserves_canonical_rows_and_ownership(kecil, lokasi):
    params = dict(lokasi_id=lokasi)
    old = kecil.execute(SUMBER_NATIVE + ' AND ' + LOKASI_NATIVE + '=:lokasi_id', params).fetchall()
    new = kecil.execute(builder()(True, False, True), params).fetchall()
    assert sorted(old, key=repr) == sorted(new, key=repr)
    assert len(new) == len(set(new))


def test_explicit_then_direct_dryer_then_lot_then_default(kecil):
    query = builder()(True, False, True)
    assert sorted(kecil.execute(query, dict(lokasi_id=1))) == [
        (101, None, 1), (103, None, 1), (105, None, 1), (107, None, 1), (111, 7, 1)]
    assert sorted(kecil.execute(query, dict(lokasi_id=2))) == [(102, 7, 2), (104, 7, 2), (106, 7, 2)]
    assert list(kecil.execute(query, dict(lokasi_id=3))) == [(108, 7, 3)]


def test_new_read_observes_location_and_cancellation_changes(kecil):
    query = builder()(True, False, True)
    kecil.execute('UPDATE purchase_batches SET warehouse_id=NULL,dryer_id=20 WHERE id=1')
    kecil.execute("UPDATE purchase_batches SET dibatalkan_pada='cancelled' WHERE id=3")
    kecil.commit()
    for lokasi in (1, 2, 3):
        params = dict(lokasi_id=lokasi)
        assert sorted(kecil.execute(query, params), key=repr) == sorted(
            kecil.execute(SUMBER_NATIVE + ' AND ' + LOKASI_NATIVE + '=:lokasi_id', params), key=repr)
    assert (101, None, 2) in list(kecil.execute(query, dict(lokasi_id=2)))


def test_unrestricted_g1_source_stays_native(kecil):
    assert sorted(kecil.execute(builder()(True, False, False)), key=repr) == sorted(
        kecil.execute(SUMBER_NATIVE), key=repr)


def test_missing_default_warehouse_stays_unknown(kecil):
    kecil.execute("DELETE FROM warehouses WHERE kode_fungsi='g1'")
    query = builder()(True, False, True)
    assert (107, None, 1) not in list(kecil.execute(query, dict(lokasi_id=1)))
    assert list(kecil.execute(query, dict(lokasi_id=None))) == []
