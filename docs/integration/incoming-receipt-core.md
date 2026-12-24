# Incoming receipt business component (inactive)

PadiFlow base: #195, commit
`11f2e7ae196d80a75b77b38139f8d61b4ea34df3`.

This component is not registered in the Laravel Rust host. It has no endpoint,
HTTP client, authorization provider, credential, migration, repository, UI or
stock writer. Existing application behavior and fallback are unchanged.

## Shared physical contract

TeraFlow owns physical observations, tare and stored derived results. The
consumer reuses the exact types and validation rules of
`hmu.flow.physical.v1-draft.1`, review R4:

- Public TeraFlow commit:
  `8d43f02c66af1dff2b6fb8b0410cbdae309b0878`.
- Tree: `eca3e3f9cb6072153ee5aa77790a73bb5d7aa4f5`.
- TeraFlow base: #120. The public R4 parent is
  `ba744c4e1f2e907b1328b5312cce0af75b311887`.
- Eighteen shared domain/contract files are byte-identical; the crate location
  maps from backend/modules/physical-facts to backend/contracts/physical-facts.
- Schema SHA256:
  `2cc322a43a94500659c3f7dfad392047a2a963f2260f9d20377a7ae6c2a2860c`.

There is no parallel PadiFlow wire schema. Incoming bytes are passed directly
to the shared strict decoder. Contract records must be objects and enum fields
must be strings. Positional arrays, enum maps, duplicate fields and noninteger
number tokens cannot become otherwise identical replay receipts.

The complete snapshot is preserved. Independently rounded stored results
10000g bridge net, 13g tare and 9988g goods are valid. Do not recalculate goods
by subtracting already rounded tare. Missing data is not zero. A raw second
reading without a valid derived result remains provisional.

## Trusted host and own-history boundary

HostContext is an input describing a future admitted host's decisions. This
module does not authenticate, issue permissions or establish a grant. The host
must prove local company, pair, source issuer/company/room/ticket, actor and
effective access from authoritative state, never from a request body.

The own intake must belong to that exact local-company/pair/source binding.
A receipt string alone cannot establish the relation. Eligibility comes from
the canonical PadiFlow receiving rules, not physical stage or a peer approval.

EventClaim represents an authoritative own index lookup by
(issuer_instance, event_id) across tickets and rooms. Unavailable is distinct
from Absent. The own ticket journal must match accepted immutable receipts.
Do not synthesize missing history from a network payload or fuzzy identifiers.

Physical and receiving versions are opaque. Sequence/predecessor describes
the ordered source chain. Do not interpret a digest as a numeric revision.

## Receipt rules

A new valid fact prepares one immutable receipt and advances current. Exact
retry returns the original receipt and current separately; a historical replay
never rewinds current. Changed content under an event ID, reused version,
stale sequence or missing predecessor is rejected or held without success.

Scope, current access and actor revocation are checked before replay too.
Every own receipt retains its binding when restored. Human and service actors
are distinct. LegacyUnknown can preserve exact authoritative history, but it
cannot execute a new receiver action or a new physical correction.

The in-memory commit model fences expected generation and current and checks
event/version uniqueness again before append, including converged histories.
It is not proof of durable transactions or cross-process concurrency. The
future canonical own UOW must atomically enforce the global event index,
append receipt/audit, update current and retain receiving review state.
It must not introduce a second stock writer.

## Receiving projection and reopening

Use project_with_history for the new consumer. A Known view carries the full
source key and must match the own current stage/version. Opaque version and
stage equality alone are insufficient across tickets, issuers or companies.

source_version on a recorded intake is the version accepted by an OWN
receiving decision, not the latest transport receipt. review_pending is own
outstanding business state. If a ticket has ever been final, a changed source
version keeps review required through reopening, provisional state, outage,
restart and replay. A physical message cannot clear an existing pending flag.

Only an authorized own receiving decision may accept the relevant version and
settle that flag. ReviewExistingReceipt delegates to the existing reconciler
and verifier; it does not impose a new manual operator step. Existing rules
decide when automatic verification or business inspection applies.

Recorded provisional receiving stays in Diterima. An unrecorded eligible
integrated ticket can appear in Menunggu. Physical final is not acceptance.
Standalone unlinked/manual receiving skips peer reads and ignores stale peer
cache. Unavailable must not become Standalone, Missing or an empty queue.

## Rollout and integration requirements

The component does not activate anything. Before runtime integration, the
admitted host/repository must provide real scope, complete own journals and
atomic persistence. Operator UI, pair delivery, interruption/restart,
mixed-version and rollback require their own authorized validation.

Open tickets and linked receiving must keep their original IDs when a rollout
stops. Use the proven original path or an explicit recovery state; do not
delete or replace a ticket, silently switch ownership, or finalize/post twice.

Discovery and automatic list invalidation are outside this per-ticket core.
Polling a known ticket cannot discover a new ticket ID. A future authorized
scoped source and background update mechanism must preserve filters, drafts,
focus, scroll and receiving identity while keeping outage visible.

The isolated component can be checked with:
`cargo test --offline --locked --manifest-path backend/modules/incoming-receipt-core/Cargo.toml`.
Such unit tests do not prove host authorization, PostgreSQL, operator UI or an
application release.
