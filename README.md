# gyldan-python

Python 3.12+ objects, transactions, queries, folders and schema migrations over
`gyldan-core-py`.
The object layer runs on `gyldan-test-py` without any C++ module. Classes are
generated from committed concept metadata using released YIDL templates.

```python
from gyldan import ObjectHandle, concept, concept_property, query
from gyldan_testing import MemoryStorage

database = MemoryStorage()
handle = ObjectHandle(database.get_handle("example"))

@concept
class Book:
    title: str = concept_property(required=True)

with handle.transaction():
    handle.define(Book)
with handle.transaction():
    dune = handle.create("Book", title="Dune")
q = query(handle.get_class("Book"))
assert q.where(q.title == "Dune").first() is dune
```

Apply a decorated class in a transaction to create its concept or reconcile
its own fields. An unchanged definition produces no writes. A field omitted
from a later declaration is detached. A type change must be compatible with
the values already stored for the field. Supply a validator with
`concept_property(validator=rule)` to add or replace it.

Subclass a decorated class to express inheritance and install the parent
first. `@concept(parents=("FolderEntry",))` can refer to a concept already visible
to the handle. Annotate a property with a declared class for a reference to
that concept. Use `list[str]` for an ordered list of strings or `list[Note]`
for an ordered list of references to a declared `Note` concept. Use
`dict[QueryKey, int]` or `dict[QueryKey, Note]` for a map of values or
references. Import `QueryKey` from `gyldan`. Map reads and writes accept raw
boolean, integer, real and string keys, and iteration yields tagged `QueryKey`
objects. Dictionary annotations take `QueryKey` as their key type.
An existing field must retain its list, map or single-value shape when
reconciled. Set `required=True` when declaring a new field. Create data objects
through the handle after committing the schema.

Use `payload: bytes`, `list[bytes]`, or `dict[QueryKey, bytes]` for immutable
binary values. A scalar or selected entry supports substring queries such as
`q.payload.contains(b"\x00\xff")`. A whole collection's `contains` searches
for an entry equal to the supplied value. Byte order follows unsigned
lexicographic comparison, with shorter equal prefixes first.

Use `order_by(q.path.asc())` or `order_by(q.path.desc())` to order results by
a list of numbers, big integers, strings, bytes or booleans. Lists compare element
by element in index order, with a shorter equal prefix first in ascending
order. For example, `[1, 2]` precedes `[1, 10]`. A list with no entries or
with a NaN value uses the sort term's missing-value placement. Multiple sort
terms are applied in the given order, with the instance ID breaking final ties.

The distribution supplies the pure object layer. The `gyldan-shared-py` plugin
supplies native Core handles, file-backed catalogs and logging controls.
See the implementation notes for provider boundaries, tagged map keys,
provenance and validation scope. [Implementation](dev-docs/IMPLEMENTATION.md).

## Schema migrations

Install the migration vocabulary in a transaction. Configure a runner on the
idle handle when you trust the stored Python source. Preflight reads the
committed views. An eligible report supplies the token that lets the caller
stage the new definition and its Migration record in one transaction.

This Reference-provider example renames a note's `body` to `text`. The converter
reads only the record being migrated.

```python
from gyldan import ObjectHandle, concept
from gyldan.migrations import (
    check_migrations,
    configure_runner,
    install,
    prepare_schema_change,
    run_migrations,
    stage_schema_change,
)
from gyldan_testing import MemoryStorage

database = MemoryStorage()
handle = ObjectHandle(database.get_handle("notes"))
configure_runner(handle)

@concept
class Note:
    body: str

with handle.transaction():
    install(handle)
    handle.define(Note)
with handle.transaction():
    note = handle.create("Note", body="First draft")

@concept(name="Note")
class RevisedNote:
    text: str

source = """\
class RenameBody:
    def migrator(self, old, new):
        new.text = old.body
"""
prepared = prepare_schema_change(handle, {
    "name": "rename_body",
    "definition": RevisedNote,
    "migrator": {"source": source, "class_name": "RenameBody"},
})
report = check_migrations(prepared)
assert report.eligible
with handle.transaction() as transaction:
    stage_schema_change(transaction, prepared, report.token)

with handle.transaction():
    assert run_migrations(handle, "Note") == 1
    assert note.text == "First draft"
    handle.rollback()

with handle.transaction():
    assert run_migrations(handle, handle.get_concept("Note")) == 1
    assert run_migrations(handle, "Note") == 0
```

Call `run_migrations` in an active writable transaction. Pass a concept name
or a concept object from the same handle to select visible instances of that
concept and its derived concepts. The return value counts newly converted
records. Already staged or applied records do not count. A successful run
remains pending until the caller commits. A conversion or validation failure
discards that run's entire batch and leaves earlier work in the caller's
transaction. If the exception leaves a transaction context, that context
rolls back the transaction.

A live read can also stage a conversion. When it starts a transaction, use
`handle.commit()` or `handle.rollback()` to end the attempt, or enter a normal
transaction context to adopt it. Fixed historical views keep their captured
data and definitions.

Keep every converter record-local. Reading another record, even via a
reference or through the same handle, is unsupported in alpha. This also
applies to records on different overlays or COW handles. If a conversion
depends on such data, resolve it in ordinary application code, store the chosen
inputs on each record to be migrated, and commit them before preflight.
Keep database writes and external side effects outside the converter.

## Diagnostics

Diagnostic configuration forwards to the selected provider:

```python
import gyldan
from gyldan_shared import Catalog

with Catalog("./data").open() as database:
    path = gyldan.enable_logging(database, "debug")
    gyldan.set_log_level(database, "warning", category="files")
    gyldan.disable_logging(database)
```

`enable_logging_in(database, directory, level="warning")` selects a directory.
The native Shared plugin owns worker startup, joining and normal-interpreter-exit
cleanup. Its Python-only `GYLDAN_ENABLE_LOGS` switch enables logging during native
opening. The reference-memory package remains separate and does not acquire a
native file logger through this facade.

Proven staging failures roll back live object and collection state while
allowing a new transaction in the same open session. See the
[rollback contract and 15-profile GCI qualification](dev-docs/STAGING_ROLLBACK_VALIDATION.md).
