import fs from "node:fs";
const names=["react","react-dom","scheduler"];
fs.writeFileSync("dist/THIRD-PARTY-LICENSES.txt",names.map(n=>n+"\n"+fs.readFileSync("node_modules/"+n+"/LICENSE","utf8")).join("\n\n"));
