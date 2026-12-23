# Pengaturan Operasional
Presentation-only React migration for /pengaturan/sebab-berhenti and /pengaturan/mutu.
The canonical Native GET handlers own authorization and settings reads. Existing POST handlers own all validation, audit and commits. This slice adds no stock writer, API credential or cross-app call.
The versioned view contract describes server-rendered read data; it is not a claim that the backend has migrated to Rust or that a new REST protocol is live.
Native HTML is rendered first and remains with no JavaScript, the flag off, invalid data or an edited/focused form. The React module does not submit or retry forms.
Build with physical dependencies pinned by package-lock.json (not an external node_modules symlink). Run npm ci --ignore-scripts --no-audit --no-fund followed by npm run build in an approved build environment.
PADIFLOW_OPERASIONAL_REACT defaults OFF until the application, tenant, rollback and image release gates pass.
