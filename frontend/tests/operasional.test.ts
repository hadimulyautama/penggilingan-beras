import assert from "node:assert/strict";
import {test} from "node:test";
import {isView} from "../src/features/operasional/types.ts";
const valid={contract:1,mode:"mutu",csrf:"synthetic-only",proses:[["giling","Giling"]],sebab:{giling:["Perawatan"]},target:"14.0",mutu:true};
const cases:[string,unknown,boolean][]=[
 ["mutu",valid,true],["reasons",{...valid,mode:"sebab-berhenti"},true],
 ["version",{...valid,contract:2},false],["empty-csrf",{...valid,csrf:""},false],
 ["other-page",{...valid,mode:"akun"},false],["numeric-target",{...valid,target:14},false],
 ["string-switch",{...valid,mutu:"1"},false],["incomplete-process",{...valid,proses:[["giling"]]},false],
 ["invalid-reason",{...valid,sebab:{giling:[1]}},false],
 ["absent-csrf",(({csrf,...rest})=>rest)(valid),false],["null",null,false],["array",[],false],
 ["extra-property",{...valid,role:"admin"},false],
];
for(const [name,value,expected]of cases)test("view contract "+name,()=>assert.equal(isView(value),expected));
