import type {AsalIsian,FasilitasView} from "./types.js";
const KOSONG:Readonly<Record<string,string>> = Object.freeze({});

/** Select one server-owned form draft. A shared field name is not provenance.
 * Inconsistent/missing source or target identity never transfers values or retry
 * tokens to another form. This is presentation selection, not authorization.
 */
export function isianUntuk(v:FasilitasView,formulir:AsalIsian["formulir"],id:number|null):Readonly<Record<string,string>> {
  const asal=v.asal_isian;
  if (!asal || asal.formulir !== formulir || asal.id !== id) return KOSONG;
  const f=v.isian;
  if (formulir === "jenis" || formulir === "lini") {
    if (f.objek !== formulir || (f.id ?? "") !== (id === null ? "" : String(id))) return KOSONG;
  } else {
    if (f.objek) return KOSONG;
    if (formulir === "dryer-edit" && f.dryer_id !== String(id)) return KOSONG;
    if (formulir === "dryer-tambah" && f.dryer_id) return KOSONG;
  }
  return f;
}
