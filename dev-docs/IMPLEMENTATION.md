# Pure object-layer implementation

The `gyldan` package now runs over public Core Py APIs using Test Py as its
reference provider. Native modules, filesystem factories, recovery and migrations
are not imported or emulated. Production dependencies are Core Py, released
YIDL 0.1.4 and Astichi 1.1.5; Test Py and pytest are test dependencies only.

## Probe adaptation

The prior prop8 probe supplied useful ObjectHandle, wrapper transaction/cache,
fluent query, folder and YIDL compilation mechanisms. Selected reference files
were inspected/copied as ignored build material; no scratch directory was
mirrored into another scratch directory. Maintained source lives under
`src/gyldan`; probe reference material is not packaged.

- `objects.py` adapts canonical handles, per-view classes, transaction
  participants and committed-value facades. Typed state/deltas are kept in a
  private runtime binding rather than repeating transaction logic in every
  generated getter. It accesses no concrete-provider fields.
- `query.py` adapts the probe's eager shape/type/provenance checks and fluent
  operators. It constructs the shared `gyldan_core.query` AST directly and
  forwards it unchanged. Iteration flushes pending participants, consumes the
  provider's cursor metadata and wraps through the original canonical registry.
  There is no Python filtering, sorting or extra cold-result identification.
- `folders.py` adapts ordinary folder concepts, inheritance, idempotent adds,
  removals, reverse queries and cycle-safe walking through the public API.
- The maintained YIDL template adapts the probe's generated getter/setter and
  factory pattern. Factory bases provide actual generated-class inheritance,
  including diamond inheritance, while property access delegates to the runtime.
  `tools/compile_generator.py` records template hashes and both tool versions.
  Qualification checks exact regeneration of the wrapper and definition records.
- The probe query/folder regressions are ported to Test Py. Additional cases
  cover cold metadata, one-public-read getters, tagged collisions, failed query
  flushes, exact typed changes, stale retention and cache lifetimes.

## Values, objects and caches

Objects are canonical within one ObjectHandle for an instance and schema shape.
Data/default commits reuse the class and object; structural schema changes give
new bindings on the next lookup. Generation keys depend on declared schema,
never sample data. Factories are shared across views of one runtime owner;
bound classes remain private to each ObjectHandle. Weak cache scopes do not
retain storage/database owners. Reference targets resolve through the owning
handle, including cold scalar and collection targets.

Attribute reads use Core Py's combined reading API, including current default,
view identity and reference class metadata. Cache checks and misses make at
most one public scalar read. Unchanged tokens do not fetch stored values again.
Full ancestor versions and transaction revisions participate in freshness.
`current(obj)` is a stable read-only committed-values facade, not a permanently
frozen historical object; references return their corresponding facades.

Writes require an explicit transaction. Scalar/collection edits retain typed
original/staged values, and flushing writes only changed entries. A query flush
does not commit; reverting an earlier flush restores provider staging before
no-op detection. Body/definite failures clear local edits and roll back;
rollback cleanup errors do not replace the original failure. Commit I/O failure
retains local edits and unread provider state, permanently refusing mutations.

Proven staging append failures use Core Py's distinct `StagingIOError` contract.
The native provider must restore its pinned start view before raising. The
object layer immediately clears working/staged/baseline values and all cached
readings for that ObjectHandle, including nonparticipating cached objects, and
invalidates its pending creations. It does this at query flush and creation as
well as at exit, so catching the first exception cannot expose tentative values.
The failure stays latched until the end callback acknowledges the provider
attempt and throws the original cause again. Context-entry failures are ended
inside `__enter__`, since Python will not call `__exit__` for them.

Mutable collections use guarded views over instance state. Retained list/map
views therefore reflect rollback and join a later transaction through the same
instance; they cannot silently edit an abandoned Python list. Outside a writable
transaction their writes refuse. Ordinary detached copies and previously
captured immutable provider views are unaffected. A new transaction uses the
same ObjectHandle and instances; stopped-writer recovery belongs to the provider.
The wrapper never repairs journals, resumes a stopped writer or retries edits.

The fault adapter in `tests/test_staging_rollback.py` exercises that public
provider transition using Test Py snapshots and rollback. It proves wrapper
behavior, not native journal durability or a compiled Python binding. Engine's
actual writer/recovery tests remain separate. The native mapping is documented
in Core Py's [API addendum](../../gyldan-core-py/dev-docs/CATALOG_AND_HISTORY_API.md).
The [rollback validation report](STAGING_ROLLBACK_VALIDATION.md) records the
completed 15-profile GCI run and its native integration limits.

## Map-key decision

Maps follow Query's tagged variants, superseding the earlier homogeneous-map
proposal in PY-99. `True`, `1`, `1.0` and `"1"` may all be present. `KeyMap`
accepts raw or wrapped keys for indexing; iteration yields `QueryKey` wrappers,
so a subsequent `dict()` conversion preserves every kind. Supply colliding
inputs as `KeyMap([(True, a), (1, b), (1.0, c)])` or use explicit QueryKey keys
in a dict. A raw Python dict has already lost colliding entries before a call.
No key-kind metadata, implicit kind conversion or new built-in definition is
introduced. Lists still use ordinary integer positions.

## Current boundaries

This implements the metadata-driven object/query/folder path; it does not
claim the complete native `gyldan-python` requirements. `ObjectHandle.define`
accepts decorated scalar and reference declarations and reconciles local field
additions, removals, type changes and validator additions or replacements.
This implements the class-to-schema direction of PY-26.

Where the requirements leave a choice open, this version keeps probe-compatible
behavior or refuses unsafe ambiguity. Retained objects from a structural schema
change refuse with `definition_changed`; look them up again. Separate `at` calls
have separate ObjectHandles. Same-database cross-handle scalar references are
rebound to the owner's canonical object; query operands/folder entries require
the same ObjectHandle. These local behavior choices do not freeze the eventual
provider-wide policies. Missing object attributes use PY-82's default-or-None
rule. Generated code is cached in-process only.

Core/Test Py cross-layer history ordering remains unresolved as before. Native
factory/lifecycle/GIL/OS-fault tests and native provider implementations of the
expanded ABCs remain separate work. See [validation](VALIDATION.md).
