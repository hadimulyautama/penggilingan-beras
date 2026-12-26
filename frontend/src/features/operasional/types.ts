export interface OperasionalView {
 contract: 1;
 mode: "sebab-berhenti" | "mutu";
 csrf: string;
 proses: [string,string][];
 sebab: Record<string,string[]>;
 target: string;
 mutu: boolean;
}
export function isView(value:unknown):value is OperasionalView {
 if(!value||typeof value!=="object")return false;
 const allowed=["contract","mode","csrf","proses","sebab","target","mutu"];
 if(Object.keys(value).some(k=>!allowed.includes(k)))return false;
 const v=value as Partial<OperasionalView>;
 return v.contract===1&&(v.mode==="sebab-berhenti"||v.mode==="mutu")&&
 typeof v.csrf==="string"&&v.csrf.length>0&&typeof v.target==="string"&&typeof v.mutu==="boolean"&&
 Array.isArray(v.proses)&&v.proses.every(p=>Array.isArray(p)&&p.length===2&&p.every(x=>typeof x==="string"))&&
 !!v.sebab&&typeof v.sebab==="object"&&!Array.isArray(v.sebab)&&Object.values(v.sebab).every(xs=>Array.isArray(xs)&&xs.every(x=>typeof x==="string"));
}
