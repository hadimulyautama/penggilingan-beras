# React navigation migration component

Independent React + TypeScript/Vite build package. Migrates existing Riwayat tab/type controls while preserving server-selected labels, links, disabled states, existing CSS and server permission guards. No client permission decisions and no new application URL.

Enable PADIFLOW_RIWAYAT_REACT=1 after npm ci --ignore-scripts --no-audit --no-fund and npm run build. The owned native loader adds the module to the existing navigation template at runtime; no vendored template edits. Flag off or JavaScript unavailable retains canonical native controls.

This is an incremental React component, not a full standalone React SPA or migrated history data page. Router/query/form layers remain subsequent slices when those responsibilities move. No extra framework or business backend is introduced.

## QC Sosoh read view

`src/qc-sosoh.tsx` renders typed result/session/sample table seeds, with the same CSS and write-button selectors. It does not own the editor or issue writes. `PADIFLOW_QC_SOSOH_REACT=0` retains Native HTML. QC loading does not enable the legacy navigation/Jeda components unless their existing bootstrap flag is enabled. See the view-v1 contract and migration note.
