// Satu paket, satu berkas keluaran per layar. Tiap layar dimuat sendiri oleh
// halaman server, jadi bundelnya tidak saling berbagi potongan.
import {rm} from "node:fs/promises";
import {build} from "vite";

const layar = {
  "fasilitas": "fasilitas-react.js",
  "integration-settings": "integration-settings.js",
  "operasional": "operasional-react.js",
  "riwayat-nav": "riwayat-nav.js",
};
await rm("dist", {recursive: true, force: true});
for (const [masuk, keluar] of Object.entries(layar)) {
  await build({
    configFile: false,
    define: {"process.env.NODE_ENV": JSON.stringify("production")},
    build: {
      lib: {entry: `src/app/${masuk}.tsx`, formats: ["es"], fileName: () => keluar},
      outDir: "dist", emptyOutDir: false, minify: true,
    },
  });
}
