# Object-layer qualification

The subsequent [staging rollback qualification](STAGING_ROLLBACK_VALIDATION.md)
records all 15 profiles / 30 configurations passing with 183 cases each,
including actual x86-64 Python under Rosetta and same-session object reuse.
The earlier package validation below remains a historical record of its slice.

Validated 17 November 2026. One GCI snapshot of Core Py, Test Py and the pure
object layer was dispatched to five environments in parallel. Both Debug and
Release harness configurations passed in each environment.

| Environment | Python interpreter used by the tests | Pytest result per configuration |
| --- | --- | --- |
| Linux x86-64 under WSL | 3.14.4 | 169 passed |
| Raspberry Pi Linux ARM64 | 3.13.5 | 169 passed |
| macOS ARM64 | 3.14.3 | 169 passed |
| Windows x86-64 | 3.15.2 | 168 passed, 1 skipped |
| Additional Windows x86-64 environment | 3.14.0rc3 | 168 passed, 1 skipped |

The skipped case uses real `fork`, unavailable on Windows; the process-marker
guard case still runs there. The additional Windows interpreter is a release
candidate, not evidence for the final 3.14 release. The minimum Python 3.12
suite also passed with warnings treated as errors: 168 passed, 1 fork skip.
Interpreter versions above were read from the test process reports, rather
than inferred from GCI's bootstrap Python or CMake's compiler architecture.

Each GCI configuration built all three real wheels, installed them into an
isolated environment, ran `pip check`, verified object-layer import without
Test Py/pytest/native-module imports, checked exact YIDL artifact regeneration,
and ran the complete three-repository pytest suite against installed packages.
Test subprocesses remove source `PYTHONPATH`/`PYTHONHOME` overrides. YIDL's
portable Python lowering path was used. A separate smoke check also exercised
the default lowering selection.

The CMake/CTest bridge exists for the current GCI runner; no C++ extension is
compiled and ordinary pip installation needs no compiler or CMake. Debug and
Release are harness labels, not different Python compilation modes. Intel
macOS, native bindings, filesystem/GIL/recovery behavior and migrations were
not qualified by this run.

## Evidence covered

- Core Py values, named errors, shared Query shape, tagged key ordering,
  construction refusal and reusable model conformance.
- Test Py histories, versions, child modes, merges, failure atomicity,
  session/process guards and the public object API additions.
- Common folder-catalogue create/list/open, selection diagnostics, independent
  read-only sessions and per-handle writer contention through MemoryCatalog.
- Explicit layer-qualified history, changed-property enumeration, transaction
  version bounds, ordered multiple parents, tombstone precedence, explicit merge
  destinations and derived lookup. Two 700-operation independent Query traces
  verify staged/live/fixed results and property history over seven-layer trees.
- YIDL-generated scalar/collection/reference access, per-handle class identity,
  schema inheritance, schema/default/data change behavior and weak cache lifetime.
- All adapted probe query/folder regression cases, including eager syntax/type/
  provenance refusal, derived results, cycles and child/history views.
- One-public-read cold scalar references and defaults, no scalar refetch on
  unchanged cache tokens, no extra query result identification/schema lookup,
  and no eager reads of all matched data.
- Shared AST forwarding without tuple conversion, Python filtering or sorting;
  typed mixed map keys including True/integer/real collisions; arbitrary integers,
  signed zero and NaN payload preservation; NaN literal refusal.
- Query flush followed by a reversion/no-op, rollback after flushing, local
  cleanup after rollback errors and retained unread state after injected commit
  I/O failure. These are reference semantics, not durable recovery evidence.
- Exact regeneration of the maintained template artifact with YIDL 0.1.4 and
  Astichi 1.1.5, and the absence of concrete-provider private access in the facade.

All 59 runtime/build/test files were compared byte for byte with the successful
GCI snapshot after qualification. Later edits were documentation only. Ruff
checks pass; the generated artifact is validated by regeneration rather than
rewritten by a formatter. Remaining scope limits are in
[IMPLEMENTATION.md](IMPLEMENTATION.md).
