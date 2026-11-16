# gyldan-python design

Status: 16 November 2026. Reconciled with the current
[requirements](REQUIREMENTS.md). This is a documentation design, not evidence
that the Gyldan implementation or its platform tests have run. Interface
spellings marked proposed in the requirements remain proposals.

## Responsibility and scope

The `gyldan-python` distribution has one import root, `gyldan`. Its native
module implements gyldan-core-py's abstract classes using gyldan-core and the
public factories of gyldan-memory and gyldan-shared. Its object layer provides
YIDL-generated classes, transactions, queries and ordinary folder concepts.
It owns Python conversion, object identity, caches and binding lifetimes; it
owns no database model, file layout, journal codec, recovery algorithm or lock.

This reconciliation changes only this `DESIGN.md`. Requirements, production
code, tests, dependencies and other repositories are reference-only. Future
implementation is bounded by PY-2: no access beneath the public core, memory
and shared interfaces. Follow the [workspace brief](../../dev-docs/DESIGN_BRIEF.md),
[dependency contracts](../../dev-docs/DEPENDENCY_CONTRACTS.md) and
[C++ coding standards](../../dev-docs/CPP_CODING_STANDARDS.md).

Production dependencies are gyldan-core-py, gyldan-core, gyldan-memory,
gyldan-shared, pybind11 and the released `yidl` package. Tests additionally use
pytest and gyldan-test-py. Python requires 3.12 or later. The object layer
uses core-py's public interface and runs unchanged over either provider; it
must not import `_native` to implement model operations.

PY-100 is a strict boundary: neither layer constructs, encodes or decodes
journal records. The native databases consume core's taut-generated record
schema and deterministic CBOR, stream encoding version and exact bigint
encoding. Those facts do not create a Python codec or schema dependency.

## Package and native boundary

The proposed internal split keeps native imports separate from pure object
use. These module boundaries are implementation choices, not new public APIs.

| Component | Responsibility |
| --- | --- |
| `gyldan`, native adapter modules and `_native` | Public exports, core-py ABC implementations, memory/shared factories and pybind11 conversion. |
| Native conversion, error and lifetime helpers | Lossless values, local exception translation, session ownership and GIL boundaries. |
| `gyldan.objects` | ObjectHandle, per-handle classes/objects, descriptors, value caches and transaction participants. |
| Private generation modules and maintained `.yidl` resources | Definition capture, validation, canonical generator facts, reusable generated factories and handle bindings. |
| `gyldan.query` | Query and term construction, eager validation and condition-tree forwarding. |
| `gyldan.folders` | Ordinary concepts and relationship operations through core-py. |
| `gyldan.migrations` | Deferred module; no migration behavior is claimed in the first build. |

Implement the actual core-py names and forms: `StorageIf`, `Handle`,
`ConceptInstance`, `ConceptBuilder`, `HandleEnum`, `AllKeysEnum`, `PropertyValue`,
`PropertyKey`, `Version` and `LayerChange`. The native adapter must not define
parallel Python value/error types or silently rename the public ABCs.

Every baseline call follows the table in
[core-py's requirements](../../gyldan-core-py/dev-docs/REQUIREMENTS.md#interface).
The following are the important bounds and differences at this layer.

| Python operation | Public native meaning |
| --- | --- |
| `NativeStorage()` | `memory::Database::create`, retain that database value, then `open`; test source injection uses memory's public overload. |
| `create`, `open`, `databases` | Shared factory/list with the chosen name or selector, access mode and segment-size option. |
| `get_handle(name)` | `core::Storage::get_handle`; the first root request names the sole root under CORE-24. Repeated requests return the same Python root facade; another name is refused. Creation does not preselect `main`. |
| Native identity, concept and name getters | Core-py's documented lookup or bound identity. `get_id` returns the handle label; UUIDs in `Version` and `LayerChange` remain UUID text. |
| Single-value get | Core `reading`, then PYC-14: definition and value from one state; required missing is refused even with a default. |
| Keyed get, set, remove and store properties | The corresponding core call with the same key. `None` selects the single slot; a missing keyed entry is not supplied by a default. |
| `define_property`, `use_property` | The documented create/set/remove or validation/attachment sequence in PYC-3. No assumed native `define_property(spec)` or savepoint API replaces that mapping. |
| Builder `build` | One core create-with-initial-values call, preserving supplied value order and CORE-91's all-or-nothing refusal. |
| Transactions | Core begin/commit/rollback; handle-local numbering and provider writer ownership. |
| Versions and history | `get_version` returns the full `Version`; `at`/`record_at` accept that vector or an own-layer number; `last_change_number` returns `LayerChange`. `iterator` visits the handle and descendants depth first; `iterator_for` follows core's history contract. |
| Children, merge and handle close | Core calls; merge from a root/fixed/closed child or into a closed parent is refused, including the active-transaction restrictions of CORE-107. A closed handle still reads while its storage is usable. |
| Query and concept listing | Core `find`/`instances_of` with the typed `Condition`; consume result identity, captured query view and separately stamped class metadata without follow-up identification/schema reads, under PYC-42. |
| Outcome lookup | `Storage::transaction_outcome(handle_uuid, transaction_uuid)` with status and optional local change number unchanged. |

Argument validation and the fixed number of prerequisite reads are the only
additional native work allowed by PY-3. An unbounded scalar-write loop is not
a fixed few calls. In particular, the builder already has its one-call native
route; there is no reason to add another provider API for it.

`define_property` validates the name, type, exact boolean `required` and
default before writing. Revision preserves the definition's UUID, removes
the old default before changing type, and omits the new default when absent.
`use_property` validates the existing definition's concept and mandatory
fields before attaching it under its own name. Both operate in the caller's
transaction. Builder reuse or a setter after build is refused; a rejected
build leaves no part of its instance in the transaction.

## Values, keys and errors

The conversion boundary preserves PYC-20's concrete Python forms. `NUMBER`
accepts an integer fitting signed 64 bits or a float, never a boolean;
`BIGINT` accepts an arbitrary integer, never a boolean. PY-61 settles explicit
`NUMBER` overflow: raise `NotAcceptable` with a reason naming `bigint`, without
truncation or silently changing the type. Null and null reference remain
distinct `PropertyValue` alternatives. `UNKNOWN` is a property declaration,
never a stored value tag; the object layer selects a concrete tag under PY-93.

Preserve native float bits, including signed zero and NaN payloads; do not
introduce NaN normalization. Equality used to detect edits follows core's
stored type/content equality, not Python's mixed numeric equality. Query
numeric comparison is the separate exact value comparison of QRY-10 of
gyldan-query (was CORE-43).
Bigint conversion uses public integer/interchange operations, never a float
or a narrowing machine integer and never CPython's private integer layout.

Keys are `None`, arbitrary `int`, `str`, `bool` or `float`. Position and
integer are the same kind; position 2 and integer key 2 name one entry.
Dispatch boolean before integer. Integer, real, boolean and text keys remain
distinct even when Python equates their contents. Float keys normalize -0 to
0 and refuse NaN. Preserve core order: no key, booleans, integers, floats,
then text. The boundary uses kind-aware values internally rather than a
Python dict that would collapse `1`, `1.0` and `True`. Object map attributes
have the separate homogeneous-key rule described below.

Built-in identities are the fixed UUID text constants from core-py; no
`__concept__`/`__property__` aliases are introduced. A malformed instance UUID
or an unavailable change number raises `NotThere` (PY-60), not a generic
value error. A malformed mode, value wrapper or condition shape raises
`NotAcceptable` before model I/O. Invalid property-name input follows PYC-30.
Native instance equality/hash use the same instance through the same handle,
and native handles/instances have readable `repr` output.

Model text and filesystem paths are different boundaries. Python `str`
values must round-trip without loss. Native text can contain arbitrary bytes;
the Python form for native non-UTF-8 model text is not settled by these
requirements, and is recorded under unresolved boundaries below. Do not
resolve it by forbidding native values. Filesystem paths explicitly preserve
`os.fsencode` bytes under PY-59.

Use core-py's six classes: `NotThere`, `NotAcceptable`, `NotAllowed`,
`WriterBusy`, `CommitOutcomeUnknown` and `DatabaseRefused`. Preserve each
named reason. Translate OS failures to `OSError` with the supplied system
error number, allowing subclasses such as `PermissionError`; never turn them
into missing-database results. `DatabaseRefused` preserves shared's file and
journal-position context where supplied. No duplicate exception classes or
unapproved `NativeFailure` hierarchy is introduced.

Use a module-local translation boundary so unrelated extension registrations
do not lengthen the dispatch path (PY-7). Verify behavior and dispatch counts
under both import orders. Ordinary absence follows nonthrowing core paths on
both sides; it does not create an exception internally. Python exceptions
raised during argument conversion retain their identity.

Loading a handle opens and maps all existing segments in its selected working
set before returning a usable handle. The same translation boundary applies
to that work and when a later read first reaches a segment added by another
session or process: provider opening/mapping may allocate and throw, and its
ordinary I/O exception propagates through storage to the pybind11 boundary as
`OSError` under PY-18. Preserve the system cause, operation and file diagnostics
supplied by the provider. A named damaged, missing or replaced-state refusal
keeps its distinct classification; it is not relabelled as transient I/O.
Generated YIDL accessors propagate the resulting Python exception unchanged.
Translate exceptions from lazy iterator advancement and metadata/property
access too, not just the initial query call. Failure is never successful
exhaustion, an empty query, zero or `None`. This adds no wrapper error/result
type and no promise that cold access cannot fail. A read/first-map failure
alone does not make the session stale under PY-107; transaction cleanup follows
the existing operation's rules. A segment already mapped after restart may
still need provider first-use checksum verification. Its I/O errors and named
damage refusals follow the same distinct translation paths. The warm access
cost applies only after mapping and required validation have completed;
physical mapping alone is insufficient. This does not require a blanket
checksum scan at handle open.
The scope is that selected handle's working set, with ancestor mapping policy
left separate. Unrelated handles are not opened by this operation. Attaching
a later segment does not change the identity or state of an already captured
snapshot.

## Opening, paths and session lifetime

Folder factories pass a path to shared and never inspect files themselves.
The root-handle journal stem is the database's symbolic name. With no selector,
exactly one logical database opens; zero or several is a named refusal. The
proposed `name`, `root_journal` and `database_id` selectors are mutually
exclusive and retain explicit kinds. Listing preserves UUIDs, symbolic fields
and provider diagnostics, including unavailable fields for damaged sets.
Creation passes the name; related filenames come from the catalogue.
Header UUID relationships determine membership, not shared prefixes.

Every folder open, including an explicit selector, invokes shared's scan of
all files for the header catalogue and file UUID-to-handle/unit inventory.
This is not journal replay or a body audit, and opening cost may grow with
directory size. Child journals and segments are not additional selectable
databases. Duplicate roots claiming a database remain a conflict.

Resolve relative paths against the working directory when supplied and keep
that absolute opening recipe for `folder()` and reopen. Reject empty text
paths as an OS error without creating anything; an empty `Path` already means
the working directory. Preserve non-UTF-8 path bytes, and include their usable
path representation in errors without raising a decoding error. Segment size
is forwarded wherever segments may be made; shared/memory validate it.
A read-only open creates no segment and ignores a supplied segment size.

Opening reports `AS_FOUND`, `BROUGHT_UP_TO_DATE`, `REBUILT` or `AS_PUBLISHED`
for the root unit and, when used, for child units. Memory reports `AS_FOUND`.
`AS_PUBLISHED` applies to available state opened read-only or without writer
ownership. During rebuild, normal reads, new handles and transactions needing
the affected current state are unavailable until the final handle-local
change is known and complete state is published. Forward `DatabaseRefused`
with proposed reason `rebuilding`; never expose a usable partial candidate.
Read-only checks take no locks, and healthy writable opens exclude rebuild.
Already captured complete reads may finish; retained stale views stay readable
as their captured state. A fresh open may refuse and be retried later.

A proposed session owner tracks usable, explicitly closed and permanently
stale states separately. Native values retained across a GIL release own
their backing state. Validate session state after conversion too: a Python
conversion callback may close the storage (PY-51). Never use a released handle.
Explicit close releases all descendants and fixed handles, abandons open
transactions through the provider and is idempotent. Memory keeps its database
value for reopening; shared uses the original path/selection/access recipe.
Reopen returns access to committed state with new handles; old handles stay
refused and the root keeps its name. Generated objects reject reads and
assignments after explicit close (PY-95).

Fork detection and disposal belong to memory/shared. The wrapper adds no PID
check, fork callback or separate rollback/close in the child. Forward both
providers' `forked` refusals as the same `NotAllowed` reason. Every inherited
database operation and reopen refuses; dropping inherited objects writes
nothing and releases no parent lock. Fresh child storage is independent.

For calls that may wait, validate Python inputs while holding the GIL, pin
owning native values, release the GIL around the wait, and reacquire it before
using Python objects or translating results. Safe ownership and cache
synchronization are required even while the GIL is released. This does not
settle the allowed concurrent-call policy in open decision 8. Multiple
storages, including several over one database in one process, retain provider
coordination and observe each other's commits.

## Commit failure and outcome lookup

After commit I/O failure or unknown outcome, keep existing native and Python
objects readable and permanently stale. Retain local creations, values and
removals over the captured provider base, including previously unread
properties, definitions, collections and references. A warmed Python cache
alone is insufficient. Read ownership must survive recovery and reuse of
storage in a fresh session; retained values do not establish a committed result.

Writer cleanup releases writable capabilities without discarding the retained
read state or preventing fresh recovery. Mutation, new or completed
transactions, new handles/fixed views and failed-instance reopen refuse with
`NotAllowed`, proposed reason `stale_after_io_failure`. Explicit close remains
separate. A fresh storage at the same location never rebinds or restores
writability to old objects, including after an outcome answer. Ordinary read
I/O failure alone does not invoke this transition.

`CommitOutcomeUnknown` carries handle UUID and transaction UUID. After a fresh
open at the original database location, lookup returns `committed`,
`not_committed` or `unknown`, with an optional local change number only when
committed and numbered. An unnumbered lifecycle commit has no number. A
successful no-change API transaction is a journal rollback and therefore has
outcome `not_committed`. Partial, damaged, unavailable or still-live evidence
cannot be treated as non-commit; ordinary I/O errors retain their reporting.
A copied directory with matching UUIDs is not the original runtime location.

Lookup performs no retry or rollback. A retry uses a fresh transaction UUID;
a candidate local number is reusable only after proven non-commit and when no
intervening numbered change on that handle consumed it. Unnumbered operations
do not consume that number. Reopening alone need not resolve uncertainty.

## Versions, lineage and object identity

Use full `Version` pairs for view equality and cache validity, not only the
local change counter: an overlay's ancestor can advance independently.
`LayerChange` names its owning layer. Never compare unrelated handles' local
numbers. Do not invent ancestor-first history order or global query order;
core's open decisions govern those points.

Direct-parent metadata is a separate UUID list, empty at a root and containing
one parent for a first-build child. Parents are in the same logical database
and cycles are illegal; the root may use the database UUID. Multiple-parent
handle input is unsupported, never truncated. Existing single-parent APIs
remain; this deferral has no effect on concept multiple inheritance.

An ObjectHandle owns a canonical object registry and its handle-bound classes.
Lookup, query and reference access return the same object for an instance in
that ObjectHandle until its concept definition changes (PY-79). Data-only
commits keep the class and object. Historical handles and child handles own
different class bindings; their objects are not instances of another handle's
bound class. Whether repeated `at(n)` calls share one ObjectHandle remains
open decision 2. Database membership checks must distinguish runtime instances,
including copied folders with equal stored UUIDs; the core-py call and identity
representation remain deferred.

## Generated classes and caches

Use maintained YIDL templates through the released package's supported route,
as recorded in [YIDL feasibility](YIDL_FEASIBILITY.md). Python supplies typed
schema facts and binds generated results; it never joins source fragments to
make classes. The existing check establishes the route, not a complete Gyldan
accessor implementation. First exercise one accessor, then inheritance and a
collection over the public reference provider before widening the templates.

Core's native bootstrap already contains the built-in concept/property
instances and generator metadata (CORE-93). Generate their classes like any
others; Python does not install a parallel bootstrap transaction. Concepts,
property definitions, `properties` and `extends` are ordinary generated
objects/maps. Concept multiple inheritance becomes Python class inheritance,
including inherited attributes. Native validation still owns concept cycles
and conflicting property definitions.

Validate the complete class description before invoking YIDL: normalized
Python identifiers, keywords, double-underscore prefixes, duplicate attribute
names, reserved class/query names, shape/type agreement and visible concept
targets. Explicit Python names override model names while store operations
keep the original property names. Reserved query names such as `where` and
`first` are refused by PY-87; an invented query escape does not waive that rule.
Generated classes expose only concept properties publicly. Helpers such as
`current` and `instance_id` are module functions, so those property names are
valid (PY-91).

Keep generation separate from class binding and data caching:

- Canonical generator facts contain the names, Python names, shapes, types and
  target concepts required by PY-90, with properties in name order and
  inheritance represented consistently. Defaults and ordinary data are not
  source-generation keys. A reference target's own definition change does
  not regenerate the referring class.
- One storage reuses generated source/factories for an unchanged definition.
  Each ObjectHandle binds its own classes; a committed definition change
  selects a new class and objects from the next lookup, reusing generated
  source when the source-relevant facts did not change.
- A transaction keeps classes from its starting committed schema (PY-98).
  Pending definition edits produce no new class. A concept whose definition
  is not yet committed cannot be instantiated through object `create`
  (PY-86). This design does not harvest a pending query view to bypass that.
- Generation caches are scoped to the storage and do not themselves retain
  it or its database. Use nonowning/weak lifecycle links where needed; prove
  release with weak-reference tests. Kept generated artifacts record source
  hashes and tool versions and regenerate exactly (PY-94).

What happens to an object retained from before its definition changed remains
open decision 1. Generated-code persistence between processes remains open
decision 10; in-process reuse does not require a disk code cache.

For PY-26, a class declaration/decorator is a possible local API, not a chosen
signature. It writes or checks ordinary concept/property objects in the
caller's transaction, then binds through the same committed-definition route.
It must not create a second schema model or generate pending-definition classes.

## Attributes and transaction participants

A scalar attribute uses at most one store read, including a missing value's
default from the same state (PY-24). The future core-py reading operation maps
to core `reading`; an extra default lookup is not allowed. Object semantics
differ from low-level PYC-14: under PY-82 a missing attribute gives its default
or `None`; the alternative required-value policy remains open decision 6.
Assigning `None` removes a nonreference value and stores a null reference for
a reference. The cold reference-class case is a capability gap described below,
not permission to exceed the read bound.

Cache committed property values and absence under the object's full view
version. A repeat in an unchanged view reads no value again; a live version
change invalidates entries before returning an outdated value. Fixed views
retain valid cached values. Class metadata is not fetched again on each
attribute read. A version check is itself a public store read; it is not
exempt from PY-24's bound. The live-cache miss issue is recorded below.
The additional transaction-view support needed for complete PY-97 behavior is
explicitly deferred in the requirements; do not substitute a local scalar or
promise transaction-cache completion before that seam exists.

References resolve through the owner's ObjectHandle and its canonical registry,
including references inside collections and null references as `None`.
Assignment validates same-database membership and target concept/ancestry
before retaining the value. Cross-handle assignment within one database is
open decision 7; query operands and folder membership already require the
same handle. Reading a stored reference whose target no longer fits is open
decision 4. `current(obj)` is a stable, read-only committed-values facade:
it ignores pending edits, remains valid across commit/rollback, maps references
to their targets' corresponding facades and exposes immutable collections.
It is not a permanently frozen `at(n)` object and does not mutate the original.

Collections are one attribute loaded from one state. Outside a transaction
lists are tuples and maps are read-only mappings; inside they are editable
lists/dicts and in-place edits participate in the transaction. A list uses
integer positions and no length field. A map attribute converts every key
without loss to one declared key kind, preventing Python-equal mixed kinds
from naming separate entries of that attribute. The storage still supports
mixed key kinds. How the map declares its kind remains open decision 5; do
not invent a bootstrap property or choose a default kind here.

The existing key enumeration plus keyed reads can obtain a collection in one
captured fixed view, or the transaction's own view. PY-74 requires one state,
not a one-call collection bound. A bulk entries operation may be useful but
is not imposed as a prerequisite or added to the public API by this design.
The core-py key/removal/view additions remain explicitly deferred.

Setters require an ObjectHandle transaction and register touched values and
collection entries with their initial typed state. On flush, validate all
participants and write only the net changes, removing dropped entries.
Use core equality: replacing integer 5 by float 5.0 is a change. Keep ordering
where supplied, especially initial values to `create`. UNKNOWN single-valued
properties select concrete text/number/boolean tags, with wide integers as
BIGINT; defaults still agree with their property's type. A failed type check
leaves the transaction uncommitted.

A query flush writes pending edits into the existing backend transaction,
without committing. Retain the local overlay and track what is staged
separately, so later edits are still committed correctly and commit I/O failure
can retain all values. If an edit is returned to its initial value after an
earlier query flush, staging must restore the provider's transaction state;
final no-op detection must not leave the earlier flushed value behind.

One transaction may be open per handle; independent handles may transact at
once. Normal exit flushes and commits once; the context result contains the
handle-local change, or the existing number for no change. Body exceptions
and definite non-I/O refusal follow PY-89's discard/rollback rules, including
local cleanup and reusable objects even if rollback raises. Query flushing
may already have emitted uncommitted journal records; rollback leaves no
committed or published effects, and recovery/replay never applies the
rolled-back transaction as committed state. The records need not be physically
removed. Commit I/O failure follows
the separate retained-stale contract. Object creation returns the canonical
object, validates all named refusals of PY-86, and a rolled-back creation is
not committed state.

## Queries

`query(cls)` accepts a class made by an ObjectHandle, excluding user subclasses.
The Query records that class, owning handle/view, cached descriptors and an
optional condition. Its terms use property attribute names. `where` combines
conditions with all-of and rejects nonconditions. Construction performs no
store reads, including definition reads.

| Form | Allowed shape and lowering |
| --- | --- |
| `==`, `!=`, `is_in` | Single value/reference or selected entry; equals, its negation or one-of. |
| `<`, `<=`, `>`, `>=`, `between` | Single/selected text, number, bigint or boolean; range, with inclusive `between` bounds and either bound optionally absent. No reference ranges. |
| `exists`, `missing` | Any property or selected entry; existence or its negation. Many-entry existence means any entry. |
| `contains` | List/map; any entry equals the supplied value. |
| `has_key`, `term[key]` | List/map; validate its position/key, select that entry and test or compare it. |
| `&`, `|`, `~` | Conditions only; all-of, any-of and negation. |

Validate property, shape, operand kind, ranges, key forms and class/view
provenance eagerly. Booleans are not numbers; NUMBER integers fit int64,
BIGINT takes no float, list positions are integers and map keys use the stated
scalar kinds. `None` as a comparison value is refused with guidance to
`exists`/`missing`; omitted `between` bounds remain allowed. Reference operands
must be objects of the same query handle and allowed target concept. Terms
and conditions have no truth value or Python containment operation, so `and`,
`or`, `not`, `in`, chained comparisons and bitwise operators on bare terms
refuse rather than drop a condition.

`!=` is exactly negated equality and includes missing values. Conditions test
stored values, not defaults; exact numeric comparison spans integer/real/bigint
while keeping booleans separate. Reference equality compares the target
instance. A missing value is outside every range. Forward the entire condition
tree to the provider without Python filtering or sorting.

Each iteration starts a new run at the handle's then-current view. Flush all
participants first when inside a transaction, then call the required core-py
query/list operation. The provider cursor fixes the run's matching set under
CORE-48. With no condition use the provider's listing. Preserve provider order
(PY-96), including each derived instance once as its actual concept's class.
Each result carries its instance UUID, actual concept UUID, captured query
view and class/schema metadata. The native wrapper returns `ConceptInstance`
objects bound to the requesting handle, and the object layer constructs generated objects
without another identification or schema read, even on a cold cache. Python
only constructs conditions, flushes pending edits and wraps provider results.

The provider may deduplicate a finite recursive schema graph by concept and
reuse it across results. Identity links terminate recursive descriptions;
ordinary result-property values are not eagerly loaded (CORE-19). Exact
cursor/envelope names remain proposed, but the metadata capability is required
now and applies to no-condition listing as well as filtered queries.

Matching membership and result metadata retain their captured state. Generated
objects still come from the original ObjectHandle's canonical registry
(PY-79) and use that handle's own classes (PY-80). No sibling facade or
per-run rebinding changes an existing object. Later attribute reads follow
the owning handle's existing live, fixed or transaction rules. Inside a
transaction, provider class-construction metadata comes from the starting
committed schema, with an explicit schema view/stamp distinct from the query
view that includes staged values (PY-98). Materializing an uncommitted concept
definition is refused under PY-86, and PY-81 still governs later committed
definition changes. `first()` wraps one result or returns `None` by this route.

## Folders

Folder and folder-entry definitions are ordinary concepts. Installation creates
them only when neither is visible, returns the existing classes when both are
present, and refuses when exactly one is visible. Allowing a concept in folders
adds ordinary concept inheritance. Installation must use the caller's normal
schema/transaction route, not a private native path.

Membership is by instance ID and does not own or alter an entry. An instance
can occur once in each of several folders. Add is idempotent; removing an
absent entry is a named error. Add, remove and allow require a transaction.
Only an allowed entry concept is accepted, including a concept allowed through
inheritance; both entry and folder must belong to the same handle. Reject a
nonfolder argument. Lists and historical/child views follow ordinary property
semantics. `walk` tracks visited IDs and returns each reachable entry once,
including in cycles. Do not choose new order, name/path or cycle-admission
policy beyond the current rules. Reverse membership may use a store query;
storing a second relation remains open decision 9, not a required schema.

## Acceptance and implementation sequence

Tests use pytest on Python 3.12+, and native builds run on macOS, Linux and
Windows. Test package import/resources and a reference-only object run without
building `_native`. Apply braced C-style control-flow and explicit conditional
compilation boundaries from the workspace rules; inspect disabled platform
branches with syntax-aware source checks. Exact packaging/build choices are
implementation proposals, not reasons to change dependency build systems.

Test-only hooks forward shared's boot source and named commit/rebuild Watch
points; add no private event points or OS access. Native memory accepts the
same deterministic source as test-py and must produce identical IDs and
results, not merely isomorphic random graphs. Random timing uses a reported,
settable seed, and process waits are bounded. Include multiple storages in
one process and readers/writers in separate processes, with killed writers at
provider-controlled points.

| Requirements | Acceptance coverage |
| --- | --- |
| PY-1, PY-2, PY-3, PY-100 | All current ABCs and required query support; unchanged core-py suite on native memory/shared; public-call mapping/count review; no private storage or record-codec access. Unrelated deferred-call cases join with their calls. |
| PY-4, PY-5, PY-104 | Named create/list/select, zero/one/several behavior, full-directory scan forwarding, duplicate roots, access/opening outcomes, paused rebuild refusal and completed publication; retained reads survive. |
| PY-6, PY-7, PY-8 | Six shared classes and exact reasons/context; OS errors separate; import-order independent translation; ordinary absence uses no exception. |
| PY-9, PY-19, PY-50, PY-51, PY-95 | Idempotent close, abandoned transactions, all handles refused, memory/shared reopen, closed-during-conversion reads/history/writes, generated object read/write refusal. |
| PY-10, PY-52 | All inherited storage/handle/object operations and reopen refuse forked; child disposal alters no parent bytes or locks; parent transaction still commits. |
| PY-11, PY-68 | Other Python work proceeds during blocked native waits; owning state survives; safety checks under the concurrent-call policy once chosen. |
| PY-12, PY-60, PY-61, PY-62 | Lossless values and keys, position/integer equivalence, distinct Python-equal key kinds, wide NUMBER refusal, malformed IDs/ranges/forms and read-before-validation checks. |
| PY-13, PY-14, PY-15 | Three-platform pytest matrix; distribution/import/module/resource checks. |
| PY-16, PY-53, PY-54, PY-55, PY-56 | Single-state value/default reads; every definition validation and identity-preserving revision; builder one-call creation and reuse refusal; keyed absence. |
| PY-17, PY-18, PY-58, PY-59, PY-65 | Relative paths after chdir/reopen; empty path variants; non-UTF-8 paths; permission/mapping errors with errno and operation/file cause, including first segment access and lazy iteration; no failure-to-absence conversion or automatic read-I/O stale transition; segment sizes/read-only behavior. |
| PY-57, PY-66, PY-67 | Forwarded boot/Watch hooks, matching deterministic IDs/random traces, bounded waits and failure seeds. |
| PY-63, PY-64 | Reused root facade; instance equality/hash through same handle; readable repr. |
| PY-105 | Memory and shared storages coexist; two storages of one database take turns writing and observe each other's commits. |
| PY-20 | Entire object suite unchanged over reference and native providers, subject to explicitly deferred core-py calls. |
| PY-21, PY-22, PY-23, PY-25, PY-26 | YIDL class generation, inheritance, one generation per source definition and class-authored concept path. |
| PY-24, PY-97 | Scalar/default one-read bound; repeat value/absence reads cost zero while view unchanged; ancestor-version invalidation; cold-reference capability remains a release gate. |
| PY-27, PY-37, PY-38, PY-42, PY-43, PY-44, PY-45 | Every operator/shape/type and eager mistake; zero construction reads; exact numeric/default/missing semantics; reference and scope checks. |
| PY-39, PY-40, PY-41, PY-46, PY-96 | Iteration-time matching set, repeated runs, first/empty, all participants flushed; actual concept/captured-view/class metadata with zero follow-up identification/schema reads, including cold derived classes and recursive graphs. No eager all-property load. Preserve provider order, canonical owning objects and transaction-start classes with explicit schema stamps distinct from staged query values. |
| PY-28, PY-47, PY-48, PY-49 | Idempotent install/add, absent removal refusal, several folders, cycles, nested/historical/child views and all target/handle checks. |
| PY-72, PY-73 | Built-in generated concept/property objects, ordinary properties/extends maps and native bootstrap metadata. |
| PY-79, PY-80, PY-81, PY-90, PY-92, PY-94 | Lookup/query/reference identity; per-handle bound classes and shared source; data/default/reference-target generation counts; weak lifetime and exact artifact regeneration. |
| PY-87, PY-91 | Every class-name/shape/target validation before generation; reserved names refused; properties current and instance_id remain valid. |
| PY-88, PY-98 | Historical read-only values/schema, transaction-start classes despite external or pending definition changes. |
| PY-29, PY-70, PY-71, PY-86, PY-89 | Transaction scope and independent handles, one commit, result number/no-op, canonical ordered creation and all refusals; query flush followed by body exception leaves no published/committed effects after rollback or replay, permits unapplied journal records, and discards edits with reusable objects even if rollback raises. |
| PY-82, PY-83, PY-84, PY-85, PY-93 | Missing/default/None behavior; only net typed changes written; revert after query flush; invalid scalar/collection entries; UNKNOWN concrete tags. |
| PY-74, PY-75, PY-99 | Tuple/read-only map versus mutable list/dict, one-state collections, in-place diffs/removals, no length, homogeneous lossless map keys once key metadata is chosen. |
| PY-76, PY-77, PY-78 | Same-view canonical reference target, null/collection references, immediate assignment checks and stable committed-values facade. |
| PY-103 | Full versions and local change numbers; direct-parent lists versus ancestor vectors; root/database UUID equality; no multiple-parent handle API. |
| PY-106 | Error attempt UUIDs, three outcomes, optional numbered/unnumbered result, same-location lookup, evidence limits and new-UUID retry. |
| PY-107 | Retained uncached/local stale reads across fresh recovery/allocation; every stale mutation/open/transaction refusal; explicit close distinct. |
| PY-30, PY-31, PY-32, PY-33, PY-34, PY-35, PY-36, PY-101, PY-102 | Deferred migration contracts retained as future work, including historical immutability and caller-owned transaction boundaries; no first-build enforcement claim. |

Implement and check baseline adapters and the required query/list result
support, then lifecycle/shared opening and deterministic reference comparison.
Integrate one YIDL accessor, inheritance and collection before expanding
generation. Coordinate the remaining core-py additions before claiming the
complete object/query/folder suite.
The end-to-end flow names a root through `get_handle`, defines and commits a
concept, creates/edits/query objects, uses folders and history, merges a child,
and closes/reopens shared storage. Run corresponding object operations over
test-py and both native backends. Completion requires evidence for every
applicable row; document authoring is not a passed runtime suite.

## Deferred work and unresolved boundaries

Query/listing, conditions and result support are required now at the C++,
core-py and object layers. Core `instances_of` and `find` are the native
entry points, with `Condition` carrying the typed tree. Their result contract
includes instance/concept identity, captured query view, the appropriate
schema view/stamp and sufficient class metadata for wrapping without extra
identification/schema reads. Exact new Python and envelope spellings remain
proposals. This approved query capability is separate from optional indexing
and unrelated deferred calls.

Core-py's remaining additions cover keys, ancestry, transaction state, keyed
removal, runtime database membership and one-state value/required/default
reading. Conformance helpers and transaction-view cache support join with
their calls.
PYC-37's outcome lookup is already required and is not deferred. Migrations
PY-30 through PY-36, PY-101/PY-102, multiple-parent handles and additional object
inspection functions remain deferred. Query metadata is now required;
general scalar contents envelopes, savepoints or bulk collection-entry methods
are not added to the public API by that decision.

All current open decisions remain open: old-definition objects, repeated
historical views, newly invalid stored references, map key declaration/default,
missing required object attributes, cross-handle reference assignment, allowed
thread concurrency, additional folder policies and persistent generated-code
caching. The stale-object choice is settled, not an open decision. Core's
history inter-layer order and listing/query order are also not chosen here.

The following are actual contract boundaries to resolve, not implementation
preferences or authorization for changes to dependencies:

- **Live-cache read count.** Checking `get_version()` and then calling
  `reading()` on a cache miss uses two public store reads and can cross a
  concurrent commit. Core's `PropertyReading` does not itself give the
  captured version needed to validate or update a live cache. Metadata checks
  are not a hidden exception to PY-24. A one-call route satisfying both
  PY-24 and PY-97 still needs agreement; a fixed-view cache alone does not
  establish the live-handle case.
- **Cold reference getter cost.** Core `reading` returns value, required and
  default, not the actual referenced instance's concept or missing class
  definition. A cold reference to a derived concept therefore needs
  `concept_of` and possibly schema reads under the current calls, exceeding
  PY-24 if those occur within its getter. Warm canonical objects/classes avoid
  those extra reads, but do not prove the cold case. The one-read requirement
  stands; a bounded agreed route or requirement clarification is needed.
  Collections do not share this scalar one-call bound.
- **Native byte text.** Native text permits non-UTF-8 bytes, while the Python
  interface returns `str`. The conversion/error policy for such model values
  is unspecified; do not claim an all-native-value bijection, narrow core's
  text domain or confuse this with PY-59's already specified path behavior.
