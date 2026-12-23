/** View-only contract mapped from #193 app/web/fasilitas.py.
 * IDs, permissions, validation, operation receipts and writes remain server-owned.
 * Decimal display values are strings: no browser rounding or numeric coercion.
 */
export interface Jenis {id:number; nama:string; kode:string; aktif:boolean; versi:number}
export interface Gudang {id:number; nama_gudang:string; aktif:boolean}
export interface Lini {id:number; nama:string; kode:string; aktif:boolean; versi:number;
  warehouse_id:number; jenis_proses_id:number; dryer_id:number|null}
export interface Dryer {id:number; nama:string; warehouse_id:number; kapasitas_kg:string;
  target_kadar_air:string|null; status:string}
/** Set by the failed canonical handler, never inferred from request body fields. */
export type AsalIsian =
  | {formulir:"jenis"|"lini"; id:number|null}
  | {formulir:"dryer-edit"; id:number}
  | {formulir:"dryer-tambah"; id:null};
export interface FasilitasView {
  mode:"mesin"|"jenis";
  jenis:readonly Jenis[]; gudang:readonly Gudang[]; lini:readonly Lini[]; dryer:readonly Dryer[];
  penjalan:readonly string[];
  detail:Lini|null; pengering:Dryer|null;
  target_global:string; tungku:Readonly<Record<string,string>>;
  csrf:string;
  /** Issued by the existing host per intended form; never generated in render. */
  operasi:{tambahDryer:string; editDryer:string};
  isian:Readonly<Record<string,string>>;
  asal_isian:AsalIsian|null;
  err:string; pesan:string; tersimpan:boolean;
}
