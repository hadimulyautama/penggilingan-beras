# Flow physical v1-draft.1 — proposal domain Barang Masuk

Basis TF #120 120a50bb0135736a5aefeda5a1724eb3f8b5ec30 dan PF #195
11f2e7ae196d80a75b77b38139f8d61b4ea34df3. Belum ada rilis atau admission runtime.

## Batas implementasi
Crate Rust baru hanya business models dan fungsi deterministik assess atas journal
input. Tidak membaca, mengimpor atau menyalin source/payload CP74/CP59 yang ditahan.
Tidak ada provider HTTP, token, issuer, cookie, custody, registry, SQL, migration0053,
callback, worker, konfigurasi atau endpoint. OpenAPI hanya components, paths kosong.
Tidak memindahkan patch terlarang ke nama, direktori, principal atau transport lain.
Tidak ada perubahan host Laravel Rust atau flag live. Unit murni kelak dipakai host
existing setelah adapter dan persistence di-admit; tidak membuat layanan baru.

## Satu kontrak bersama
Schema: contracts/flow/incoming-physical-v1.schema.json, identitas
hmu.flow.physical.v1-draft.1. Hanya family=incoming. Pengiriman/Transfer/Retur bukan
fitur yang otomatis ikut karena memiliki berat. Semua contoh sintetis.
Field asing ditolak; field nullable wajib hadir sebagai null bila belum diketahui.

Scope issuer_instance/company_ref/room_ref adalah identitas sumber opaque. Tidak
menyamakan ID company/room/user/siklus/supplier antarapp. expected_scope hanyalah
input domain, bukan principal terautentikasi atau pemberian akses. Adapter harus
mendapat scope sah dari server, bukan header atau payload browser.

ticket memakai namespace teraflow.ticket, ticket_number adalah nomor resmi yang
sudah tersimpan. Tidak menjatah nomor/tiket/intent baru. physical_cycle_ref=null
dipertahankan untuk historis tanpa pemetaan sah; jangan auto-backfill dari tanggal,
pelat, nama, ID pengiriman atau berat. Dua siklus nyata berbeda tetap dua tiket.

event_id stabil per publikasi; version opaque tidak diurutkan sebagai hash.
sequence naik dalam feed scope+ticket, predecessor menunjuk versi sebelumnya.
Ini proposal publikasi baru, bukan menafsir ulang revisi live. Replay hanya event
yang identik dan sudah tercatat. ID sama dengan isi/scope/tiket lain conflict.
Versi sama dengan ID baru conflict; stale tanpa receipt identik bukan ACK sukses.
Gap/out-of-order menunggu predecessor. Fungsi tidak menyimpan journal atau menahan
lock; atomic CAS, ledger durable dan race/restart adalah kewajiban adapter kelak.

Semua observasi retained append-only, ID yang sama tidak berubah/hilang. Selected
IDs memilih bacaan yang dipakai. Dua baris Partai dengan berat sama tetap dua baris.
Actor human/service/legacy_unknown berbeda, subject ber-namespace/instance/key.
Tidak mengaku layanan sebagai manusia, tidak menebak aktor historis.

## Angka dan status hasil
Bacaan dan masing-masing kolom Numeric(14,3) memakai integer gram, bukan float atau
centi-kg. Tara per satuan Numeric(9,4) belum disertakan. Bila diperlukan nanti,
unit 0.0001kg harus field terpisah yang direview, bukan dipotong menjadi gram.

bridge_net_g, tare_total_g dan goods_net_g menyalin masing-masing hasil resmi.
Jangan menghitung ulang hasil dari kolom yang sudah dibulatkan: netto10.000kg
dan potongan asli0.0125kg menyimpan tuple10000/13/9988gram. Bukan9987 dan bukan
toleransi umum. Writer TF tetap pemilik formula, kapasitas, pembulatan dan sumber
tara. Modul tidak menggantikan logic.hitung atau memproduksi angka turunan.
Sumber publik TF120: models.py blob e013c62813069a6e202ffdebdca594b0bb5a4b8b
L79–80,468–498; logic.py blob e5b519fe5f91580ede557f2590c4593b841494aa
L435,442–540. Pembacaan source public ini tidak memakai materi held.

Open belum punya hasil akhir. Provisional dapat memuat raw second yang tersimpan
dengan result=null bila tara belum sah; unknown bukan nol. Final wajib result resmi
dan calculation_ref snapshot lokal. reference/difference=null berarti belum ada
acuan, bukan acuan nol. Waktu observasi historis nullable tidak direka dari waktu
publikasi. Tidak ada QC, harga, keputusan pemeriksaan/stock/receipt PF dalam DTO.

Koreksi sesudah final wajib alasan dan menghasilkan CorrectionCandidate; tidak
otomatis menyetujui ulang penerimaan, melepas tautan atau mengubah stok.
PF memiliki keputusan apakah kandidat dipakai atau menunggu review bisnis bila
hasil sebelumnya sudah approved. Tidak memanggil balik_verifikasi otomatis.
Bacaan lama immutable; final/reopen dan izin tetap dijaga writer existing.
Fakta/Replay/Advance bukan ACK transport, receipt penerimaan atau verifikasi.

## Mode dan rollback
Tidak ada menu, label, field atau urutan operator yang diubah.
Mandiri memakai perhitungan/tara lokal sah tanpa peer. Terintegrasi tidak menjadikan
HTTP syarat simpan raw. Roadmap Pengiriman: first independen dari perintah, open fact
untuk picker, link hanya lokal PF; raw second commit sebelum meminta rincian normatif
dan tara, kemudian TF menyimpan hasil resmi dan menerbitkan fakta final. Outage
pending/retry, bukan raw-only disebut final atau diam-diam Mandiri. Ini acceptance
tahap berikut, bukan implementasi Shipping pada irisan ini.

Sebelum ON, outbox/receipt lokal wajib atomik bersama mutasi resmi dan tidak ada IO
peer saat lock terbuka. In-memory journal test bukan bukti durable/restart/SQL.
Tidak double-write atau fallback setelah commit ambigu. Writer hasil tetap satu.

Jika rollout berhenti dengan tiket terbuka, tiket tetap ditemukan dan dilanjutkan
melalui ownership yang terekam dengan ID sama, atau tampak tertahan/pemulihan.
Jangan hapus/menerbitkan pengganti. Sebelum aktivasi wajib image compatibility floor
yang bisa read/retry/menyelesaikan row baru, maksimal satu finalisasi/efek stok.
#118 bukan floor Shipping yang sesuai. Bukti2/2 tanggal23Des hanya exactPF194/TF119,
bukan runtimePF195/TF120 atau protokolbaru. #120 web/settings dan #195 packaging
harus dipertahankan. Skema/receipt/audit tidak diturunkan saat rollback.
Saat ini tidak ada row baru karena modul tidak diimpor host.

## Bukti dan pekerjaan yang belum dilakukan
Rust offline:7tes,34vektor sintetis, typed round-trip/field asing/null wajib,
scope/replay/conflict/predecessor/stale/koreksi/Partai/presisi. Tidak mengulang
komponen lama. Tidak ada DB, token, akun live, jaringan peer atau sesi A/B.
Belum diuji: operator/browser/HTTP/auth/admission/pair/stock/PostgreSQL/restart/
mixed-version/image/rollback runtime. Tidak mengklaim domain test sebagai bukti
entry point operator. Protokol dan flag lama tetap OFF.

Struktur tiga lapis tidak diisi pura-pura: saat ini hanya business, tanpa
presentation/persistence palsu. Wiring ke Laravel Rust existing menunggu scope
sah. Dampak website belum ada karena belum dirilis atau mengubah fitur pengguna.

## Review revision 2 — batas kompatibilitas decoder
Timestamp positif dibatasi i64 (maksimum9223372036854775807) pada schema dan Rust.
Token paling banyak160 karakter Unicode, bukan160 byte; whitespace tepi dan
karakter kontrol ditolak. Semua angka integer wajib token JSON tanpa titik atau
eksponen. JSON Schema menguji nilai matematis, sehingga 1.0 dapat lolos bentuk;
decoder typed raw harus menolak bentuk tersebut, jangan normalize/reencode dahulu.

event_id unik dalam issuer_instance, kunci receipt (issuer_instance,event_id),
bukan (company,ticket,event). Reuse pada feed/scope lain conflict tanpa memindahkan
tiket. Koreksi baru dengan alasan wajib aktor Human/Service bersubjek eksplisit;
LegacyUnknown hanya untuk export historis/observasi lama, bukan pengganti petugas
yang mengoreksi. Replay receipt lama yang benar-benar identik boleh dibaca tanpa
mengarang aktor; otorisasi akses receipt tetap tugas adapter yang belum ada.
Ini bukan pemberian izin layanan/manusia untuk melakukan koreksi.

34vektor awal tetap byte-identik. Hanya10vektor batas baru dan2token leksikal baru
diuji pada review ini, termasuk tidak mengganti LegacyUnknown pada receipt lama.

Kelas karakter token eksplisit: kontrolU+0000–001F/007F–009F dilarang di seluruh
teks; whitespace tepi U+0020/00A0/1680/2000–200A/2028/2029/202F/205F/3000
dilarang. U+FEFF bukan whitespace tepi kontrak ini. Rust dan regex schema memakai
set yang sama, bukan definisi implisit\s/trim lintas runtime. Tambahan3vektor
Unicode melengkapi13vektor r2;2token leksikal terpisah.

## Review revision 3 — strict actor dan riwayat final
LegacyUnknown memakai empty struct variant agar field asing tetap ditolak oleh
decoder, termasuk aktor pada observasi. BentukJSON tetap kind=legacy_unknown.
Satu feed yang pernah final tetap jalur koreksi saat reopen provisional dan
finalisasi ulang: alasan dan aktor koreksi baru tetap wajib, klasifikasi tetap
CorrectionCandidate. Final pada feed/tiket lain tidak memengaruhi keputusan ini.
Journal otoritatif harus mempertahankan bukti final sebelumnya; jangan memotong
riwayat lalu memperlakukan pengganti sebagai final pertama. Tidak ada perubahan
status bisnis/approval PF atau penerbitan ulang tiket dari aturan ini.

## Review revision 4 — object-only pada byte JSON asli
Setiap contractobject dan Actor hanya menerima map/object, bukan representasi
array posisi Serde. Helper deserialize privat menerima MapAccess langsung, tanpa
buffering ke Value atau serialize-normalize. Array observations dan selectedIDs
yang memang bagian schema tetap array. Kunci ganda dan field asing tetap ditolak
sebelum normalisasi; token integer mentah, nullable wajib dan hasil resmi utuh.
Tidak ada endpoint atau perintah baru.

Enum family/mode/stage/observationrole wajib string literal canonical. Bentuk map
eksternal seperti family={incoming:null} ditolak, bukan dinormalisasi menjadi
string. Seluruh sembilan literal variant diuji round-trip, tanpa perubahan wire.
