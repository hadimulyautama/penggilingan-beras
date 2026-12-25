"""Salinan tabel antar-aplikasi lewat API. Berkas ini SAMA PERSIS di PadiFlow dan TeraFlow.

Setiap aplikasi memakai basis datanya sendiri. Tabel yang juga perlu dibaca
aplikasi sebelah disalin ke tabel bernama sama di sana, sehingga layar dan
laporan tetap membaca basis datanya sendiri, dan tetap bisa dibuka saat
aplikasi sebelah mati.

Cara kerjanya:

  pemilik   pemicu mencatat kunci setiap baris yang berubah beserta nomor
            transaksinya. Yang dikirim selalu keadaan TERAKHIR barisnya, jadi
            mengulang kiriman tidak pernah salah.
  penerima  menarik mulai dari kursornya, menulis dengan pemicu dan foreign
            key dimatikan (`session_replication_role`), lalu memajukan kursor
            dalam transaksi yang sama.

Baris dari transaksi yang masih berdampingan dengan transaksi lain yang belum
selesai tetap dikirim, tetapi kursor tidak melewatinya: nomor yang lebih kecil
masih bisa muncul belakangan.

Selama kedua aplikasi memakai basis data yang sama, sidiknya sama dan tak ada
yang disalin.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

KONTRAK = 1
SEHALAMAN = 500
AWAL = [0, "", "{}"]
#: Sesudah semua perubahan: jawabannya kosong, hanya menyebut basis datanya.
TANYA = [2 ** 62, "", "{}"]


@dataclass(frozen=True)
class Tabel:
    nama: str
    kunci: tuple[str, ...] = ("id",)
    #: Tidak pernah dikirim: rahasia, atau nomor yang diberikan basis data penerima.
    lewati: tuple[str, ...] = ()
    #: Hanya baris yang kolom kuncinya bernilai begini.
    hanya: dict = field(default_factory=dict)
    #: Penerima menambah yang belum ada saja; barisnya milik penerima sejak itu.
    isi_saja: bool = False
    tanpa_hapus: bool = False


SQL_BASIS = """
    SELECT left(encode(sha256(convert_to(system_identifier::text || '/' ||
           (SELECT oid FROM pg_database WHERE datname = current_database()), 'UTF8')), 'hex'), 12)
      FROM pg_control_system()"""


# ── Skema, dipakai migrasi ───────────────────────────────────────────────

def sql_skema(awalan: str) -> list[str]:
    """Tabel catatan perubahan dan kursor. `awalan` membedakan milik siapa."""
    return [f"""
        CREATE TABLE {awalan}salinan_perubahan (
            tabel varchar(63) NOT NULL, kunci jsonb NOT NULL, xid bigint NOT NULL,
            dihapus boolean NOT NULL DEFAULT false, PRIMARY KEY (tabel, kunci))""",
            f"CREATE INDEX ix_{awalan}salinan_perubahan_urutan ON {awalan}salinan_perubahan (xid, tabel, kunci)",
            f"""
        CREATE TABLE {awalan}salinan_sumber (
            nama varchar(20) PRIMARY KEY, basis varchar(12), kursor jsonb NOT NULL DEFAULT '[0, "", "{{}}"]',
            terpisah boolean NOT NULL DEFAULT false, galat text, selisih integer NOT NULL DEFAULT 0,
            waktu timestamptz, dicocokkan timestamptz)"""]


def sql_fungsi(awalan: str, skema: str) -> str:
    # SECURITY DEFINER: penyimpanan barisnya tak boleh gagal hanya karena
    # penulisnya tak punya hak atas tabel catatan.
    return f"""
CREATE OR REPLACE FUNCTION {awalan}salinan_catat() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = "{skema}", pg_temp AS $f$
DECLARE
    lama jsonb;
    baru jsonb;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        SELECT jsonb_object_agg(c, to_jsonb(OLD) -> c) INTO lama FROM unnest(TG_ARGV) c;
    END IF;
    IF TG_OP <> 'DELETE' THEN
        SELECT jsonb_object_agg(c, to_jsonb(NEW) -> c) INTO baru FROM unnest(TG_ARGV) c;
    END IF;
    IF lama IS NOT NULL AND lama IS DISTINCT FROM baru THEN
        INSERT INTO {awalan}salinan_perubahan AS p VALUES (TG_TABLE_NAME, lama, txid_current(), true)
        ON CONFLICT (tabel, kunci) DO UPDATE SET xid = EXCLUDED.xid, dihapus = true;
    END IF;
    IF baru IS NOT NULL THEN
        INSERT INTO {awalan}salinan_perubahan AS p VALUES (TG_TABLE_NAME, baru, txid_current(), false)
        ON CONFLICT (tabel, kunci) DO UPDATE SET xid = EXCLUDED.xid, dihapus = false
         WHERE p.dihapus OR p.xid <> EXCLUDED.xid;
    END IF;
    RETURN NULL;
END $f$"""


def sql_pasang(awalan: str, t: Tabel) -> list[str]:
    """Pemicu, lalu semua baris yang sudah ada dicatat sebagai perubahan pertama."""
    pasangan = ", ".join(f"'{k}', r.{k}" for k in t.kunci)
    argumen = ", ".join(f"'{k}'" for k in t.kunci)
    return [f"CREATE OR REPLACE TRIGGER {awalan}salinan_catat AFTER INSERT OR UPDATE OR DELETE ON {t.nama} "
            f"FOR EACH ROW EXECUTE FUNCTION {awalan}salinan_catat({argumen})",
            f"INSERT INTO {awalan}salinan_perubahan SELECT '{t.nama}', jsonb_build_object({pasangan}), "
            f"txid_current(), false FROM {t.nama} r ON CONFLICT DO NOTHING"]


def sql_pagar(awalan: str, pemilik: str, skema: str) -> str:
    """Tabel salinan tidak boleh ditulis selain oleh penyalin (yang pemicunya mati)."""
    return f"""
CREATE OR REPLACE FUNCTION {awalan}salinan_pagar() RETURNS trigger
LANGUAGE plpgsql SET search_path = "{skema}", pg_temp AS $f$
BEGIN
    RAISE EXCEPTION 'Tabel % di basis data ini salinan milik {pemilik}; ubah lewat {pemilik}.', TG_TABLE_NAME
        USING ERRCODE = 'read_only_sql_transaction';
END $f$"""


def sql_pasang_pagar(awalan: str, tabel: str) -> str:
    return (f"CREATE OR REPLACE TRIGGER {awalan}salinan_pagar BEFORE INSERT OR UPDATE OR DELETE ON {tabel} "
            f"FOR EACH ROW EXECUTE FUNCTION {awalan}salinan_pagar()")


# ── Sisi pemilik ─────────────────────────────────────────────────────────

async def basis(db: AsyncSession) -> str | None:
    return None if db.get_bind().dialect.name != "postgresql" else await db.scalar(text(SQL_BASIS))


async def _kolom(db: AsyncSession, tabel: str) -> list[str]:
    return list((await db.scalars(text("""
        SELECT attname FROM pg_attribute WHERE attrelid = to_regclass(:t) AND attnum > 0
           AND NOT attisdropped AND attgenerated = '' ORDER BY attnum"""), {"t": tabel})).all())


def _cocok(t: Tabel, kunci: dict) -> bool:
    return all(kunci.get(k) == v for k, v in t.hanya.items())


async def perubahan(db: AsyncSession, awalan: str, daftar: dict[str, Tabel], sesudah: list, batas: int = SEHALAMAN) -> dict:
    """Satu halaman perubahan. `db` harus sesi baru: seluruhnya satu potret."""
    await db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    aman = await db.scalar(text("SELECT txid_snapshot_xmin(txid_current_snapshot())"))
    catatan = (await db.execute(text(f"""
        SELECT xid, tabel, kunci::text AS kunci, dihapus FROM {awalan}salinan_perubahan
         WHERE (xid, tabel, kunci) > (:x, cast(:t AS varchar), cast(:k AS jsonb))
         ORDER BY xid, tabel, kunci LIMIT :n"""),
        {"x": int(sesudah[0]), "t": sesudah[1], "k": sesudah[2], "n": batas})).all()
    per_tabel: dict[str, list] = {}
    for c in catatan:
        if c.tabel in daftar and _cocok(daftar[c.tabel], json.loads(c.kunci)):
            per_tabel.setdefault(c.tabel, []).append(c)
    hasil = {}
    for nama, isi in per_tabel.items():
        t = daftar[nama]
        kolom = [k for k in await _kolom(db, nama) if k not in t.lewati]
        ada = dict((await db.execute(text(f"""
            SELECT k.kunci, row_to_json(x)::text FROM unnest(cast(:kunci AS text[])) k(kunci)
             CROSS JOIN LATERAL jsonb_populate_record(NULL::{nama}, k.kunci::jsonb) p
             CROSS JOIN LATERAL (SELECT {', '.join('r.' + k for k in kolom)} FROM {nama} r
                                  WHERE {' AND '.join(f'r.{k} = p.{k}' for k in t.kunci)}) x"""),
            {"kunci": [c.kunci for c in isi if not c.dihapus]})).all())
        hasil[nama] = {"kolom": kolom, "baris": [[c.xid, c.kunci, ada.get(c.kunci)] for c in isi]}
    akhir = [catatan[-1].xid, catatan[-1].tabel, catatan[-1].kunci] if catatan else list(sesudah)
    return {"kontrak": KONTRAK, "basis": await basis(db), "aman": aman, "akhir": akhir,
            "lanjut": len(catatan) == batas, "tabel": hasil}


async def ringkasan(db: AsyncSession, daftar: dict[str, Tabel]) -> dict:
    """Jumlah baris per tabel, untuk membuktikan salinannya lengkap."""
    hasil = {}
    for nama, t in daftar.items():
        if t.isi_saja or t.tanpa_hapus or not await _kolom(db, nama):
            continue
        syarat = " AND ".join(f"{k} = :{k}" for k in t.hanya) or "true"
        hasil[nama] = await db.scalar(text(f"SELECT count(*) FROM {nama} WHERE {syarat}"), dict(t.hanya))
    return hasil


# ── Sisi penerima ────────────────────────────────────────────────────────

async def _tulis(db: AsyncSession, t: Tabel, kolom: list[str], baris: list) -> None:
    k = " AND ".join(f"r.{x} = p.{x}" for x in t.kunci)
    hapus = [b[1] for b in baris if b[2] is None]
    if hapus and not (t.isi_saja or t.tanpa_hapus):
        await db.execute(text(f"""
            DELETE FROM {t.nama} r USING unnest(cast(:kunci AS text[])) q(kunci),
                   LATERAL jsonb_populate_record(NULL::{t.nama}, q.kunci::jsonb) p WHERE {k}"""), {"kunci": hapus})
    isi = [b[2] for b in baris if b[2] is not None]
    if not isi:
        return
    kol = ", ".join(kolom)
    ubah = [x for x in kolom if x not in t.kunci]
    if t.isi_saja or not ubah:
        lalu = "DO NOTHING"
    else:
        # Baris yang sama tidak ditulis ulang. Dibandingkan sebagai jsonb
        # karena tipe json tidak punya pembanding.
        beda = lambda a: "jsonb_build_array(" + ", ".join(f"{a}.{x}" for x in ubah[:90]) + ")"  # noqa: E731
        semua = ubah[90:]
        lain = "" if not semua else (" OR jsonb_build_array(" + ", ".join(f"r.{x}" for x in semua)
                                     + ") IS DISTINCT FROM jsonb_build_array("
                                     + ", ".join(f"EXCLUDED.{x}" for x in semua) + ")")
        lalu = (f"({', '.join(t.kunci)}) DO UPDATE SET " + ", ".join(f"{x} = EXCLUDED.{x}" for x in ubah)
                + f" WHERE {beda('r')} IS DISTINCT FROM {beda('EXCLUDED')}{lain}")
    await db.execute(text(f"""
        INSERT INTO {t.nama} AS r ({kol})
        SELECT {', '.join('p.' + x for x in kolom)} FROM unnest(cast(:isi AS text[])) q(isi),
               LATERAL json_populate_record(NULL::{t.nama}, q.isi::json) p
        ON CONFLICT {lalu}"""), {"isi": isi})


async def terapkan(db: AsyncSession, daftar: dict[str, Tabel], tabel: dict) -> tuple[int | None, str | None]:
    """Tulis satu halaman. → (xid terkecil yang gagal, sebabnya) atau (None, None).

    Yang gagal tidak menahan baris lain, tetapi kursor berhenti sebelumnya
    sehingga dicoba lagi dan terlihat di `/health`.
    """
    await db.execute(text("SET LOCAL session_replication_role = replica"))
    await db.execute(text("SET LOCAL lock_timeout = '2s'"))
    gagal, sebab = None, None
    for nama, isi in tabel.items():
        if (t := daftar.get(nama)) is None:
            continue
        punya = set(await _kolom(db, nama))
        kolom = [k for k in isi["kolom"] if k in punya and k not in t.lewati]
        if not punya or not set(t.kunci) <= set(kolom):
            continue
        try:
            async with db.begin_nested():
                await _tulis(db, t, kolom, isi["baris"])
        except Exception:  # noqa: BLE001 — dicari barisnya satu per satu
            for b in isi["baris"]:
                try:
                    async with db.begin_nested():
                        await _tulis(db, t, kolom, [b])
                except Exception as e:  # noqa: BLE001
                    if gagal is None or b[0] < gagal:
                        gagal = b[0]
                    sebab = f"{nama} {b[1]}: {type(getattr(e, 'orig', e)).__name__}"[:300]
    await db.execute(text("SET LOCAL session_replication_role = origin"))
    return gagal, sebab


async def tarik(sesi, awalan: str, sumber: str, daftar: dict[str, Tabel], ambil) -> bool:
    """Tarik semua perubahan sampai habis. → True bila basis datanya memang terpisah.

    `sesi` pabrik sesi, `ambil(sesudah)` mengambil satu halaman lewat HTTP.
    Kursornya dikunci selama satu halaman, jadi pekerja latar dan permintaan
    yang datang bersamaan bergiliran, tidak saling menimpa.
    """
    maju, masih, tahan, sebab = None, True, None, None
    while masih:
        async with sesi() as db:
            await db.execute(text(f"INSERT INTO {awalan}salinan_sumber (nama) VALUES (:n) ON CONFLICT DO NOTHING"),
                             {"n": sumber})
            await db.execute(text("SET LOCAL lock_timeout = '20s'"))
            s = (await db.execute(text(f"SELECT * FROM {awalan}salinan_sumber WHERE nama = :n FOR UPDATE"),
                                  {"n": sumber})).mappings().one()
            sendiri = await basis(db)
            jawab = await ambil(maju or (s["kursor"] if s["terpisah"] else TANYA))
            if jawab["kontrak"] != KONTRAK or not jawab["basis"]:
                raise RuntimeError("Kontrak salinan berbeda")
            if jawab["basis"] == sendiri:
                await db.execute(text(f"""UPDATE {awalan}salinan_sumber SET basis = :b, terpisah = false,
                    kursor = cast(:k AS jsonb), galat = NULL, selisih = 0, waktu = now() WHERE nama = :n"""),
                    {"b": sendiri, "k": json.dumps(AWAL), "n": sumber})
                await db.commit()
                return False
            if not maju and (not s["terpisah"] or s["basis"] != jawab["basis"]):
                # Baru dipisah, atau basis data sumbernya diganti: nomor
                # transaksinya tak sebanding, jadi seluruhnya dari awal.
                jawab = await ambil(AWAL)
            gagal, sebab_baru = await terapkan(db, daftar, jawab["tabel"])
            sebab = sebab_baru or sebab
            tahan = min((x for x in (tahan, gagal) if x is not None), default=None)
            akhir, masih = jawab["akhir"], jawab["lanjut"]
            batas = jawab["aman"] if tahan is None else min(jawab["aman"], tahan)
            simpan = akhir if akhir[0] < batas and masih else [batas, "", "{}"]
            await db.execute(text(f"""UPDATE {awalan}salinan_sumber SET basis = :b, terpisah = true,
                kursor = cast(:k AS jsonb), galat = :g, waktu = now() WHERE nama = :n"""),
                {"b": jawab["basis"], "k": json.dumps(simpan), "g": sebab, "n": sumber})
            await db.commit()
            maju = akhir
    return True


async def cocokkan(sesi, awalan: str, sumber: str, daftar: dict[str, Tabel], punya_sumber: dict) -> int:
    """Berapa tabel yang jumlah barisnya berbeda dari pemiliknya."""
    async with sesi() as db:
        sini = await ringkasan(db, daftar)
        beda = sum(sini.get(t) is not None and sini[t] != n for t, n in punya_sumber.items())
        await db.execute(text(f"UPDATE {awalan}salinan_sumber SET selisih = :s, dicocokkan = now() WHERE nama = :n"),
                         {"s": beda, "n": sumber})
        await db.commit()
        return beda


async def keadaan(db: AsyncSession, awalan: str, sumber: str) -> str:
    """Untuk `/health`: tanpa nama tabel atau isi baris."""
    s = (await db.execute(text(f"""SELECT basis, terpisah, galat, selisih, dicocokkan IS NOT NULL AS dicocokkan,
        extract(epoch FROM now() - waktu)::int AS umur FROM {awalan}salinan_sumber WHERE nama = :n"""),
        {"n": sumber})).mappings().first()
    sendiri = await basis(db)
    if s is None or s["umur"] is None:
        return f"belum-berjalan; basis={sendiri}"
    return (f"{'terpisah' if s['terpisah'] else 'satu-basis'}; basis={sendiri}; {sumber}={s['basis']}; "
            f"umur={s['umur']}s; galat={int(s['galat'] is not None)}; "
            f"selisih={s['selisih'] if s['dicocokkan'] else 'belum-dicocokkan'}")


async def terpisah(db: AsyncSession, awalan: str, sumber: str) -> bool:
    return bool(db.get_bind().dialect.name == "postgresql" and await db.scalar(
        text(f"SELECT terpisah FROM {awalan}salinan_sumber WHERE nama = :n"), {"n": sumber}))
