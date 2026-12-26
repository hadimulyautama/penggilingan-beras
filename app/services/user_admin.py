"""Manajemen pengguna (registrasi/aktivasi) — dikelola admin.

Dua cara mendaftar:
1. Telegram ID  -> langsung aktif.
2. Nomor HP     -> pra-daftar (status 'pending'); pengguna mengaktifkan
   sendiri dengan membagikan kontak Telegram-nya (nomor HP dicocokkan).
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User, Warehouse
from hmu_identitas import peran as P
from hmu_identitas.peran import admin_keatas  # noqa: F401  (dipakai pemanggil lama)

#: Tangga peran sejak 3 September 2026. "staff" tidak lagi ditawarkan,
#: tetapi baris lama yang menyebutnya tetap sah dibaca.
_ROLES = set(P.PERAN_SAH)


class UserAdminError(Exception):
    """Kesalahan manajemen user dengan pesan siap-tampil (args[0])."""


def norm_phone(s: str | None) -> str | None:
    """Normalkan nomor HP Indonesia ke bentuk kanonik '62xxxxxxxxxx'."""
    if not s:
        return None
    d = re.sub(r"\D", "", s)
    if not d:
        return None
    if d.startswith("0"):
        d = "62" + d[1:]
    elif d.startswith("8"):
        d = "62" + d
    return d


def _role_label(role: str) -> str:
    return P.LABEL.get(P.normal(role), role)


async def _warehouse_for_gudang(db: AsyncSession, gudang: int | None) -> Warehouse | None:
    kode = "g2" if gudang == 2 else "g1"  # default operator -> selepan
    return (
        await db.execute(select(Warehouse).where(
            Warehouse.kode_fungsi == kode, Warehouse.aktif.is_(True)))
    ).scalars().first()


async def register_user(
    db: AsyncSession, *, actor, nama: str | None, role: str | None,
    gudang: int | None, telegram_id: int | None, no_hp: str | None,
    lewat_sandi: bool = False,
) -> str:
    """Daftarkan pengguna baru. Kembalikan pesan konfirmasi siap-tampil.

    `lewat_sandi` menandai orang yang akan masuk lewat **webapp**, dengan nama
    pengguna dan sandi — bukan lewat Telegram.

    Kenapa itu mengubah aturannya: syarat "sebutkan Telegram ID atau nomor HP"
    lahir dari keterbatasan bot, yang tidak punya cara lain mengenali siapa
    yang sedang bicara. Webapp punya — kredensialnya sendiri. Memaksa Telegram
    ID untuk orang yang tak akan pernah memakai Telegram justru melanggengkan
    ikatan yang sedang dilepas Fase B, dan mendorong orang mengarang angka.
    """
    # `PERAN_ADMIN_KEATAS`, bukan `!= "admin"`. Ini kali KESEMBILAN pola yang
    # sama: peran baru ditambahkan di puncak, gerbang lama menyebut namanya
    # satu per satu, dan peran TERTINGGI jadi yang paling tak berdaya. Kali
    # ini akibatnya langsung terasa — pemilik naik ke `superadmin` pada 10
    # September 2026 dan seketika tak bisa mendaftarkan orang baru, padahal
    # halaman Kelola pengguna baru saja dikunci ke Super Admin saja.
    if not actor or not admin_keatas(actor.role):
        raise UserAdminError("⛔ Hanya Direksi ke atas yang bisa mendaftarkan pengguna.")
    if not nama:
        raise UserAdminError("Sebutkan nama pengguna. Contoh: `daftarkan operator Budi id 12345678 gudang 1`")
    role = (role or "").lower()
    if role not in _ROLES:
        raise UserAdminError("Peran harus: *operator*, *staff*, atau *admin*.")
    phone = norm_phone(no_hp)
    if not telegram_id and not phone and not lewat_sandi:
        raise UserAdminError(
            "Sebutkan *Telegram ID* atau *nomor HP*-nya.\n"
            "Contoh: `daftarkan operator Budi id 12345678 gudang 1`\n"
            "atau `daftarkan operator Budi hp 081234567890 gudang 1`"
        )

    if telegram_id:
        dup = (
            await db.execute(select(User).where(User.telegram_user_id == telegram_id))
        ).scalars().first()
        if dup:
            raise UserAdminError(f"Telegram ID {telegram_id} sudah terdaftar atas nama {dup.nama}.")
    if phone:
        dup = (
            await db.execute(select(User).where(User.whatsapp_number == phone))
        ).scalars().first()
        if dup:
            raise UserAdminError(f"Nomor HP {phone} sudah terdaftar atas nama {dup.nama}.")

    wh = await _warehouse_for_gudang(db, gudang) if P.operator_saja(role) else None
    # "pending" berarti menunggu orangnya membuktikan diri lewat Telegram.
    # Yang masuk lewat sandi tidak punya penantian itu — ia aktif begitu
    # kredensialnya dibuatkan, dan tanpa kredensial ia tak bisa masuk sama
    # sekali. Menandainya "pending" hanya akan membuatnya tak muncul di daftar
    # orang yang belum punya akun, sehingga akunnya tak pernah bisa dibuat.
    status = "aktif" if (telegram_id or lewat_sandi) else "pending"
    db.add(
        User(
            nama=nama,
            role=role,
            telegram_user_id=telegram_id,
            whatsapp_number=phone,
            default_warehouse_id=wh.id if wh else None,
            access_level="full" if P.admin_keatas(role) else "operational",
            status=status,
        )
    )
    await db.commit()

    tempat = f" {wh.nama_gudang}" if wh else ""
    if status == "aktif" and lewat_sandi and not telegram_id:
        return (f"{nama} terdaftar sebagai {_role_label(role)}{tempat}. "
                "Sekarang buatkan akunnya di daftar di bawah.")
    if status == "aktif":
        return f"✓ {nama} terdaftar sebagai *{_role_label(role)}*{tempat} — langsung aktif (ID {telegram_id})."
    return (
        f"✓ {nama} terdaftar sebagai *{_role_label(role)}*{tempat} via HP {phone}.\n"
        "Status *menunggu aktivasi*: minta {nama} mengirim pesan ke bot lalu tekan "
        "tombol *📱 Bagikan Nomor HP* — akun otomatis aktif."
    ).replace("{nama}", nama)

