import {defineConfig} from "vite";
export default defineConfig({define:{"process.env.NODE_ENV":JSON.stringify("production")},build:{lib:{entry:"src/main.tsx",formats:["es"],fileName:()=>"riwayat-nav.js"},outDir:"dist",emptyOutDir:true,minify:true},esbuild:{jsx:"automatic"}});
