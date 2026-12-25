"""Facade model: re-export semua model + Base agar Alembic & aplikasi menemukannya.

Definisi model tinggal di paket domain (app.penggilingan.gudang1.models, app.penggilingan.gudang2.models)
dan master/system/transfer di sini. Konsumen tetap pakai `from app.models import X`.
"""
from app.database import Base
from app.penggilingan.gudang1.model_qc_kiriman import QcGabahKiriman
from app.penggilingan.gudang2.model_qc_kiriman import QcPkLuarKiriman
from app.penggilingan.gudang2.model_qc import SampelQcSosoh
from app.models.klaim_tiket import KlaimTiket, SambunganTeraflow
from app.models.salinan import PerintahTeraflow
from app.models.master import (
    Armada,
    Dryer,
    Pelanggan,
    Silo,
    Supplier,
    User,
    Warehouse,
)
from app.penggilingan.gudang1.models import (
    DryingCoolingLog,
    DryingLot,
    DryingLotBatch,
    DryingMoistureLog,
    GabahKeringBongkar,
    GabahKeringLot,
    JedaProses,
    JedaCatatan,
    MillingProcess,
    MillingProcessSource,
    MillingProcessVerification,
    MillingProgressLog,
    MillingQcLog,
    PurchaseBatch,
    PurchaseBatchQc,
    PurchaseBatchQcSample,
    PurchaseBatchVerification,
    SiloMovingLog,
    SiloStorage,
)
from app.penggilingan.gudang2.models import (
    BerasKeSilo,
    BrokenKeSilo,
    HasilSampingKeSilo,
    PkGudang2Intake,
    PkPurchaseBatch,
    PkPurchaseVerification,
    PkPurchaseQcLog,
    PkRejection,
    PkTumpukanToSilo,
    PolishingOutputLog,
    PolishingProcess,
    PolishingSiloUsage,
)
from app.penggilingan.inventory.models import (
    Brand,
    ByproductPrice,
    ByproductStock,
    BrokenKarungDibongkar,
    KemasanTara,
    ReturRincian,
    CustomerReturn,
    CustomerReturnItem,
    FinishedGoodsStock,
    OutgoingItem,
    OutgoingRecord,
    KirimanKeluar,
    PackageSize,
    PackagingLoss,
    PackagingMaterial,
    PackagingPurchase,
    ProductSku,
    RiceQualityStandard,
)
from app.models.akun import ProduksiAkun
from app.models.jasa import Jasa
from app.models.retur_supplier import (ReturSupplier, ReturSupplierItem,
    ReturSupplierAktual, ReturSupplierPemeriksaan, ReturSupplierKeluar)
from app.models.peristiwa import (Peristiwa, ProyeksiGabahMasuk, ProyeksiPindahTumpukanSilo,
                                  ProyeksiPkLuarMasuk, ProyeksiPkMasukG2, ProyeksiTransferPk)
from app.models.system import ActivityLog, KodeUrut, Notification, NotificationRead, SetelanPabrik
from app.models.permintaan import PermintaanPk
from app.models.transfer import InternalTransfer
from app.models import cermin  # noqa: E402,F401  (pasang saringan cermin bertanda)

__all__ = [
    "Base",
    # master
    "Warehouse",
    "User",
    "Pelanggan",
    "Supplier",
    "Silo",
    "Dryer",
    "Armada",
    # gudang1
    "PurchaseBatch",
    "PurchaseBatchVerification",
    "PurchaseBatchQc",
    "PurchaseBatchQcSample",
    "QcGabahKiriman",
    "QcPkLuarKiriman",
    "DryingLot",
    "DryingLotBatch",
    "DryingMoistureLog",
    "JedaProses", "JedaCatatan",
    "DryingCoolingLog",
    "SiloMovingLog",
    "SiloStorage",
    "GabahKeringLot",
    "GabahKeringBongkar",
    "MillingProcess",
    "MillingProgressLog",
    "MillingQcLog",
    "MillingProcessVerification",
        # gudang2
    "PkPurchaseBatch",
    "PkPurchaseVerification",
    "PkPurchaseQcLog",
    "PkRejection",
    "PkGudang2Intake",
    "PkTumpukanToSilo",
    "BrokenKeSilo",
    "BerasKeSilo",
    "PolishingProcess",
    "PolishingSiloUsage",
    "PolishingOutputLog",
    # inventory (produk & kemasan)
    "RiceQualityStandard",
    "Brand",
    "PackagingMaterial",
    "PackageSize",
    "ProductSku",
    "PackagingPurchase",
    "PackagingLoss",
    "FinishedGoodsStock",
    "KemasanTara",
    "ReturRincian",
    "CustomerReturn",
    "CustomerReturnItem",
    "ByproductStock",
    "BrokenKarungDibongkar",
    "ByproductPrice",
    "OutgoingRecord",
    "KirimanKeluar",
    "OutgoingItem",
    # jasa (toll milling) — pemilik barang, bukan pembelinya
    "Jasa",
    # transfer (bridge)
    "InternalTransfer",
    "PermintaanPk",
    # system
    "ActivityLog",
    "DrafKeluar",
    "KemasUlang",
    "KodeUrut",
    "SetelanPabrik",
    "Notification", "NotificationRead",
    # akun webapp (kredensial; peran tetap di users)
    "ProduksiAkun",
    "Peristiwa",
    "ProyeksiGabahMasuk",
    "ProyeksiPkLuarMasuk",
    "ProyeksiPkMasukG2",
    "ProyeksiTransferPk",
    "ProyeksiPindahTumpukanSilo",
]

from app.models.draf_keluar import DrafKeluar
from app.models.kemas_ulang import KemasUlang
from app.models.skema_produksi import pasang as _pasang_skema_produksi
_pasang_skema_produksi(Base.metadata)

from app.models.portal import PortalAccount, PortalNotificationRead, PortalOwnershipEvent

from app.models.retur_supplier_koreksi import ReturSupplierEfektif, ReturSupplierPerubahan, ReturSupplierSelisih, ReturSupplierDrafKoreksi
from app.models.koreksi_pengiriman import KoreksiPengiriman
from app.models.retur_supplier import pasang_saldo_sumber as _pasang_saldo_retur_supplier
_pasang_saldo_retur_supplier()

__all__.append("SampelQcSosoh")

from app.models.fasilitas import JenisProsesProduksi, LiniProduksi, AuditFasilitas

from .pengiriman_pk import PengirimanPk, PengirimanPkItem
from app.models.console import SesiConsole

# Metadata bersama untuk monitoring dan pemulihan; tidak mengubah model transaksi.
from hmu_identitas.monitoring import SumberMonitoring, KejadianPemakaian, PembukaanMasuk, RencanaBantuan, PemulihanAkun

from app.models.transfer_barang import PermintaanTransferBarang, TransferBarang, TransferBarangItem

from app.models.siklus_timbang import SiklusTimbang, JejakSiklusTimbang
