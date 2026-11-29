(function(){
 function mulai(){
  const root=document.querySelector("[data-pengeringan-report-native]");if(!root||root.dataset.drPdfReady)return;root.dataset.drPdfReady="1";
  const pending=new AbortController();
  const observer=new MutationObserver(()=>{if(!root.isConnected){pending.abort();observer.disconnect();}});observer.observe(document.body,{childList:true,subtree:true});
  const pdfUrl = root.dataset.pdf;
  const fileName = "laporan-pengeringan-"+root.dataset.kode+".pdf";
  const shareButton = root.querySelector("#bagikan-pdf");
  const status = root.querySelector("#status-bagikan");
  let pdfFile = null;

  fetch(pdfUrl, { credentials: "same-origin", signal:pending.signal })
    .then(response => {
      if (!response.ok) throw new Error("PDF tidak dapat dimuat.");
      return response.blob();
    })
    .then(blob => {
      if(!root.isConnected)return;
      pdfFile = new File([blob], fileName, { type: "application/pdf" });
      shareButton.disabled = false;
      status.textContent = "PDF siap dibagikan atau diunduh.";
    })
    .catch(() => {
      if(!root.isConnected)return;
      shareButton.disabled = false;
      status.textContent = "PDF belum berhasil dimuat. Coba muat ulang halaman. Tombol Bagikan tetap dapat menyalin tautan laporan.";
    });

  shareButton.addEventListener("click", async () => {
    const absoluteUrl = new URL(pdfUrl, window.location.href).href;
    try {
      if (pdfFile && navigator.share && navigator.canShare &&
          navigator.canShare({ files: [pdfFile] })) {
        await navigator.share({ files: [pdfFile], title: "Laporan pengeringan "+root.dataset.kode });
        status.textContent = "PDF dibagikan.";
        return;
      }
      if (navigator.share) {
        await navigator.share({ title: "Laporan pengeringan "+root.dataset.kode, url: absoluteUrl });
        status.textContent = "Tautan laporan dibagikan. Penerima perlu masuk ke aplikasi untuk membukanya.";
        return;
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(absoluteUrl);
        status.textContent = "Tautan laporan disalin. Buka di perangkat yang sudah masuk ke aplikasi.";
        return;
      }
      window.prompt("Salin tautan laporan ini:", absoluteUrl);
    } catch (error) {
      if (error.name !== "AbortError") {
        status.textContent = "Gagal membagikan PDF. Gunakan tombol Unduh PDF.";
      }
    }
  });
 }
 window.PadiLaporanPengeringan={versi:1,mulai};
 if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",mulai,{once:true});else mulai();
})();
