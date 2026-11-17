# Staging rollback qualification

Validated 17 November 2026. The object layer implements PY-108/PYC-45 and
CORE-149: a proven noncommitted staging failure restores existing live objects
and retained collection views, invalidates pending-only objects, reports the
failure at transaction end, and permits another transaction through the same
open session and existing objects after provider-managed writer recovery.

## Parallel GCI matrix

One frozen collection of Core Py, Test Py and the object layer passed all 15
configured profiles, each in Debug and Release harness configurations. Some
profile names are aliases for the same environment; the table groups those
labels rather than presenting them as additional machines.

| Environment | Profiles / configurations | Actual test Python | Result per configuration |
| --- | --- | --- | --- |
| Linux x86-64 under WSL, GCC and Clang bridge profiles | 2 / 4 | 3.14.4 x86-64 | 183 passed |
| Raspberry Pi Linux ARM64, ext4/XFS/btrfs cache profiles | 3 / 6 | 3.13.5 ARM64 | 183 passed |
| macOS ARM64 | 1 / 2 | 3.14.3 ARM64 | 183 passed |
| macOS x86-64 under Rosetta | 1 / 2 | 3.13.12 x86-64 | 183 passed |
| Windows 11 x64, NTFS/ReFS and alias profiles | 4 / 8 | 3.13.5 or 3.15.2 x64 | 182 passed, 1 skipped |
| Windows 10 x64, NTFS/ReFS and alias profiles | 4 / 8 | 3.14.0rc3 x64 | 182 passed, 1 skipped |

That is 30 passing harness configurations, 5,474 pytest passes and 16 expected
skips of the real-fork case on Windows. Process-marker guards still run there.
The 3.14.0rc3 result is prerelease-interpreter evidence, not qualification of a
final 3.14 release. Intel macOS uses an actual x86-64 interpreter under Rosetta;
it is emulated execution, not native Intel hardware. Python 3.12 separately
passed 182 tests with the Windows fork skip and warnings treated as errors.

Each configuration builds and installs all three wheels in an isolated
environment, runs `pip check`, checks object imports without native/Test Py/
pytest imports, verifies exact YIDL generation and runs every test in all three
repositories against installed packages. POSIX environments preserve the
interpreter executable through symlinks so relocatable Python runtimes can
locate their shared library. No source Python path overrides are used.
Debug/Release are harness labels; no native C++ extension is compiled.

Actual interpreter versions/architectures and all 183 pytest case outcomes per
configuration were read from the completed workers' interpreter reports and
JUnit files, rather than inferred from GCI's bootstrap Python or CMake compiler.
The frozen snapshot SHA-256 is:

`14802a3bb95e72afb08cb742924635eb2160bb0f6e0004c80bf2d54a0b0a1064`

All 84 bundled files were compared byte for byte with the successful archive.
This report and documentation links were added afterward. Ruff checks and
pinned generator reproduction pass. Host/login details, private tool paths and
local run/cache locations are intentionally absent from this report.

## Failure behavior covered

The public-provider fault adapter covers caught intermediate query-flush
failures, creation/builder failures, failure during exit and before context
entry, and secondary cleanup errors without replacement of the original cause.
Earlier accepted edits and pending creations are removed; scalar/reference/
default/schema readings, previously unread values and retained list/map/reference
collection views return to the pinned start state. Captured immutable provider
snapshots retain their original pending capture.

Further writes in the failed transaction refuse, end acknowledges the saved
failure, and the next transaction reuses the same instances and retained mutable
views with a fresh attempt UUID and no consumed change number. Recovery refusal
can be retried without closing the session. Another unit's staged transaction
is unaffected. Explicit storage close still invalidates access. Separate tests
keep unrelated read I/O and unknown commit outcomes out of the staging rollback
path; unknown commit failures retain their pending readable state and refuse
new writes. The typed error preserves its I/O cause, identities and OS fields.

## Native integration boundary

The adapter exercises public provider operations using Test Py snapshots and
rollback. This proves the Python object/cache/collection behavior and agreed
error contract. The native Python binding is not implemented by this package;
actual native mapping and stopped journal writer recovery require their own
Engine/Shared integration tests. No native durability, power-off recovery or
sealed restart acceptance is claimed. Engine owns its separate same-session
provider and journal tests. See [implementation](IMPLEMENTATION.md) and Core Py's
[error contract](../../gyldan-core-py/dev-docs/CATALOG_AND_HISTORY_API.md).
