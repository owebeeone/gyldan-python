# gyldan-python design

Status: 16 November 2026. Documentation design, including the current PY-27 and
PY-37 through PY-41 query requirements. New API spellings below are proposals;
the semantics in [REQUIREMENTS.md](REQUIREMENTS.md) govern them. The released
YIDL baseline has been exercised; the Gyldan implementation has not been built.

## Responsibility, scope and dependencies

This repository delivers the `gyldan-python` distribution with one import root,
`gyldan`. It owns conversion and lifetime management between Python and the
abstract native model, plus generated object classes, queries and ordinary
folder concepts. The native memory and shared-file databases are alternative
providers of the same interface. It owns no storage layout, model evaluation,
journal, recovery algorithm, file mapping or OS lock.

Production dependencies are gyldan-core-py, gyldan-core, gyldan-memory,
gyldan-shared, released YIDL and pybind11. The Python object layer imports only
gyldan-core-py's model interfaces, its own modules, standard-library facilities
and the generation dependency; it never imports a native backend to operate.
Tests additionally use gyldan-test-py and pytest. Astichi is consumed through
YIDL's supported generated output and transitive dependency, not a replacement
generation path maintained here.

An implementation agent may change this repository's Python package, native
binding code, YIDL templates, packaging, tests and documentation when authorized
to implement. Other repositories and external packages remain provider-owned.
This task changes only developer documents. Follow the workspace
[brief](../../dev-docs/DESIGN_BRIEF.md) and
[contract record](../../dev-docs/DEPENDENCY_CONTRACTS.md) and relevant
[shared design rationale](../../dev-docs/DESIGN_RATIONALE.md); proposed provider
additions are handshakes, not permission to edit another repository.

Migrations PY-30 through PY-36 remain deferred. The named `gyldan.migrations`
module may expose a clear unsupported-feature result but must not pretend to
enforce or execute migrations. Index planning, a distributed service, another
language binding, a separate engine plugin ABI and generated-code persistence
inside the database are not first-build requirements.

## Package and binding structure

| Component | Ownership |
| --- | --- |
| `gyldan.__init__`, `gyldan.native` | Deliberate public exports, backend factories and Python ABC adapters; native import is lazy. |
| `gyldan._native` | One pybind11 extension exposing opaque storage/handle/instance/cursor owners and core operations. |
| Native `conversion` / `errors` / `lifetime` headers | Checked scalar/key/condition conversion, local error boundary and operation/session ownership. |
| Native registration translation units | Mechanical module/type registration; common algorithms remain template/header code with substitutable core facades. |
| `gyldan.objects` and private `binding`, `transactions` | ObjectHandle, identity/view bindings, dirty object participants and commit protocol. |
| `gyldan.generation.harvest`, `schema`, `cache` | Fixed-view definition capture, canonical input rows, validation and definition/view cache identities. |
| Maintained generation `.yidl` resources and generated runtime artifact | Source templates, assembly and reproducibly prepared generator library. Generated application classes are never handwritten source strings. |
| `gyldan.query` | Query/PropertyTerm/Condition facade and eager schema validation; lowering to core-py's condition values. |
| `gyldan.folders` | Ordinary model definitions and relationship operations, with no privileged backend path. |
| `gyldan.migrations` | Reserved import surface and explicit deferred capability only. |

`NativeStorage`, handle, instance and builder Python facades subclass the actual
gyldan_core ABCs. Their bodies normalize arguments and forward to native tokens;
they do not reimplement model policy. This avoids inventing duplicate Python
value/error classes inside the extension. Importing `gyldan.objects` with
gyldan-test-py works from the package source without building `_native`.

## Native operation map

The [core design](../../gyldan-core/dev-docs/DESIGN.md) and
[Python interface design](../../gyldan-core-py/dev-docs/DESIGN.md) own the model.
The adapter implements every baseline ABC method and the required additions.

| Python surface | Core/provider operation; bound |
| --- | --- |
| `NativeStorage()` | memory factory with an injected UUID source and retained heap owner; no folder. |
| `create`, `open`, `databases` | shared factory/list; forward access, database selection and named opening result. |
| `get_handle(name)` | Core root lookup, once. Factories create the initial `main` root; unknown name is an error, not an implicit write. |
| Identity/concept/name getters | Native value identity or the corresponding core lookup. Reserved built-in text aliases translate at the boundary. |
| `get_instance` / combined concept-instance lookup | Existence/concept lookup, then optional ancestry validation, a fixed number of calls on one view. |
| Get/set/remove and keyed equivalents | `get`, `try_get`, `set`, `remove` with the same normalized Key. Ordinary missing uses try-get only. |
| `reading`, `entries`, `keys` | One model call for scalar+definition metadata, an ordered typed entry batch, or key enumeration respectively. |
| `read_property_contents` | One captured-view batch for scalar/keyed data and resolved reference/default target class metadata; no follow-up target/schema lookup. |
| Definition enumeration / ancestry | Corresponding own/all/property-definition or concept-is-a call; inheritance is resolved by the model. |
| Store properties | Core store-property operations, without a synthetic public instance ID. |
| Transaction operations | Begin/commit/rollback; no wrapper lock or commit-number policy. |
| Fixed/read version/historical view | Core's atomic view capture and opaque ReadVersion; `at` uses a unit-local history coordinate. |
| History and iterators | Core history events/cursors, including unit-qualified positions and returned event views; never compare unrelated local counters. |
| Child/merge/close | Corresponding core operation; closing a handle differs from closing its storage session. |
| Query/list | One `find` or `instances_of` plus cursor iteration; cursor owns the run's result view. |

The coordinated proposed compound methods are
`create_instance_with_values(concept, name, ordered_assignments)` and
`define_property(concept, spec)`. Each is one core call, applying ordinary
create/set semantics inside a transaction savepoint; no new logical record
kind is needed. A failed helper restores the prior staged state rather than
leaving a partial instance or definition. Validate before drawing identities
where possible; a failed helper exposes no drawn ID, record or instance, but
cannot rewind an external UUID source. Exact result/error spelling remains a
provider handshake. A number of scalar property
sets growing with the input is not called a "fixed few". Failure fixtures
exercise each internal staging step and verify prior transaction work remains
intact; the wrapper does not implement savepoints itself.

The additive `entries(instance, property)` batch is necessary for PY-24: a
keyed attribute cannot be loaded by enumerating keys and making one call per
entry. It returns an ordered sequence of typed `(Key, Value)` pairs, including
empty results, from one view; it is not a Python dict that collapses key types.

## Values, keys and errors

Conversion validates before entering model code. Distinguish exact bool from
int before integer conversion. Text is Unicode scalar text: reject surrogate
code points with the shared named invalid-text error before UTF-8 encoding;
do not replace or silently drop them. Strings, returned values and batches
own their data; no mapped byte view escapes to Python.

| Value | Conversion |
| --- | --- |
| Explicit STRING / BOOLEAN | Exact Python str/bool to the corresponding core alternative. |
| NUMBER integer / real | Preserve the integer-versus-binary64 tag, including core's canonical float-value identity. |
| BIGINT | Convert sign and arbitrary magnitude without a float or machine-width intermediate. |
| Explicit null | `PropertyValue(None, NULL)`; outer `None` still means absent. |
| Reference / null reference | Canonical target identity or the reference-null variant; neither is explicit null. |
| Key | Tagged none, position, arbitrary integer, text, boolean or real; real -0 normalizes, NaN is refused. |

Python integer extraction uses public integer operations such as `bit_length`
and `to_bytes`; it must not depend on CPython's private long-object layout.
Core's bigint interchange and text/UUID representations are adapted through
core's public types. Huge inferred integers select BIGINT; explicitly tagged
NUMBER outside int64 is rejected under the coordinated proposal, never
truncated. The PYC-6 wording question remains recorded with the provider.

Float Value identity uses core's proposed canonical NaN payload and preserved
signed-zero bits, unlike float-key canonicalization. Numeric query comparisons
may compare integer/real/bigint exactly while excluding bool; converting all
operands to double would be wrong. Built-in aliases are normalized before
identity-bearing value/hash comparisons; ordinary text keys remain literal.

Use one module-local pybind11 exception translator or equivalent local catch
boundary, referencing the classes imported from `gyldan_core.errors`.
The [pybind11 exception documentation](https://pybind11.readthedocs.io/en/stable/advanced/exceptions.html#local-vs-global-exception-translators)
supports local translators and explains global import-order effects. No new
Python exception class with the same name is created in `_native`.

Maintain an exhaustive table for model KeyError/ValueError/StateError,
WriterBusy, CommitOutcomeUnknown, assembly refusals, damage and I/O failures,
preserving named reason and useful structured context. Convert unexpected
native failures to a core-py-defined NativeFailure reason instead of bare
RuntimeError; resource-exhaustion mapping is explicitly included in that
table. Python exceptions already raised during validation/callbacks propagate
with their original identity. A missing value does not construct or translate
an exception. Tests count local translator work with unrelated extension
modules loaded in both orders; wall-clock equality is not a portable assertion.

## Ownership, close, fork and the GIL

A NativeStorage has an owning backend/session object, a monotonically replaced
session token, its opening recipe and access mode. Handles/instances/cursors
retain an owning reference plus the token under which they were created. Every
entry checks that token and obtains an operation ticket before releasing the
GIL. A strong C++ value reference pins the backend while the operation runs.

Close marks the session closed before releasing resources, prevents new
tickets, waits for active operations where necessary with the GIL released,
and delegates transaction cleanup to the backend. It never commits implicitly.
Memory close retains the heap database owner while the NativeStorage exists;
reopen creates a fresh session over it. Shared reopen invokes the stored
folder/identity/access recipe and reports its actual opening outcome. Old
handles remain closed after either reopen; they are not rebound to a new
database. A backend handle close still preserves reads as core requires.

On platforms with `fork`, register Python's process lifecycle callbacks and
mark all inherited sessions closed in the child. The shared provider supplies
a fork-safe child-discard hook: inherited descriptors/locks are detached by
their owning platform layer without releasing the parent's lock. Do not
implement that hook by normal rollback/unlock/destructor calls in the wrapper,
or reach into files directly. Memory sessions are also invalidated, so the
child explicitly creates/opens its own database. Callback and active-operation
coordination must cover a fork while another Python thread is in native code;
the process-lock implementation's own fork handling remains provider-owned.

For an operation that may wait: under the GIL validate/convert all inputs,
obtain the operation ticket and owning native values; release the GIL around
core execution; reacquire it before constructing Python results, translating
errors or dropping Python references. No borrowed `py::object` is accessed
without the GIL. Avoid holding a wrapper mutex while waiting to reacquire it.

The memory factory's injected production UUID source is a binding-owned
adapter around standard-library `uuid.uuid4`. This satisfies memory's file-free
dependency graph without importing gyldan-files. It retains the callback in
the interpreter's session lifetime and acquires the GIL for invocation. Obtain
IDs during transaction preparation, before durable work that runs without the
GIL; no callback should execute while holding a lock that another thread may
hold while waiting for the GIL. Counting sources are test-only. These lifecycle
hooks and source injection are explicit assembly handshakes, not new filesystem
logic here. Native subinterpreter/free-threaded qualification is not claimed
without its own test matrix.

## YIDL generation and definition identity

The supported released route was exercised in
[YIDL_FEASIBILITY.md](YIDL_FEASIBILITY.md). The maintained `.yidl` templates
define class factories, accessors, reference conversion, inheritance and class
metadata. Preparation compiles these templates to a generator runtime artifact;
generation supplies immutable schema facts and receives executable class AST.
Python never assembles class source by concatenating fragments. Regeneration
checks compare the prepared artifact with its authored templates.

Harvest a concept through one immutable read view, including its own and
inherited property definitions, type/shape/required/default/reference metadata,
stable IDs and base definition. Validate inheritance cycles, Python name
mapping and unsupported shapes before calling YIDL. An input schema contains
only typed facts, not user-provided Python source. Explicitly bind runtime
bridge/base-class objects as supported captures; do not embed process addresses
or stringify them into generated source. Outside a transaction use `fixed()`.
Inside a transaction first flush its object edits, then capture the provider's
immutable pending view. The proposed cursor contract supplies that capability
through a fresh `instances_of` cursor's `result_view()` without consuming
results; a direct `capture_read_view()` convenience can share that
implementation if the providers agree it. Never replace this with committed
`fixed()`: a just-created or changed concept must be harvestable from the
transaction's schema. The token includes its transaction identity/revision.

There are three separate cache identities:

1. A view/definition lookup cache maps `(session, handle/view identity,
   ReadVersion, concept ID)` to the immutable schema description.
2. A generator cache maps a complete canonical definition fingerprint,
   inherited definition fingerprints, template version and generator version
   to the compiled class factory. This performs YIDL generation once per
   definition and retains the result for its owning object runtime.
3. A binding cache maps that factory and ObjectHandle view identity to its
   view-bound class facade. `query(cls)` therefore has one unambiguous source
   view even when several handles share identical schema. Factory binding does
   not rerun YIDL or compose new source. Base facades are bound first in the
   same originating ObjectHandle, preserving Python subclass relationships.
   The class's origin is query-binding metadata; each instance separately owns
   its actual read/result-view binding. Capturing a result view does not require
   replacing the queried class with a sibling snapshot class.

A scalar local change number is not a cache key for a live overlay; its parent
can change independently. Use the provider's full opaque ReadVersion. Generated
classes retain immutable metadata; reading an attribute never fetches the
concept definitions again. The binding selects a compatible view when an
object is acquired. A retained read object keeps that view; obtaining a fresh
object through a live ObjectHandle captures a current view. Objects returned
inside a transaction carry the transaction participant binding described below.

Core owns the built-in concept/property schema and fixed identity mapping.
Python installs optional generation metadata such as `python_name` and `shape`
using ordinary model calls in a named schema transaction. Reserved Concept and
Property facade names and declared fallback shapes let initial harvesting work
before those optional fields exist. There is no need to alter core's bootstrap
merely to teach it Python vocabulary. An explicit metadata override handles
names unsuitable for Python syntax; keep original property-name mappings for
store operations and a named lookup escape for attributes that collide with
facade helpers. Do not silently remove a valid model property from the class.

## Object access, editing and class-authored concepts

Each wrapper binds instance ID, its generated definition and a read or active
transaction view. Wrapper equality/identity policy includes database session,
view and ID; expose `instance_id` for stable database identity. A reference
attribute rebinds its target ID through the same view and class cache, never
through another object's remembered live handle. For reference scalars/entries,
use the coordinated `read_property_contents` envelope: typed contents and
required/default values, the captured read token, each returned reference's
actual target concept ID, and a finite SchemaGraph of logical concept/property
definitions and ordinary metadata needed to build its class and ancestry.
Cycles are represented by identity; this does not traverse arbitrary instance
data or require generator vocabulary in core. A default reference receives
the same metadata treatment. Pass known per-node SchemaStamp values; the
provider validates them against its captured view using schema revision and
identity metadata, so matching class definitions need not be returned or read
again. A new target class can be built from the returned graph without
another store call. Hidden `concept_of`, definition fetches or per-entry
reads are forbidden on this getter path. Test a cold target, an actual derived
target, cyclic reference types, a default reference and repeated cache hits.

For a non-reference scalar getter, make one `try_get` call against that view. The compiled
descriptor already knows required/default metadata at that view. Return the
stored value, including explicit null, without further definition reads. On
absence, either return the cached default or obtain the default through one
additional provider read if it is represented by a referenced definition;
never exceed PY-24's two reads. A required missing value without a default is
a named model/object error. Collection getters use one `entries` batch, or
`read_property_contents` when references need class metadata, and return a
managed collection whose comparisons preserve typed Value identity.

Use positional keys for list-shaped properties and explicit tagged Key values
for map-shaped properties. Ordinary Python dict equality cannot distinguish
integer 1, real 1.0 and bool True, and ordinary list comparison cannot detect
the model change from integer 1 to real 1.0. Managed collections therefore
store canonical typed entries and compare through core-py semantics. They are
not persisted as UNKNOWN values containing arbitrary Python lists/dicts.

Writes are allowed only in an ObjectHandle transaction. Setters validate
against cached definition metadata and stage typed edits in a participant
registry keyed by object identity and property/key. The registry records a
stable first-touch order, creation order, pending deletions and each object's
original typed values. Reading the edited object returns its staged value;
unchanged values use the provider view. Schema/class changes are represented
through ordinary concept/property instances, not a parallel wrapper schema.

Flush first validates the entire pending batch, then writes changes to the
store transaction in deterministic dependency/creation order. Emit definitions
and newly referenced instances before dependent values. Within independent
changes use property name and typed key order. Preserve explicit ordering
inputs rather than relying on dictionary/set iteration. Clear a dirty entry
only after it has been staged successfully. A partial provider-staging failure
marks the transaction rollback-only or rolls it back under the agreed helper
contract; the wrapper must not continue to query or commit a partial flush.

The transaction context begins once, flushes before query and before commit,
and commits once on normal exit. A body exception rolls back the active
transaction. A definite commit failure follows the provider's aborted state.
CommitOutcomeUnknown invalidates writable participants and poisons the session;
do not issue rollback or retry as if that proved the commit absent. Explicit
reopen resolves uncertainty. Read snapshots already handed to callers remain
subject to their backend lifetime/replacement checks.

For PY-26, a proposed `concept` decorator/declaration API records Python class
annotations and explicit property descriptors as a schema declaration. `str`,
`bool`, `float` and explicitly declared arbitrary/int64 number forms map to
known model types; reference and keyed collection annotations carry their
target/shape. The registrar writes ordinary concept/property instances within
the caller's transaction, or validates that the existing definition matches.
It then uses the same harvester/templates over the captured definition,
including the immutable pending view when the transaction is still open. Generated metadata
keeps the source declaration and store definition aligned; there is no second
independent handwritten wrapper implementation. A schema change invalidates
the affected definition cache but does not silently migrate old data. Exact
decorator spelling and annotation helpers are local API proposals.

## Queries: terms, validation and run-time view

The current required public shape is `query(cls)`, immutable Query values,
PropertyTerm attributes, and composable Condition values. A query records the
generated facade's concept, complete cached schema, source ObjectHandle view
identity and optional condition. `where` returns a new query combining old and
new conditions with all-of; it does not execute or mutate the original query.

Term lookup uses the class's property-name map, including inherited fields.
Unknown fields fail immediately. Query's own methods can collide with legal
property names such as `where` and `first`; provide the additive proposed
escape `q.term("where")`, which looks up any schema property with the same
validation. A property named `term` remains reachable as `q.term("term")`.
Normal `q.title` syntax remains as required. Terms hold descriptor metadata and
a selector; they do not fetch a value or definition from the store.

| Facade expression | Core-py condition lowering |
| --- | --- |
| `term == value` | Equals leaf for the term's selection. |
| `term != value` | Negation of equals; under the core proposal this includes absent values. |
| `<`, `<=`, `>`, `>=` | Range with one exclusive/inclusive bound. |
| `between(lower, upper)` | Inclusive lower and upper range, after order/type validation. |
| `is_in(values)` | Immutable one-of leaf; eagerly convert every operand. |
| `exists()` / `missing()` | Exists leaf / its negation. |
| `contains(value)` | Any-entry selection with equals, only for a many-entry property. |
| `has_key(key)` | One-entry selection with exists. |
| `term[key]` | A new term selecting one validated tagged key. |
| `a & b`, `a | b`, `~a` | All-of, any-of and negation nodes; no Python evaluation of matches. |

Each condition carries its concept-definition and source-view identity.
Combining conditions or passing one to `where` requires those identities to
match, even if two classes have fields with identical names. Validate value
types, scalar/many-entry operators, keys, bound order and unsupported reference
ranges while building the condition, entirely from cached metadata. Numeric
query operands use exact numeric-family semantics; booleans are separate.
An operand of another PropertyTerm is not a value. Condition truth conversion
raises a named misuse error so Python `and`, `or`, chained comparisons and
accidental `if condition` cannot silently choose a branch. All these failures
occur before store reads, including schema reads (PY-38).

Each call to `iter(query)` is a new run. For a live ObjectHandle it uses the
view current at that run's start; an explicitly historical ObjectHandle stays
at its fixed view. Inside a transaction, first flush all dirty objects sharing
that transaction context, not just objects previously reached by this query.
Then call provider `find` with the lowered tree, or `instances_of` for no
condition. That call captures the run-start view once. Never call committed-only
`fixed()` to capture an active transaction's pending writes.

The cursor owns a read-only `result_view()` containing the complete base plus
the captured transaction overlay, schema and creations at its revision. Bind
each yielded object to that view through its per-instance binding while
retaining the queried facade class. A derived instance uses the matching
derived facade whose base is that queried class; `isinstance(result, cls)` is
always true. Do not make a sibling snapshot facade merely to hold the result
view. Later
transaction edits, commit or rollback do not change its matches or object
reads. The ephemeral view token contains transaction identity/revision and
cannot be passed to durable historical `at`. Iteration forwards IDs and wraps
objects; it filters none. `first()` starts one run, consumes one result or end,
then closes the cursor. Reiterating the Query can observe newer live state.

A schema change after a class/condition was built is a run-time concurrency
event, not a missed eager validation. Before returning incompatible objects,
the run validates the captured definition identity; if changed incompatibly,
raise the named schema-changed state and require a fresh class/query. This
guard is not per-row filtering or per-attribute schema lookup. Exact query
error names and the view-bound class-factory escape are local proposals to be
covered by the shared query fixtures.

## Folders and the end-to-end path

`install_folders` idempotently creates ordinary folder/entry concepts and
relationship definitions, validating an existing incompatible definition
instead of overwriting it. `allow_in_folders` attaches the ordinary capability
schema. Membership is a keyed reference relation; `add` and `remove` run in the
caller's transaction and update both directions together where reverse lookup
is stored. Repeated add/remove are deterministic no-ops when already satisfied.
`contains` uses a keyed read, `entries` a typed batch, and `folders_of` the
reverse relation or a store query. `walk` pins one view, tracks visited IDs and
does not recurse forever on cycles. Cycle/duplicate traversal policy is local
and tested; folders never invoke native-only methods.

The complete acceptance flow is: construct memory or shared NativeStorage;
look up `main`; define a concept through a Python declaration/ordinary model
transaction; obtain its generated facade; create and edit objects in an object
transaction; query with typed terms; install/use folders; capture a historical
view; create/merge a child; close/reopen shared storage and observe committed
data. Run the same object/query/folder operations over MemoryStorage from
gyldan-test-py without importing `_native`. Shared-only reopen, reader/crash
and read-only repair behavior is forwarded from its assembly, not simulated
by the object layer.

## Packaging, tests and acceptance

Use one extension wheel containing the Python modules and template/runtime
resources. A proposed CMake plus Python wheel backend builds `_native` against
the public C++ targets; choose and verify its exact backend in implementation.
Do not infer a requirement to change provider build systems before a small
consumer build proves their supported route insufficient. Keep template
resources accessible through package-resource APIs, not working-directory
paths. Test both wheel installation and source-only object tests on Python
3.12+; qualify concrete Python/pybind11/YIDL versions in the release matrix.

Native build/source checks enforce semantic quantity boundaries, braced
control flow and no project preprocessor conditionals. Platform selections
are build-selected files/headers; inspect every platform source with the
syntax-aware checker even when not compiled locally. Run actual native suites
on macOS, Linux and Windows; the YIDL check on this host is not that matrix.

| Requirements | Design coverage | Acceptance check |
| --- | --- | --- |
| PY-1, PY-2, PY-3 | ABC adapters and operation map | Bind all abstractions; unchanged core-py suite on native memory/shared; dependency audit and call-count spies including compound helpers. |
| PY-4, PY-5 | Factories/opening | Memory, create, existing open, read-only, zero/one/several identities and all opening outcomes. |
| PY-6, PY-7 | Local error boundary | Every domain/refusal/fault reason maps to shared class; unrelated extension import permutations have identical results and local dispatch counts. |
| PY-8 | Nonthrowing absence | C++ and Python exception counters stay zero on missing; explicit null/null reference remain stored values. |
| PY-9 | Session tokens | Close during operation, close/reopen, stale handle/cursor, retained memory owner and shared reopening tests. |
| PY-10 | Fork lifecycle | Child inherited sessions refuse; child fresh open succeeds; parent lock/data remain valid, including fork with an active writer. |
| PY-11 | Operation tickets and GIL boundary | A Python thread progresses while a controllably blocked native commit waits; exceptions/lifetime cleanup reacquire correctly. |
| PY-12 | Lossless typed conversion | Huge integers, boundaries, floats/signed zero/NaN, Unicode, bool, null, references and typed keys round-trip on all backends. |
| PY-13, PY-14, PY-15 | Build/package plan | pytest native matrix on three systems; wheel/resource/import checks; source-only object tests import without native build. |
| PY-20 | Object-layer dependency boundary | Identical complete object suite with reference/native providers; forbid native imports during reference run. |
| PY-21, PY-22, PY-23 | Harvest/templates/caches | Generated attributes/inheritance bind through public API; generator invocation count once per definition; cache invalidation includes ancestor schema and overlay read token. |
| PY-24 | Scalar/contents/entries read paths | Counting provider asserts one read per scalar/keyed/reference attribute and at most two on default; cold/derived/default references need no follow-up lookup and cache hits do not reread definitions. |
| PY-25, PY-26 | Inheritance and declaration registration | Base/derived Python relationships, inherited fields, class-to-concept round trip, conflict detection and transactional failure. |
| PY-27, PY-37 | Terms and lowering | Every comparison/named operator/combiner maps to expected typed condition tree, including property-name collisions and keyed distinctions. |
| PY-38 | Eager validation | For each unknown field/type/reference-range/cross-class/cross-view error, provider read counter is zero; condition bool misuse fails. |
| PY-39 | Iteration-time capture | Build then commit then iterate; repeat iteration; fixed views; first empty/nonempty; yielded objects retain run view while writer advances. |
| PY-40 | Dirty participant flush | Edit existing/new/keyed objects without flushing, query sees them; next mutation cannot alter old cursor results; flush fault never executes a partial query. |
| PY-41 | Store evaluation | Spy verifies find/list receives complete tree; backend result IDs pass through without wrapper filtering; scan backend and native agree. |
| PY-28 | Ordinary folder schemas | Add/remove/list/reverse/nested/walk and cycle checks on both providers with no native privilege. |
| PY-30, PY-31, PY-32, PY-33, PY-34, PY-35, PY-36 | Deferred migrations | First-build tests assert no claimed automatic migration behavior; future implementation requires its own design/acceptance. |

Differential random traces compare values, keys, histories, query results and
error class/reason across reference, native memory and native shared storage.
Use logical identity labels when independently random UUID sources differ;
do not require identical random draws. Real-process tests include readers
beside a writer, killed writer, same-unit writer refusal and independent-unit
writers. The shared repository owns crash truth; this suite proves the Python
surface preserves it. Correctness and API-call counts are the acceptance
criteria; no unverified benchmark ratio is a pass bar.

## Implementation order and remaining handshakes

1. Freeze core-py additions/error vectors, native factory ownership, compound
   helper semantics and contents/entries/cursor result-view seams with providers.
2. Implement value/key/condition conversion and native memory adapters; run
   all core-py semantic tests before adding object generation.
3. Implement session/GIL/error/fork handling and shared factories; run lifecycle,
   import-order, process and wheel tests on each target.
4. Build one maintained YIDL scalar accessor over test-py using the verified
   released route, then inheritance, references and typed keyed attributes.
   Add cache and call-count tests before broadening templates.
5. Implement participants/flush and class-declaration registration; test failures,
   commit uncertainty and view lifetime before query support depends on them.
6. Implement Query/PropertyTerm eager validation and lowering, then iteration,
   transaction flush and result-view bindings. Execute all PY-37..41 fixtures
   unchanged against reference and native providers.
7. Add folders through ordinary schemas and run the complete end-to-end flow.

Completion requires every first-build row above to have evidence, all model
ABCs implemented, no private provider access, no ordinary-absence exceptions,
lossless values, reproducible YIDL generation and the full object/query suite
on both native backends and the reference. Migrations remain explicitly absent.

Provider handshakes have bounded owners: core/core-py own typed values, numeric
ambiguity, compound helpers, property contents/entries and query result views; memory/shared
own session construction and child-fork disposal; shared owns read-only recovery
and durable-opening constraints; this repository owns facade binding, error
translation and generation. The workspace's sealing/recovery gates remain
native integration gates, not reasons to postpone the pure object/reference
path or to change an external dependency.

