# Fasilitas, mesin dan jenis proses

React/TypeScript presentation for the existing Facilities routes. Native handlers retain authorization, validation, transactions, stock and audit ownership. No new writer or process rules are introduced.

Build with the pinned package lock: npm ci --ignore-scripts --no-audit --no-fund, then npm run build. The official Dockerfile packages the JavaScript and third-party licenses and verifies their hashes.

The existing Native section and delegated dirty guard remain mounted. Ordered guard readiness precedes React replacement. Dirty or pending forms retain Native DOM. Server handlers identify the draft form and target, whitelist its fields and keep operation receipts in the canonical writer. Each new DOM intent obtains one operation ID; React adopts that ID and status requests use the ID captured in the submitted FormData. There is no automatic POST replay.

PADIFLOW_FASILITAS_REACT=0 keeps the Native presentation. With JavaScript unavailable the same Native forms remain usable. The new image enables the React presentation by default. Cross-application protocol flags are unchanged.

The targeted application regression is tests/pg/test_fasilitas_react.py. It requires an explicitly allocated isolated PostgreSQL QA fixture, UJI_BROWSER_FASILITAS=1 and BUKTI_FASILITAS. It must never run on production or an unallocated database. Each test is independently selectable so unchanged passing evidence can be reused.
