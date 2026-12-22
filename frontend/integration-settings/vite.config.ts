import {defineConfig} from "vite";
export default defineConfig({define:{"process.env.NODE_ENV":JSON.stringify("production")},build:{lib:{entry:"src/main.tsx",formats:["es"],fileName:()=>"integration-settings.js"},outDir:"dist",emptyOutDir:true,minify:true}});
